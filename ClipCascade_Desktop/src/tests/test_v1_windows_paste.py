"""Pasting from the history and choosing a shortcut on real Windows: real keys, a real window to paste into."""
import ctypes
import io
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from unittest import mock

import pytest

if sys.platform != "win32":
    pytest.skip("needs real Windows", allow_module_level=True)

import v1_support  # noqa: E402

v1_support.ensure_crypto()

import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402
import win32security  # noqa: E402
from PIL import Image  # noqa: E402

import i18n  # noqa: E402
from clipboard import clipboard_monitor_win as monitor  # noqa: E402
from clipboard.clipboard_manager import ClipboardManager  # noqa: E402
from core.config import Config  # noqa: E402
from history.panel import HistoryPanel  # noqa: E402
from history.service import HistoryService  # noqa: E402
from history.store import HistoryStore  # noqa: E402
from snippets.service import SnippetService  # noqa: E402
from utils import paste  # noqa: E402
from utils.global_hotkey import parse_hotkey  # noqa: E402
from utils.hotkeys import Hotkeys, character_typed_by  # noqa: E402
from utils.hotkeys_panel import HotkeysPanel  # noqa: E402
from utils.withheld import Withheld  # noqa: E402

TESTS = os.path.dirname(os.path.abspath(__file__))
CTRL, ALT, SHIFT, ENTER, DOWN, TAB, ESCAPE = 0x11, 0x12, 0x10, 0x0D, 0x28, 0x09, 0x1B
HOTKEY = "Ctrl+Alt+J"
TEXTS = ["ba", "Hợp đồng số 12 👍 ký ngày mai", "một"]  # As the list shows them, the newest first.


def wait(condition, seconds=15, what=""):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out {what}: in front is {paste.window_in_front()}"
        time.sleep(0.02)


def key(code, up=False):
    event = paste._Input()
    event.type = 1
    event.any.keyboard = paste._KeyboardInput(code, paste._user32.MapVirtualKeyW(code, 0), 2 if up else 0, 0, 0)
    assert paste._user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) == 1


def press(*codes):
    for code in codes:
        key(code)
        time.sleep(0.02)
    for code in reversed(codes):
        key(code, up=True)
        time.sleep(0.02)


def press_hotkey(text=HOTKEY):
    _, code = parse_hotkey(text)
    press(*([CTRL] if "Ctrl" in text else []), *([ALT] if "Alt" in text else []), *([SHIFT] if "Shift" in text else []), code)


class Box:
    """tests/windows_text_box.py, and what it said so far."""

    def __init__(self, *options):
        self.process = subprocess.Popen(
            [sys.executable, os.path.join(TESTS, "windows_text_box.py"), *options], stdout=subprocess.PIPE)
        self.said, self.window, self.text, self.images, self.keys = queue.Queue(), None, "", [], []
        threading.Thread(target=lambda: [self.said.put(json.loads(line)) for line in self.process.stdout], daemon=True).start()
        wait(lambda: self.listen().window, what="for the text box")
        self.to_front()

    def listen(self):
        while not self.said.empty():
            said = self.said.get()
            self.window = said.get("window", self.window)
            self.text = said.get("text", self.text)
            self.images += [said["image"]] if "image" in said else []
            self.keys += [said["key"]] if "key" in said else []
        return self

    def to_front(self):
        # A program in the background may not do this. Attached to the one in front it may.
        front = paste._user32.GetForegroundWindow()
        ours = paste._kernel32.GetCurrentThreadId()
        other = paste._user32.GetWindowThreadProcessId(front, None) if front else 0
        attached = other and other != ours and paste._user32.AttachThreadInput(ours, other, True)
        win32gui.BringWindowToTop(self.window)
        paste._user32.SetForegroundWindow(self.window)
        if attached:
            paste._user32.AttachThreadInput(ours, other, False)
        wait(lambda: paste._user32.GetForegroundWindow() == self.window, what="for the text box in front")
        time.sleep(0.2)

    def close(self):
        self.process.kill()
        self.process.wait(10)


@pytest.fixture
def box():
    for held in (CTRL, ALT, SHIFT, ENTER):  # What a test before may have left.
        key(held, up=True)
    found = Box()
    yield found
    found.close()


class App:
    """The parts of the app that matter here, put together as core/application.py does it."""

    def __init__(self, folder, texts=TEXTS):
        self.config = Config(file_name=str(folder / "DATA"))
        self.config.data.update(history_hotkey=HOTKEY)
        self.history = HistoryService(
            self.config, str(folder / "history"), open_store=lambda path: (HistoryStore(path, bytes(32)), True))
        self.history.start()
        for text in reversed(texts):
            self.history.store().add_text(text, "local", ())
        self.snippets = SnippetService(str(folder / "snippets"))
        self.clipboard = ClipboardManager(self.config)
        self.clipboard.history = self.history
        self.sent = []
        self.clipboard.on_copy(lambda payload, kind, is_current, content_size_bytes: self.sent.append((kind, payload)))
        wait(lambda: monitor._hwnd)
        time.sleep(0.5)
        self.ended = []
        paster = self.paster = paste.Paster(self.config, monitor.find_copied)
        paster.ended = self.ended.append
        self.panel = HistoryPanel(
            self.history, self.clipboard.copy_from_history, snippets=self.snippets, reader=mock.Mock(), paster=paster)
        self.hotkeys = Hotkeys(self.config)
        self.hotkeys.start({"history": lambda: self.panel.open(by_shortcut=True), "plain_text": lambda: None})
        assert self.hotkeys.working("history") == HOTKEY

    def in_front(self):
        front = paste.window_in_front()
        return front is not None and self.panel._process is not None and front["process"] == self.panel._process.pid

    def wait_until_open(self):
        wait(self.in_front, 30, "for the history in front")
        time.sleep(1)  # It has asked for its list, and its first 300 ms above all others are over.

    def open(self):
        press_hotkey()
        self.wait_until_open()

    def close(self):
        self.hotkeys.stop()
        self.history.begin_shutdown()
        self.panel.close()
        self.clipboard.stop()
        self.history.close()
        self.snippets.close()


@pytest.fixture
def app(tmp_path):
    i18n.set_language("en")
    found = App(tmp_path)
    yield found
    found.close()


def on_clipboard():
    kind, text = monitor.read_now()
    return text if kind == "text" else kind


# What people do --------------------------------------------------------------------

def test_the_second_item_is_pasted_where_one_was_writing(app, box):
    app.open()
    assert app.paster.target["window"] == box.window
    press(DOWN)
    press(ENTER)
    wait(lambda: box.listen().text == TEXTS[1], what="for the text")
    wait(lambda: app.ended == ["pasted"])
    wait(lambda: not app.panel.is_open)
    assert paste._user32.GetForegroundWindow() == box.window
    assert on_clipboard() == TEXTS[1]
    wait(lambda: app.sent == [("text", TEXTS[1])])
    time.sleep(1.5)
    assert app.sent == [("text", TEXTS[1])], "a copy from the history goes out once, as before"
    assert box.listen().text == TEXTS[1]
    assert not any(name in ("Return", "Down") for name in box.keys), "no key of ours was typed there"
    assert not paste.keys_held()


def test_again_with_the_window_that_waits_ready(app, box):
    app.panel.stay_prepared()
    time.sleep(3)
    for count in (1, 2):
        app.open()
        press(DOWN)
        press(ENTER)
        wait(lambda: len(app.ended) == count, what="for the end of pasting")
        wait(lambda: not app.panel.is_open)
        # The chosen one is the first of the list then, so the second time it is the other one.
        wait(lambda: app.history.list()[0]["text"] == TEXTS[2 - count], what="for the list")
    assert app.ended == ["pasted", "pasted"]
    wait(lambda: box.listen().text == TEXTS[1] + TEXTS[0])


def test_control_enter_only_copies(app, box):
    app.open()
    press(CTRL, ENTER)
    wait(lambda: not app.panel.is_open)
    time.sleep(0.5)
    assert on_clipboard() == TEXTS[0]
    assert box.listen().text == "" and app.ended == []


def test_opened_from_the_tray_it_only_copies(app, box):
    app.open()
    app.panel.open()
    time.sleep(1)
    press(ENTER)
    wait(lambda: not app.panel.is_open)
    time.sleep(0.5)
    assert on_clipboard() == TEXTS[0]
    assert box.listen().text == "" and app.ended == []


def test_one_that_may_be_sensitive(app, box):
    """Pasted like any other, and still hidden and sent, or not sent, as the person has chosen."""
    code = "Mã OTP của bạn là 482913"
    app.clipboard.withheld = Withheld()
    app.clipboard.notification_manager.notify = mock.Mock()
    app.history.store().add_text(code, "local", ())
    for count, (choice, sent) in enumerate((("hide", [("text", code)]), ("skip", [])), 1):
        assert app.history.set_sensitive_choice(choice)
        app.sent.clear()
        app.open()
        press(ENTER)
        wait(lambda: len(app.ended) == count, what="for the end of pasting")
        wait(lambda: box.listen().text == code * count, what="for the code")
        wait(lambda: not app.panel.is_open)
        time.sleep(1.5)
        assert app.sent == sent and app.clipboard.withheld.is_it(code) is (choice == "skip")
        assert app.history.list()[0]["secret"] == "otp" and "482913" not in repr(app.history.list())
    assert app.ended == ["pasted", "pasted"]


def test_a_picture(app, box):
    picture = Image.new("RGB", (57, 31), (200, 30, 40))
    with io.BytesIO() as output:
        picture.save(output, format="PNG")
        app.history.store().add_image(output.getvalue(), "local", ())
    app.open()
    press(ENTER)
    wait(lambda: box.listen().images == [[57, 31]], what="for the picture")
    wait(lambda: app.ended == ["pasted"])
    wait(lambda: [kind for kind, _ in app.sent] == ["image"])


def test_a_snippet(app, box):
    assert app.snippets.save("Chữ ký", "Trân trọng,\nLan") == ""
    app.open()
    press(TAB)
    time.sleep(0.7)
    press(ENTER)
    wait(lambda: box.listen().text == "Trân trọng,\nLan", what="for the snippet")


def test_enter_that_stays_down_writes_nothing_in_the_other_window(app, box):
    app.open()
    key(ENTER)
    time.sleep(0.4)
    assert box.listen().text == "" and app.ended == [], "it waits until the key is up"
    key(ENTER, up=True)
    wait(lambda: box.listen().text == TEXTS[0])
    time.sleep(0.3)
    assert box.listen().text == TEXTS[0]
    assert app.clipboard.history.list()[0]["text"] == TEXTS[0]


# What can be in the way ---------------------------------------------------------------

def test_a_key_that_is_held_too_long(app, box):
    app.open()
    key(SHIFT)
    try:
        press(ENTER)
        wait(lambda: app.ended == ["held"])
    finally:
        key(SHIFT, up=True)
    assert on_clipboard() == TEXTS[0] and box.listen().text == ""


def test_the_other_window_has_closed(app):
    box = Box("--closes")
    app.open()
    wait(lambda: box.process.poll() is not None)
    press(ENTER)
    wait(lambda: app.ended == ["gone"])
    assert on_clipboard() == TEXTS[0]
    wait(lambda: not app.panel.is_open)


def test_another_program_was_used_meanwhile(app, box):
    """Back in the history, Enter pastes neither there nor in the one from before."""
    app.open()
    history = paste.window_in_front()["window"]
    second = Box()
    try:
        wait(lambda: app.paster.target is None)
        second.window, kept = history, second.window
        second.to_front()
        press(ENTER)
        wait(lambda: not app.panel.is_open)
        assert app.ended == [] and on_clipboard() == TEXTS[0]
        second.window = kept
        second.to_front()
        app.open()  # And with the shortcut pressed there, it is that one.
        press(ENTER)
        wait(lambda: second.listen().text == TEXTS[0])
        assert box.listen().text == ""
    finally:
        second.close()


def test_our_own_window_is_in_front(app, box, tmp_path):
    """The window for the shortcuts, for example. It is no place to paste into."""
    settings = HotkeysPanel(app.hotkeys)
    settings.open()
    try:
        wait(lambda: settings._process and (paste.window_in_front() or {}).get("process") == settings._process.pid, 30)
        time.sleep(1)
        press_hotkey()
        wait(lambda: app.panel.is_open)
        app.wait_until_open()
        assert not app.paster.ready
        press(ENTER)
        wait(lambda: not app.panel.is_open)
        assert app.ended == [] and on_clipboard() == TEXTS[0]
    finally:
        settings.close()


def test_the_clipboard_changes_in_between(app, box):
    copied = app.clipboard.copy_from_history("text", TEXTS[0])
    position = monitor.find_copied(copied)
    assert position == monitor.position()
    target = paste._about(box.window)
    subprocess.run([sys.executable, os.path.join(TESTS, "windows_clipboard_source.py"), "text", "của người khác"], check=True)
    assert monitor.find_copied(copied) is None
    assert paste.paste_into(target, position) == "changed"
    assert box.listen().text == ""


def test_a_third_window_is_in_front_by_now(app, box):
    """Somebody has gone on to another program in the moment after Enter. It is not taken away, and nothing is pasted."""
    position = monitor.find_copied(app.clipboard.copy_from_history("text", TEXTS[0]))
    target = paste._about(box.window)
    second = Box()
    try:
        with mock.patch.object(paste._user32, "SetForegroundWindow") as moved:
            assert paste.paste_into(target, position) == "front"
            assert not moved.called
        assert paste._user32.GetForegroundWindow() == second.window
        assert box.listen().text == "" and second.listen().text == ""
    finally:
        second.close()


@pytest.mark.parametrize("taken", range(5))
def test_windows_takes_only_some_of_the_keys(app, box, taken):
    """No key stays down then: Ctrl would make a command of each letter typed next."""
    real, asked = paste._user32.SendInput, []

    def send(count, keys, size):
        asked.append(count)
        return real(min(count, taken), keys, size) if len(asked) == 1 else real(count, keys, size)

    with mock.patch.object(paste._user32, "SendInput", send):
        assert paste.press_paste() is (taken == 4)
    time.sleep(0.1)
    assert not paste.keys_held() and not paste._user32.GetAsyncKeyState(ord("V")) & 0x8000
    assert len(asked) == (1 if taken in (0, 4) else 2)


def test_what_is_on_the_clipboard_is_known_exactly(app):
    for text in ("một\r\nhai\n", "tab\t và  khoảng trắng ", "e\u0302\u0301 👍🏽", "trước\0sau", "x" * 500_000):
        assert monitor.find_copied(app.clipboard.copy_from_history("text", text)) == monitor.position()
        assert monitor.find_copied(("text", text + "x" if "\0" not in text else "khác")) is None
    for mode, colour in (("RGB", (1, 2, 3)), ("RGBA", (1, 2, 3, 100)), ("L", 9)):
        with io.BytesIO() as output:
            Image.new(mode, (33, 17), colour).save(output, format="PNG")
            copied = app.clipboard.copy_from_history("image", output.getvalue())
        assert monitor.find_copied(copied) == monitor.position()


def medium_rights(command):
    """Start a program with the rights of ordinary programs. Everything on the test machine has those of an administrator."""
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.MAXIMUM_ALLOWED)
    token = win32security.DuplicateTokenEx(
        token, win32security.SecurityImpersonation, win32con.MAXIMUM_ALLOWED, win32security.TokenPrimary)
    label = win32security.ConvertStringSidToSid("S-1-16-8192")
    win32security.SetTokenInformation(token, win32security.TokenIntegrityLevel, (label, 0x20))
    start = win32process.STARTUPINFO()
    process, thread, *_ = win32process.CreateProcessAsUser(
        token, None, subprocess.list2cmdline(command), None, None, False, win32con.CREATE_NO_WINDOW, None, None, start)
    thread.Close()
    return process


def test_a_window_with_more_rights_is_not_said_to_have_got_it(app, box, tmp_path):
    """Windows takes the keys, drops them, and says that all went well."""
    if paste.integrity_level() < 0x3000:
        pytest.skip("this needs the rights of an administrator")
    assert not paste.refuses_keys(box.process.pid)  # The same rights.
    app.clipboard.copy_from_history("text", TEXTS[0])
    report = tmp_path / "report"
    process = medium_rights([sys.executable, os.path.join(TESTS, "windows_paste_attempt.py"), str(report),
                             json.dumps(paste._about(box.window))])
    try:
        wait(lambda: report.exists() and report.stat().st_size, 60, "for the program with fewer rights")
    finally:
        print("exit code", win32process.GetExitCodeProcess(process))
    time.sleep(0.5)
    found = json.loads(report.read_text())
    print("\na program with ordinary rights and a window of an administrator:", found)
    assert found["own"] == 0x2000 and found["result"] == "elevated" and found["refuses"]
    assert found["taken"] is True
    assert box.listen().text == "", "the keys did not arrive"
    assert paste.press_paste()  # From here they do.
    wait(lambda: box.listen().text == TEXTS[0])


@pytest.fixture
def console(tmp_path):
    """The command window of Windows itself, with a program that reads a line."""
    written = tmp_path / "read"
    script = tmp_path / "reads.py"
    script.write_text(
        "import sys\nprint('type here', flush=True)\n"
        f"line = input()\nopen({str(written)!r}, 'w', encoding='utf-8').write(line)\ninput()\n", encoding="utf-8")
    process = subprocess.Popen(
        ["conhost.exe", sys.executable, str(script)], creationflags=subprocess.CREATE_NEW_CONSOLE)
    found = []

    def look(window, _):
        if win32gui.IsWindowVisible(window) and win32gui.GetClassName(window) == "ConsoleWindowClass":
            found.append(window)

    def window():
        found.clear()
        win32gui.EnumWindows(look, None)
        return found[0] if found else None

    wait(window, 30, "for the console")
    time.sleep(2)
    yield window(), written
    process.kill()
    process.wait(10)


def test_a_command_window(app, box, console):
    """One line is pasted with Ctrl+V. Several would run at once, so they stay a copy."""
    window, written = console
    box.window, box_window = window, box.window
    box.to_front()
    app.history.store().add_text("rm a\nrm b", "local", ())
    app.history.store().add_text("echo xin", "local", ())
    app.open()
    assert app.paster.target["class"] == "ConsoleWindowClass"
    press(ENTER)
    wait(lambda: app.ended == ["pasted"])
    wait(lambda: not app.panel.is_open)
    time.sleep(0.5)
    press(ENTER)
    wait(lambda: written.exists() and written.read_text(encoding="utf-8"), what="for the line in the console")
    assert written.read_text(encoding="utf-8") == "echo xin"
    app.open()
    press(DOWN)
    press(ENTER)
    wait(lambda: app.ended == ["pasted", "lines"])
    assert on_clipboard() in ("rm a\nrm b", "rm a\r\nrm b")
    wait(lambda: paste._user32.GetForegroundWindow() == window, what="for the console in front again")
    wait(lambda: not app.panel.is_open)
    box.window = box_window


# The shortcuts -------------------------------------------------------------------------

def test_choosing_another_one_with_real_keys(app, box):
    settings = HotkeysPanel(app.hotkeys)
    settings.open()
    try:
        wait(lambda: settings._process and (paste.window_in_front() or {}).get("process") == settings._process.pid, 30)
        time.sleep(1)
        press(TAB)
        wait(lambda: app.hotkeys.working("history") == "", what="for the field to wait")
        press_hotkey()  # The present one: it arrives in the field and opens nothing.
        time.sleep(0.5)
        assert not app.panel.is_open and app.config.data["history_hotkey"] == HOTKEY
        press(CTRL, ord("C"))
        time.sleep(0.5)
        assert app.config.data["history_hotkey"] == HOTKEY
        press_hotkey("Ctrl+Shift+F9")
        wait(lambda: app.config.data["history_hotkey"] == "Ctrl+Shift+F9")
        press_hotkey("Alt+Shift+K")  # Without Ctrl these go another way through Windows.
        wait(lambda: app.config.data["history_hotkey"] == "Alt+Shift+K")
        press(ESCAPE)
        wait(lambda: app.hotkeys.working("history") == "Alt+Shift+K")
        assert settings.is_open
        press(ESCAPE)
        wait(lambda: not settings.is_open)
    finally:
        settings.close()
    box.to_front()
    press_hotkey("Alt+Shift+K")
    app.wait_until_open()
    press(ENTER)
    wait(lambda: box.listen().text == TEXTS[0])


def test_one_that_another_program_has(app, caplog):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    modifiers, code = parse_hotkey("Ctrl+Alt+F22")
    assert user32.RegisterHotKey(None, 77, modifiers, code)
    try:
        caplog.set_level(logging.WARNING)
        assert app.hotkeys.set("history", "Ctrl+Alt+F22") == {"problem": "taken", "types": ""}
        assert "error 1409" in caplog.text
        assert app.hotkeys.working("history") == HOTKEY and app.config.data["history_hotkey"] == HOTKEY
    finally:
        user32.UnregisterHotKey(None, 77)
    assert app.hotkeys.set("history", "Ctrl+Alt+F22")["problem"] == ""


def test_keys_that_type_a_character_on_some_keyboards():
    user32 = ctypes.WinDLL("user32")
    user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
    layouts = {name: user32.LoadKeyboardLayoutW(name, 0) for name in ("00000407", "00000415", "00000409", "0000042A")}
    print("\nlayouts:", layouts)
    german, polish, english, vietnamese = layouts.values()

    def typed(text, *on):
        return character_typed_by(*parse_hotkey(text), layouts=on)

    assert typed("Ctrl+Alt+Q", german) == "@"
    assert typed("Ctrl+Alt+E", german) == "€"
    assert typed("Ctrl+Alt+L", polish) == "ł"
    assert typed("Ctrl+Alt+L", english, polish) == "ł"
    for text in ("Ctrl+Alt+H", "Ctrl+Alt+P", "Ctrl+Alt+Q"):
        assert typed(text, english) == "", text
    for text in ("Ctrl+Alt+H", "Ctrl+Alt+P"):
        assert typed(text, german, polish, vietnamese) == "", text
    assert typed("Ctrl+Shift+Q", german) == "" and typed("Ctrl+Alt+F5", german) == ""
