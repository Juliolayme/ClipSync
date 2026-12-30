"""
Read what the apps will say about the new version from the PR body.

    ## Notice (vi)
    One or two sentences.

    ## Notice (en)
    The same in English.

Both sections are optional. They end up as "notes" in version.json, where the
apps and the administrator page show them as plain text next to "a new version
is out". At most 300 characters each: longer ones stop the release here,
before anything is built, because the apps would cut them.

Env:
    PR_BODY - PR body markdown (full)

Outputs (GITHUB_OUTPUT):
    notes=<one line of JSON, {} without notes>
"""

from __future__ import annotations

import json
import os
import re
import sys

MAX_LENGTH = 300
SECTION = re.compile(r"^\s*##\s+Notice\s*\((vi|en)\)\s*$(.*?)(?=^\s*##\s|\Z)", re.MULTILINE | re.DOTALL | re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def read_notes(body: str) -> dict[str, str]:
    notes = {}
    for language, text in SECTION.findall(COMMENT.sub("", body.replace("\r\n", "\n"))):
        text = " ".join(text.split())
        if len(text) > MAX_LENGTH:
            sys.exit(f"::error::Notice ({language}) has {len(text)} characters. The apps show {MAX_LENGTH}. Shorten it, then run this again.")
        if text:
            notes[language.lower()] = text
    return notes


def main() -> None:
    notes = read_notes(os.environ.get("PR_BODY", ""))
    line = json.dumps(notes, ensure_ascii=False)
    print(f"notes={line}")
    if not notes:
        print("::warning::No 'Notice (vi)' or 'Notice (en)' in the PR. The apps will only say that the version is out.")
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"notes={line}\n")


if __name__ == "__main__":
    main()
