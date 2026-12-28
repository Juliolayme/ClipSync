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
from PIL import Image, ImageGrab  # noqa: E402

import i18n  # noqa: E402
from clipboard import clipboard_monitor_win as monitor  # noqa: E402
from clipboard.clipboard_manager import ClipboardManager  # noqa: E402
from core.config import Config  # noqa: E402
from gui import tk_owner  # noqa: E402
from gui.tray import TaskbarPanel  # noqa: E402
from history.key import SERVICE, open_history  # noqa: E402
from history.service import HistoryService  # noqa: E402
from utils import secret_storage  # noqa: E402
from utils.global_hotkey import GlobalHotkey  # noqa: E402

HELPER = os.path.join(os.path.dirname(__file__), "windows_clipboard_source.py")
MARKER_SCRIPT = os.path.join(
    v1_support.SRC_DIR, "..", "..", "scripts", "gate1_manual", "win_set_sensitive_clipboard.py")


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
    panel = TaskbarPanel(ws_interface=connection, config=config, history_panel=mock.Mock())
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
        except BaseException as error:
            problems.append(error)
        finally:
            panel._on_quit(None, None)

    try:
        threading.Thread(target=drive, daemon=True).start()
        panel.run()
    finally:
        i18n.set_language("en")
        tk_owner._gui_root = None  # Quitting destroyed it.
    if problems:
        raise problems[0]
