"""Sending files while the network breaks, and whole folders, between two real desktop apps through the real server.

Every connection of an app takes a way that this check can break: `networks` to the
server, `wire` straight to the other computer. One device at the end is version 3.11.0.

With E2E_NO_WINDOWS set both computers have no window, to repeat checks by hand.
"""
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import unicodedata
from pathlib import Path

from file_steps import (
    MIB, NAMES, arrives_whole, come_back, digest, empty, ends, files, find, long_file, moving, names, nothing_left,
    random_file, saved, see_each_other, send, source)
from harness import REPO, WINDOWS, WORK, App, Device, MemoryWatch, Network, Report, Server, Wire, print_logs, wait

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"
AN, BINH = "Máy của An", "Máy của Bình"
BEFORE = "be9e5e9"  # The last commit of version 3.11.0.
PLAIN = bool(os.environ.get("E2E_NO_WINDOWS"))

report = Report(f"Going on after a break, and folders, {'Windows' if WINDOWS else 'Linux'}")
server = Server(18200, JAVA_TOOL_OPTIONS="-Xmx256m", CC_FILE_RELAY_DAILY_MiB="-1")
networks = {name: Network(server.port) for name in ("resume-an", "resume-binh")}
wire = Wire()


def device(name, title):
    return Device(name, networks[name].url, ACCOUNT, PASSWORD, title, clipboard=False)


if PLAIN:
    an = device("resume-an", AN)
elif WINDOWS:
    import windows_desktop as desktop

    folder = WORK / "resume-an-received"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    an = desktop.WindowsApp("resume-an", "vi", {"device_name": AN, "default_file_download_location": str(folder)})
    an.received = folder
else:
    from screen import Screen, sign_in

    def computer(name, language, title):
        app = App(name, language, {"device_name": title}, Screen())
        app.received = app.home / "Downloads" / "ClipCascade"
        return app

    an = computer("resume-an", "vi", AN)
binh = device("resume-binh", BINH) if PLAIN or WINDOWS else computer("resume-binh", "en", BINH)
apps = [an, binh]
NAMES.update({an: AN, binh: BINH})


# What the checks do ----------------------------------------------------------

def start():
    seconds = server.start()
    server.add_user(ACCOUNT, PASSWORD)
    for app in apps:
        app.start()
        if isinstance(app, Device):
            continue
        if WINDOWS:
            desktop.sign_in(app, networks[app.name].url, ACCOUNT, PASSWORD)
        else:
            sign_in(app, PASSWORD, networks[app.name].url, ACCOUNT)
    for app in apps:
        if not isinstance(app, Device):
            app.wait_ready(60)
        through_the_wire(app)
    found = see_each_other(*apps)
    return f"server up in {seconds:.1f} s; both see each other {found:.1f} s after signing in"


def through_the_wire(app):
    files(app, "wire", port=wire.port)
    assert files(app, "direct", enabled=True), "this machine has no private address, so nothing can go directly"


def straight(possible):
    """Whether the two can reach each other without the server."""
    wire.closed = not possible
    if not possible:
        wire.cut()


def paused(*group, transfer_id, seconds=15):
    for app in group:
        wait(lambda: find(app, transfer_id)["phase"] == "paused", f"{app.name} to wait for the network", seconds, 0.01)


def goes_on(app, transfer_id, seconds=60):
    """How long it takes until more arrives."""
    started, before = time.monotonic(), find(app, transfer_id)["done"]
    wait(lambda: find(app, transfer_id)["done"] > before, f"{app.name} to go on", seconds, 0.01)
    return time.monotonic() - started


def done_whole(app, target, transfer_id, path, way=None, seconds=120):
    found = ends({app: "done", target: "done"}, transfer_id, seconds)
    assert way is None or found["way"] == way, f"it went by {found['way']}"
    assert saved(target) == [path.name], saved(target)
    assert digest(target.received / path.name) == digest(path), "the file differs"
    empty(target)


def tree(top):
    """{path: content} of everything in a folder."""
    return {path.relative_to(top).as_posix(): path.read_bytes() for path in top.rglob("*") if path.is_file()}


# The checks ------------------------------------------------------------------

def line_breaks(app, target):
    path, gaps = random_file("phim.bin", 300 * MIB), []
    wire.rate = 80 * MIB
    try:
        with MemoryWatch(sender=app.process.pid, receiver=target.process.pid) as watch:
            transfer_id = send(app, target, path)
            for share in (0.05, 0.3, 0.32, 0.7):
                moving(app, transfer_id, least=share * path.stat().st_size)
                wire.cut()
                gaps.append(goes_on(target, transfer_id))
            done_whole(app, target, transfer_id, path, "tcp")
    finally:
        wire.rate = None
    assert watch.more("sender") < 60 and watch.more("receiver") < 60, str(watch)
    return f"300 MB, cut 4 times; went on after {', '.join(f'{gap:.1f}' for gap in gaps)} s; {watch}"


def everything_is_gone():
    """Both lose every connection for a while, as when the router restarts."""
    path = random_file("lâu.bin", 200 * MIB)
    wire.rate = 80 * MIB
    transfer_id = send(an, binh, path)
    moving(an, transfer_id, least=50 * MIB)
    for name in networks:
        networks[name].down()
    straight(False)
    paused(an, binh, transfer_id=transfer_id)
    before = find(binh, transfer_id)
    time.sleep(8)
    waiting = find(binh, transfer_id)
    assert waiting["done"] == before["done"] and 580 < waiting["waits"] < 593, waiting
    told = [line for app in apps for line in app.notifications() if "lâu.bin" in line or "10 ph" in line]
    assert not told, f"a pause is no news: {told}"
    wire.rate = None
    straight(True)
    for name in networks:
        networks[name].up()
    seconds = goes_on(binh, transfer_id)
    done_whole(an, binh, transfer_id, path)
    see_each_other(an, binh)
    return f"waited with {before['done'] / MIB:.0f} of 200 MiB; went on {seconds:.1f} s after the network was back"


def silence():
    """Nothing arrives and nobody is told. What is left then goes through the server."""
    path = random_file("phim.bin", 150 * MIB)
    wire.rate = 60 * MIB
    transfer_id = send(an, binh, path)
    moving(an, transfer_id, least=70 * MIB)
    wire.freeze()
    started = time.monotonic()
    paused(an, binh, transfer_id=transfer_id, seconds=45)
    noticed = time.monotonic() - started
    straight(False)
    wire.thaw()
    try:
        done_whole(an, binh, transfer_id, path, "relay")
    finally:
        wire.rate = None
        straight(True)
    return f"noticed after {noticed:.0f} s; the rest went through the server"


def there_and_back():
    """From the direct way to the server and back to the direct way."""
    path = random_file("phim.bin", 90 * MIB)
    wire.rate, networks[binh.name].rate = 60 * MIB, 8 * MIB
    try:
        transfer_id = send(an, binh, path)
        assert moving(an, transfer_id, least=20 * MIB)["way"] == "tcp"
        straight(False)
        paused(an, transfer_id=transfer_id)
        wait(lambda: find(an, transfer_id)["way"] == "relay", "the way through the server", 40)
        on_the_way = moving(an, transfer_id, least=find(an, transfer_id)["done"] + 10 * MIB)["done"]
        straight(True)
        networks[an.name].down()
        paused(an, transfer_id=transfer_id)
        networks[an.name].up()
        done_whole(an, binh, transfer_id, path, "tcp")
    finally:
        wire.rate = networks[binh.name].rate = None
    see_each_other(an, binh)
    return f"direct, through the server until {on_the_way / MIB:.0f} of 90 MiB, direct again"


def one_side_through_the_server(app):
    """Only one of the two has no network for some seconds."""
    path = random_file("ảnh.bin", 60 * MIB)
    straight(False)
    networks[binh.name].rate = 10 * MIB
    try:
        transfer_id = send(an, binh, path)
        moving(an, transfer_id, least=10 * MIB)
        networks[app.name].down()
        paused(an, binh, transfer_id=transfer_id)
        time.sleep(2)
        networks[app.name].up()
        seconds = goes_on(binh, transfer_id)
        networks[binh.name].rate = None
        done_whole(an, binh, transfer_id, path, "relay")
    finally:
        networks[binh.name].rate = None
        straight(True)
    see_each_other(an, binh)
    return f"went on {seconds:.1f} s after the network was back"


def cancel_while_apart():
    """The other one hears of it as soon as it is there again."""
    delays = []
    for app, other in ((an, binh), (binh, an)):
        transfer_id = send(an, binh, long_file("dài.bin", 4096))
        moving(an, transfer_id)
        networks[other.name].down()
        straight(False)
        paused(an, binh, transfer_id=transfer_id)
        files(app, "cancel", id=transfer_id)
        ends({app: "cancelled_here"}, transfer_id, 5)
        time.sleep(1)
        assert find(other, transfer_id)["phase"] == "paused"
        networks[other.name].up()
        started = time.monotonic()
        ends({other: "cancelled_there"}, transfer_id, 30)
        delays.append(time.monotonic() - started)
        nothing_left(binh)
        straight(True)
        see_each_other(an, binh)
    return f"heard {delays[0]:.1f} s and {delays[1]:.1f} s after its network was back"


def sender_crashes():
    """Its next file is taken at once, not declined because of the one that never ends."""
    server.saved()
    transfer_id = send(binh, an, long_file("dài.bin", 4096))
    moving(binh, transfer_id)
    binh.kill()
    paused(an, transfer_id=transfer_id)
    come_back(binh)
    through_the_wire(binh)
    see_each_other(an, binh)
    path = random_file("a.bin", 1000)
    later = send(binh, an, path)
    ends({an: "forgotten"}, transfer_id)
    done_whole(binh, an, later, path)


def vietnamese_folder():
    """1,000 files with names in both Unicode forms, some of zero bytes, deep folders. Returns what has to arrive."""
    top = source / "Ảnh Đà Lạt"
    shutil.rmtree(top, ignore_errors=True)
    folders = ["", "Ngày 1 – Hồ Xuân Hương", "Ngày 2/Đồi chè Cầu Đất", "/".join(f"lớp {number}" for number in range(12)),
               *(f"Đường {number}/Số nhà {number * 3}" for number in range(16))]
    expected = {}
    for number in range(1000):
        name = f"{folders[number % len(folders)]}/Kỷ niệm lần thứ {number} ở Huế.jpg".strip("/")
        path = top / (unicodedata.normalize("NFD", name) if number % 3 == 0 else name)
        path.parent.mkdir(parents=True, exist_ok=True)
        content = os.urandom(0 if number % 50 == 0 else 200 + number * 37 % 60_000)
        path.write_bytes(content)
        expected[unicodedata.normalize("NFC", name)] = content
    (top / "trống" / "cũng trống").mkdir(parents=True)
    (top / "Thumbs.db").write_bytes(b"x")
    return top, expected


def same_tree(expected, received):
    """The same contents. A folder whose name was there in both forms gets a number behind it."""
    found = tree(received)
    assert len(found) == len(expected), f"{len(found)} of {len(expected)} files"
    if sys.platform == "darwin" or found.keys() == expected.keys():
        assert found == expected, "a file differs"
    else:
        odd = sorted(found.keys() - expected.keys())
        assert all(" (1)" in path for path in odd), odd[:5]
        assert all(found[path] == expected[path.replace(" (1)", "")] for path in found), "a file differs"


def folder_arrives(app, target, breaks, way):
    top, expected = vietnamese_folder()
    empty(target)
    started = time.monotonic()
    transfer_id = send(app, target, top)
    for number, break_it in breaks:
        wait(lambda: find(target, transfer_id) and find(target, transfer_id)["finished"] >= number,
             f"{number} files", 60, 0.005)
        break_it()
    found = ends({app: "done", target: "done"}, transfer_id, 120)
    seconds = time.monotonic() - started
    assert (found["count"], found["finished"], found["way"], found["name"]) == (1000, 1000, way, top.name), found
    assert Path(find(target, transfer_id)["folder"]) == target.received / top.name
    assert saved(target) == [top.name], saved(target)
    same_tree(expected, target.received / top.name)
    empty(target)
    return f"1,000 files, {found['total'] / MIB:.0f} MiB, identical, {seconds:.1f} s"


def restart_the_server():
    server.stop()
    server.start()


def folder_through_the_server():
    networks[binh.name].rate = 8 * MIB
    straight(False)
    try:
        return folder_arrives(an, binh, [(300, restart_the_server)], "relay")
    finally:
        networks[binh.name].rate = None
        straight(True)
        see_each_other(an, binh, seconds=60)


def twenty_thousand(way):
    """Through the server too: it closes a connection for which too many records wait, however small they are."""
    straight(way == "tcp")
    top = source / "Hai mươi nghìn"
    shutil.rmtree(top, ignore_errors=True)
    for number in range(20_000):
        folder = top / f"{number // 250:03}"
        if number % 250 == 0:
            folder.mkdir(parents=True)
        (folder / f"IMG_{number:05}.jpg").write_bytes(b"%05d" % number * 20)
    answers, stopped = {app: [] for app in apps}, threading.Event()

    def ask(app):
        """As its window does all the time."""
        while not stopped.wait(0.02):
            before = time.monotonic()
            files(app, "state")
            answers[app].append(time.monotonic() - before)

    askers = [threading.Thread(target=ask, args=(app,)) for app in apps]
    try:
        with MemoryWatch(sender=an.process.pid, receiver=binh.process.pid) as watch:
            started = time.monotonic()
            transfer_id = send(an, binh, top)
            for asker in askers:
                asker.start()
            wait(lambda: find(an, transfer_id)["phase"] not in ("waiting", "counting"), "the end of counting", 60)
            counted = time.monotonic() - started
            assert ends({an: "done", binh: "done"}, transfer_id, 400)["way"] == way
            seconds = time.monotonic() - started
    finally:
        stopped.set()
        for asker in askers:
            if asker.ident is not None:
                asker.join()
        straight(True)
    assert sum(len(found) for _, _, found in os.walk(binh.received)) == 20_000
    empty(binh)
    shutil.rmtree(top)
    slowest = {app: max(times) for app, times in answers.items()}
    assert max(slowest.values()) < 1.5, f"the app did not answer for {max(slowest.values()):.1f} s"
    return (f"counted in {counted:.1f} s, all there after {seconds:.0f} s; the app answers its window within "
            f"{slowest[an] * 1000:.0f} ms (sender) and {slowest[binh] * 1000:.0f} ms (receiver) at worst; {watch}")


def version_before():
    """Files go both ways as before, a break ends them as before, and a folder is not even offered."""
    code = WORK / "before"
    shutil.rmtree(code, ignore_errors=True)
    code.mkdir()
    packed = WORK / "before.tar"
    subprocess.run(["git", "-C", str(REPO), "archive", "-o", str(packed), BEFORE, "ClipCascade_Desktop/src",
                    "ClipCascade_Mobile/scripts/smoke", "scripts/v1/e2e"], check=True)
    with tarfile.open(packed) as archive:
        archive.extractall(code, filter="data")
    assert not (code / "ClipCascade_Desktop/src/files/folders.py").exists(), "this is not the version before"
    networks["resume-old"] = Network(server.port)
    old = Device("resume-old", networks["resume-old"].url, ACCOUNT, PASSWORD, "Máy bản cũ", clipboard=False, tree=code)
    apps.append(old)
    NAMES[old] = "Máy bản cũ"
    old.start()
    try:
        see_each_other(an, old)
        path = random_file("a.bin", 20 * MIB)
        for app, target in ((an, old), (old, an)):
            arrives_whole(app, target, path, way="tcp")
        try:
            send(an, old, source / "Ảnh Đà Lạt")
            raise AssertionError("the folder was offered")
        except RuntimeError as error:
            assert "folders_there" in str(error), error
        for app in (an, old):
            files(app, "direct", enabled=False)
        straight(False)
        for app, target in ((an, old), (old, an)):
            arrives_whole(app, target, path, way="relay")
            networks["resume-old"].rate = networks[an.name].rate = 5 * MIB
            transfer_id = send(app, target, path)
            moving(app, transfer_id)
            networks["resume-old"].down()
            ends({an: "gone", old: "connection"}, transfer_id, 20)
            nothing_left(target)
            networks["resume-old"].rate = networks[an.name].rate = None
            networks["resume-old"].up()
            see_each_other(an, old)
    finally:
        through_the_wire(an)
        straight(True)
        old.kill()
    wait(lambda: "Máy bản cũ" not in names(an), "it to leave the list", 10)
    return "files both ways, directly and through the server; after a break both sides end as before"


def repair():
    """Everything as it was, so that one problem does not show up in every check after it."""
    try:
        wire.rate = None
        wire.thaw()
        straight(True)
        for network in networks.values():
            network.rate = None
            network.thaw()
            network.down()
            network.up()
        if server.process.poll() is not None:
            server.start()
        see_each_other(an, binh)
        for app in (an, binh):
            for found in files(app, "state")["transfers"]:
                if found["reason"] is None:
                    files(app, "cancel", id=found["id"])
        time.sleep(2)
        empty(an)
        empty(binh)
    except Exception as error:
        print(f"could not make everything as it was: {type(error).__name__}: {error}")


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run):
        if only and not any(part in title for part in only):
            return
        report.check(title, run)
        if report.rows[-1][0] == "FAIL":
            repair()

    report.need("Sign in on two computers that find each other", start)
    check("Direct: the line breaks four times", lambda: line_breaks(an, binh))
    check("Direct: the other way", lambda: line_breaks(binh, an))
    check("Everything is gone for a while", everything_is_gone)
    check("Direct: silence", silence)
    check("From direct to the server and back", there_and_back)
    check("Cancel while they are apart", cancel_while_apart)
    check("The sender crashes", sender_crashes)
    check("Relay: the sender has no network", lambda: one_side_through_the_server(an))
    check("Relay: the receiver has no network", lambda: one_side_through_the_server(binh))
    check("A folder", lambda: folder_arrives(an, binh, [], "tcp"))
    check("A folder, the line breaks", lambda: folder_arrives(binh, an, [(0, wire.cut), (200, wire.cut), (700, wire.cut)], "tcp"))
    check("A folder, the server restarts", folder_through_the_server)
    check("A folder with 20,000 files", lambda: twenty_thousand("tcp"))
    check("A folder with 20,000 files through the server", lambda: twenty_thousand("relay"))
    check("Version 3.11.0 on the other side", version_before)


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
