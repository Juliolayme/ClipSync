"""Stands in for the program somebody is writing in: one window with a text field (test helper).

Prints one line of JSON for each change: {"window": ...} once it is there, {"text": ...} for what the field holds,
{"image": [width, height]} when a picture is pasted, and {"keys": [...]} for keys that arrive.
"""
import json
import sys
import tkinter as tk

from PIL import ImageGrab


def say(**values):
    sys.stdout.buffer.write((json.dumps(values) + "\n").encode("ascii"))
    sys.stdout.buffer.flush()


root = tk.Tk()
root.title("ClipCascade test target")
root.geometry("420x200+20+20")
field = tk.Text(root, undo=True)
field.pack(fill="both", expand=True)
other = tk.Entry(root)
other.pack(fill="x")


def pasted(_event):
    picture = ImageGrab.grabclipboard()
    if picture is not None and not isinstance(picture, list):
        say(image=[picture.width, picture.height])


def changed(_event):
    field.edit_modified(False)
    say(text=field.get("1.0", "end-1c"))


field.bind("<<Paste>>", pasted, add="+")
field.bind("<<Modified>>", changed)
root.bind("<Key>", lambda event: say(key=event.keysym), add="+")
root.update()
field.focus_force()
root.update()
say(window=root.winfo_id() and int(root.wm_frame(), 16))
if "--closes" in sys.argv:  # As soon as it loses the keyboard.
    root.bind("<FocusOut>", lambda event: root.after(300, root.destroy))
root.mainloop()
