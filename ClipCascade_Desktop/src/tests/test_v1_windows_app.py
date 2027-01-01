"""F1 and F2 on real Windows: Credential Manager, the clipboard, the shortcut and the tray menu."""
import ctypes
import io
import os
import subprocess
import sys
import threading
import time
import uuid
from ctypes import wintypes
from unittest import mock

import pytest

if sys.platform != "win32":
    pytest.skip("needs real Windows", allow_module_level=True)

import v1_support  # noqa: E402

v1_support.ensure_crypto()

import win32clipboard  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402
from PIL import Image, ImageGrab  # noqa: E402

import i18n  # noqa: E402
from clipboard import clipboard_monitor_win as monitor  # noqa: E402
from clipboard.clipboard_manager import ClipboardManager  # noqa: E402
from core.config import Config  # noqa: E402
from gui import tk_owner  # noqa: E402
from gui.tray import TaskbarPanel  # noqa: E402
from history.key import SERVICE, open_history  # noqa: E402
from history.service import HistoryService  # noqa: E402
from utils import programs, secret_storage  # noqa: E402
from utils.global_hotkey import GlobalHotkey  # noqa: E402
from utils.hold_next import HoldNext  # noqa: E402
from utils.pause import Pause  # noqa: E402
from utils.programs import ProgramRules  # noqa: E402
from windows_clipboard_source import set_clipboard  # noqa: E402

HELPER = os.path.join(os.path.dirname(__file__), "windows_clipboard_source.py")
MARKER_SCRIPT = os.path.join(
    v1_support.SRC_DIR, "..", "..", "scripts", "gate1_manual", "win_set_sensitive_clipboard.py")

ended_roots = []


def wait(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def run(*command):
    result = subprocess.run([sys.executable, *command], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture
def key_name():
    name = f"test-{uuid.uuid4().hex}"
    yield name
    try:
        secret_storage.backend().delete_password(SERVICE, name)
    except Exception:
        pass


def test_key_in_credential_manager_survives_a_restart(tmp_path, key_name):
    path = str(tmp_path / "history")
    store, persistent = open_history(path, key_name=key_name)
    assert persistent
    store.add_text("CLIPCASCADE_SECRET tiếng Việt")
    store.close()
    assert b"CLIPCASCADE_SECRET" not in open(path, "rb").read()
    store, persistent = open_history(path, key_name=key_name)
    assert persistent and [item["text"] for item in store.list()] == ["CLIPCASCADE_SECRET tiếng Việt"]
    store.close()


@pytest.fixture
def app(tmp_path, key_name):
    config = Config(file_name=str(tmp_path / "DATA"))
    history = HistoryService(
        config, str(tmp_path / "history"), open_store=lambda path: open_history(path, key_name=key_name))
    history.start()
    manager = ClipboardManager(config)
    manager.history = history
    manager.sent = []
    manager.on_copy(lambda payload, kind, is_current, content_size_bytes: manager.sent.append((kind, payload)))
    wait(lambda: monitor._hwnd)
    time.sleep(0.5)
    yield manager
    history.begin_shutdown()
    manager.stop()
    assert monitor._clipboard_thread is None
    history.close()


def texts(manager):
    manager.history.flush()
    return [item.get("text", "image") for item in manager.history.list()]


def test_copies_reach_history_and_sync_but_secrets_reach_neither(app):
    run(HELPER, "text", "bình thường")
    wait(lambda: app.sent == [("text", "bình thường")])
    for marker in ("exclude", "history", "cloud", "both"):
        run(MARKER_SCRIPT, "--marker", marker, "--text", f"SECRET-{marker}")
        time.sleep(1.5)
    assert texts(app) == ["bình thường"] and len(app.sent) == 1
    run(HELPER, "image", "7")
    wait(lambda: len(app.sent) == 2)
    wait(lambda: texts(app) == ["image", "bình thường"])


def test_history_records_while_sync_is_stopped(app):
    app.stop()
    run(HELPER, "text", "khi đã dừng")
    wait(lambda: texts(app) == ["khi đã dừng"])
    assert app.sent == []


def test_received_items_are_not_echoed_and_copying_them_again_sends_them(app):
    app.content_to_clipboard("đã nhận", "text")
    time.sleep(1.5)
    red = Image.new("RGB", (40, 30), (200, 10, 20))
    with io.BytesIO() as output:
        red.save(output, format="PNG")
        app.content_to_clipboard(output.getvalue(), "image")
    time.sleep(1.5)
    assert app.sent == []
    assert [(item["kind"], item["source"]) for item in app.history.list()] == [
        ("image", "remote"), ("text", "remote")]

    image, text = app.history.list()
    app.copy_from_history(*app.history.get(text["id"]))
    wait(lambda: app.sent == [("text", "đã nhận")])
    win32clipboard.OpenClipboard()
    try:
        assert win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) == "đã nhận"
    finally:
        win32clipboard.CloseClipboard()
    app.copy_from_history(*app.history.get(image["id"]))
    wait(lambda: len(app.sent) == 2)
    assert ImageGrab.grabclipboard().convert("RGB").getpixel((5, 5)) == (200, 10, 20)
    assert texts(app) == ["image", "đã nhận"]  # Moved to the top, not doubled.


# Pausing, programs and formatting ------------------------------------------------

OWNER = """
import sys, tkinter
root = tkinter.Tk()
root.clipboard_clear()
root.clipboard_append(sys.argv[1])
root.update()
print("copied", flush=True)
root.mainloop()
"""


@pytest.fixture
def notepad():
    """A program that every Windows has, told to copy its own text."""
    process = subprocess.Popen(["notepad.exe"])
    found = []

    def look(window, _):
        if win32process.GetWindowThreadProcessId(window)[1] == process.pid and win32gui.IsWindowVisible(window):
            found.append(window)

    def edit():
        found.clear()
        win32gui.EnumWindows(look, None)
        return next((field for window in found for field in [win32gui.FindWindowEx(window, 0, "Edit", None)] if field), None)

    wait(edit, 20)

    def copy(text):
        field = edit()
        win32gui.SendMessage(field, win32con.WM_SETTEXT, 0, text)
        win32gui.SendMessage(field, win32con.EM_SETSEL, 0, -1)
        win32gui.SendMessage(field, win32con.WM_COPY, 0, 0)

    yield copy
    process.kill()
    process.wait(10)


def test_which_program_copied(notepad):
    assert programs.supported()
    notepad("chép trong Notepad")
    assert programs.clipboard_owner() == "notepad.exe"
    assert "notepad.exe" in [program["name"].lower() for program in programs.running()]
    print("\nrunning programs:", programs.running())
    started = time.perf_counter()
    for _ in range(20):
        programs.clipboard_owner()
    print(f"asking Windows for the owner: {(time.perf_counter() - started) * 50:.2f} ms")
    process = subprocess.Popen([sys.executable, "-c", OWNER, "từ Python"], stdout=subprocess.PIPE)
    try:
        process.stdout.readline()
        assert programs.clipboard_owner().lower() == os.path.basename(os.path.realpath(sys.executable)).lower() \
            or programs.clipboard_owner().lower().startswith("python")
    finally:
        process.kill()
        process.communicate()
    run(HELPER, "text", "không có chủ")  # Opened without a window: Windows then names nobody.
    assert programs.clipboard_owner() is None


def test_copies_of_a_program_on_the_list_stay_here(app, notepad):
    rules = app.program_rules = ProgramRules(app.config)
    rules.set("NOTEPAD", keep=False)
    run(HELPER, "text", "trước")
    wait(lambda: app.sent == [("text", "trước")])
    notepad("mật khẩu")
    time.sleep(1.5)
    assert texts(app) == ["trước"] and len(app.sent) == 1
    rules.set("notepad.exe", keep=True)
    notepad("chỉ ở đây")
    wait(lambda: texts(app) == ["chỉ ở đây", "trước"])
    assert app.history.list()[0]["here"] and len(app.sent) == 1
    # Another program copies while the monitor still waits to read the copy from the list.
    rules.set("notepad.exe", keep=False)
    run(HELPER, "text", "sau")
    notepad("mật khẩu hai")
    time.sleep(1.5)
    run(HELPER, "text", "cuối")
    wait(lambda: ("text", "cuối") in app.sent)
    assert not any("mật khẩu" in text for _, text in app.sent) and not any("mật khẩu" in text for text in texts(app))


def test_pausing_with_the_real_clipboard(app):
    pause = app.pause = Pause(app.config)
    app.stop()
    app.on_copy(lambda payload, kind, is_current, content_size_bytes: app.sent.append((kind, payload)))
    wait(lambda: monitor._hwnd)
    time.sleep(0.5)
    run(HELPER, "text", "trước")
    wait(lambda: len(app.sent) == 1)
    subprocess.Popen([sys.executable, HELPER, "text", "ngay lúc bấm"]).wait(30)
    pause.begin(5)  # The monitor waits half a second before it reads.
    app.start_anew()
    assert monitor._clipboard_thread is None
    run(HELPER, "text", "trong lúc dừng")
    time.sleep(1)
    pause.end()
    app.start_anew()
    time.sleep(1.5)
    assert app.sent == [("text", "trước")] and texts(app) == ["trước"]
    run(HELPER, "text", "sau đó")
    wait(lambda: app.sent[1:] == [("text", "sau đó")])


def test_the_next_copy_stays_here(app):
    hold = app.hold = HoldNext(monitor.position)
    run(HELPER, "text", "đã chép rồi")
    hold.arm()  # That copy has not been read yet, and it is not the next one.
    wait(lambda: app.sent == [("text", "đã chép rồi")])
    assert hold.armed
    run(HELPER, "text", "riêng")
    wait(lambda: texts(app)[0] == "riêng")
    run(HELPER, "text", "chung")
    wait(lambda: len(app.sent) == 2)
    assert app.sent[1] == ("text", "chung") and not hold.armed
    # Copied again from the history it still stays here.
    item = next(item for item in app.history.list() if item["text"] == "riêng")
    app.copy_from_history("text", "riêng", here=True)
    time.sleep(1.5)
    assert len(app.sent) == 2 and app.history.is_here(item["id"])


def formats():
    win32clipboard.OpenClipboard()
    try:
        found, number = [], win32clipboard.EnumClipboardFormats(0)
        while number:
            found.append(number)
            number = win32clipboard.EnumClipboardFormats(number)
        return found
    finally:
        win32clipboard.CloseClipboard()


def test_removing_the_formatting(app):
    html, rtf = map(win32clipboard.RegisterClipboardFormat, ("HTML Format", "Rich Text Format"))
    text = "Đậm\r\n\t thụt  vào e\u0302\u0301 👍🏽 \r\n"
    set_clipboard((win32con.CF_UNICODETEXT, text), (html, b"<b>x</b>"), (rtf, rb"{\rtf1 x}"))
    wait(lambda: len(app.sent) == 1)
    assert html in formats()
    assert app.remove_formatting() == "text"
    assert html not in formats() and rtf not in formats()
    assert monitor.read_now() == ("text", text)
    time.sleep(1.5)
    assert app.sent == [("text", text)]
    run(HELPER, "image", "9")
    wait(lambda: len(app.sent) == 2)
    assert app.remove_formatting() == "image" and win32con.CF_DIB in formats()
    run(HELPER, "files", HELPER)
    assert monitor.read_now() == ("files", None)
    run(MARKER_SCRIPT, "--marker", "exclude", "--text", "SECRET")
    assert app.remove_formatting() == "private"


def test_shortcut_works_and_a_taken_one_is_only_logged(caplog):
    pressed = threading.Event()
    first = GlobalHotkey("Ctrl+Alt+F23", pressed.set)
    assert first.start()
    ctypes.windll.user32.PostThreadMessageW(first._thread_id, 0x0312, 1, 0)
    assert pressed.wait(5)
    second = GlobalHotkey("Ctrl+Alt+F23", pressed.set)
    assert not second.start()
    assert "used by another program" in caplog.text
    first.stop()
    third = GlobalHotkey("Ctrl+Alt+F23", pressed.set)
    assert third.start()
    third.stop()


def native_menu(icon):
    """Read the menu Windows really shows: texts and the bold default entry."""
    user32 = ctypes.windll.user32
    user32.GetMenuStringW.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR, ctypes.c_int, wintypes.UINT]
    user32.GetMenuItemCount.argtypes = [wintypes.HMENU]
    user32.GetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    handle = icon._menu_handle[0]
    result = []
    for position in range(user32.GetMenuItemCount(handle)):
        buffer = ctypes.create_unicode_buffer(200)
        user32.GetMenuStringW(handle, position, buffer, 200, 0x0400)
        result.append(buffer.value)
    default = user32.GetMenuDefaultItem(handle, 1, 1)
    return [text for text in result if text], result[default] if 0 <= default < len(result) else None


def test_tray_menu_in_the_real_notification_area(tmp_path):
    config = Config(file_name=str(tmp_path / "DATA"))
    connection = mock.Mock(is_connected=True, disconnected=False)
    connection.get_stats.return_value = "Đã kết nối"
    i18n.set_language("vi")
    panel = TaskbarPanel(
        ws_interface=connection, config=config, history_panel=mock.Mock(), pause=Pause(config),
        hold=HoldNext(monitor.position), on_plain_text=mock.Mock(), on_clean_link=mock.Mock(), programs_panel=mock.Mock())
    panel.history_hotkey = "Ctrl+Alt+H"
    problems = []

    def drive():
        try:
            wait(lambda: getattr(panel.icon, "_menu_handle", None) and panel.icon._running)
            panel.update_menu()
            wait(lambda: native_menu(panel.icon)[1] == "Lịch sử sao chép…\tCtrl+Alt+H")
            print(native_menu(panel.icon))
            panel.enable_files_download({"a.txt": io.BytesIO(b"x")})
            wait(lambda: native_menu(panel.icon)[1] == "Lưu tệp nhận được…")
            panel.icon._menu_open = True  # As while the user has the menu open.
            panel._set_language("en")
            wait(lambda: "Sync: Connected" in native_menu(panel.icon)[0])
            panel.icon._menu_open = False
            panel.disable_files_download()
            wait(lambda: native_menu(panel.icon)[1] == "Clipboard history…\tCtrl+Alt+H")
            panel.icon()  # What a click on the icon does.
            assert panel.history_panel.open.call_count == 1
            print(native_menu(panel.icon))
            panel._hold_next()
            wait(lambda: "What I copy (the next copy stays here)" in native_menu(panel.icon)[0])
            panel.pause.begin(5)
            ends = time.strftime("%H:%M", time.localtime(panel.pause.snapshot()["until"]))
            wait(lambda: f"Sync: Paused until {ends}" in native_menu(panel.icon)[0])
            assert "Resume sync" in native_menu(panel.icon)[0]
            wait(lambda: panel.icon.title == f"ClipCascade · Paused until {ends}")
            panel.pause.end()
            wait(lambda: "Pause" in native_menu(panel.icon)[0])
            print(native_menu(panel.icon))
        except BaseException as error:
            problems.append(error)
        finally:
            panel._on_quit(None, None)

    try:
        threading.Thread(target=drive, daemon=True).start()
        panel.run()
    finally:
        i18n.set_language("en")
        # Quitting destroyed it. Kept all the same, as the app keeps it: Tcl ends the process
        # when another thread happens to collect the last of it, which it did in a later test.
        ended_roots.append(tk_owner._gui_root)
        tk_owner._gui_root = None
    if problems:
        raise problems[0]
