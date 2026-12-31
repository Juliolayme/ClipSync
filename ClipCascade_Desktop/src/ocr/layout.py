"""Put the pieces of text found on a picture in the order a person reads them.

Tesseract finds the words, but reads straight across a list and the page next to it when their lines
happen to be level. So only its words and lines are used, and what stands beside what is decided here.
"""
from dataclasses import dataclass
from statistics import median

MANY = 500  # More pieces than on a full screen of small text. They are read row by row, to stay quick.
FEW_WORDS = 4  # Vietnamese syllables count as words. The lines of an article have more.
WIDE = 1.5  # Times the height of a line. Words of one sentence never stand this far apart.


@dataclass(frozen=True)
class Piece:
    """Words of one line that stand close together."""
    left: int
    top: int
    right: int
    bottom: int
    text: str

    @property
    def height(self):
        return self.bottom - self.top

    def shared_height(self, other):
        return min(self.bottom, other.bottom) - max(self.top, other.top)

    def beside(self, other):
        """On the same row. Numbers are lower than letters like Ấ and g, so compare what they have in common."""
        return self.shared_height(other) > 0.6 * min(self.height, other.height)


def pieces(words):
    """Cut a line of (text, box) where there is a wide gap."""
    height = median(bottom - top for _, (_, top, _, bottom) in words)
    parts = [[words[0]]]
    for before, word in zip(words, words[1:]):
        if word[1][0] - before[1][2] > WIDE * height:
            parts.append([])
        parts[-1].append(word)
    result = []
    for part in parts:
        lefts, tops, rights, bottoms = zip(*(box for _, box in part))
        result.append(Piece(min(lefts), min(tops), max(rights), max(bottoms), " ".join(text for text, _ in part)))
    return result


def _split(found, start, end, gap):
    """Cut where nothing stands for at least this gap; start and end say along which direction."""
    parts, reached = [], None
    for piece in sorted(found, key=start):
        if reached is None or start(piece) - reached >= gap:
            parts.append([])
            reached = end(piece)
        parts[-1].append(piece)
        reached = max(reached, end(piece))
    return parts


def _are_amounts(cells, others):
    """Whether these are the numbers next to the goods, which belong on their rows.

    A title or a total between the columns may be among them, so look at what shares a row with the others.
    """
    level = [cell for cell in cells if any(cell.beside(other) for other in others)]
    numbers = [cell for cell in cells if len(cell.text) <= 2 or (  # A single 1 is easily taken for another sign.
        any(char.isdigit() for char in cell.text) and len(cell.text.split()) <= 3)]
    level_numbers = sum(cell in level for cell in numbers)
    return len(level) > 1 and level_numbers >= max(0.5 * len(level), 0.6 * len(numbers))


def _are_answers(cells, others):
    """Whether these are what was filled in next to the names of the fields, row for row and in a few words."""
    def fits(some, rest):
        short = sum(len(piece.text.split()) for piece in some) <= FEW_WORDS * len(some)
        return short and sum(any(piece.beside(other) for other in rest) for piece in some) >= 0.8 * len(some)

    return len(cells) > 1 and fits(cells, others) and fits(others, cells)


def _side_by_side(one, other):
    """Two columns, and not the messages of two people, who write below each other."""
    few, many = sorted((one, other), key=len)
    level = sum(any(piece.shared_height(line) > 0 for line in many) for piece in few)
    return level >= max(2, 0.3 * len(few))


def _columns(found, height):
    result = []
    for column in _split(found, lambda piece: piece.left, lambda piece: piece.right, WIDE * height):
        if result and (_are_amounts(column, result[-1]) or _are_answers(column, result[-1])
                       or not _side_by_side(result[-1], column)):
            result[-1] = result[-1] + column
        else:
            result.append(column)
    return result


def _bands(found):
    """Cut in two at the widest gap between two rows."""
    rows = _split(found, lambda piece: piece.top, lambda piece: piece.bottom, 1)
    if len(rows) < 2:
        return [found]
    gaps = [min(piece.top for piece in below) - max(piece.bottom for piece in above)
            for above, below in zip(rows, rows[1:])]
    cut = gaps.index(max(gaps)) + 1
    return [sum(rows[:cut], []), sum(rows[cut:], [])]


def _in_order(found, height):
    """The parts that are read one after the other. None of them has columns any more."""
    if len(found) > MANY:
        return [found]
    waiting, result = [found], []
    while waiting:
        part = waiting.pop()
        smaller = _columns(part, height)
        if len(smaller) == 1:
            smaller = _bands(part)
        if len(smaller) == 1:
            result.append(part)
        else:
            waiting.extend(reversed(smaller))
    return result


def as_text(found):
    """The text of all pieces."""
    if not found:
        return ""
    rows = []
    for part in _in_order(found, median(piece.height for piece in found)):
        first = len(rows)
        for piece in sorted(part, key=lambda piece: piece.top + piece.bottom):
            if len(rows) > first and rows[-1][-1].beside(piece):
                rows[-1].append(piece)
            else:
                rows.append([piece])
    return _write([sorted(row, key=lambda piece: piece.left) for row in rows])


def _write(rows):
    """One line for a row, and an empty one where there is more room than usual or another column begins."""
    gaps = [min(piece.top for piece in below) - max(piece.bottom for piece in above)
            for above, below in zip(rows, rows[1:])]
    level = median(row[0].height for row in rows)
    usual = median([gap for gap in gaps if gap >= -level] or [0])
    text = " ".join(piece.text for piece in rows[0])
    for gap, row in zip(gaps, rows[1:]):
        apart = gap < -level or gap > max(level, 1.8 * usual)
        text += ("\n\n" if apart else "\n") + " ".join(piece.text for piece in row)
    return text
