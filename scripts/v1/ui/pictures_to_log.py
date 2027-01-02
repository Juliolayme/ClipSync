#!/usr/bin/env python3
"""Prints pictures as text, so that a machine that can only read the job's log can look at them.

Usage: pictures_to_log.py <folder> <name pattern, a regular expression> [<longest side>]
The other end is pictures_from_log.py. Only for pictures of test runs: the log of a public repository is public.
"""
import base64, io, pathlib, re, sys
from PIL import Image

folder, pattern = pathlib.Path(sys.argv[1]), re.compile(sys.argv[2])
longest = int(sys.argv[3]) if len(sys.argv) > 3 else 1100
for path in sorted(folder.rglob("*.png")):
    name = path.relative_to(folder).as_posix()
    wanted = bool(pattern.search(name))
    print(f"@@name {'*' if wanted else '-'} {name}", flush=False)
    if not wanted:
        continue
    picture = Image.open(path).convert("RGB")
    picture.thumbnail((longest, longest))
    packed = io.BytesIO()
    picture.save(packed, "JPEG", quality=62, optimize=True)
    text = base64.b64encode(packed.getvalue()).decode()
    print(f"@@open {name}")
    for start in range(0, len(text), 4000):
        print("@@" + text[start:start + 4000])
    print("@@close")
