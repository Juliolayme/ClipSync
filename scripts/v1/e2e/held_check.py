"""Files that the server keeps while a device is off (docs/v1/HELD.md): the real server, real desktop apps, the phone's own
code without a phone, version 3.12.0 beside them, and what can go wrong on the way there and back.

"An" is always a real app with its windows. On Linux "Bình" is a second one, and the phone's code (phone/Phone.kt) is there
too. On Windows, where two apps would share the screen, Bình is the app's own code without a window (keys_device.py).
"""
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

from file_steps import (
    MIB, NAMES, arrives_whole, digest, empty, files, long_file, names, random_file, saved, see_each_other, source, tree,
    vietnamese_folder)
from harness import (
    WINDOWS, WORK, App, Device, KeyDevice, MemoryWatch, Network, Report, Server, code_of, print_logs, wait)
from phone_program import NAME as PHONE, KeyPeer, Peer, Phone

import held_reference as reference
import keys_reference

PASSWORD, NEXT = "Mat-khau-2026-moi", "Con-meo-den-2027"
AN, BINH, CU, PLAIN = "Máy của An", "Máy của Bình", "Máy bản cũ", "Máy không mã hóa"
BEFORE = "75ba8e3"  # Version 3.12.0.
SLOW = 12 * MIB  # Bytes per second, so that something can happen in the middle.

report = Report(f"Files that the server keeps, {'Windows' if WINDOWS else 'Linux'}")
server = Server(18260, JAVA_TOOL_OPTIONS="-Xmx256m", CC_FILE_RELAY_DAILY_MiB="-1", CC_NEW_ACCOUNTS_WITH_OWN_KEY="false")
networks = {}
an = binh = phone = None
devices = []  # Those of the account that is tried now.
are_off = set()
others = []  # And what else was started.
account = password = None
told_names = set()  # Names of files, which no log may have.
said_when_off = {}  # About files that waited, once the server kept none any more.

if WINDOWS:
    import win32con

    import windows_desktop as desktop
else:
    from screen import Screen, sign_in as type_sign_in


# Computers and the phone --------------------------------------------------------------

def new_app(name, language, title):
    if WINDOWS:
        folder = WORK / f"{name}-received"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        app = desktop.WindowsApp(name, language, {"device_name": title, "default_file_download_location": str(folder)})
        app.received = folder
    else:
        app = App(name, language, {"device_name": title}, Screen())
        app.received = app.home / "Downloads" / "ClipCascade"
    return app


def join(device, title, network=None):
    devices.append(device)
    NAMES[device] = title
    networks[device] = network or Network(server.port)
    return device


def first_sign_in(device):
    if isinstance(device, Device):
        assert device.ask("sign_in", server=networks[device].url, username=account, password=password) == {"signed_in": True}
    elif WINDOWS:
        desktop.sign_in(device, networks[device].url, account, password)
    else:
        type_sign_in(device, password, networks[device].url, account)


def sign_in_again(device, was_started=False):
    """After its login has ended. An app that was started since asks by itself."""
    if isinstance(device, Device):
        return first_sign_in(device)
    if not was_started:
        wait(lambda: "sign_in_again" in device.ask("status")["keys"], f"{device.name} to say that it is out", 60, 0.1)
        device.open_sign_in()
    if WINDOWS:
        handle = wait(lambda: desktop.window("ClipCascade"), "the sign-in window", 60, 0.1)
        time.sleep(1.5)
        desktop.click(handle)
        device.type(password)
        device.key(win32con.VK_RETURN)
    else:
        type_sign_in(device, password)
    device.wait_ready(60)


def turn_on(device):
    are_off.discard(device)
    if device is phone:
        device.ask("on")
        return
    device.start()
    if isinstance(device, Device):
        assert device.ask("come_back") == {"signed_in": True}
    else:
        device.wait_ready(60)


def look(device):
    return device.ask("state") if device is phone else files(device, "state")


def that_are_off(device):
    """As its window or screen lists them after asking anew."""
    device.ask("look") if device is phone else files(device, "look")
    time.sleep(0.2)
    state = look(device)
    return (state["held"] or {"devices": []})["devices"] if device is phone else state["off"]["devices"]


def problem(device):
    """Why nothing can be sent to a device that is off."""
    that_are_off(device)
    state = look(device)
    return (state["held"] or {}).get("problem") if device is phone else state["off"]["refusal"]


def turn_off(device, seen_by, seconds=30):
    are_off.add(device)
    device.ask("off") if device is phone else device.quit()
    wait(lambda: any(found["name"] == NAMES[device] and found["held"] for found in that_are_off(seen_by)),
         f"{seen_by.name} to see that {device.name} is off", seconds)


# Parcels --------------------------------------------------------------------------------

def hold(sender, receiver, *paths):
    """To a device that is off. Returns the id."""
    told_names.update(path.name for path in paths)
    before = {found["id"] for found in look(sender)["transfers"]}
    if sender is phone:
        sender.ask("send", to=NAMES[receiver], paths=[str(path) for path in paths], where="off")
        return next(found["id"] for found in look(sender)["transfers"] if found["id"] not in before)
    parcel, = files(sender, "send", to=NAMES[receiver], paths=[str(path) for path in paths], off=True)
    return parcel


def row(device, parcel):
    """The line of it in the list, with the desktop's words for how it ended."""
    found = next((found for found in look(device)["transfers"] if found["id"] == parcel), None)
    if found is None or device is not phone:
        return found
    outcome = found["outcome"] and re.sub("([A-Z])", r"_\1", found["outcome"]).lower()
    return {**found, "done": found["moved"], "reason": "cancelled_here" if outcome == "cancelled" else outcome}


def waits(sender, parcel, seconds=60):
    def there():
        found = row(sender, parcel)
        assert found and found["reason"] is None, f"{sender.name}: {found}"
        return found["phase"] == "held"

    wait(there, f"{sender.name} to say that the server has it", seconds, 0.05)


def ended(device, parcel, reason, seconds=60):
    def over():
        found = row(device, parcel)
        return found and found["reason"]

    found = wait(over, lambda: f"{device.name}: the end; {row(device, parcel)}", seconds, 0.05)
    assert found == reason, f"{device.name} says {found}, not {reason}"


def moved(device, parcel, least, seconds=60):
    """Until so many bytes are there."""
    def far_enough():
        found = row(device, parcel)
        assert found is None or found["reason"] is None, f"{device.name}: ended early: {found['reason']}"
        return found and found["done"] >= least and found["done"]

    return wait(far_enough, lambda: f"{device.name}: {least} bytes; {row(device, parcel)}", seconds, 0.02)


def kept():
    """What lies on the server's disk: {id: size}."""
    found = {}
    for path in (server.folder / "held-files").iterdir():
        try:
            found[path.name] = path.stat().st_size
        except FileNotFoundError:
            pass  # Deleted a moment ago.
    return found


def nothing_kept(seconds=10):
    wait(lambda: not kept(), lambda: f"the server to throw it away; it has {kept()}", seconds, 0.05)


def as_before():
    """Everybody is on and nothing is under way, whatever a check that failed has left behind."""
    for device in devices:
        networks[device].rate = networks[device].rate_up = None
        if device in are_off or device is not phone and device.process.poll() is not None:
            turn_on(device)
    for device in devices:
        for found in look(device)["transfers"]:
            if row(device, found["id"])["reason"] is None:
                cancel(device, found["id"])
    nothing_kept()
    for device in devices:
        empty(device)


def received(device):
    """What is in the list of a device about files that came to it: {id: the line}."""
    return {found["id"]: found for found in look(device)["transfers"]
            if not (found["outgoing"] if device is phone else found["direction"] == "send")}


def nothing_comes(device, seconds=4):
    before = received(device)
    time.sleep(seconds)
    assert not saved(device), f"{device.name} got {saved(device)}"
    new = [found for parcel, found in received(device).items() if parcel not in before]
    assert not new, f"{device.name} shows {new}"


def arrives(sender, receiver, expected, *parcels, seconds=90):
    """`expected`: {path: content} of everything together."""
    for parcel in parcels:
        ended(receiver, parcel, "done", seconds)
        ended(sender, parcel, "done", 15)
    found = tree(receiver.received)
    assert found.keys() == expected.keys(), sorted(found.keys() ^ expected.keys())[:6]
    assert found == expected, "a file differs"
    nothing_kept()
    empty(receiver)


def small(name="ghi chú tối qua.txt"):
    path = source / name
    path.write_bytes(os.urandom(100_000))
    return path


def restart(**settings):
    server.saved()
    server.stop()
    server.start(**settings)


def database(statement):
    """Ask the server's database while the server is stopped, with the tool that comes with it."""
    with zipfile.ZipFile(os.environ["E2E_JAR"]) as jar:
        driver = jar.extract(next(name for name in jar.namelist() if re.fullmatch(r"BOOT-INF/lib/h2-[\d.]+\.jar", name)), WORK)
        settings = jar.read("BOOT-INF/classes/application.properties").decode()
    login = [value for option, name in (("-url", "url"), ("-user", "username"), ("-password", "password"))
             for value in (option, re.search(rf"^spring\.datasource\.{name}=\$\{{\w+:(.*)\}}\s*$", settings, re.M)[1])]
    done = subprocess.run(["java", "-cp", driver, "org.h2.tools.Shell", *login, "-sql", statement],
                          cwd=server.folder, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0 and "Error" not in done.stdout, done.stdout + done.stderr
    return done.stdout


def ends_in(parcel, seconds):
    """The time of a parcel that waits is nearly over. There is no setting for that, so the row is changed."""
    server.saved()
    server.stop()
    answer = database(f"UPDATE held_parcels SET ends_at = {int((time.time() + seconds) * 1000)} WHERE id = '{parcel}' AND state = 'ready'")
    assert "Update count: 1" in answer, answer
    server.start()


# The checks -----------------------------------------------------------------------------

def start(name, own_key):
    global an, binh, phone, account, password
    leave()
    account, password = name, PASSWORD
    server.add_user(account, password, own_key=own_key)
    an = join(new_app(f"held-{name}-an", "vi", AN), AN)
    binh = join(KeyDevice(f"held-{name}-binh", BINH) if WINDOWS else new_app(f"held-{name}-binh", "en", BINH), BINH)
    for device in (an, binh):
        device.start()
        first_sign_in(device)
        if not isinstance(device, Device):
            device.wait_ready(60)
        assert device.ask("account")["own_key"] == own_key
    for app, other in ((an, binh), (binh, an)):
        assert files(app, "direct", enabled=True), "this machine has no private address, so nothing can go directly"
    see_each_other(an, binh)


def leave():
    """The devices of the account before."""
    for device in devices:
        if device is phone:
            device.process.kill()
        else:
            device.kill()
            if not WINDOWS:
                device.screen.close()
    devices.clear()


def by_hand():
    """Choose the device that is off in the window, and a file in the system's own window, and press Send."""
    turn_off(binh, an)
    path = random_file("bao-cao.pdf", 2 * MIB + 17)  # A name that can be typed.
    told_names.add(path.name)
    find_window, press = (desktop.window, an.key) if WINDOWS else (an.screen.window, an.screen.key)
    keys = {"Tab": win32con.VK_TAB, "Return": win32con.VK_RETURN, "Escape": win32con.VK_ESCAPE, "o": ord("O")} if WINDOWS else {}

    def key(name, **modifiers):
        press(keys.get(name, name), **modifiers)
        time.sleep(0.2)

    an.ask("click", key="files")
    handle = wait(lambda: find_window("Gửi tệp"), "the window", 30, 0.05)
    time.sleep(2)
    if WINDOWS:
        desktop.click(handle, 30, 45)
    key("Tab", shift=True)  # The cursor is on "choose files", and before it is the only device.
    key("Return")
    key("o", control=True)
    wait(lambda: find_window("Chọn tệp để gửi"), "the window for choosing files", 20, 0.05)
    time.sleep(1)
    (an.type if WINDOWS else an.screen.type)(str(path))
    time.sleep(0.3)
    key("Return")
    wait(lambda: not find_window("Chọn tệp để gửi"), "it to close", 10)
    time.sleep(0.7)
    key("Return")  # The cursor is on Send.
    parcel = wait(lambda: look(an)["transfers"], "it in the list", 10)[0]["id"]
    waits(an, parcel)
    assert 86_000 < row(an, parcel)["waits"] <= 86_400, row(an, parcel)
    key("Escape")
    wait(lambda: not find_window("Gửi tệp"), "the window to close", 10)
    turn_on(binh)
    arrives(an, binh, {path.name: path.read_bytes()}, parcel)
    if not WINDOWS:
        here, there = (next((line for line in app.notifications() if text in line), None) for app, text in (
            (binh, "Sent while this device was off"), (an, f"{BINH} đã nhận.")))
        assert here and path.name in here and AN in here and there, (binh.notifications(), an.notifications())
        return f"{here!r}; {there!r}"


def several_and_a_folder(sender, receiver):
    turn_off(receiver, sender)
    paths = [random_file(name, size) for name, size in (
        ("Báo cáo quý 4 – Đường Nguyễn Huệ.pdf", 2 * MIB + 17), ("ảnh chụp (1).png", 300_000), ("trống.txt", 0),
        ("Hợp đồng thuê nhà ở Thừa Thiên Huế, bản cuối cùng đã ký.docx", MIB), ("một.bin", 1))]
    listed = [[path.name, path.stat().st_size] for path in paths]
    size = reference.held_bytes(4 + len(reference.compact(listed)) + sum(length for _, length in listed))
    first = hold(sender, receiver, *paths)
    waits(sender, first)
    assert kept() == {first: size}, f"{kept()}, expected {size}"
    top, contents = vietnamese_folder(300)
    second = hold(sender, receiver, top)
    waits(sender, second)
    assert kept().keys() == {first, second}, kept()
    assert not saved(receiver)
    started = time.monotonic()
    turn_on(receiver)
    arrives(sender, receiver, {path.name: path.read_bytes() for path in paths}
            | {f"{top.name}/{name}": content for name, content in contents.items()}, first, second)
    return f"5 files and a folder with {len(contents)}: there {time.monotonic() - started:.1f} s after it was started"


def it_is_on_again():
    """Chosen while it was off, sent when it has just come on: the server tells it at once."""
    turn_off(binh, an)
    device = next(found["id"] for found in that_are_off(an) if found["name"] == BINH)
    turn_on(binh)
    see_each_other(an, binh)
    path = small()
    started = time.monotonic()
    parcel, = files(an, "send", id=device, paths=[str(path)])
    arrives(an, binh, {path.name: path.read_bytes()}, parcel, seconds=10)
    return f"there after {time.monotonic() - started:.1f} s"


def both_restart_while_it_waits(sender, receiver):
    turn_off(receiver, sender)
    path = random_file("phim.bin", 5 * MIB)
    parcel = hold(sender, receiver, path)
    waits(sender, parcel)
    restart()
    assert kept().keys() == {parcel}, kept()
    waits(sender, parcel)
    if sender is not phone:
        sender.quit()
        turn_on(sender)
        found = wait(lambda: row(sender, parcel), "the app to know what it sent before", 30, 0.1)
        assert (found["name"], found["device"], found["phase"]) == (path.name, NAMES[receiver], "held"), found
    turn_on(receiver)
    arrives(sender, receiver, {path.name: path.read_bytes()}, parcel)


def power_fails():
    """At the server, right after it has taken the last word of the sender. What it has said must still be so."""
    turn_off(binh, an)
    path = small()
    parcel = hold(an, binh, path)
    waits(an, parcel)
    server.process.kill()
    server.process.wait(10)
    server.start()
    turn_on(binh)
    arrives(an, binh, {path.name: path.read_bytes()}, parcel, seconds=60)


def goes_on(device, parcel, seconds=60):
    """How long it takes until more is there than what was already in the line."""
    started, before = time.monotonic(), row(device, parcel)["done"] + 2 * MIB
    wait(lambda: row(device, parcel)["done"] > before, lambda: f"{device.name} to go on after {before} bytes; {row(device, parcel)}", seconds, 0.02)
    return time.monotonic() - started


def up_and_down(sender, receiver, disturb):
    """Sends 48 MiB slowly and calls `disturb` in the middle, on the way up and on the way down."""
    turn_off(receiver, sender)
    path = random_file("phim.bin", 48 * MIB)
    said = []
    try:
        networks[sender].rate_up = SLOW
        parcel = hold(sender, receiver, path)
        said.append(f"up {disturb(sender, parcel)}")
        networks[sender].rate_up = None
        waits(sender, parcel, 120)
        networks[receiver].rate = SLOW
        turn_on(receiver)
        said.append(f"down {disturb(receiver, parcel)}")
    finally:
        networks[sender].rate_up = networks[receiver].rate = None
    arrives(sender, receiver, {path.name: path.read_bytes()}, parcel)
    return "; ".join(said)


def server_restarts(sender, receiver):
    def disturb(device, parcel):
        moved(device, parcel, 10 * MIB)
        restart()
        return f"went on {goes_on(device, parcel, 90):.1f} s after the server was back"

    return up_and_down(sender, receiver, disturb)


def line_breaks(sender, receiver):
    def disturb(device, parcel):
        gaps = []
        for share in (4, 14):
            moved(device, parcel, share * MIB)
            networks[device].cut()
            gaps.append(goes_on(device, parcel))
        networks[device].down()
        time.sleep(8)
        assert row(device, parcel)["phase"] == "paused", row(device, parcel)
        networks[device].up()
        gaps.append(goes_on(device, parcel))
        return f"after {', '.join(f'{gap:.1f}' for gap in gaps)} s"

    return up_and_down(sender, receiver, disturb)


def nobody_tells_the_server(sender, receiver):
    """A computer that changes its network. For the server the old request goes on, until nothing has moved for a minute."""
    def disturb(device, parcel):
        moved(device, parcel, 6 * MIB)
        networks[device].leave()
        return f"after {goes_on(device, parcel, 100):.0f} s"

    said = up_and_down(sender, receiver, disturb)
    started = time.monotonic()
    turn_off(receiver, sender, 200)  # The server still has a connection of it, and asks there whether somebody answers.
    seconds = time.monotonic() - started
    turn_on(receiver)
    return f"{said}; it counts as off {seconds:.0f} s after it has ended"


def cancelled(sender, receiver):
    path = random_file("bỏ.bin", 48 * MIB)
    turn_off(receiver, sender)
    networks[sender].rate_up = SLOW
    try:
        parcel = hold(sender, receiver, path)
        moved(sender, parcel, 6 * MIB)
        assert kept(), "nothing is there"
        cancel(sender, parcel)
        ended(sender, parcel, "cancelled_here", 15)
        nothing_kept()
    finally:
        networks[sender].rate_up = None
    parcel = hold(sender, receiver, path)
    waits(sender, parcel)
    cancel(sender, parcel)
    ended(sender, parcel, "cancelled_here", 15)
    nothing_kept()
    turn_on(receiver)
    nothing_comes(receiver)
    networks[receiver].rate = SLOW
    try:
        for by, here, there in ((sender, "cancelled_here", "held_gone"), (receiver, "cancelled_there", "cancelled_here")):
            turn_off(receiver, sender)
            parcel = hold(sender, receiver, path)
            waits(sender, parcel)
            turn_on(receiver)
            moved(receiver, parcel, 4 * MIB)
            cancel(by, parcel)
            ended(sender, parcel, here, 15)
            ended(receiver, parcel, there, 30)
            nothing_kept()
            wait(lambda: not saved(receiver), lambda: f"nothing to stay; there is {saved(receiver)}", 5)
    finally:
        networks[receiver].rate = None


def cancel(device, parcel):
    device.ask("cancel", id=parcel) if device is phone else files(device, "cancel", id=parcel)


def receiving_is_off(sender, receiver):
    def receive(on):
        receiver.ask("receive", **{"is": "on" if on else "off"}) if receiver is phone else files(receiver, "receive", enabled=on)

    receive(False)
    try:
        turn_off(receiver, sender)
        path = small()
        parcel = hold(sender, receiver, path)
        waits(sender, parcel)
        turn_on(receiver)
        nothing_comes(receiver)
        assert kept().keys() == {parcel}, kept()
    finally:
        receive(True)
    arrives(sender, receiver, {path.name: path.read_bytes()}, parcel, seconds=20)


def large(sender, receiver):
    """1.5 GB, and what is said when more is to lie there than may."""
    size = 1500 * MIB
    path = random_file("phim dài.mkv", size)
    turn_off(receiver, sender)
    with MemoryWatch(sender=sender.process.pid, server=server.process.pid) as up:
        started = time.monotonic()
        parcel = hold(sender, receiver, path)
        waits(sender, parcel, 400)
        seconds_up = time.monotonic() - started
    for mib, reason, used in ((700, "held_full", sum(kept().values())), (2100, "held_too_large", None)):
        refused = hold(sender, receiver, long_file("quá nhiều.bin", mib))
        ended(sender, refused, reason, 20)
        found = row(sender, refused)
        assert found["limit"] == 2048 * MIB and (used is None or found["used"] == used), found
    turn_on(receiver)
    with MemoryWatch(receiver=receiver.process.pid, server=server.process.pid) as down:
        wait(lambda: row(receiver, parcel), "it to begin", 30, 0.02)
        started = time.monotonic()
        ended(receiver, parcel, "done", 400)
        seconds_down = time.monotonic() - started
    ended(sender, parcel, "done", 15)
    assert saved(receiver) == [path.name] and digest(receiver.received / path.name) == digest(path), "the file differs"
    nothing_kept()
    empty(receiver)
    path.unlink()
    for watch, part, device in ((up, "sender", sender), (down, "receiver", receiver)):
        assert device is phone or watch.more(part) < 60, str(watch)  # The phone's program has a limit of its own.
        assert watch.more("server") < 150, str(watch)
    return (f"up {seconds_up:.0f} s, {1500 / seconds_up:.0f} MiB/s, {up}; "
            f"down {seconds_down:.0f} s, {1500 / seconds_down:.0f} MiB/s, {down}")


def older_app():
    old = Device("held-old", server.url, account, password, CU, clipboard=False, tree=code_of(BEFORE, "3.12.0"))
    others.append(old)
    NAMES[old] = CU
    old.start()
    straight(an, old)
    old.quit()
    found = wait(lambda: next((found for found in that_are_off(an) if found["name"] == CU), None), "it to be off", 30)
    assert found["held"] is False, found
    ended(an, hold(an, old, small()), "held_cannot_take", 15)
    return "files go directly; when it is off it cannot be chosen, and the server says so too"


def without_encryption():
    plain = KeyDevice("held-plain", PLAIN, encrypted=False)
    others.append(plain)
    networks[plain] = Network(server.port)
    NAMES[plain] = PLAIN
    plain.start()
    first_sign_in(plain)
    turn_off(binh, an)
    wait(lambda: any(found["name"] == BINH for found in that_are_off(plain)), "it to see that Bình is off", 20)
    assert problem(plain) == "held_encryption", problem(plain)
    refuses(plain, "held_encryption")
    turn_on(binh)
    plain.quit()
    assert not next(found for found in that_are_off(an) if found["name"] == PLAIN)["held"]


def refuses(device, reason):
    try:
        hold(device, binh, small())
    except RuntimeError as error:
        assert reason in str(error), error
    else:
        raise AssertionError(f"{device.name} sends all the same")


def straight(first, second):
    """What always worked still does."""
    see_each_other(first, second, seconds=90)
    for app in (first, second):
        files(app, "direct", enabled=True)
    arrives_whole(first, second, small(), way="tcp")
    arrives_whole(second, first, small(), way="tcp")


def switched_off():
    """With something that waits, which the server then throws away."""
    turn_off(binh, an)
    parcels = {}
    for sender in (an,) if phone is None else (an, phone):
        parcels[sender] = hold(sender, binh, small())
        waits(sender, parcels[sender])
    restart(CC_HELD_FILES_ACCOUNT_MiB="0")
    try:
        assert not kept(), kept()
        wait(lambda: problem(an) == "held_off", lambda: f"An to say so; {problem(an)}", 60)
        refuses(an, "held_off")
        if phone is not None:
            wait(lambda: problem(phone) == "off", lambda: f"the phone to say so; {problem(phone)}", 60)
        turn_on(binh)
        nothing_comes(binh)
        straight(an, binh)
        said_when_off.update({NAMES[sender]: row(sender, parcel) for sender, parcel in parcels.items()})
    finally:
        restart(CC_HELD_FILES_ACCOUNT_MiB="2048")
    wait(lambda: problem(an) is None, "An to see that it is on again", 60)


def nothing_waits_for_ever():
    still = [name for name, found in said_when_off.items() if found and found["reason"] is None]
    assert said_when_off and not still, f"it still waits there for {BINH} to come on: {still}"


def older_server():
    """3.12.0 is put back for a while, with the database of now and a parcel that waits."""
    turn_off(binh, an)
    path = small("chờ máy chủ.txt")
    parcel = hold(an, binh, path)
    waits(an, parcel)
    server.saved()
    server.stop()
    server.command = ["java", "-jar", os.environ["E2E_OLDER_JAR"]]
    try:
        server.start()
        wait(lambda: problem(an) == "held_old_server", lambda: f"An to say so; {problem(an)}", 60)
        refuses(an, "held_old_server")
        if phone is not None:
            wait(lambda: problem(phone) == "server", lambda: f"the phone to say so; {problem(phone)}", 60)
        turn_on(binh)
        straight(an, binh)
    finally:
        server.saved()
        server.stop()
        server.command = None
        server.start()
    wait(lambda: saved(binh) == [path.name], lambda: f"what waited to arrive after the update; {saved(binh)}", 60)
    assert digest(binh.received / path.name) == digest(path), "the file differs"
    nothing_kept()
    empty(binh)
    return "what waited is there after the update"


def nothing_readable():
    """Everything that the server has while something waits: its files, its log and what is in its database."""
    own_key = an.ask("account")["own_key"]
    login = (KeyPeer if own_key else Peer)(server.url, account, password)
    account_key = login.key if own_key else login.shared_key()
    top = source / "so-mat-4711"
    shutil.rmtree(top, ignore_errors=True)
    top.mkdir()
    secret = "khong-ai-duoc-doc"
    (top / "luong-thang-chap.txt").write_text(secret * 100_000)
    turn_off(binh, an)
    to = next(found["id"] for found in that_are_off(an) if found["name"] == BINH)
    parcel = hold(an, binh, top)
    waits(an, parcel)
    server.saved()
    server.stop()
    dump = WORK / "held-database.sql"
    dump.unlink(missing_ok=True)
    database(f"SCRIPT TO '{dump.as_posix()}'")
    text = dump.read_text(encoding="utf-8")
    note = re.search(rf"'{parcel}', 'device', [^\n]*?'([A-Za-z0-9_-]{{60,}})'", text)[1]
    opened = reference.open_device_note(
        account_key, keys_reference.unb64u(parcel, 16), to, keys_reference.unb64u(note, len(note) * 3 // 4))
    assert (opened["name"], opened["count"], opened["from"]) == (top.name, 1, AN), {**opened, "key": "…"}
    private = [*map(str.encode, (top.name, "luong-thang-chap", secret, opened["key"])), keys_reference.unb64u(opened["key"], 32)]
    looked_for = [form for word in private for form in (word, word.hex().encode(), word.hex().upper().encode())]
    places = {dump, *(path for path in server.folder.rglob("*") if path.is_file())}
    assert any(path.name == parcel for path in places) and any("logs" in path.parts for path in places), places
    found = {path for path in places if any(word in path.read_bytes() for word in looked_for)}
    assert not found, f"something private is in {found}"
    if not WINDOWS:
        assert (server.folder / "held-files" / parcel).stat().st_mode & 0o077 == 0, "others on the server may read it"
    server.start()
    turn_on(binh)
    arrives(an, binh, {f"{top.name}/luong-thang-chap.txt": (secret * 100_000).encode()}, parcel)
    return f"the note opens with the account's key alone; looked through {len(places)} files"


def time_is_over():
    """Once with nobody asking, so that the server finds out by itself, and once in the middle of fetching it."""
    turn_off(binh, an)
    parcel = hold(an, binh, small())
    waits(an, parcel)
    ends_in(parcel, 40)
    waits(an, parcel)
    started = time.monotonic()
    ended(an, parcel, "held_expired", 100)
    seconds = time.monotonic() - started
    nothing_kept()
    turn_on(binh)
    nothing_comes(binh)
    turn_off(binh, an)
    parcel = hold(an, binh, random_file("phim.bin", 48 * MIB))
    waits(an, parcel)
    networks[binh].rate = MIB
    try:
        ends_in(parcel, 45)
        turn_on(binh)
        moved(binh, parcel, MIB)
        ended(an, parcel, "held_expired", 90)
        ended(binh, parcel, "held_gone", 60)
    finally:
        networks[binh].rate = None
    nothing_kept()
    wait(lambda: not saved(binh), lambda: f"nothing to stay; there is {saved(binh)}", 5)
    return f"said {seconds:.0f} s after the server had started, at most 40 s of which were left"


def sign_out(device):
    web = server.web(account, password)
    found = next(found["id"] for found in web.get(server.url + "/my-devices", timeout=10).json()["devices"]
                 if found["name"] == NAMES[device])
    assert web.delete(f"{server.url}/my-devices/{found}", timeout=10).status_code == 204


def signed_out():
    turn_off(binh, an)
    parcel = hold(an, binh, small())
    waits(an, parcel)
    started = time.monotonic()
    sign_out(binh)
    ended(an, parcel, "held_signed_out", 70)
    seconds = time.monotonic() - started
    nothing_kept()
    binh.start()
    sign_in_again(binh, was_started=True)
    nothing_comes(binh)
    # And in the middle of fetching it.
    turn_off(binh, an)
    networks[binh].rate = SLOW
    try:
        parcel = hold(an, binh, random_file("phim.bin", 48 * MIB))
        waits(an, parcel)
        turn_on(binh)
        moved(binh, parcel, 4 * MIB)
        sign_out(binh)
        ended(an, parcel, "held_signed_out", 70)
        ended(binh, parcel, "signed_out", 30)
    finally:
        networks[binh].rate = None
    nothing_kept()
    wait(lambda: not saved(binh), lambda: f"nothing to stay; there is {saved(binh)}", 5)
    sign_in_again(binh)
    nothing_comes(binh)
    return f"the sender heard of it after {seconds:.1f} s"


def new_password():
    """Every login ends, also that of the sender."""
    global password
    turn_off(binh, an)
    parcel = hold(an, binh, small())
    waits(an, parcel)
    networks[an].rate_up = SLOW
    coming = hold(an, binh, random_file("phim.bin", 48 * MIB))
    moved(an, coming, 4 * MIB)
    server.change_password(account, password, NEXT)
    password = NEXT
    nothing_kept()
    networks[an].rate_up = None
    ended(an, coming, "signed_out", 30)
    wait(lambda: row(an, parcel) is None, lambda: f"it to leave the list; {row(an, parcel)}", 30)
    sign_in_again(an)
    binh.start()
    sign_in_again(binh, was_started=True)
    nothing_comes(binh)
    see_each_other(an, binh)
    turn_off(binh, an)
    path = small()
    parcel = hold(an, binh, path)
    waits(an, parcel)
    turn_on(binh)
    arrives(an, binh, {path.name: path.read_bytes()}, parcel)


def the_phone():
    global phone
    network = Network(server.port)
    phone = join(Phone(network.url, account, password, own_key=an.ask("account")["own_key"]), PHONE, network)
    wait(lambda: PHONE in names(an) and len(look(phone)["devices"]) == 2, "all three to see each other", 30)


def nothing_in_the_logs():
    texts = {"server": server.log(), **{f"{device.name} {kind}": text for device in devices + others if device is not phone
                                       for kind, text in (("log", device.log()), ("output", device.output()))}}
    found = {name for name, text in texts.items() if any(word in text for word in told_names)}
    assert not found, f"names of files are in {found}"
    return f"{len(told_names)} names looked for"


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run, pairs=None, **options):
        for pair in pairs or [()]:
            named = f"{title}{', from ' + ' to '.join(NAMES[device] for device in pair) if pair else ''}, {kind}"
            if not only or any(part in named for part in only):
                report.check(named, lambda: run(*pair), **options)
                if report.rows[-1][0] == "FAIL":
                    report.check(f"Going on after that, {kind}", as_before)

    report.need("Server starts", lambda: f"{server.start():.1f} s")
    for name, own_key, kind in (("lan", False, "today's way"), ("minh", True, "a key of its own")):
        if own_key:
            restart(CC_NEW_ACCOUNTS_WITH_OWN_KEY="true")
        report.need(f"Two computers sign in, {kind}", lambda: start(name, own_key))
        check("Sent by hand", by_hand)
        ways = [(an, binh), (binh, an)]
        if not WINDOWS:
            report.need(f"And the phone, {kind}", the_phone)
            ways += [(an, phone), (phone, an)]
        some = [(an, binh)] if WINDOWS else [(an, binh), (binh, phone), (phone, an)]
        check("Several files and a folder", several_and_a_folder, ways)
        check("It has just come on", it_is_on_again)
        check("The server and the sender restart while it waits", both_restart_while_it_waits, some)
        check("The server restarts on the way", server_restarts, some)
        check("The line breaks", line_breaks, some)
        if not own_key:
            check("The server loses its power", power_fails)
            check("The line breaks and nobody tells the server", nobody_tells_the_server, some[:1])
            check("Cancelled", cancelled, some)
            check("Receiving is switched off", receiving_is_off, some[:2])
            check("1.5 GB, and no room for more", large, some)
            check("With version 3.12.0 beside", older_app)
            check("Without encryption", without_encryption)
            check("Switched off on the server", switched_off)
            check("What waited when it was switched off", nothing_waits_for_ever,
                  known_bug="it is said to wait still; feat/hold-review has the change", always=False)
            check("An older server", older_server)
            check("The time is over", time_is_over)
        check("Nothing readable on the server", nothing_readable)
        check("The receiver is signed out", signed_out)
        check("A new password", new_password)
        check("No names in the logs", nothing_in_the_logs)


try:
    main()
finally:
    server.stop()
    logs = [device for device in devices + others if device is not phone and device.process is not None]
    code = report.finish()
    if code:
        print_logs(logs, [server])
    leave()
    for device in others:
        device.kill()
sys.exit(code)
