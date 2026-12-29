"""Sending files between real desktop apps through the real server: directly, through the server, and when it goes wrong.

On Linux two apps with a screen each, on Windows one app and a computer without
a window (device.py). Direct connections use the private address this machine
has, because the app refuses the loopback address.
"""
import hashlib
import json
import os
import shutil
import statistics
import sys
import threading
import time
import uuid

import websocket

from harness import WINDOWS, WORK, App, Device, MemoryWatch, Network, Report, Server, print_logs, wait

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"
MIB = 1024 * 1024
RELAY_LIMIT = 100 * MIB  # The server's default.
AN, BINH, PLAIN, PLAIN_TOO = "Máy của An", "Máy của Bình", "Máy không mã hóa", "Máy không mã hóa nữa"
TITLE, CHOOSE_TITLE = "Gửi tệp", "Chọn tệp để gửi"

report = Report(f"Sending files, {'Windows' if WINDOWS else 'Linux'}")
# Little memory on purpose: the server passes files on, it must not collect them.
# More goes through it here than one account may send in a day.
server = Server(18100, JAVA_TOOL_OPTIONS="-Xmx256m", CC_FILE_RELAY_DAILY_MiB="-1")
networks = {}
source = WORK / "source"
source.mkdir(parents=True, exist_ok=True)
long_files = []


def network(name):
    networks[name] = Network(server.port)
    return networks[name].url


if WINDOWS:
    import win32con

    import windows_desktop as desktop

    folder = WORK / "files-an-received"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    an = desktop.WindowsApp("files-an", "vi", {"device_name": AN, "default_file_download_location": str(folder)})
    an.received = folder
    network("files-an")
    binh = Device("files-binh", network("files-binh"), ACCOUNT, PASSWORD, BINH)
    KEYS = {"Return": win32con.VK_RETURN, "Tab": win32con.VK_TAB, "Escape": win32con.VK_ESCAPE, "o": ord("O")}

    def press(key, **modifiers):
        an.key(KEYS[key], **modifiers)

    type_text, find_window = an.type, desktop.window
else:
    from screen import Screen, sign_in

    def computer(name, language, device_name):
        app = App(name, language, {"device_name": device_name}, Screen())
        app.received = app.home / "Downloads" / "ClipCascade"  # Nothing is chosen, so this is the usual place.
        network(name)
        return app

    an, binh = computer("files-an", "vi", AN), computer("files-binh", "en", BINH)
    press, type_text, find_window = an.screen.key, an.screen.type, an.screen.window

# These two have end-to-end encryption switched off.
plain, plain_too = (
    Device(name, server.url, ACCOUNT, PASSWORD, title, encrypted=False, clipboard=False)
    for name, title in (("files-plain", PLAIN), ("files-plain-too", PLAIN_TOO)))
apps = [an, binh, plain, plain_too]
NAMES = {an: AN, binh: BINH, plain: PLAIN, plain_too: PLAIN_TOO}


# What the checks do ----------------------------------------------------------

def files(app, do, **values):
    return app.ask("files", do=do, **values)


def names(app):
    return sorted(device["name"] for device in files(app, "state")["devices"])


def find(app, transfer_id):
    return next((found for found in files(app, "state")["transfers"] if found["id"] == transfer_id), None)


def see_each_other(*group, seconds=30):
    started = time.monotonic()
    for app in group:
        expected = {NAMES[other] for other in group if other is not app}
        wait(lambda: expected <= set(names(app)), f"{app.name} to see {expected}", seconds, 0.05)
    return time.monotonic() - started


def send(app, target, *paths):
    transfer_id, = files(app, "send", to=NAMES[target], paths=[str(path) for path in paths])
    return transfer_id


def moving(app, transfer_id, seconds=30, least=1):
    """Until some of it is written on the other side."""
    def look():
        found = find(app, transfer_id)
        assert found is None or found["reason"] is None, f"{app.name}: ended early: {found['reason']}"
        return found is not None and found["done"] >= least and found

    return wait(look, f"{app.name} to be in the middle of it", seconds, 0.005)


def end(app, transfer_id, seconds=60):
    def look():
        found = find(app, transfer_id)
        return found is not None and found["phase"] == "ended" and found

    return wait(look, f"{app.name}: the end of the transfer", seconds, 0.02)


def ends(expected, transfer_id, seconds=60):
    """`expected` is {app: reason}."""
    found = {app: end(app, transfer_id, seconds) for app in expected}
    reasons = {app.name: transfer["reason"] for app, transfer in found.items()}
    assert reasons == {app.name: reason for app, reason in expected.items()}, reasons
    return next(iter(found.values()))


def digest(path):
    with open(path, "rb") as content:
        return hashlib.file_digest(content, "sha256").digest()


def random_file(name, size):
    path = source / name
    with open(path, "wb") as target:
        for start in range(0, size, MIB):
            target.write(os.urandom(min(MIB, size - start)))
    return path


def long_file(name, mib):
    """Large, but takes no time to make. For transfers that are not meant to end. Replaces the one before."""
    path = source / name
    for old in long_files:
        old.unlink(missing_ok=True)
    long_files[:] = [path]
    path.write_bytes(b"start")
    if WINDOWS:
        desktop.stretch(path, mib * MIB)  # Python's own way writes every zero, and the disk is busy for minutes.
    else:
        os.truncate(path, mib * MIB)
    return path


def saved(app):
    return sorted(path.name for path in app.received.iterdir()) if app.received.exists() else []


def empty(app):
    for path in app.received.iterdir() if app.received.exists() else ():
        path.unlink()


def nothing_left(app):
    """Not even a hidden part file. Windows may need a moment to let go of it."""
    wait(lambda: not saved(app), f"{app.name} to clean up; it still has {saved(app)}", 5)


def arrives_whole(app, target, *paths, way, seconds=60):
    empty(target)
    started = time.monotonic()
    transfer_id = send(app, target, *paths)
    found = ends({app: "done", target: "done"}, transfer_id, seconds)
    took = time.monotonic() - started
    assert found["way"] == way, f"it went by {found['way']}"
    assert saved(target) == sorted(path.name for path in paths), saved(target)
    for path in paths:
        assert digest(target.received / path.name) == digest(path), f"{path.name} differs"
    empty(target)
    return took


def both_ways_at_once(way):
    paths = {an: random_file("đi.bin", 40 * MIB), binh: random_file("về.bin", 40 * MIB)}
    started = time.monotonic()
    ids = [send(an, binh, paths[an]), send(binh, an, paths[binh])]
    for transfer_id in ids:
        assert ends({an: "done", binh: "done"}, transfer_id)["way"] == way
    seconds = time.monotonic() - started
    for app, target in ((an, binh), (binh, an)):
        assert digest(target.received / paths[app].name) == digest(paths[app]), f"{paths[app].name} differs"
        empty(target)
    return f"40 MiB each way in {seconds:.1f} s, identical"


def direct(enabled):
    for app in apps:
        if app.process is not None and app.process.poll() is None:
            addresses = files(app, "direct", enabled=enabled)
    return addresses


def leave(app):
    app.quit()


def come_back(app):
    app.start()
    if isinstance(app, Device):
        return
    app.wait_ready(40)


# The clipboard while files move

def copy_text(app, text):
    if isinstance(app, Device):
        app.ask("copy", text=text)
    elif WINDOWS:
        desktop.copy("text", text)
    else:
        app.screen.copy(text)


def text_of(app):
    if isinstance(app, Device):
        return (app.ask("texts") or [None])[-1]
    return desktop.clipboard_text() if WINDOWS else app.screen.text()


class Clipboard:
    """Copies a text every half second and measures when it is on the other computer, both ways."""

    def __enter__(self):
        self.delays, self.lost = [], []
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._copy, daemon=True)
        self._thread.start()
        return self

    def _copy(self):
        number = 0
        while not self._stopped.is_set():
            app, target = (an, binh) if number % 2 else (binh, an)
            text = f"trong lúc gửi tệp {time.time()} {number}"
            copy_text(app, text)
            started = time.monotonic()
            try:
                wait(lambda: text_of(target) == text, "", 20, 0.01)
                self.delays.append(time.monotonic() - started)
            except AssertionError:
                self.lost.append(f"{app.name}: {text}")
            number += 1
            self._stopped.wait(0.6)

    def __exit__(self, *_):
        self._stopped.set()
        self._thread.join(25)

    def __str__(self):
        assert len(self.delays) >= 5 and not self.lost, f"texts that did not arrive: {self.lost}; delays: {self.delays}"
        assert max(self.delays) < 3, f"too slow: {self.delays}"
        return (f"{len(self.delays)} texts copied meanwhile arrived after {statistics.median(self.delays) * 1000:.0f} ms, "
                f"at worst {max(self.delays) * 1000:.0f} ms")


# The checks ------------------------------------------------------------------

web = None


def start():
    global web
    seconds = server.start()
    server.add_user(ACCOUNT, PASSWORD)
    web = server.web(ACCOUNT, PASSWORD)
    for app in (an, binh):
        app.start()
        if isinstance(app, Device):
            continue
        if WINDOWS:
            desktop.sign_in(app, networks[app.name].url, ACCOUNT, PASSWORD)
        else:
            sign_in(app, PASSWORD, networks[app.name].url, ACCOUNT)
    an.wait_ready(60)
    if not WINDOWS:
        binh.wait_ready(60)
    found = see_each_other(an, binh)
    addresses = direct(True)
    assert addresses, "this machine has no private address, so nothing can go directly"
    return f"server up in {seconds:.1f} s; both see each other {found:.1f} s after signing in; addresses {addresses}"


def device_count():
    """What the web page shows."""
    return web.get(server.url + "/connected-devices", timeout=10).json()["count"]


def counted(expected):
    wait(lambda: device_count() == expected, f"the web page to show {expected} devices; it shows {device_count()}", 10, 0.2)
    return f"{expected} devices"


def by_hand():
    """Open the window from the tray menu, choose a file in the system's own window, press Send."""
    empty(binh)
    path = random_file("bao-cao.bin", 3 * MIB)
    an.ask("click", key="files")
    handle = wait(lambda: find_window(TITLE), "the window", 30, 0.05)
    time.sleep(1.5)
    if WINDOWS:
        desktop.click(handle, 30, 45)
    choose(path)
    press("Return")  # The cursor is on Send.
    wait(lambda: files(an, "state")["transfers"], "the transfer in the list", 10)
    transfer_id = files(an, "state")["transfers"][0]["id"]
    assert ends({an: "done", binh: "done"}, transfer_id)["way"] == "tcp"
    assert digest(binh.received / path.name) == digest(path), "the file differs"
    empty(binh)
    # And the button in the list that ends a transfer.
    choose(long_file("phim-dai.bin", 4096))
    press("Return")
    wait(lambda: files(an, "state")["transfers"][0]["id"] != transfer_id, "the second transfer", 10)
    transfer_id = files(an, "state")["transfers"][0]["id"]
    moving(an, transfer_id)
    time.sleep(0.5)
    for _ in range(2):  # Past "Clear finished".
        press("Tab")
    press("Return")
    ends({an: "cancelled_here", binh: "cancelled_there"}, transfer_id, 20)
    nothing_left(binh)
    press("Escape")
    wait(lambda: not find_window(TITLE), "the window to close", 10)
    return "sent 3 MB, then cancelled a large one with its button"


def choose(path):
    press("o", control=True)
    wait(lambda: find_window(CHOOSE_TITLE), "the window for choosing files", 20, 0.05)
    time.sleep(1)
    type_text(str(path))
    time.sleep(0.3)
    press("Return")
    wait(lambda: not find_window(CHOOSE_TITLE), "it to close", 10)
    time.sleep(0.7)


def vietnamese_names(app, target, way):
    paths = [random_file(name, size) for name, size in (
        ("Báo cáo quý 4 – Đường Nguyễn Huệ.pdf", 2 * MIB + 17), ("ảnh chụp (1).png", 300_000), ("trống.txt", 0),
        ("Hợp đồng thuê nhà ở Thừa Thiên Huế, bản cuối cùng đã ký.docx", 256 * 1024), ("một.bin", 1))]
    times = [arrives_whole(one, other, *paths, way=way) for one, other in ((app, target), (target, app))]
    return f"5 files each way, identical, {times[0]:.1f} s and {times[1]:.1f} s"


def told():
    """What a person hears when files have arrived."""
    line = next((line for line in binh.notifications() if "bao-cao.bin" in line), None)
    assert line and AN in line and str(binh.received) in line, binh.notifications()
    return line


def big_file(app, target):
    path = random_file("phim 300 MB.mkv", 300 * MIB)
    with MemoryWatch(sender=app.process.pid, receiver=target.process.pid, server=server.process.pid) as watch:
        seconds = arrives_whole(app, target, path, way="tcp", seconds=180)
    path.unlink()
    assert watch.more("sender") < 60 and watch.more("receiver") < 60, str(watch)
    return f"{seconds:.1f} s, {300 / seconds:.0f} MiB/s; {watch}"


def clipboard_meanwhile():
    """While something is under way all the time, straight from one to the other."""
    transfer_id = send(an, binh, long_file("dài.bin", 6 * 1024))
    moving(an, transfer_id)
    with Clipboard() as clipboard:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and find(an, transfer_id)["reason"] is None:
            time.sleep(0.1)
        done = find(an, transfer_id)["done"]
        files(an, "cancel", id=transfer_id)
    ends({an: "cancelled_here", binh: "cancelled_there"}, transfer_id)
    nothing_left(binh)
    assert done > 300 * MIB, f"only {done / MIB:.0f} MiB moved meanwhile, too little to tell"
    return f"{clipboard}; {done / MIB:.0f} MiB went by"


def cancelling(way):
    path = long_file("hủy.bin", 4096 if way == "tcp" else 95)
    delays = []
    for app, reasons in ((an, ("cancelled_here", "cancelled_there")), (binh, ("cancelled_there", "cancelled_here"))):
        transfer_id = send(an, binh, path)
        found = moving(an, transfer_id)
        assert found["way"] == way, found["way"]
        files(app, "cancel", id=transfer_id)
        started = time.monotonic()
        ends(dict(zip((an, binh), reasons)), transfer_id, 15)
        delays.append(time.monotonic() - started)
        nothing_left(binh)
    return f"both sides knew after {delays[0]:.1f} s (sender cancels) and {delays[1]:.1f} s (receiver cancels)"


def receiving_switched_off():
    files(binh, "receive", enabled=False)
    try:
        transfer_id = send(an, binh, random_file("a.bin", 10))
        ends({an: "declined_off"}, transfer_id)
        assert find(binh, transfer_id) is None and not saved(binh)
    finally:
        files(binh, "receive", enabled=True)
    arrives_whole(an, binh, source / "a.bin", way="tcp")


def busy():
    """Two computers send to a third at once: the second hears that it is taken."""
    first = send(an, binh, long_file("dài.bin", 4096))
    moving(an, first)
    # One device cannot offer two at a time, so the second offer comes from another one.
    third = Device("files-third", server.url, ACCOUNT, PASSWORD, "Máy thứ ba", clipboard=False)
    apps.append(third)
    NAMES[third] = "Máy thứ ba"
    third.start()
    try:
        see_each_other(an, binh, third)
        if find(an, first)["reason"] is None:
            ends({third: "declined_busy"}, send(third, binh, source / "a.bin"))
        else:
            raise AssertionError("the first transfer ended too early for this check")
        files(an, "cancel", id=first)
        ends({an: "cancelled_here", binh: "cancelled_there"}, first)
        arrives_whole(third, binh, source / "a.bin", way="tcp")
    finally:
        third.quit()


def file_changes():
    grown = long_file("đang ghi.log", 700)
    transfer_id = send(an, binh, grown)
    moving(an, transfer_id)
    with open(grown, "ab") as target:
        target.write(b"more")
    ends({an: "changed", binh: "failed_there"}, transfer_id)
    nothing_left(binh)
    shorter = long_file("bị cắt.bin", 3000)
    transfer_id = send(an, binh, shorter)
    moving(an, transfer_id)
    os.truncate(shorter, 1000)
    ends({an: "changed", binh: "failed_there"}, transfer_id)
    nothing_left(binh)
    return "one grew, one was cut; nothing was kept"


def receiver_quits(way):
    path = long_file("dài.bin", 4096 if way == "tcp" else 95)
    transfer_id = send(an, binh, path)
    moving(an, transfer_id)
    started = time.monotonic()
    leave(binh)
    found = end(an, transfer_id, 40)
    seconds = time.monotonic() - started
    nothing_left(binh)
    wait(lambda: BINH not in names(an), "the list without it", 10)
    come_back(binh)
    direct(way == "tcp")
    back = see_each_other(an, binh)
    assert found["reason"] in ("cancelled_there", "connection", "gone"), found["reason"]
    arrives_whole(an, binh, source / "a.bin", way=way)
    return f"the sender says {found['reason']!r} after {seconds:.1f} s; after the restart they saw each other in {back:.1f} s"


def receiver_crashes(way):
    transfer_id = send(an, binh, long_file("dài.bin", 4096 if way == "tcp" else 95))
    moving(an, transfer_id)
    started = time.monotonic()
    binh.kill()
    found = end(an, transfer_id, 40)
    seconds = time.monotonic() - started
    assert found["reason"] == ("connection" if way == "tcp" else "gone"), found["reason"]
    left = saved(binh)
    assert len(left) == 1 and left[0].endswith(".part"), left
    come_back(binh)
    nothing_left(binh)
    direct(way == "tcp")
    see_each_other(an, binh)
    arrives_whole(an, binh, source / "a.bin", way=way)
    return f"the sender says {found['reason']!r} after {seconds:.1f} s; the part file was removed at the next start"


def server_restarts(way):
    """A direct transfer goes on without the server, one through the server ends."""
    path = long_file("dài.bin", 4096 if way == "tcp" else 95)
    server.saved()  # The receiver has signed in again just now.
    transfer_id = send(an, binh, path)
    moving(an, transfer_id)
    stopping = threading.Thread(target=server.stop)
    stopping.start()
    if way == "tcp":
        wait(lambda: files(an, "state")["state"] != "ready", "noticing that the server is gone", 20)
        without = find(an, transfer_id)
        assert without["reason"] is None, f"ended with {without['reason']}"
        ends({an: "done", binh: "done"}, transfer_id, 120)
        assert (binh.received / path.name).stat().st_size == path.stat().st_size
        empty(binh)
        detail = f"{(without['total'] - without['done']) / MIB:.0f} MiB of it went without the server"
    else:
        ends({an: "connection", binh: "connection"}, transfer_id, 30)
        nothing_left(binh)
        detail = "both sides say that the connection was lost, nothing is left"
    stopping.join()
    server.start()
    seconds = see_each_other(an, binh, seconds=60)
    if isinstance(binh, Device):
        binh.ask("reconnect")  # Its clipboard does not do that by itself.
    arrives_whole(an, binh, source / "a.bin", way=way)
    arrives_whole(binh, an, source / "a.bin", way=way)
    global web
    web = server.web(ACCOUNT, PASSWORD)
    return f"{detail}; they found each other {seconds:.1f} s after the server was back"


def different_encryption():
    plain.start()
    see_each_other(an, binh, plain)
    for app, target in ((an, plain), (plain, an)):
        started = time.monotonic()
        transfer_id = send(app, target, source / "a.bin")
        ends({app: "encryption"}, transfer_id)
        assert find(target, transfer_id) is None and not saved(target)
        assert time.monotonic() - started < 5, "it took too long"
    arrives_whole(an, binh, source / "a.bin", way="tcp")
    return "each side is told why; the encrypted two still work"


def without_encryption():
    plain_too.start()
    see_each_other(plain, plain_too)
    seconds = []
    for way in ("tcp", "relay"):
        direct(way == "tcp")
        seconds.append(vietnamese_names(plain, plain_too, way))
    direct(True)
    plain.quit()
    plain_too.quit()
    return f"direct: {seconds[0]}; through the server: {seconds[1]}"


def exactly_the_limit():
    """The largest the server passes on, with copies going on meanwhile."""
    path = random_file("đúng 100 MB.bin", RELAY_LIMIT)
    with MemoryWatch(sender=an.process.pid, receiver=binh.process.pid, server=server.process.pid) as watch:
        with Clipboard() as clipboard:
            seconds = arrives_whole(an, binh, path, way="relay", seconds=180)
    assert watch.more("sender") < 60 and watch.more("receiver") < 60, str(watch)
    return f"{seconds:.1f} s of which 8 s looking for a direct way; {clipboard}; {watch}"


def above_the_limit():
    path = long_file("quá mức.bin", 101)
    started = time.monotonic()
    ends({an: "unreachable", binh: "unreachable"}, send(an, binh, path))
    seconds = time.monotonic() - started
    nothing_left(binh)
    # An app that does not know the limit is stopped by the server.
    files(an, "believe_limit", limit=-1)
    try:
        found = ends({an: "too_large", binh: "failed_there"}, send(an, binh, path), 90)
    finally:
        files(an, "believe_limit", limit=RELAY_LIMIT)
    nothing_left(binh)
    assert found["done"] <= RELAY_LIMIT + MIB, found["done"]
    return f"both told after {seconds:.1f} s; without knowing the limit the sender got {found['done'] / MIB:.0f} MiB through"


def slow_line():
    """The receiver's connection takes 200 KB/s. The transfer waits for it and the server keeps nothing."""
    path = random_file("mạng chậm.bin", 5 * MIB)
    networks[binh.name].rate = 200_000
    try:
        with MemoryWatch(server=server.process.pid) as watch:
            seconds = arrives_whole(an, binh, path, way="relay", seconds=120)
        transfer_id = send(an, binh, path)
        moving(an, transfer_id)
        time.sleep(3)
        started = time.monotonic()
        files(an, "cancel", id=transfer_id)
        ends({an: "cancelled_here", binh: "cancelled_there"}, transfer_id, 60)
        cancelled = time.monotonic() - started
    finally:
        networks[binh.name].rate = None
    nothing_left(binh)
    return f"5 MiB in {seconds:.0f} s; after a cancel the receiver heard it {cancelled:.1f} s later; {watch}"


class Raw:
    """A device that follows no rules."""

    def __init__(self, name):
        session = server.web(ACCOUNT, PASSWORD)
        self.socket = websocket.create_connection(
            server.url.replace("http", "ws") + "/filesharing", timeout=20,
            header=[f"Cookie: JSESSIONID={session.cookies['JSESSIONID']}"])
        self.socket.send(json.dumps({"type": "HELLO", "version": 1, "name": name, "kind": "linux"}))
        self.id = self.next("WELCOME")["id"]

    def next(self, kind):
        while True:
            opcode, data = self.socket.recv_data()
            if opcode == websocket.ABNF.OPCODE_CLOSE:
                raise ConnectionError(f"closed: {data!r}")
            if opcode == websocket.ABNF.OPCODE_TEXT and (message := json.loads(data))["type"] == kind:
                return message

    def flood(self, target, count):
        frame = uuid.UUID(target).bytes + uuid.uuid4().bytes + os.urandom(256 * 1024)
        for _ in range(count):
            self.socket.send_binary(frame)


def receivers_that_do_not_read():
    """Five devices get 60 MB each and read nothing. The server gives up on them, and on nobody else."""
    before = device_count()
    with MemoryWatch(server=server.process.pid) as watch:
        stuck = [Raw(f"đứng im {number}") for number in range(5)]
        flooder = Raw("gửi ào ạt")
        started = time.monotonic()
        for device in stuck:
            flooder.flood(device.id, 230)
        flooded = time.monotonic() - started
        seconds = arrives_whole(an, binh, random_file("lúc đó.bin", 20 * MIB), way="relay")
        assert device_count() == before, "the web page counts them as devices"
    log = server.log()
    assert log.count("is too slow, closing it") >= 5, "the server kept them"
    assert "OutOfMemoryError" not in log
    wait(lambda: not any(name.startswith("đứng im") for name in names(an)), "them to leave the list", 60, 0.2)
    flooder.socket.close()
    for device in stuck:
        device.socket.shutdown()
    return f"300 MB taken in {flooded:.1f} s and dropped; a 20 MiB file of others passed in {seconds:.1f} s; {watch}"


def direct_mode_server():
    """A server that only introduces devices to each other passes files on as well."""
    other = Server(18110, CC_P2P_ENABLED="true", CC_P2P_STUN_URL="", CC_FILE_RELAY_LIMIT_MiB="3")
    pair = [Device(f"files-p2p-{number}", other.url, ACCOUNT, PASSWORD, title, clipboard=False)
            for number, title in enumerate(("Máy P2P một", "Máy P2P hai"))]
    try:
        other.start()
        other.add_user(ACCOUNT, PASSWORD)
        for device in pair:
            NAMES[device] = device.options["name"]
            device.start()
        see_each_other(*pair)
        arrives_whole(*pair, random_file("p2p.bin", 5 * MIB), way="tcp")
        for device in pair:
            assert files(device, "direct", enabled=False)
        ends({pair[0]: "unreachable", pair[1]: "unreachable"}, send(*pair, source / "p2p.bin"))
        arrives_whole(*pair, random_file("nhỏ.bin", 2 * MIB), way="relay")
    finally:
        for device in pair:
            device.kill()
        other.stop()
    return "directly and through the server; its own limit of 3 MiB is kept"


def signing_out():
    """The others see it leave, and it cannot come back without a password."""
    an.quit("logout")
    wait(lambda: AN not in names(binh), "the other list without it", 10)


def password_changed():
    """An old login ends here too, and the window says what to do instead of trying for ever."""
    server.change_password(ACCOUNT, PASSWORD, "Mat-khau-moi-2027")
    started = time.monotonic()
    wait(lambda: files(binh, "state")["state"] == "sign_in", "the app to ask for a new sign-in", 40, 0.1)
    assert not names(binh), "it still lists devices"
    return f"after {time.monotonic() - started:.1f} s"


def packaged_app():
    """The finished ClipCascade.exe takes a file, and sends it back from its own window."""
    leave(an)
    received = WORK / "packaged-received"
    received.mkdir(exist_ok=True)
    app = desktop.PackagedApp(os.environ["E2E_EXE"], {
        "language": "vi", "device_name": "Bản đóng gói", "default_file_download_location": str(received)})
    app.received = received
    app.start()
    try:
        desktop.sign_in(app, server.url, ACCOUNT, PASSWORD)
        wait(lambda: "Bản đóng gói" in names(binh), "it to appear in the list", 60, 0.2)
        path = random_file("den-ban-dong-goi.bin", 40 * MIB)
        with MemoryWatch(app=app.main_pid()) as watch:
            transfer_id, = files(binh, "send", to="Bản đóng gói", paths=[str(path)])
            found = ends({binh: "done"}, transfer_id)
        assert found["way"] == "tcp" and digest(received / path.name) == digest(path), "the file differs"
        # Now by hand. `press` and `type_text` type for whichever window is in front.
        time.sleep(3)
        app.choose_in_tray("Gửi tệp…")
        handle = wait(lambda: find_window(TITLE), "its window", 60, 0.1)
        time.sleep(2)
        desktop.click(handle, 30, 45)
        empty(binh)
        choose(received / path.name)
        press("Return")
        wait(lambda: files(binh, "state")["transfers"][0]["direction"] == "receive", "its offer", 20)
        ends({binh: "done"}, files(binh, "state")["transfers"][0]["id"])
        assert digest(binh.received / path.name) == digest(path), "the file differs on the way back"
        app.choose_in_tray("Thoát")
        wait(lambda: "Bản đóng gói" not in names(binh), "it to leave the list", 20, 0.2)
    finally:
        app.kill()
        if app.log():
            print("--- packaged app ---\n" + app.log()[-3000:])
    return f"40 MiB each way, identical; {watch}"


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run, **options):
        if not only or any(part in title for part in only):
            report.check(title, run, **options)

    report.need("Sign in on two computers that find each other", start)
    check("The web page counts devices, not their connections for files", lambda: counted(2))
    random_file("a.bin", 10)
    check("Send and cancel in the window", by_hand)
    if not WINDOWS:
        check("The receiver is told", told)
    check("Direct: Vietnamese names", lambda: vietnamese_names(an, binh, "tcp"))
    check("Direct: 300 MB", lambda: big_file(an, binh))
    check("Direct: 300 MB the other way", lambda: big_file(binh, an))
    check("Direct: the clipboard meanwhile", clipboard_meanwhile)
    check("Direct: cancel from both sides", lambda: cancelling("tcp"))
    check("Direct: both ways at once", lambda: both_ways_at_once("tcp"))
    check("Receiving switched off", receiving_switched_off)
    check("The receiver is busy", busy)
    check("The file changes while it is sent", file_changes)
    check("Direct: the receiver quits", lambda: receiver_quits("tcp"))
    check("Direct: the receiver crashes", lambda: receiver_crashes("tcp"))
    check("Direct: the server restarts", lambda: server_restarts("tcp"))
    check("Another encryption setting", different_encryption)
    check("Encryption off", without_encryption)
    direct(False)
    check("Relay: Vietnamese names", lambda: vietnamese_names(an, binh, "relay"))
    check("Relay: 100 MiB, exactly the limit", exactly_the_limit)
    check("Relay: above the limit", above_the_limit)
    check("Relay: cancel from both sides", lambda: cancelling("relay"))
    check("Relay: both ways at once", lambda: both_ways_at_once("relay"))
    check("Relay: a slow line", slow_line)
    check("Relay: the receiver quits", lambda: receiver_quits("relay"))
    check("Relay: the receiver crashes", lambda: receiver_crashes("relay"))
    check("Relay: the server restarts", lambda: server_restarts("relay"))
    check("Relay: receivers that do not read", receivers_that_do_not_read)
    check("The web page still counts right", lambda: counted(2))
    direct(True)
    if not WINDOWS:
        check("A server in direct mode", direct_mode_server)
    elif os.environ.get("E2E_EXE"):
        check("The packaged app", packaged_app)
        return
    check("Signing out", signing_out)
    check("The web page counts one less", lambda: counted(1))
    check("The password changes on the web page", password_changed)


try:
    main()
finally:
    server.stop()
    for app in apps:
        app.kill()
        if getattr(app, "screen", None) is not None:
            app.screen.close()
    code = report.finish()
    if code:
        print_logs([app for app in apps if app.process is not None], [server])
sys.exit(code)
