"""Read the text on a picture, on this computer and without a network. Uses Tesseract; see docs/v1/OCR_PLAN.md."""
import os
import sys
from statistics import median

from PIL import ImageDraw

from ocr.layout import as_text, pieces
from ocr.picture import prepare

LANGUAGE = "vie"  # Reads English too. Adding "eng" made it lose marks in the trial and find nothing more.
MAX_CHARS = 100_000  # More than can be read on a picture of the size allowed.
SURE = 75  # Tesseract's own confidence, 0 to 100. Text it reads correctly nearly always has more than 90.
WELL_READ = 88  # Below this for the whole picture, it is prepared in another way and read once more.
SURE_OF_NUMBER = 30
SPECK = 0.45  # Of the height of a line. A digit has about 0.6, an accent 0.2.
VERY_SURE = 85  # For what is found only when the rest is looked at once more.
LEFT_OVER = 0.01  # Of all that is dark. Less than this can only be specks.
NOT_GRAIN = 60  # Grass or grain, read as if it were scattered words, gives 20 to 40.
FEW, FEW_SURE = 4, 70  # A line with fewer letters has to be this sure: often it is an icon or a corner.


def data_folder():
    """Where the language file is: inside the packaged app, or next to this file."""
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tessdata")


def read_picture(image, folder=None, language=LANGUAGE):
    """Return the text on a PIL image, "" if there is none."""
    import tesserocr

    with tesserocr.PyTessBaseAPI(path=folder or data_folder(), lang=language, psm=tesserocr.PSM.AUTO) as api:
        best = _read(api, tesserocr.RIL, prepare(image))
        if best.sure < WELL_READ:
            again = _read(api, tesserocr.RIL, prepare(image, one_surface=True))
            if again.weight > best.weight or best.picture is None:
                best = again
        found = _without_specks(best.found)
        # To Tesseract a few short words are not a page, and a narrow column of numbers may be a drawing.
        rest = best.what_is_left()
        if rest is not None:
            api.SetPageSegMode(tesserocr.PSM.SPARSE_TEXT)
            more = _read(api, tesserocr.RIL, rest, at_least=VERY_SURE if found else 0)
            if found:
                found = found + _worth_adding(more.found, found)
            elif more.sure > NOT_GRAIN:
                found = more.found
        # A number that is hard to read is still better than one that is missing without a word.
        numbers = [number for number in _worth_adding(best.numbers, found)
                   if any(number.beside(piece) for piece in found)] if found else []
    return as_text(found + numbers)[:MAX_CHARS]


def _without_specks(found):
    """Leave out short pieces much smaller than the rest: marks of letters, taken for letters of their own."""
    if not found:
        return found
    line = median(piece.height for piece in found)
    return [piece for piece in found if len(piece.text.replace(" ", "")) > 2 * FEW or piece.height > SPECK * line]


def _worth_adding(more, found):
    """What of a second look is text.

    Not one letter, which is more often a corner, though a digit can be how many of something. Not the marks
    of letters that were read already: they are much smaller than a line, or read as many signs and few letters.
    """
    line = median(piece.height for piece in found)

    def is_text(piece):
        chars = piece.text.replace(" ", "")
        return (piece.height > SPECK * line and (len(chars) > 1 or chars.isdigit())
                and sum(char.isalnum() for char in chars) > len(chars) / 2)

    return [piece for piece in more if is_text(piece)]


class _Reading:
    def __init__(self, picture):
        self.picture = picture
        self.found = []  # The pieces of text that are worth showing.
        self.numbers = []  # Pieces that were not sure enough, but are numbers.
        self.seen = []  # (text, how sure, box) of every word, whatever it was.

    @property
    def sure(self):
        letters = sum(len(text) for text, _, _ in self.seen)
        return sum(len(text) * sure for text, sure, _ in self.seen) / letters if letters else 0

    @property
    def weight(self):
        return sum(len(piece.text) for piece in self.found) * self.sure

    def what_is_left(self):
        """The picture without the words that were seen, or None if hardly anything is left on it."""
        if self.picture is None:
            return None
        rest = self.picture.copy()
        draw = ImageDraw.Draw(rest)
        for _, _, (left, top, right, bottom) in self.seen:
            draw.rectangle((left - 3, top - 3, right + 3, bottom + 3), fill=255)
        dark, dark_left = (sum(part.histogram()[:128]) for part in (self.picture, rest))
        return rest if dark_left > LEFT_OVER * dark else None


def _read(api, level, ready, at_least=0):
    """Read a prepared picture. Lines that Tesseract is less sure of than `at_least` do not count."""
    result = _Reading(ready)
    if ready is None:
        return result
    api.SetImage(ready)
    api.Recognize()
    words, line = api.GetIterator(), []
    while words is not None:
        text = "" if words.Empty(level.WORD) else words.GetUTF8Text(level.WORD).strip()
        if text:
            line.append((text, words.Confidence(level.WORD), words.BoundingBox(level.WORD)))
        line_ends = words.IsAtFinalElement(level.TEXTLINE, level.WORD)
        more = words.Next(level.WORD)
        if line_ends or not more:
            result.seen += line
            kept = _without_marks(line)
            if kept and min(sure for _, sure, _ in kept) >= at_least:
                result.found += pieces([(text, box) for text, _, box in kept])
            elif len(line) == 1 and line[0][1] >= SURE_OF_NUMBER and any(char.isdigit() for char in line[0][0]):
                result.numbers += pieces([(line[0][0], line[0][2])])
            line = []
        if not more:
            break
    return result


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
