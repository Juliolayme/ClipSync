"""Plays the owner: starts the trial, answers its questions, closes the window and reads what it wrote."""
import ctypes
import pathlib
import subprocess
import sys
import time

from PIL import ImageGrab

import win

executable, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
find = ctypes.windll.user32.FindWindowW


def wait_for(title):
    for _ in range(300):
        if handle := find(None, title):
            return handle
        time.sleep(.2)
    sys.exit(f"no {title}")


ctypes.windll.shcore.SetProcessDpiAwareness(1)
process = subprocess.Popen([executable])
question = wait_for("ClipCascade - xem thử")
time.sleep(1)
ImageGrab.grab().save(out / "trial-question.png")
ctypes.windll.user32.PostMessageW(question, 0x0111, 1, 0)
window = wait_for(win.TITLE)
time.sleep(25)
ImageGrab.grab().save(out / "trial.png")
ctypes.windll.user32.PostMessageW(window, 0x0010, 0, 0)
time.sleep(1)
thanks = wait_for("ClipCascade - xem thử")
time.sleep(1)
words = ctypes.create_unicode_buffer(3000)
ctypes.windll.user32.GetDlgItemTextW(thanks, 0xFFFF, words, 3000)
print("It says:", words.value)
ImageGrab.grab().save(out / "trial-thanks.png")
ctypes.windll.user32.PostMessageW(thanks, 0x0010, 0, 0)
print("ended with", process.wait(30))
print(executable.with_name("ClipCascade-ket-qua.txt").read_text(encoding="utf-8"))
