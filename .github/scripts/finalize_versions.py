"""Update the public version files locally, only after the release is published.

OLD_VERSIONS_JSON is the public baseline captured by prep. VERSIONS_JSON is
the built release's versions. NOTES_JSON is what the apps say about it, from
release_notes.py. Refuse stale updates; repeated finalization is safe.
The workflow commits and pushes these files after this script succeeds.
"""

import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]


def main():
    previous = json.loads(os.environ["OLD_VERSIONS_JSON"])
    versions = json.loads(os.environ["VERSIONS_JSON"])
    notes = json.loads(os.environ.get("NOTES_JSON") or "{}")
    announced = {**versions, "notes": notes} if notes else versions
    path = ROOT / "version.json"
    current = json.loads(path.read_text(encoding="utf-8"))
    if current == announced:
        print("Release versions already announced; no changes needed.")
        return
    if current != previous:
        sys.exit("Public versions changed since preparation; refusing to overwrite another release.")
    subprocess.run(
        [sys.executable, str(ROOT / ".github/scripts/apply_app_version.py"), "all"],
        check=True,
    )
    # In one step, so that a failure never leaves half a file.
    temporary = path.with_suffix(".new")
    temporary.write_text(json.dumps(announced, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    print(f"Ready to announce release {versions['release']}.")


if __name__ == "__main__":
    main()
