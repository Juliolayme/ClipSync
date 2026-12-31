"""An account gets a key of its own (docs/v1/KEYS.md): the real server, real desktop apps, version 3.12.0 beside them,
and every way that moving, signing in and restoring can go wrong.

"An" is always a real app with its windows. On Linux "Bình" is a second one; on Windows, where two would share the
screen and the clipboard, it is the app's own code without a window (keys_device.py), like the devices at the edge.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time

import harness
from file_steps import MIB, NAMES, arrives_whole, files, random_file, saved, see_each_other
from harness import DESKTOP_SRC, REPO, WINDOWS, WORK, App, Device, Report, Server, StartedAgain, print_logs, sha3
from middle import CLIPBOARD, FILES, Middle, page

sys.path.append(str(DESKTOP_SRC))
from files.network import own_addresses  # noqa: E402

ACCOUNT, OLD = "lan", "Mat-khau-2026"
NEW, NEXT, LAST, AGAIN = "Con-meo-den-2027", "Chiec-thuyen-nan-28", "Hoa-sua-thang-muoi-9", "Qua-cau-gio-bay-41"
TWO, THREE, FOUR, NEVER = "hai", "ba", "bon", "nam"  # More accounts, with the same password.
AN, BINH, CU = "Máy của An", "Máy của Bình", "Máy bản cũ"
BEFORE = "75ba8e3"  # Version 3.12.0.
MOVE = "/account-key/move"

report = Report(f"The account's own key, {'Windows' if WINDOWS else 'Linux'}")
server = Server(18220, CC_FILE_RELAY_DAILY_MiB="-1", CC_P2P_ENABLED="false", CC_P2P_STUN_URL="")
secrets, contents = {OLD, NEW, NEXT, LAST, AGAIN, *map(sha3, (OLD, NEW, NEXT, LAST, AGAIN))}, set()


class KeyDevice(Device):
    """One more computer without a window that knows about keys: keys_device.py."""

    def __init__(self, name, title):
        super().__init__(name, "", "", "", title)
        self.said = None

    def start(self):
        self._run(str(REPO / "scripts" / "v1" / "e2e" / "keys_device.py"), json.dumps(self.options))
        return self


if WINDOWS:
    import win32con

    import windows_desktop as desktop

    folder = WORK / "keys-an-received"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    an = desktop.WindowsApp("keys-an", "vi", {"device_name": AN, "default_file_download_location": str(folder)})
    an.received = folder
    binh = KeyDevice("keys-binh", BINH)
    KEYS = {"Return": win32con.VK_RETURN, "Tab": win32con.VK_TAB, "Escape": win32con.VK_ESCAPE}
else:
    from Xlib import X

    import linux_checks
    from screen import Screen, sign_in as type_sign_in

    an, binh = (App(name, language, {"device_name": title}, Screen())
                for name, language, title in (("keys-an", "vi", AN), ("keys-binh", "en", BINH)))
    for app in (an, binh):
        app.received = app.home / "Downloads" / "ClipCascade"

one, two, three = (KeyDevice(f"keys-{number}", f"Máy số {number}") for number in (1, 2, 3))
lines = {device: Middle(server.port) for device in (an, binh, one, two, three)}
NAMES.update({an: AN, binh: BINH, **{device: device.options["name"] for device in (one, two, three)}})
apps = [an, binh, one, two, three]
old = None  # The computer with version 3.12.0.


# People and their computers ---------------------------------------------------------

def wait(condition, what, seconds=20, step=0.02):
    """`what` may be a function, for what can be said only when it has failed."""
    try:
        return harness.wait(condition, "", seconds, step)
    except AssertionError as error:
        raise AssertionError(f"{error}{what() if callable(what) else what}") from None


def has_window(device):
    return not isinstance(device, Device)


def press(app, *keys, shift=False):
    for key in keys:
        app.key(KEYS[key], shift=shift) if WINDOWS else app.screen.key(key, shift=shift)
        time.sleep(0.15)


def type_into(app, text):
    app.type(text) if WINDOWS else app.screen.type(text)


def window(app):
    return desktop.window("ClipCascade") if WINDOWS else app.screen.window("ClipCascade")


def look(app):
    return app.ask("account")


def note_secrets(device):
    secrets.update(device.ask("secrets"))


def first_sign_in(device, password, username=ACCOUNT):
    """At a computer that knows nothing yet."""
    if not has_window(device):
        return sign_in(device, password, username)
    if WINDOWS:
        desktop.sign_in(device, lines[device].url, username, password)
    else:
        type_sign_in(device, password, lines[device].url, username)


def sign_in(device, password, username=ACCOUNT, address=None):
    """Type the password. What happens then is for comes_in() and asks()."""
    if not has_window(device):
        device.said = device.ask("sign_in", server=address or lines[device].url, username=username, password=password)
        return
    if WINDOWS:
        handle = wait(lambda: window(device), "the sign-in window", 60, 0.1)
        time.sleep(1.5)
        desktop.click(handle)
        type_into(device, password)
        press(device, "Return")
    else:
        type_sign_in(device, password)


def open_sign_in(device):
    """The way a person takes after the login has ended: the entry in the tray menu."""
    if not has_window(device):
        return
    before = device.process
    device.ask("click", key="sign_in_again")
    device.port_file.unlink()
    wait(lambda: before.poll() is not None, f"{device.name} to end", 25)
    wait(device.port_file.exists, f"{device.name} to start again", 40)
    device.process = StartedAgain(device.ask("pid"))
    wait(lambda: window(device), "the sign-in window", 40, 0.1)


def again(device, password):
    open_sign_in(device)
    sign_in(device, password)


def comes_in(*devices):
    for device in devices:
        if has_window(device):
            device.wait_ready(60)
        else:
            assert device.said == {"signed_in": True}, f"{device.name}: {device.said}"
        note_secrets(device)
    time.sleep(1)  # Until the others have heard of it. What is copied before that does not reach it, as always.


def asks(device, kind):
    if has_window(device):
        wait(lambda: (look(device) or {}).get("question") == kind, f"{device.name} to ask {kind}", 60, 0.1)
        time.sleep(0.7)
    else:
        assert device.said.get("question") == kind, device.said


def says_yes(device, password=None):
    if not has_window(device):
        device.said = device.ask("answer", value=password or True)
    elif password:
        type_into(device, password)
        press(device, "Tab")
        type_into(device, password)
        press(device, "Return")
    else:  # The careful questions start on Cancel, and the other button is the one before.
        press(device, "Tab", shift=True)
        press(device, "Return")


def move_in_window(app, current, new):
    app.ask("click", key="move_key")
    handle = wait(lambda: window(app), "the window for moving", 40, 0.1)
    time.sleep(1.5)
    if WINDOWS:
        desktop.click(handle, 30, 45)
    for text in (current, new):
        type_into(app, text)
        press(app, "Tab")
    type_into(app, new)
    press(app, "Return")


def close_window(app):
    if not WINDOWS:
        # Without a window manager the keyboard belongs to the window under the pointer, and this one has become small.
        window(app).set_input_focus(X.RevertToParent, X.CurrentTime)
        app.screen.display.sync()
    press(app, "Escape")
    wait(lambda: not window(app), lambda: f"the window to close; {seen(app)}", 10)


def seen(app):
    """What is on the screen, for a window that does not do what it should."""
    if WINDOWS:
        return ""
    shown = app.screen.display
    windows = [(hex(found.id), found.get_wm_name(), found.get_attributes().map_state)
               for top in shown.screen().root.query_tree().children for found in (top, *top.query_tree().children)]
    return f"focus {shown.get_input_focus().focus}, windows {windows}, account {look(app)}"


def is_out(*devices, why="signed_out", seconds=45):
    """It has stopped, says why, and has no key any more."""
    for device in devices:
        wait(lambda: look(device)["stopped_for"] == why, lambda: f"{device.name} to say {why}; it is {look(device)}", seconds, 0.1)
        state = look(device)
        assert not state["connected"] and not state["own_key"] and state["peers"] == 0, state
        if has_window(device):
            wait(lambda: "sign_in_again" in device.ask("status")["keys"], "the way back in the tray menu", 10, 0.1)


def is_connected(*devices, seconds=60, **expected):
    for device in devices:
        def there():
            state = look(device)
            return state["connected"] and all(state[name] == value for name, value in expected.items())
        wait(there, lambda: f"{device.name} to be connected with {expected}; it is {look(device)}", seconds, 0.1)
    if server.settings["CC_P2P_ENABLED"] == "false":
        time.sleep(0.5)  # Until each has heard who is there.


def reconnects(device):
    """Its line breaks and comes back, so it has another name now."""
    def count():
        return sum(path in (CLIPBOARD, FILES) for _, path in lines[device].requests)
    before = count()
    lines[device].cut()
    wait(lambda: count() >= before + 2, f"{device.name} to come back", 40, 0.1)
    is_connected(device)
    wait(lambda: files(device, "state")["state"] == "ready", "files to be there again", 30, 0.1)


def copy(device, text):
    contents.add(text)
    if not has_window(device):
        device.ask("copy", text=text)
    elif WINDOWS:
        desktop.copy("text", text)
    else:
        device.screen.copy(text)


def clipboard(device):
    if not has_window(device):
        return (device.ask("texts") or [None])[-1]
    return desktop.clipboard_text() if WINDOWS else device.screen.text()


def arrives(source, *targets, text=None):
    text = text or f"từ {source.name} {time.time()}"
    copy(source, text)
    for target in targets:
        wait(lambda: clipboard(target) == text, lambda: f"{source.name}'s text on {target.name}; {look_or_none(target)}", 25, 0.1)
    time.sleep(0.8)  # An app looks at an X11 clipboard about three times a second.


def look_or_none(device):
    return None if device is old else look(device)


def both_ways(first, second):
    arrives(first, second)
    arrives(second, first)


def stays(device, text, seconds=3):
    time.sleep(seconds)
    assert clipboard(device) == text, f"{device.name} has another text now"


def same_key(*devices, other_than=()):
    found = {look(device)["keyId"] for device in devices}
    assert len(found) == 1 and None not in found and not found & set(other_than), (found, other_than)
    return found.pop()


def files_go(first, second, *ways):
    see_each_other(first, second)
    for way in ways:
        for app in (first, second):
            assert files(app, "direct", enabled=way == "tcp") is not None
        for number, (source, target) in enumerate(((first, second), (second, first))):
            arrives_whole(source, target, random_file(f"Báo cáo {number}.bin", 2 * MIB), way=way)


# The server ---------------------------------------------------------------------------

def stop_server():
    server.saved()
    server.stop()


def back_up(name):
    stop_server()
    shutil.rmtree(WORK / f"keys-{name}", ignore_errors=True)
    shutil.copytree(server.folder / "database", WORK / f"keys-{name}")
    server.start()


def restore(name):
    stop_server()
    shutil.rmtree(server.folder / "database")
    shutil.copytree(WORK / f"keys-{name}", server.folder / "database")
    server.start()


def version_before():
    """The app and its check as they were in 3.12.0."""
    code = WORK / "keys-3.12.0"
    shutil.rmtree(code, ignore_errors=True)
    code.mkdir(parents=True)
    packed = code / "code.tar"
    subprocess.run(["git", "-C", str(REPO), "archive", "-o", str(packed), BEFORE, "ClipCascade_Desktop/src",
                    "ClipCascade_Mobile/scripts/smoke", "scripts/v1/e2e"], check=True)
    with tarfile.open(packed) as archive:
        archive.extractall(code, filter="data")
    return code


def older_app(password, username=ACCOUNT):
    global old
    if old is not None:
        old.kill()
        apps.remove(old)
    old = Device("keys-old", server.url, username, password, CU, tree=code_before)
    apps.append(old)
    NAMES[old] = CU
    return old


# The checks -----------------------------------------------------------------------------

def start():
    global code_before
    code_before = version_before()
    seconds = server.start()
    for name in (ACCOUNT, TWO, THREE, FOUR, NEVER):
        server.add_user(name, OLD)
    for device in apps:
        device.start()
    for device in (an, binh):
        first_sign_in(device, OLD)
        comes_in(device)
    return f"server up in {seconds:.1f} s"


def not_moved():
    """For an account that has not moved everything is as before, except for the line that offers it."""
    older_app(OLD).start()
    for device in (an, binh):
        state = look(device)
        assert (state["own_key"], state["older_login"], state["can_move"], state["note"]["v"]) == (False, True, True, 1), state
    assert "move_key" in an.ask("status")["keys"]
    arrives(an, binh, old)
    arrives(old, an, binh)
    arrives(binh, an, old)
    files_go(an, old, "relay")
    files_go(an, binh, "relay", "tcp")
    sign_in(three, OLD, FOUR)
    comes_in(three)
    back_up("before-moving")
    is_connected(an, binh, three)
    both_ways(an, binh)
    return "text and files with 3.12.0 and with each other"


def ends_before_it_saves():
    """The server has moved the account, the answer is lost, the network is gone, and then the app dies."""
    line = lines[an]
    line.loses.add(MOVE)
    line.closes = True
    move_in_window(an, OLD, NEW)
    wait(lambda: look(an)["unknown"], lambda: f"it to say that nobody knows; it is {look(an)}", 60, 0.1)
    assert window(an), "the window is gone"
    assert not look(an)["own_key"]
    an.kill()
    line.closed = line.closes = False
    an.start()
    wait(lambda: (look(an) or {}).get("ended") == "changed", lambda: f"it to say that the account has changed; {look(an)}", 40, 0.1)
    is_out(binh)
    sign_in(an, NEW)
    comes_in(an)
    state = look(an)
    assert state["own_key"] and not state["older_login"] and state["note"]["v"] == 2, state
    assert line.requests.count(("POST", MOVE)) == 1, "it asked twice"
    assert "move_key" not in an.ask("status")["keys"], "it is still offered"
    again(binh, NEW)
    comes_in(binh)
    same_key(an, binh)
    both_ways(an, binh)


def older_app_after_moving():
    """It is out, and the right password does not let it in, as the text for moving says."""
    text = f"nói thầm {time.time()}"
    arrives(an, binh, text=text)
    assert text not in old.ask("texts"), "3.12.0 still gets something"
    try:
        older_app(NEW).start()
    except AssertionError as error:
        assert "could not sign in" in str(error), error
    else:
        raise AssertionError("3.12.0 is in")


def everything_sealed():
    both_ways(an, binh)
    if not WINDOWS:
        linux_checks.texts(an, binh)
        linux_checks.images(an, binh)
        linux_checks.files(an, binh, lambda app: app.folder / "downloads")
    files_go(an, binh, "relay", "tcp")
    large = "ế" * (server_limit() // 3)
    arrives(binh, an, text=large)
    contents.discard(large)
    return "text, pictures, copied files and sent files" if not WINDOWS else "text and sent files"


def server_limit():
    return int(server.web(ACCOUNT, NEW).get(server.url + "/max-size", timeout=10).json()["maxsize"])


def lost_answer():
    """The app finds out by itself whether the server has moved."""
    for device in (one, two):
        sign_in(device, OLD, THREE)
    comes_in(one, two)
    lines[one].loses.add(MOVE)
    result = one.ask("move", current=OLD, new=NEW)
    assert result == {"state": "done"}, result
    assert lines[one].requests.count(("POST", MOVE)) == 1 and not lines[one].loses
    is_connected(one, own_key=True)
    is_out(two)
    sign_in(two, NEW, THREE)
    comes_in(two)
    same_key(one, two)
    both_ways(one, two)


def two_at_once():
    for device in (one, two):
        sign_in(device, OLD, TWO)
    comes_in(one, two)
    together, results = threading.Barrier(2), {}
    passwords = {one: NEXT, two: LAST}
    for device in (one, two):
        lines[device].waits[MOVE] = lambda: together.wait(25)
    threads = [threading.Thread(target=lambda device=device: results.update(
        {device: device.ask("move", current=OLD, new=passwords[device])["state"]})) for device in (one, two)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(70)
    for device in (one, two):
        lines[device].waits.clear()
    assert sorted(results.values()) == ["done", "elsewhere"], results
    first, second = sorted((one, two), key=results.get)
    is_connected(first, own_key=True)
    is_out(second)
    sign_in(second, passwords[first], TWO)
    comes_in(second)
    kid = same_key(one, two)
    both_ways(one, two)
    # The administrator gives the account another name. Its key goes with it.
    server.rename_user(TWO, "hai-moi")
    is_out(first, second)
    for device in (first, second):
        sign_in(device, passwords[first], "hai-moi")
        comes_in(device)
    assert same_key(one, two) == kid, "another name made another key"
    both_ways(one, two)
    return "one moved, the other says that somebody was faster; under a new name the key stays"


def plain_move():
    """Without anything in the way. This device stays signed in for the checks with a restored server."""
    is_connected(three)
    result = three.ask("move", current="sai-mat-khau", new=NEW)
    assert result == {"state": "field", "field": "current", "error": "wrong"}, result
    assert three.ask("move", current=OLD, new=NEW) == {"state": "done"}
    note_secrets(three)
    is_connected(three, own_key=True)
    back_up("before-a-new-password")
    is_connected(an, binh, three)
    both_ways(an, binh)


def recorded_text():
    """Whoever holds the line or the server sends an earlier packet once more."""
    line = lines[an]
    line.mark(CLIPBOARD)
    arrives(binh, an, text="số tài khoản cũ")
    frames = line.recorded(CLIPBOARD)
    assert frames, "nothing was recorded"
    arrives(binh, an, text="số tài khoản mới")
    line.repeat(CLIPBOARD, frames)
    stays(an, "số tài khoản mới")
    assert look(an)["dropped"]["clipboard"] == {"old": 1}, look(an)["dropped"]
    reconnects(an)
    line.repeat(CLIPBOARD, frames)
    stays(an, "số tài khoản mới")
    assert look(an)["dropped"]["clipboard"] == {"notForUs": 1}, look(an)["dropped"]
    reconnects(an)  # What was sent again also told it about devices that are gone.
    both_ways(an, binh)
    return "on the same connection: too old; on a new one: not for this device"


def recorded_file():
    see_each_other(an, binh)
    for app in (an, binh):
        files(app, "direct", enabled=False)
    line = lines[an]
    line.mark(FILES)
    arrives_whole(binh, an, random_file("Hợp đồng.bin", MIB), way="relay")
    frames = line.recorded(FILES)
    transfers = {transfer["id"] for transfer in files(an, "state")["transfers"]}
    for expected in ("old", "notForUs"):
        line.repeat(FILES, frames)
        time.sleep(3)
        now = {transfer["id"] for transfer in files(an, "state")["transfers"]}
        assert now <= transfers and not saved(an), f"it took the file once more: {saved(an)}"
        dropped = look(an)["dropped"].get("files", {})
        assert set(dropped) == {expected}, dropped
        reconnects(an)
    files_go(an, binh, "relay")
    return f"an offer with everything that followed, {len(frames)} messages: nothing came of it"


def another_key():
    sign_in(one, NEW)
    comes_in(one)
    same_key(an, one)
    wait(lambda: files(one, "state")["state"] == "ready", "files to be there", 20, 0.1)
    one.ask("with_another_key")
    before, text = len(an.notifications()), clipboard(an)
    copy(one, "không ai mở được")
    copy(one, "cái này cũng không")
    stays(an, text)
    assert look(an)["dropped"]["clipboard"].get("otherKey") == 2, look(an)["dropped"]
    told = an.notifications()[before:]
    assert WINDOWS or len(told) == 1 and "khóa khác" in told[0], told
    copy(an, "từ khóa đúng")
    wait(lambda: any("different key" in line for line in one.ask("told")), "the other computer to say so too", 15, 0.1)
    assert "từ khóa đúng" not in one.ask("texts")
    sign_in(one, OLD, NEVER)  # Out of the way.
    return f"told once: {told[0]}" if told else "told"


def new_password_at_the_same_moment():
    """Changed on the web page. Both devices sign in at once, and both want to make the key."""
    before = same_key(an, binh)
    server.change_password(ACCOUNT, NEW, NEXT)
    is_out(an, binh)
    copy(an, "không được đi đâu cả")
    together = threading.Barrier(2)
    for device in (an, binh):
        open_sign_in(device)
        lines[device].waits["/account-key"] = lambda: together.wait(25)
    for device in (an, binh):
        sign_in(device, NEXT)
    comes_in(an, binh)
    for device in (an, binh):
        lines[device].waits.clear()
    assert together.n_waiting == 0 and not together.broken, "they were not there together"
    same_key(an, binh, other_than=[before])
    for device in (an, binh):
        assert before in look(device)["note"]["replaced"], look(device)["note"]
    assert clipboard(binh) != "không được đi đâu cả"
    both_ways(an, binh)


def directly():
    """The server only introduces them. Then one of them is signed out while they are connected."""
    stop_server()
    server.start(CC_P2P_ENABLED="true")
    is_connected(an, binh, mode="P2P", peers=1, seconds=90)
    sent = [lines[device].sent for device in (an, binh)]
    arrives(binh, an, text="x" * 200_000)
    both_ways(an, binh)
    assert max(lines[device].sent - before for device, before in zip((an, binh), sent)) < 5000, "it went through the server"
    if not WINDOWS:
        linux_checks.texts(an, binh)
        linux_checks.images(an, binh)
    web = server.web(ACCOUNT, NEXT)
    found = {device["name"]: device["id"] for device in web.get(server.url + "/my-devices", timeout=10).json()["devices"]}
    started = time.monotonic()
    assert web.delete(f"{server.url}/my-devices/{found[AN]}", timeout=10).status_code == 204
    is_out(an)
    seconds = time.monotonic() - started
    wait(lambda: look(binh)["peers"] == 0, "the other computer to notice", 20, 0.1)
    here = clipboard(an)
    copy(binh, "sau khi đăng xuất")
    if not WINDOWS or not has_window(binh):
        stays(an, here)
    copy(an, "từ máy đã đăng xuất")
    stays(binh, clipboard(binh) if not has_window(binh) else "sau khi đăng xuất")
    again(an, NEXT)
    comes_in(an)
    is_connected(an, binh, peers=1, seconds=90)
    both_ways(an, binh)
    stop_server()
    server.start(CC_P2P_ENABLED="false")
    is_connected(an, binh, mode="P2S", seconds=90)
    both_ways(an, binh)
    return f"signed out while connected: all of it had ended after {seconds:.1f} s"


def older_server():
    """3.12.0 is put back for a while, with the database of now."""
    jar = os.environ["E2E_OLDER_JAR"]
    stop_server()
    server.command = ["java", "-jar", jar]
    try:
        server.start()
        for device in (an, binh):
            wait(lambda: look(device)["stopped_for"] == "server_older", lambda: f"{device.name} to say so; {look(device)}", 60, 0.1)
            assert look(device)["own_key"], "it gave its key away for nothing"
        text = clipboard(binh)
        copy(an, "không cho máy chủ cũ")
        if has_window(binh):
            stays(binh, text)
        menu = an.ask("status")["menu"][0]
        for device in (one, two):
            sign_in(device, OLD, NEVER)
        comes_in(one, two)
        assert not look(one)["can_move"], "it offers what this server cannot do"
        both_ways(one, two)
        files_go(one, two, "relay")
    finally:
        stop_server()
        server.command = None
        server.start()
    is_connected(an, binh, seconds=90)
    both_ways(an, binh)
    wait(lambda: look(one)["can_move"], "moving to be offered again", 60, 0.1)
    return f"moved: stopped, {menu!r}, and on again by itself after the update; not moved: as always"


def restored_from_before_a_new_password():
    """The backup has the old key, which a lost device may still have."""
    before = look(an)["note"]["replaced"] + [same_key(an, binh)]
    restore("before-a-new-password")
    is_out(an, binh, seconds=90)
    is_connected(three, seconds=90)  # Nothing has changed for this account.
    again(an, NEW)
    asks(an, "new_password")
    says_yes(an, LAST)
    comes_in(an)
    again(binh, LAST)
    comes_in(binh)
    same_key(an, binh, other_than=before)
    both_ways(an, binh)
    return "asked for a new password, and then there is a new key"


def restored_from_before_moving():
    restore("before-moving")
    is_out(three, why="changed", seconds=90)  # Its session is one of the backup, but not its key.
    is_out(an, binh, seconds=90)
    for device in (an, binh):
        again(device, OLD)
        asks(device, "older_way")
        says_yes(device)
        comes_in(device)
        state = look(device)
        assert (state["own_key"], state["older_login"], state["note"]["v"]) == (False, True, 2), state
    older_app(OLD).start()
    both_ways(an, binh)
    arrives(an, binh, old)
    arrives(old, an)


def moves_again():
    move_in_window(an, OLD, AGAIN)
    is_connected(an, own_key=True)
    time.sleep(1.5)
    assert window(an), "the window closed by itself"
    close_window(an)
    note_secrets(an)
    is_out(binh)
    again(binh, AGAIN)
    comes_in(binh)
    same_key(an, binh)
    both_ways(an, binh)


def not_an_answer():
    """None of these may count as "this account is an old one": then the password would go out in the old form."""
    line, kinds = lines[one], {}
    answers = {
        "429": page("429 Too Many Requests", '{"reason":"wait","minutes":1}', "application/json", "Retry-After: 60"),
        "502": page("502 Bad Gateway", "<h1>502</h1>"),
        "a hotel": page("200 OK", "<html><form action=/welcome><input name=room></form></html>"),
        "a hotel elsewhere": page("302 Found", "", "text/html", "Location: http://127.0.0.1:9/welcome"),
        "another version": page("200 OK", '{"v":3}', "application/json"),
        "few rounds": page("200 OK", '{"v":2,"salt":"AAECAwQFBgcICQoLDA0ODw","rounds":1000}', "application/json")}
    for name, answer in answers.items():
        line.answers["/sign-in-parameters"] = answer
        line.requests.clear()
        sign_in(one, OLD, NEVER)
        assert "failure" in one.said, f"{name}: {one.said}"
        assert ("POST", "/login") not in line.requests, f"{name}: the password went out"
        kinds[name] = one.said["failure"]
    line.answers.clear()
    sign_in(one, OLD, NEVER)
    comes_in(one)
    return ", ".join(f"{name}: {kind}" for name, kind in kinds.items())


def first_time_on_an_open_line():
    """An http:// address that is not this computer: asked before the password goes out in the old form."""
    addresses = own_addresses()
    assert addresses, "this machine has no private address"
    address = f"http://{addresses[0]}:{server.port}"
    fresh = KeyDevice("keys-4", "Máy số 4")
    apps.append(fresh)
    fresh.start()
    sign_in(fresh, OLD, NEVER, address)
    asks(fresh, "first_on_http")
    fresh.said = fresh.ask("answer", value=None)
    assert fresh.said == {"cancelled": True}, fresh.said
    sign_in(fresh, OLD, NEVER, address)
    asks(fresh, "first_on_http")
    says_yes(fresh)
    comes_in(fresh)
    sign_in(fresh, OLD, NEVER, address)
    comes_in(fresh)  # Asked once.


def nothing_private_in_logs():
    texts = {"server": server.log(), **{f"{app.name} {kind}": text for app in apps if app is not old
                                       for kind, text in (("log", app.log()), ("output", app.output()))}}
    assert all(texts[name] for name in ("server", "keys-an log", "keys-1 log")), "no logs"
    private = secrets | {text for text in contents if len(text) < 1000}
    found = {name for name, text in texts.items()
             if any(secret in text for secret in private) or re.search(r"\bv2\.[A-Za-z0-9_-]{43}", text)}
    assert not found, f"something private is in {found}"
    return f"{len(private)} secrets and texts looked for"


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run):
        if not only or any(part in title for part in only):
            report.check(title, run)

    report.need("Two computers sign in to an account that has not moved", start)
    check("Not moved: with 3.12.0 and with each other", not_moved)
    report.need("Moving: the answer is lost and the app ends before it saves", ends_before_it_saves)
    check("3.12.0 after moving", older_app_after_moving)
    check("Everything that syncs, sealed", everything_sealed)
    check("Moving: only the answer is lost", lost_answer)
    check("Moving: two at once, and then another name", two_at_once)
    check("Moving: nothing in the way", plain_move)
    check("A recorded text is sent again", recorded_text)
    check("A recorded file is sent again", recorded_file)
    check("A device with another key", another_key)
    check("A new password, and two devices at the same moment", new_password_at_the_same_moment)
    check("Direct mode, and signed out while connected", directly)
    check("An older server", older_server)
    check("No useful answer from the server", not_an_answer)
    check("The first time on an open line", first_time_on_an_open_line)
    check("Restored from before a new password", restored_from_before_a_new_password)
    check("Restored from before moving", restored_from_before_moving)
    check("Moving once more", moves_again)
    check("Nothing private in the logs", nothing_private_in_logs)
    check("Quit", lambda: [app.quit() for app in (an, binh)] and None)


try:
    main()
finally:
    server.stop()
    for app in apps:
        app.kill()
        if has_window(app) and not WINDOWS:
            app.screen.close()
    code = report.finish()
    if code:
        print_logs([app for app in apps if app.process is not None], [server])
sys.exit(code)
