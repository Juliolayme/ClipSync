"""Read the text on a picture, on this computer and without a network. Uses Tesseract; see docs/v1/OCR_PLAN.md."""
import os
import sys

from ocr.layout import as_text, pieces
from ocr.picture import prepare

LANGUAGE = "vie"  # Reads English too. Adding "eng" made it lose marks in the trial and find nothing more.
MAX_CHARS = 100_000  # More than can be read on a picture of the size allowed.
SURE = 75  # Tesseract's own confidence, 0 to 100. Text it reads correctly nearly always has more than 90.
WELL_READ = 88  # Below this for the whole picture, it is prepared in another way and read once more.
NOT_GRAIN = 60  # Grass or grain, read as if it were scattered words, gives 20 to 40.
FEW, FEW_SURE = 4, 70  # A line with fewer letters has to be this sure: often it is an icon or a corner.


def data_folder():
    """Where the language file is: inside the packaged app, or next to this file."""
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tessdata")


def read_picture(image, folder=None, language=LANGUAGE):
    """Return the text on a PIL image, "" if there is none."""
    import tesserocr

    with tesserocr.PyTessBaseAPI(path=folder or data_folder(), lang=language, psm=tesserocr.PSM.AUTO) as api:
        ready = prepare(image)
        found, sure = _read(api, tesserocr.RIL, ready)
        if sure < WELL_READ:
            other = prepare(image, one_surface=True)
            again, surer = _read(api, tesserocr.RIL, other)
            if _letters(again) * surer > _letters(found) * sure:
                found = again
            if not found:  # A few short words far apart are not a page to Tesseract.
                api.SetPageSegMode(tesserocr.PSM.SPARSE_TEXT)
                few, sure = _read(api, tesserocr.RIL, ready or other)
                found = few if sure > NOT_GRAIN else []
    return as_text(found)[:MAX_CHARS]


def _letters(found):
    return sum(len(piece.text) for piece in found)


def _read(api, level, ready):
    """Return the pieces of text on a prepared picture, and how sure Tesseract is of all it saw."""
    if ready is None:
        return [], 0
    api.SetImage(ready)
    api.Recognize()
    words = api.GetIterator()
    found, line, seen = [], [], []
    while words is not None:
        text = "" if words.Empty(level.WORD) else words.GetUTF8Text(level.WORD).strip()
        if text:
            line.append((text, words.Confidence(level.WORD), words.BoundingBox(level.WORD)))
        line_ends = words.IsAtFinalElement(level.TEXTLINE, level.WORD)
        more = words.Next(level.WORD)
        if line_ends or not more:
            seen += line
            kept = _without_marks(line)
            if kept:
                found.extend(pieces([(text, box) for text, _, box in kept]))
            line = []
        if not more:
            break
    letters = sum(len(text) for text, _, _ in seen)
    return found, sum(len(text) * sure for text, sure, _ in seen) / letters if letters else 0


def _without_marks(line):
    """The words of a line, without what was a frame, an icon or a speck and not a letter."""
    def is_mark(word):
        return word[1] < SURE and not any(char.isalnum() for char in word[0])

    while line and is_mark(line[0]):
        line = line[1:]
    while line and is_mark(line[-1]):
        line = line[:-1]
    letters = [(sum(char.isalnum() for char in text), sure) for text, sure, _ in line]
    count = sum(size for size, _ in letters)
    if not count:
        return []
    needed = FEW_SURE if count < FEW else SURE / 2
    return line if sum(size * sure for size, sure in letters) / count >= needed else []
