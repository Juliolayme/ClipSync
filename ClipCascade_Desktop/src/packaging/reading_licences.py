"""Put the licences of what reads the text on images into a folder, for the people who get the app.

They are inside ClipCascade.exe as well, but nobody can open them there.

    python reading_licences.py FOLDER
"""
import importlib.metadata
import os
import shutil
import sys

SOURCE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEEDED = ("tesserocr/LICENSE", "tesseract/tesseract/LICENSE", "leptonica/leptonica-license.txt", "libiconv/COPYING.LIB")
NOTE = """Text on images is read by Tesseract. These are the licences of everything that came with it.
Chữ trên ảnh được đọc bằng Tesseract. Đây là giấy phép của mọi phần đi cùng.

language-data   What Tesseract knows about Vietnamese letters. Google and the Tesseract project, Apache-2.0.
tesserocr       How ClipCascade calls Tesseract, version {version}. MIT. https://github.com/sirfz/tesserocr
tesseract       Apache-2.0. https://github.com/tesseract-ocr/tesseract
libiconv        LGPL, a library of its own inside the app, unchanged. Source: https://www.gnu.org/software/libiconv/
The others      Libraries that these use, unchanged. Each folder has the name of its library.
"""


def collect(folder, distribution):
    """Copy them, and say how many there are. An error if an important one is missing."""
    marker = ".dist-info/licenses/"
    for file in distribution.files or ():
        path = file.as_posix()
        if marker not in path or path.lower().endswith((".docx", ".rtf")):  # The same text is there as .txt.
            continue
        name = path.split(marker, 1)[1].replace(".wheel-licenses/", "")
        _copy(distribution.locate_file(file), os.path.join(folder, name if "/" in name else f"tesserocr/{name}"))
    for name in ("LICENSE", "README.md"):
        _copy(os.path.join(SOURCE, "tessdata", name), os.path.join(folder, "language-data", name))
    missing = [name for name in NEEDED if not os.path.isfile(os.path.join(folder, name))]
    if missing:
        raise SystemExit(f"These licences are missing: {', '.join(missing)}")
    with open(os.path.join(folder, "README.txt"), "w", encoding="utf-8-sig", newline="\r\n") as note:
        note.write(NOTE.format(version=distribution.version))
    return sum(len(files) for _, _, files in os.walk(folder))


def _copy(source, target):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(source, target)


if __name__ == "__main__":
    print(collect(sys.argv[1], importlib.metadata.distribution("tesserocr")), "files with licences")
