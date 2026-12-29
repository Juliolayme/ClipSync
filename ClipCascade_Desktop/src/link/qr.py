"""QR codes (ISO/IEC 18004): bytes, error correction level M, the smallest version that fits.

encode(data) returns the rows of modules, True for dark, without the quiet zone.
"""

# For versions 1 to 40 at level M.
_CHECK_BYTES = (10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26,
                26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28)
_BLOCKS = (1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16,
           17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49)
MAX_VERSION = 40

_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)
# A finder pattern with its light side, either way round.
_FINDER_LIKE = ("00001011101", "10111010000")


def _alignment_centers(version):
    if version == 1:
        return []
    count = version // 7 + 2
    step = 26 if version == 32 else (version * 4 + count * 2 + 1) // (count * 2 - 2) * 2
    return [6] + [version * 4 + 10 - step * number for number in range(count - 2, -1, -1)]


def _all_bytes(version):
    """How many bytes, data and error correction together, a version holds."""
    bits = (16 * version + 128) * version + 64
    if version >= 2:
        count = version // 7 + 2
        bits -= (25 * count - 10) * count - 55
        if version >= 7:
            bits -= 36
    return bits // 8


def _data_bytes(version):
    return _all_bytes(version) - _CHECK_BYTES[version - 1] * _BLOCKS[version - 1]


# Error correction --------------------------------------------------------------


def _multiply(one, other):
    """In the field GF(256) of QR codes."""
    result = 0
    while other:
        if other & 1:
            result ^= one
        one = one << 1 ^ (0x11D if one & 0x80 else 0)
        other >>= 1
    return result


def _generator(degree):
    """The coefficients of (x-1)(x-2)(x-4)..., without the leading 1."""
    result, root = [0] * (degree - 1) + [1], 1
    for _ in range(degree):
        for index in range(degree):
            result[index] = _multiply(result[index], root)
            if index + 1 < degree:
                result[index] ^= result[index + 1]
        root = _multiply(root, 2)
    return result


def _check_bytes(data, generator):
    rest = [0] * len(generator)
    for value in data:
        factor = value ^ rest.pop(0)
        rest.append(0)
        rest = [one ^ _multiply(other, factor) for one, other in zip(rest, generator)]
    return rest


def _code_bytes(data, version):
    """The data with its header, padding and error correction, in the order it is drawn."""
    capacity = _data_bytes(version)
    length_bits = 8 if version < 10 else 16
    bits = f"0100{len(data):0{length_bits}b}" + "".join(f"{value:08b}" for value in data)
    bits += "0" * min(4, capacity * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    content = [int(bits[start:start + 8], 2) for start in range(0, len(bits), 8)]
    content += [(0xEC, 0x11)[number % 2] for number in range(capacity - len(content))]

    count, generator = _BLOCKS[version - 1], _generator(_CHECK_BYTES[version - 1])
    short, longer = divmod(capacity, count)  # The last blocks hold one byte more.
    blocks, start = [], 0
    for number in range(count):
        end = start + short + (number >= count - longer)
        blocks.append(content[start:end])
        start = end
    checks = [_check_bytes(block, generator) for block in blocks]
    return [block[index] for index in range(short + 1) for block in blocks if index < len(block)] + [
        check[index] for index in range(len(generator)) for check in checks]


# Drawing -----------------------------------------------------------------------


def _with_remainder(value, bits, polynomial):
    """The value followed by its remainder, as for the format and version information."""
    rest = value << bits
    while rest.bit_length() > bits:
        rest ^= polynomial << rest.bit_length() - bits - 1
    return value << bits | rest


class _Drawing:
    def __init__(self, version):
        self.size = version * 4 + 17
        # None where the data goes.
        self.rows = [[None] * self.size for _ in range(self.size)]
        last = self.size - 1
        for index in range(self.size):
            self.rows[6][index] = self.rows[index][6] = index % 2 == 0
        for x, y in ((3, 3), (last - 3, 3), (3, last - 3)):
            self._rings(x, y, 4, light=(2, 4))
        centers = _alignment_centers(version)
        for x in centers:
            for y in centers:
                if (x, y) not in ((6, 6), (6, last - 6), (last - 6, 6)):
                    self._rings(x, y, 2, light=(1,))
        self.draw_format(0)
        if version >= 7:
            information = _with_remainder(version, 12, 0x1F25)
            for bit in range(18):
                across, along = last - 10 + bit % 3, bit // 3
                self.rows[along][across] = self.rows[across][along] = bool(information >> bit & 1)

    def _rings(self, center_x, center_y, radius, light):
        for y in range(max(0, center_y - radius), min(self.size, center_y + radius + 1)):
            for x in range(max(0, center_x - radius), min(self.size, center_x + radius + 1)):
                self.rows[y][x] = max(abs(x - center_x), abs(y - center_y)) not in light

    def draw_format(self, mask):
        information = _with_remainder(mask, 10, 0x537) ^ 0x5412  # Level M is 00.
        last = self.size - 1
        for bit in range(15):
            dark = bool(information >> bit & 1)
            # Around the first finder pattern, then once more beside the other two.
            if bit < 8:
                self.rows[bit + (bit >= 6)][8] = dark
                self.rows[8][last - bit] = dark
            else:
                self.rows[8][15 - bit - (bit >= 9)] = dark
                self.rows[last - 14 + bit][8] = dark
        self.rows[last - 7][8] = True

    def places(self):
        """Where the data goes, in order: two columns at a time from the right, up and down."""
        right, up = self.size - 1, True
        while right > 0:
            if right == 6:
                right = 5
            for y in range(self.size - 1, -1, -1) if up else range(self.size):
                for x in (right, right - 1):
                    if self.rows[y][x] is None:
                        yield x, y
            right, up = right - 2, not up


def _penalty(rows):
    """How hard a drawing is to scan. The mask with the lowest value is used."""
    size, total = len(rows), 0
    texts = ["".join("01"[dark] for dark in row) for row in rows]
    texts += ["".join(column) for column in zip(*texts)]
    for text in texts:
        run = 1
        for before, after in zip(text, text[1:] + "-"):
            if before == after:
                run += 1
            else:
                total += run - 2 if run >= 5 else 0
                run = 1
        # The quiet zone around the code is light too.
        framed = f"0000{text}0000"
        total += 40 * sum(
            framed.startswith(pattern, start) for start in range(len(framed) - 10) for pattern in _FINDER_LIKE)
    for upper, lower in zip(texts[:size], texts[1:size]):
        for x in range(size - 1):
            total += 3 * (upper[x] == upper[x + 1] == lower[x] == lower[x + 1])
    dark = sum(text.count("1") for text in texts[:size])
    return total + 10 * (abs(dark * 20 - size * size * 10) // (size * size))


def encode(data, mask=None):
    """Raises ValueError for more bytes than a QR code can hold."""
    version = next((version for version in range(1, MAX_VERSION + 1)
                    if 4 + (8 if version < 10 else 16) + 8 * len(data) <= 8 * _data_bytes(version)), None)
    if version is None:
        raise ValueError("Too long for a QR code")
    drawing = _Drawing(version)
    places = list(drawing.places())
    bits = [value >> bit & 1 for value in _code_bytes(data, version) for bit in range(7, -1, -1)]
    bits += [0] * (len(places) - len(bits))
    best = None
    for number in range(8) if mask is None else (mask,):
        drawing.draw_format(number)
        for (x, y), bit in zip(places, bits):
            drawing.rows[y][x] = bool(bit) != _MASKS[number](x, y)
        penalty = _penalty(drawing.rows)
        if best is None or penalty < best[0]:
            best = penalty, [row[:] for row in drawing.rows]
    return best[1]
