"""Start the packaged Windows app as a user would and look at it. Used by CI.

    python win_smoke_test.py ClipCascade.exe SCREENSHOT_FOLDER
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

from PIL import ImageGrab

user32 = ctypes.windll.user32
WM_CLOSE = 0x0010


def app_windows():
    """Visible Tk windows with the app's title."""
    found = []

    def visit(handle, _):
        title, kind = ctypes.create_unicode_buffer(100), ctypes.create_unicode_buffer(100)
        user32.GetWindowTextW(handle, title, 100)
        user32.GetClassNameW(handle, kind, 100)
        if user32.IsWindowVisible(handle) and title.value == "ClipCascade" and kind.value.startswith("Tk"):
            found.append(handle)
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit), 0)
    return found


def check_first_window(executable, screenshots):
    started = time.monotonic()
    process = subprocess.Popen([executable])
    try:
        while not app_windows():
            assert process.poll() is None, f"the app quit with code {process.returncode}"
            assert time.monotonic() - started < 90, "no window appeared"
            time.sleep(0.2)
        handle = app_windows()[0]
        print(f"window after {time.monotonic() - started:.1f} s")
        time.sleep(10)
        assert process.poll() is None, "the app did not stay open"
        rectangle = wintypes.RECT()
        user32.GetWindowRect(handle, ctypes.byref(rectangle))
        box = (rectangle.left, rectangle.top, rectangle.right, rectangle.bottom)
        print("window at", box)
        assert box[2] - box[0] > 300 and box[3] - box[1] > 300, "the window is too small to be the sign-in form"
        os.makedirs(screenshots, exist_ok=True)
        picture = ImageGrab.grab(box)
        picture.save(os.path.join(screenshots, "exe-login.png"))
        colors = picture.convert("RGB").getcolors(1 << 24)
        assert len(colors) > 20, "the window is blank"
        user32.PostMessageW(handle, WM_CLOSE, 0, 0)
        assert process.wait(timeout=30) == 0, "closing the window did not end the app cleanly"
    finally:
        if process.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], check=False)
        log = os.path.join(os.path.dirname(executable), "clipcascade_log.log")
        if os.path.exists(log):
            with open(log, encoding="utf-8", errors="replace") as source:
                print("--- app log ---\n" + source.read())


def check_itself(executable, what):
    # The packaged app unpacks itself below TEMP, which has the user's name in it. Many names have marks.
    with tempfile.TemporaryDirectory(prefix="Nguyễn Thị Hồng ") as folder:
        report_path = os.path.join(folder, "report.json")
        code = subprocess.run(
            [executable, f"--self-test-{what}", report_path], timeout=180,
            env={**os.environ, "TEMP": folder, "TMP": folder}).returncode
        with open(report_path, encoding="utf-8") as source:
            report = json.load(source)
    print(f"{what} self-test:", report)
    assert code == 0 and report["ok"], report


if __name__ == "__main__":
    path = os.path.abspath(sys.argv[1])
    check_first_window(path, sys.argv[2])
    check_itself(path, "history")
    check_itself(path, "files")
    check_itself(path, "link")
    check_itself(path, "updates")
    check_itself(path, "reading")
    print("The packaged app works")
