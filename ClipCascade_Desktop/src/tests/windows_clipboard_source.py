"""Stands in for another Windows application that owns the clipboard (test helper)."""
import ctypes
import queue
import struct
import sys
import threading
import time

import win32clipboard
import win32con
import win32gui

WIDTH, HEIGHT = 40, 30


def dib(red):
    row = bytes((200, 100, red)) * WIDTH
    row += b"\0" * (-len(row) % 4)
    return struct.pack("<IiiHHIIiiII", 40, WIDTH, HEIGHT, 1, 24, 0, len(row) * HEIGHT, 0, 0, 0, 0) + row * HEIGHT


def drop_files(paths):
    return struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(paths) + "\0\0").encode("utf-16-le")


def set_clipboard(*items, owner=0):
    for attempt in range(50):
        try:
            win32clipboard.OpenClipboard(owner)
            break
        except win32clipboard.error:
            if attempt == 49:
                raise
            time.sleep(0.02)
    try:
        win32clipboard.EmptyClipboard()
        for fmt, data in items:
            if data is None:
                # Delayed rendering returns NULL on success, which pywin32 reports as an error.
                ctypes.windll.user32.SetClipboardData(fmt, None)
            else:
                win32clipboard.SetClipboardData(fmt, data)
    finally:
        win32clipboard.CloseClipboard()


def silent_owner():
    """Promise text, then stop responding when somebody asks for it."""

    def on_message(hwnd, msg, wparam, lparam):
        if msg == win32con.WM_RENDERFORMAT:
            print("asked", flush=True)
            time.sleep(60)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    window_class = win32gui.WNDCLASS()
    window_class.lpfnWndProc = on_message
    window_class.lpszClassName = "ClipCascadeSilentSource"
    hwnd = win32gui.CreateWindow(
        win32gui.RegisterClass(window_class), "", 0, 0, 0, 0, 0, 0, 0, 0, None)
    set_clipboard((win32con.CF_UNICODETEXT, None), owner=hwnd)
    win32gui.PumpMessages()


def delayed_images():
    """For each number on stdin, promise CF_DIB and render it on WM_RENDERFORMAT."""
    current = {"red": 0}
    requests = queue.Queue()

    def on_message(hwnd, msg, wparam, lparam):
        if msg == win32con.WM_RENDERFORMAT and wparam == win32con.CF_DIB:
            win32clipboard.SetClipboardData(win32con.CF_DIB, dib(current["red"]))
            print(f"rendered {time.monotonic() - current['set_at']:.3f}", flush=True)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    window_class = win32gui.WNDCLASS()
    window_class.lpfnWndProc = on_message
    window_class.lpszClassName = "Gate1DelayedSource"
    hwnd = win32gui.CreateWindow(win32gui.RegisterClass(window_class), "", 0, 0, 0, 0, 0, 0, 0, 0, None)
    threading.Thread(target=lambda: [requests.put(int(line)) for line in sys.stdin], daemon=True).start()
    while True:
        try:
            current.update(red=requests.get_nowait(), set_at=time.monotonic())
        except queue.Empty:
            pass
        else:
            set_clipboard((win32con.CF_DIB, None), owner=hwnd)
            print(f"set {current['red']}", flush=True)
        win32gui.PumpWaitingMessages()
        time.sleep(0.01)


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    register = win32clipboard.RegisterClipboardFormat
    text = (win32con.CF_UNICODETEXT, args[0]) if args else None
    if mode == "text":
        set_clipboard(text)
    elif mode == "allowed":
        set_clipboard(text, (register("CanIncludeInClipboardHistory"), struct.pack("<I", 1)),
                      (register("CanUploadToCloudClipboard"), struct.pack("<I", 1)))
    elif mode == "malformed":
        set_clipboard(text, (register("CanUploadToCloudClipboard"), b"\1"))
    elif mode == "image":
        set_clipboard((win32con.CF_DIB, dib(int(args[0]))))
    elif mode == "cells":  # Like a spreadsheet: the text and a picture of it.
        set_clipboard(text, (win32con.CF_DIB, dib(int(args[1]))))
    elif mode == "excel-cells":  # Excel 16 adds the marker without data to ordinary cells.
        hwnd = win32gui.CreateWindow("STATIC", "", 0, 0, 0, 0, 0, 0, 0, 0, None)
        set_clipboard(text, (win32con.CF_DIB, dib(int(args[1]))), (register("Biff12"), b"cells"),
                      (register("ExcludeClipboardContentFromMonitorProcessing"), None), owner=hwnd)
        for _ in range(200):  # The one who promised data must stay for a while.
            win32gui.PumpWaitingMessages()
            time.sleep(0.01)
    elif mode == "marked-excel-cells":
        set_clipboard(text, (register("Biff12"), b"cells"),
                      (register("ExcludeClipboardContentFromMonitorProcessing"), b"\0"),
                      (register("CanIncludeInClipboardHistory"), struct.pack("<I", 0)))
    elif mode == "marked-cells":
        set_clipboard(text, (win32con.CF_DIB, dib(int(args[1]))),
                      (register("CanIncludeInClipboardHistory"), struct.pack("<I", 0)))
    elif mode == "files":
        set_clipboard((win32con.CF_HDROP, drop_files(args)))
    elif mode == "busy":
        set_clipboard(text)
        # The monitor waits 0.5 s, then retries for about 80 ms.
        # A real owner window is needed: two openers without one do not exclude each other.
        hwnd = win32gui.CreateWindow("STATIC", "", 0, 0, 0, 0, 0, 0, 0, 0, None)
        time.sleep(0.45)
        win32clipboard.OpenClipboard(hwnd)
        time.sleep(0.09)
        win32clipboard.CloseClipboard()
    elif mode == "delayed-images":
        delayed_images()
    elif mode == "silent":
        silent_owner()
    else:
        raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
