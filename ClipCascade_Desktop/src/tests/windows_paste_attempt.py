"""Tries to paste into a window from a program with fewer rights (test helper). Writes what came out to a file.

    python windows_paste_attempt.py RESULT TARGET_AS_JSON
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from utils import paste  # noqa: E402

target = json.loads(sys.argv[2])
position = paste._user32.GetClipboardSequenceNumber()
result = {
    "own": paste.integrity_level(), "other": paste.integrity_level(target["process"]),
    "refuses": paste.refuses_keys(target["process"]), "result": paste.paste_into(target, position),
    # What Windows itself says of keys that it then drops.
    "taken": paste.press_paste(),
}
with open(sys.argv[1], "w", encoding="ascii") as report:
    json.dump(result, report)
