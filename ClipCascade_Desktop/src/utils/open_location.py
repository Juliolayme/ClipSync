"""Show a file or folder in the program the computer uses for it."""
import os
import subprocess

from core.constants import MACOS, PLATFORM, WINDOWS


def open_location(path):
    if PLATFORM == WINDOWS:
        os.startfile(path)
    else:
        subprocess.run(["open" if PLATFORM == MACOS else "xdg-open", path])
