#!/usr/bin/env python3
"""Turns the log of pictures_to_log.py back into files. Usage: pictures_from_log.py <log> <folder>"""
import base64, pathlib, re, sys

log, folder = sys.argv[1], pathlib.Path(sys.argv[2])
name, parts, count = None, [], 0
for line in open(log, encoding="utf-8", errors="replace"):
    found = re.search(r"(?:^|Z )@@(.*)$", line.rstrip("\n"))
    if not found:
        continue
    text = found[1]
    if text.startswith("name "):
        continue
    if text.startswith("open "):
        # The name comes out of a log: it may only name a file inside the folder.
        name, parts = re.sub(r"[^\w.-]+", "_", text[5:]).lstrip("."), []
    elif text == "close" and name:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).with_suffix(".jpg").write_bytes(base64.b64decode("".join(parts)))
        name, count = None, count + 1
    elif name:
        parts.append(text)
print(count, "pictures in", folder)
