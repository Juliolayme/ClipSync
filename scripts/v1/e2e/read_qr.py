"""Reads a QR code from a picture of the screen, like a phone's camera would, but only a perfectly straight one.

Written from ISO/IEC 18004 without the app's own code for drawing it. Versions 2 to 10 at level M,
which is what docs/v1/LINK.md asks for. A single wrong module is an error here, not repaired.
"""
CENTERS = {2: (18,), 3: (22,), 4: (26,), 5: (30,), 6: (34,), 7: (22, 38), 8: (24, 42), 9: (26, 46), 10: (28, 50)}
# Check bytes in each block, then how many data bytes each block has.
BLOCKS = {
    2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2), 6: (16, [27] * 4), 7: (18, [31] * 4),
    8: (22, [38] * 2 + [39] * 2), 9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44])}
MASKS = (
    lambda row, column: (row + column) % 2, lambda row, column: row % 2, lambda row, column: column % 3,
    lambda row, column: (row + column) % 3, lambda row, column: (row // 2 + column // 3) % 2,
    lambda row, column: row * column % 2 + row * column % 3, lambda row, column: (row * column % 2 + row * column % 3) % 2,
    lambda row, column: ((row + column) % 2 + row * column % 3) % 2)


def _finders(dark, width, height):
    """The centers and the module size of the three big squares."""
    found = {}
    for y in range(height):
        runs, start = [], 0
        for x in range(1, width + 1):
            if x == width or dark(x, y) != dark(start, y):
                runs.append((start, x - start, dark(start, y)))
                start = x
        for index in range(len(runs) - 4):
            (left, one, is_dark), *others = runs[index:index + 5]
            if not is_dark or one < 2 or [size for _, size, _ in others] != [one, 3 * one, one, one]:
                continue
            center = left + 7 * one // 2
            if all(dark(center + across * one, y + down * one) == (max(abs(across), abs(down)) != 2)
                   for down in range(-3, 4) for across in range(-3, 4) if 0 <= y + down * one < height):
                found.setdefault((left, one), []).append(y)
    # Only the module in the middle of a square matches in both directions.
    squares = [(left, lines[0] - 3 * one, one) for (left, one), all_lines in found.items()
               for lines in _groups(all_lines) if len(lines) == one]
    assert len(squares) == 3, f"{len(squares)} of the three corners of a QR code found"
    return squares


def _groups(numbers):
    groups = [[numbers[0]]]
    for number in numbers[1:]:
        groups[-1].append(number) if number == groups[-1][-1] + 1 else groups.append([number])
    return groups


def _modules(image):
    image = image.convert("L")
    width, height = image.size
    pixels = image.tobytes()
    squares = _finders(lambda x, y: pixels[y * width + x] < 128, width, height)
    left, top, zoom = min(squares, key=lambda square: square[0] + square[1])
    right = max(square[0] for square in squares)
    size = (right - left) // zoom + 7
    assert max(square[1] for square in squares) - top == right - left, "not square"
    border = [pixels[y * width + x] for y in range(top - 4 * zoom, top + (size + 4) * zoom)
              for x in (*range(left - 4 * zoom, left), *range(left + size * zoom, left + (size + 4) * zoom))]
    assert min(border) > 200, "the light border is narrower than 4 modules"
    return [[pixels[(top + row * zoom + zoom // 2) * width + left + column * zoom + zoom // 2] < 128
             for column in range(size)] for row in range(size)], size * zoom


def _is_data(row, column, size, version):
    if row == 6 or column == 6 or row < 9 and (column < 9 or column >= size - 8) or row >= size - 8 and column < 9:
        return False
    if version >= 7 and (row < 6 and column >= size - 11 or column < 6 and row >= size - 11):
        return False
    lines = (6, *CENTERS[version])
    return not any(abs(row - y) <= 2 and abs(column - x) <= 2 for y in lines for x in lines
                   if (y, x) not in ((6, 6), (6, lines[-1]), (lines[-1], 6)))


def _times(one, other):
    result = 0
    for bit in range(7, -1, -1):
        result = result << 1 ^ (0x11D if result & 0x80 else 0)
        result ^= one if other >> bit & 1 else 0
    return result


def _check(block, checks):
    root = 1
    for _ in range(checks):
        rest = 0
        for value in block:
            rest = _times(rest, root) ^ value
        assert rest == 0, "a module is wrong"
        root = _times(root, 2)


def read(image):
    """The text, and how many pixels wide the code is without its border."""
    modules, width = _modules(image)
    size = len(modules)
    version = (size - 17) // 4
    places = [(8, column) for column in (0, 1, 2, 3, 4, 5, 7, 8)] + [(row, 8) for row in (7, 5, 4, 3, 2, 1, 0)]
    form = int("".join("01"[modules[row][column]] for row, column in places), 2) ^ 0x5412
    assert form >> 13 == 0, "not level M"
    mask = MASKS[form >> 10 & 7]
    bits, up, right = [], True, size - 1
    while right > 0:
        right -= right == 6
        for row in range(size - 1, -1, -1) if up else range(size):
            for column in (right, right - 1):
                if _is_data(row, column, size, version):
                    bits.append(modules[row][column] != (mask(row, column) == 0))
        up, right = not up, right - 2
    stream = [int("".join("01"[bit] for bit in bits[start:start + 8]), 2) for start in range(0, len(bits) // 8 * 8, 8)]
    checks, sizes = BLOCKS[version]
    blocks, stream = [[] for _ in sizes], iter(stream)
    for index in range(max(sizes)):
        for block, length in zip(blocks, sizes):
            if index < length:
                block.append(next(stream))
    data = b"".join(map(bytes, blocks))
    for _ in range(checks):
        for block in blocks:
            block.append(next(stream))
    for block in blocks:
        _check(block, checks)
    text = "".join(f"{value:08b}" for value in data)
    assert text[:4] == "0100", "not bytes"
    start = 12 if version < 10 else 20
    length = int(text[4:start], 2)
    return bytes(int(text[start + 8 * index:start + 8 * index + 8], 2) for index in range(length)).decode(), width
