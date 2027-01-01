"""What is inside the app and under which licences, for the window and for who wonders."""
import os
import re
import sys

from core.constants import GITHUB_URL, PROJECT_URL

FILE_NAME = "licences.txt"  # scripts/licences/desktop.py puts it into the packed app.


def read():
    """(text, address of the source of this very version)."""
    packed = getattr(sys, "_MEIPASS", None)
    if packed:
        text = _file(os.path.join(packed, FILE_NAME))
    else:  # Run from its source: pip has installed the rest, and each package has its licence beside it.
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        gpl = next(filter(None, (_file(os.path.join(here, *up, "LICENSE")) for up in ((), ("..", "..")))), None)
        text = "\n".join((
            "ClipCascade is free software under the GNU General Public License, version 3 (GPL-3.0).",
            "There is no warranty.", "",
            f"This is a changed version. The original is ClipCascade by Sathvik Rao Poladi:\n    {GITHUB_URL}",
            f"The source of this version:\n    {PROJECT_URL}", "",
            "The Python packages that it uses were installed beside it. Each has its own licence there.", "",
            gpl or "The licence: https://www.gnu.org/licenses/gpl-3.0.txt"))
    if text is None:
        raise FileNotFoundError(FILE_NAME)
    exact = re.search(re.escape(PROJECT_URL) + r"/tree/[0-9a-f]{7,40}", text)
    return text, exact[0] if exact else PROJECT_URL


def _file(path):
    try:
        with open(path, encoding="utf-8") as source:
            return source.read()
    except OSError:
        return None
