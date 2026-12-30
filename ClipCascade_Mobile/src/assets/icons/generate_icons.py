"""Draws the app's icons as white PNGs; the app tints them for each theme.

Run it after changing a shape: python3 generate_icons.py (needs Pillow).
"""
from pathlib import Path
import math

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
SCALE = 16  # drawn large, then scaled down for smooth edges
STROKE = 1.9
WHITE = (255, 255, 255, 255)
NONE = (255, 255, 255, 0)


class Pen:
    """Coordinates are in a 24 x 24 box."""

    def __init__(self):
        self.image = Image.new("RGBA", (24 * SCALE, 24 * SCALE), NONE)
        self.draw = ImageDraw.Draw(self.image)

    def dot(self, x, y, r, fill=WHITE):
        s = SCALE
        self.draw.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s], fill=fill)

    def line(self, *points, width=STROKE, fill=WHITE):
        s = SCALE
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            self.draw.line([x1 * s, y1 * s, x2 * s, y2 * s], fill=fill, width=round(width * s))
        for x, y in points:
            self.dot(x, y, width / 2, fill)

    def arc(self, cx, cy, r, start, end, ry=None, width=STROKE):
        ry = r if ry is None else ry
        steps = 72
        self.line(*[
            (cx + r * math.cos(math.radians(start + (end - start) * i / steps)),
             cy + ry * math.sin(math.radians(start + (end - start) * i / steps)))
            for i in range(steps + 1)
        ], width=width)

    def polygon(self, *points, fill=WHITE):
        self.draw.polygon([(x * SCALE, y * SCALE) for x, y in points], fill=fill)


def back(p):
    p.line((20, 12), (4.5, 12))
    p.line((11, 5.5), (4.5, 12), (11, 18.5))


def chevron(p):
    p.line((9, 5.5), (15.5, 12), (9, 18.5))


def down(p):
    p.line((5.5, 9), (12, 15.5), (18.5, 9))


def clear(p):
    p.line((6, 6), (18, 18))
    p.line((18, 6), (6, 18))


def eye(p):
    p.arc(12, 16.5, 11.2, 205, 335)
    p.arc(12, 7.5, 11.2, 25, 155)
    p.arc(12, 12, 2.9, 0, 360)


def show(p):
    eye(p)


def hide(p):
    eye(p)
    p.line((5.2, 3.2), (20.2, 18.2), width=3.6, fill=NONE)
    p.line((3.8, 3.8), (20.2, 20.2))


def history(p):
    p.arc(12, 12, 8.8, 0, 360)
    p.line((12, 7), (12, 12), (15.6, 14.2))


def search(p):
    p.arc(10.5, 10.5, 6.5, 0, 360)
    p.line((15.4, 15.4), (20.5, 20.5))


def sync(p):
    p.arc(12, 12, 8, 200, 335)
    p.arc(12, 12, 8, 20, 155)
    p.line((19.9, 4.2), (19.6, 9), (14.9, 8.6))
    p.line((4.1, 19.8), (4.4, 15), (9.1, 15.4))


def gear(p):
    p.arc(12, 12, 3, 0, 360)
    p.arc(12, 12, 6.7, 0, 360)
    for i in range(8):
        a = math.radians(45 * i)
        p.line((12 + 7.2 * math.cos(a), 12 + 7.2 * math.sin(a)),
               (12 + 9.6 * math.cos(a), 12 + 9.6 * math.sin(a)), width=2.8)


def image(p):
    p.line((4, 4.5), (20, 4.5), (20, 19.5), (4, 19.5), (4, 4.5))
    p.dot(8.8, 9.3, 1.7)
    p.line((4.5, 17.5), (10, 12.8), (13, 15.4), (16.2, 11.6), (19.6, 15.4))


def more(p):
    for y in (5.5, 12, 18.5):
        p.dot(12, y, 1.7)


PIN = [(8.4, 3.6), (15.6, 3.6), (14.7, 9.4), (17.8, 13), (17.8, 14.4), (6.2, 14.4), (6.2, 13), (9.3, 9.4)]


def pin(p):
    p.line(*PIN, PIN[0])
    p.line((12, 14.6), (12, 20.6))


def pinned(p):
    p.polygon(*PIN)
    pin(p)


def trash(p):
    p.line((4.2, 6.5), (19.8, 6.5))
    p.line((9, 6.3), (9, 3.8), (15, 3.8), (15, 6.3))
    p.line((6.2, 6.7), (7, 20.2), (17, 20.2), (17.8, 6.7))
    p.line((10, 10.3), (10, 16.6))
    p.line((14, 10.3), (14, 16.6))


def share(p):
    p.line((17.6, 5.4), (6.4, 12), (17.6, 18.6))
    for x, y in ((17.6, 5.4), (6.4, 12), (17.6, 18.6)):
        p.dot(x, y, 3.1)


if __name__ == "__main__":
    for shape in (back, chevron, clear, down, gear, hide, history, image, more, pin, pinned, search, share, show, sync, trash):
        pen = Pen()
        shape(pen)
        for density in (1, 2, 3, 4):
            size = 24 * density
            suffix = "" if density == 1 else f"@{density}x"
            pen.image.resize((size, size), Image.LANCZOS).save(HERE / f"{shape.__name__}{suffix}.png", optimize=True)
