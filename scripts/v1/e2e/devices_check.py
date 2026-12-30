"""The devices that are signed in, at the real server: a real desktop app is signed out from elsewhere while it syncs and
while it sends a file, says so, and signs in again.

One real app, a second computer without a window (device.py) and a browser.
"""
import os
import signal
import sys
import time

from file_steps import MIB, NAMES, arrives_whole, ends, files, long_file, moving, names, nothing_left, random_file, see_each_other, send
from harness import WINDOWS, App, Device, Report, Server, print_logs, wait

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"
AN, BINH, TITLE = "Máy của An", "Máy của Bình", "Thiết bị đang đăng nhập"

report = Report(f"Signed-in devices, {'Windows' if WINDOWS else 'Linux'}")
server = Server(18120, CC_FILE_RELAY_DAILY_MiB="-1")

if WINDOWS:
    import win32api
    import win32con

    import windows_desktop as desktop

    an = desktop.WindowsApp("devices-an", "vi", {"device_name": AN})
    KEYS = {"Return": win32con.VK_RETURN, "Tab": win32con.VK_TAB, "Escape": win32con.VK_ESCAPE}

    def press(key, **modifiers):
        an.key(KEYS[key], **modifiers)

    find_window = desktop.window

    def copy(text):
        desktop.copy("text", text)
else:
    from screen import Screen, sign_in as type_sign_in

    an = App("devices-an", "vi", {"device_name": AN}, Screen())
    press, find_window, copy = an.screen.key, an.screen.window, an.screen.copy

binh = Device("devices-binh", server.url, ACCOUNT, PASSWORD, BINH)
NAMES.update({an: AN, binh: BINH})
web = None


class StartedAgain:
    """The app that started itself again. Nobody here is its parent, so it is only known by its number."""

    def __init__(self, pid):
        self.pid = pid
        self.returncode = None

    def poll(self):
        if self.returncode is None and not self._runs():
            self.returncode = 0
        return self.returncode

    def _runs(self):
        if WINDOWS:
            try:
                handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.SYNCHRONIZE, False, self.pid)
            except win32api.error:
                return False
            import win32event
            running = win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT
            win32api.CloseHandle(handle)
            return running
        try:
            with open(f"/proc/{self.pid}/stat") as stat:
                return stat.read().rpartition(")")[2].split()[0] != "Z"
        except OSError:
            return False

    def wait(self, seconds):
        wait(lambda: self.poll() is not None, "the app that started again to end", seconds)
        return self.returncode

    def send_signal(self, number):
        os.kill(self.pid, number)

    def kill(self):
        os.kill(self.pid, signal.SIGTERM if WINDOWS else signal.SIGKILL)


# What the checks do ----------------------------------------------------------

def devices():
    answer = web.get(server.url + "/my-devices", timeout=10).json()
    assert answer["version"] == 1, answer
    return {device["name"]: device for device in answer["devices"]}


def sign_out(device_id):
    answer = web.delete(f"{server.url}/my-devices/{device_id}", timeout=10)
    assert answer.status_code == 204, answer.status_code


def sign_in(address=None):
    if WINDOWS:
        if address:
            desktop.sign_in(an, address, ACCOUNT, PASSWORD)
            return
        handle = wait(lambda: find_window("ClipCascade"), "the sign-in window", 60, 0.1)
        time.sleep(1.5)
        desktop.click(handle)
        an.type(PASSWORD)  # The app knows the rest.
        an.key(win32con.VK_RETURN)
    else:
        type_sign_in(an, PASSWORD, address, ACCOUNT if address else None)


def is_told(before):
    """Not connected, and the first entry of the menu under the state is the way back."""
    wait(lambda: "sign_in_again" in an.ask("status")["keys"], "the way to sign in again in the tray menu", 15, 0.1)
    status = an.ask("status")
    assert not status["connected"], status
    told = an.notifications()[before:]
    assert WINDOWS or any("đăng xuất" in line for line in told), told
    assert not any("Kiểm tra mạng" in line for line in told), told  # Nothing is wrong with it.
    return "; ".join(told) or status["menu"][:2]


def signs_in_again():
    """The way a person takes: the entry in the tray menu, then the password."""
    before = an.process
    an.ask("click", key="sign_in_again")
    an.port_file.unlink()
    wait(lambda: before.poll() is not None, "the app to end", 20)
    wait(an.port_file.exists, "the app to start again", 40)
    an.process = StartedAgain(an.ask("pid"))
    sign_in()
    an.wait_ready(60)
    see_each_other(an, binh)


def arrives(text):
    copy(text)
    wait(lambda: text in (binh.ask("texts") or []), f"“{text}” on the other computer", 20)


# The checks ------------------------------------------------------------------

def start():
    global web
    server.start()
    server.add_user(ACCOUNT, PASSWORD)
    web = server.web(ACCOUNT, PASSWORD)
    binh.start()
    an.start()
    sign_in(server.url)
    an.wait_ready(60)
    see_each_other(an, binh)
    for app in (an, binh):
        assert files(app, "direct", enabled=True), "this machine has no private address, so nothing can go directly"


def the_list():
    found = devices()
    assert {AN, BINH} <= set(found), found
    for name in (AN, BINH):
        device = found[name]
        assert device["connected"] and not device["current"], device
        assert device["kind"] == ("windows" if WINDOWS else "linux"), device
    assert [device["name"] for device in found.values() if device["current"]] == [""], found
    ids = {name: device["id"] for name, device in found.items()}
    assert {name: device["id"] for name, device in devices().items()} == ids, "the ids changed"
    an.ask("click", key="devices")
    handle = wait(lambda: find_window(TITLE), "the window", 30, 0.05)
    time.sleep(2)
    if not WINDOWS:
        colors = an.screen.colors(handle, 0, 0, 400, 300)
        assert colors > 5, f"only {colors} colors: the window is empty"
    return f"{len(found)} devices, each with its name"


def the_others_by_hand():
    """In the app's own window, with the keyboard: Close has it, the next one is "Sign out all other devices"."""
    global web
    handle = find_window(TITLE)
    if WINDOWS:
        desktop.click(handle, 30, 45)
    press("Tab")
    press("Return")
    time.sleep(0.7)
    press("Tab", shift=True)  # The question starts on Cancel.
    press("Return")
    wait(lambda: files(binh, "state")["state"] == "sign_in", "the other computer to be out", 20, 0.1)
    press("Escape")
    wait(lambda: not find_window(TITLE), "the window to close", 10)
    page = web.get(server.url + "/my-devices", timeout=10)
    assert "/login" in page.url, "the browser is still signed in"
    assert an.ask("status")["connected"], "the computer that asked is out as well"
    web = server.web(ACCOUNT, PASSWORD)
    assert set(devices()) == {AN, ""}, devices()
    binh.kill()
    binh.start()
    see_each_other(an, binh)
    files(binh, "direct", enabled=True)


def while_it_syncs():
    arrives("trước khi bị đăng xuất")
    before = len(an.notifications())
    started = time.monotonic()
    sign_out(devices()[AN]["id"])
    wait(lambda: not an.ask("status")["connected"], "the app to be cut", 5)
    cut = time.monotonic() - started
    copy("không được đi đâu cả")
    said = is_told(before)
    time.sleep(12)  # Longer than one retry.
    assert not an.ask("status")["connected"], "it was let back in"
    assert "không được đi đâu cả" not in binh.ask("texts"), "it still syncs"
    assert AN not in devices(), "it is still in the list"
    kept = an.ask("history")
    assert "trước khi bị đăng xuất" in [item.get("text") for item in kept["items"]], "the history is gone"
    signs_in_again()
    if kept["persistent"]:
        assert "trước khi bị đăng xuất" in [item.get("text") for item in an.history()], "the history is gone after signing in"
    arrives("sau khi đăng nhập lại")
    return f"cut after {cut:.1f} s; told: {said}; history {'kept on disk too' if kept['persistent'] else 'only in memory here'}"


def while_a_file_goes(way):
    """First the one that receives is signed out, then the one that sends."""
    for app in (an, binh):
        files(app, "direct", enabled=way == "tcp")
    path = long_file("dài.bin", 4096 if way == "tcp" else 95)
    delays = []
    for gone, sends, takes in ((binh, an, binh), (an, an, binh)):
        other = an if gone is binh else binh
        device_id = devices()[NAMES[gone]]["id"]
        transfer_id = send(sends, takes, path)
        found = moving(sends, transfer_id)
        assert found["way"] == way, found["way"]
        started = time.monotonic()
        sign_out(device_id)
        ends({gone: "signed_out", other: "signed_out_there"}, transfer_id, 10)
        delays.append(time.monotonic() - started)
        nothing_left(takes)
        wait(lambda: NAMES[gone] not in names(other), "it to leave the list", 5)
        if gone is binh:
            binh.kill()
            binh.start()
            see_each_other(an, binh)
        else:
            is_told(0)
            signs_in_again()
        for app in (an, binh):
            files(app, "direct", enabled=way == "tcp")
    arrives_whole(an, binh, random_file("sau đó.bin", 3 * MIB), way=way)
    return f"both sides ended after {delays[0]:.1f} s (the receiver was signed out) and {delays[1]:.1f} s (the sender)"


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run):
        if not only or any(part in title for part in only):
            report.check(title, run)

    report.need("Two computers and a browser sign in", start)
    check("The list, on the web and in the app's window", the_list)
    check("Sign out all others in the app's window", the_others_by_hand)
    check("Signed out while it syncs", while_it_syncs)
    check("Signed out while a file goes directly", lambda: while_a_file_goes("tcp"))
    check("Signed out while a file goes through the server", lambda: while_a_file_goes("relay"))
    check("Quit", an.quit)


try:
    main()
finally:
    for app in (an, binh):
        app.kill()
    if not WINDOWS:
        an.screen.close()
    server.stop()
    code = report.finish()
    if code:
        print_logs([app for app in (an, binh) if app.process is not None], [server])
sys.exit(code)
