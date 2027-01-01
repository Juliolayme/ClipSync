"""The desktop of a real Windows computer: keyboard, mouse and clipboard, as any program and person uses them."""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time

import win32api
import win32clipboard
import win32con
import win32file
import win32gui
import win32process
from PIL import ImageGrab

from harness import DESKTOP_SRC, WORK, App, memory, wait

HELPER = DESKTOP_SRC / "tests" / "windows_clipboard_source.py"


class WindowsApp(App):
    def key(self, code, shift=False, control=False):
        held = [win32con.VK_SHIFT] * shift + [win32con.VK_CONTROL] * control
        for modifier in held:
            win32api.keybd_event(modifier, 0, 0, 0)
        win32api.keybd_event(code, 0, 0, 0)
        win32api.keybd_event(code, 0, win32con.KEYEVENTF_KEYUP, 0)
        for modifier in held:
            win32api.keybd_event(modifier, 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)

    def type(self, text):
        for character in text:
            code = win32api.VkKeyScan(character)
            self.key(code & 0xFF, shift=bool(code & 0x100))


class PackagedApp(WindowsApp):
    """The finished ClipCascade.exe. Nothing can look inside it, so it is only seen and used from outside."""

    _TRAY_MESSAGE = win32con.WM_USER + 11  # What pystray asks Windows to send for clicks on its icon.
    _GET_MENU = 0x01E1  # MN_GETHMENU

    def __init__(self, executable, settings):
        self.name, self.process = "packaged", None
        self.folder = WORK / self.name / "app"
        shutil.rmtree(WORK / self.name, ignore_errors=True)
        self.folder.mkdir(parents=True)
        data = WORK / self.name / "data"
        data.mkdir()
        self.env = {**os.environ, "LOCALAPPDATA": str(data), "NO_PROXY": "127.0.0.1,localhost"}
        self.executable = shutil.copy(executable, self.folder)
        (self.folder / "DATA").write_text(json.dumps(settings), encoding="utf-8")

    def start(self):
        self.process = subprocess.Popen([self.executable], cwd=self.folder, env=self.env)
        return self

    def kill(self):
        if self.process is not None and self.process.poll() is None:  # It unpacks itself and starts again.
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], check=False, capture_output=True)

    def main_pid(self):
        """The process that does the work, not the one that unpacked it: the larger one."""
        windows = wait(self._tray_windows, "its icon in the notification area", 60, 0.2)
        return max({win32process.GetWindowThreadProcessId(handle)[1] for handle in windows}, key=memory)

    @staticmethod
    def _tray_windows():
        found = []
        win32gui.EnumWindows(
            lambda handle, _: found.append(handle) if win32gui.GetClassName(handle).endswith("SystemTrayIcon") else None, None)
        return found

    def choose_in_tray(self, label):
        """Right-click the icon and click an entry of its menu."""
        for handle in self._tray_windows():
            win32gui.PostMessage(handle, self._TRAY_MESSAGE, 0, win32con.WM_RBUTTONUP)
        shown = wait(lambda: win32gui.FindWindow("#32768", None), "the tray menu", 10)
        time.sleep(0.5)
        user32 = ctypes.windll.user32
        menu = win32gui.SendMessage(shown, self._GET_MENU, 0, 0)
        entries = []
        for index in range(win32gui.GetMenuItemCount(menu)):
            text = ctypes.create_unicode_buffer(200)
            user32.GetMenuStringW(ctypes.c_void_p(menu), index, text, 200, win32con.MF_BYPOSITION)
            entries.append(text.value)
        assert label in entries, f"the tray menu shows {entries}"
        _, (left, top, right, bottom) = win32gui.GetMenuItemRect(0, menu, entries.index(label))
        win32api.SetCursorPos(((left + right) // 2, (top + bottom) // 2))
        time.sleep(0.3)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def stretch(path, size):
    """Make a file longer without writing anything."""
    handle = win32file.CreateFile(
        str(path), win32con.GENERIC_READ | win32con.GENERIC_WRITE, 0, None, win32con.OPEN_EXISTING, 0, None)
    try:
        win32file.DeviceIoControl(handle, 0x900C4, b"", 0)  # FSCTL_SET_SPARSE: it takes no room either.
        win32file.SetFilePointer(handle, size, win32con.FILE_BEGIN)
        win32file.SetEndOfFile(handle)
    finally:
        handle.Close()


def window(title):
    handle = win32gui.FindWindow(None, title)
    return handle if handle and win32gui.IsWindowVisible(handle) else None


def picture(handle):
    return ImageGrab.grab(bbox=win32gui.GetWindowRect(handle))


def choose_folder(handle, path):
    """Name a folder in the system's window for choosing one, and press its button."""
    title = win32gui.GetWindowText(handle)

    def parts():
        found = []
        win32gui.EnumChildWindows(handle, lambda child, _: found.append((
            win32gui.GetDlgCtrlID(child), win32gui.GetClassName(child), win32gui.GetWindowText(child),
            bool(win32gui.IsWindowVisible(child)), bool(win32gui.IsWindowEnabled(child)))), None)
        return [part for part in found if part[1] in ("Edit", "Button")]

    before = parts()
    edit = win32gui.GetDlgItem(handle, 0x480)  # edt1
    win32gui.SendMessage(edit, win32con.WM_SETTEXT, 0, str(path))
    for _ in range(3):  # The first time it may only go to that folder.
        time.sleep(1)
        if window(title) is None:
            return
        win32gui.PostMessage(win32gui.GetDlgItem(handle, win32con.IDOK), 0x00F5, 0, 0)  # BM_CLICK
    time.sleep(1)
    if window(title) is not None:
        others = []
        win32gui.EnumWindows(lambda other, _: others.append(
            (win32gui.GetClassName(other), win32gui.GetWindowText(other))) if win32gui.IsWindowVisible(other) else None, None)
        raise AssertionError(f"the window for choosing a folder stays: {before} then {parts()}; windows {others}")


def click(handle, x=12, y=60):
    """An empty spot of the window: gives it the keyboard, as for any user."""
    left, top, _, _ = win32gui.GetWindowRect(handle)
    win32api.SetCursorPos((left + x, top + y))
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.3)


def copy(kind, *values):
    subprocess.run([sys.executable, str(HELPER), kind, *map(str, values)], check=True, timeout=30)


def clipboard_text():
    for _ in range(50):
        try:
            win32clipboard.OpenClipboard()
        except win32clipboard.error:
            time.sleep(0.02)
            continue
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            return None
        finally:
            win32clipboard.CloseClipboard()


def sign_in(app, server_url, username, password):
    """Fill in the sign-in window with the keyboard. The cursor starts in the field for the user name."""
    handle = wait(lambda: window("ClipCascade"), "the sign-in window", 60, 0.1)
    time.sleep(1)
    click(handle)
    app.key(win32con.VK_TAB, shift=True)
    app.type(server_url)
    app.key(win32con.VK_TAB)
    app.type(username)
    app.key(win32con.VK_TAB)
    app.type(password)
    app.key(win32con.VK_RETURN)
