"""Draws the app's icons as white PNGs; the app tints them for each theme.

The shapes are written as in docs/v1/ui/mockup/index.html, the same for every
part of ClipCascade: lines of 1.8 in a box of 24 x 24, with round ends.
Run it after changing one: python3 generate_icons.py (needs Pillow).
"""
from pathlib import Path
import math
import re

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
SCALE = 16  # drawn large, then scaled down for smooth edges
STROKE = 1.8

EYE = "M2.5 12C5 7.600 8.300 5.500 12 5.500S19 7.600 21.500 12C19 16.400 15.700 18.500 12 18.500S5 16.400 2.500 12z"
PIN = "M9 4h6l-.8 6 3.3 3.2v1.3h-11v-1.3L9.8 10z"
CIRCLE = "M{x} {y}a{r} {r} 0 1 0 {d} 0a{r} {r} 0 1 0 -{d} 0z"


def circle(cx, cy, r):
    return CIRCLE.format(x=cx - r, y=cy, r=r, d=2 * r)


def box(x, y, w, h, r):
    return f"M{x + r} {y}h{w - 2 * r}a{r} {r} 0 0 1 {r} {r}v{h - 2 * r}a{r} {r} 0 0 1 -{r} {r}h-{w - 2 * r}a{r} {r} 0 0 1 -{r} -{r}v-{h - 2 * r}a{r} {r} 0 0 1 {r} -{r}z"


# name: path, or (path, width of the line), or (path, width, filled path)
ICONS = {
    "alert": circle(12, 12, 8.5) + "M12 7.5v5.5M12 16.400v.01",
    "back": "M14.5 6l-6 6 6 6",
    "bell": "M6.5 16.5V11a5.5 5.5 0 0 1 11 0v5.5l1.5 1.5H5zM10.5 20.5h3",
    "check": "M5 12.5l4.5 4.5L19 7.5",
    "chevron": "M9 6l6 6-6 6",
    "clear": "M6.5 6.5l11 11M17.5 6.5l-11 11",
    "computer": box(3, 4.5, 18, 12, 2) + "M8.5 20h7M12 16.5V20",
    "copy": box(8, 8, 12, 12, 2.5) + "M16 5.5V5a1.5 1.5 0 0 0-1.5-1.5h-9A1.5 1.5 0 0 0 4 5v9A1.5 1.5 0 0 0 5.5 15.5H6",
    "down": "M6 9.500l6 6 6-6",
    "edit": "M5 19l.8-4L15.500 5.300a1.9 1.9 0 0 1 2.700 0l.5.5a1.9 1.9 0 0 1 0 2.700L9 18.200zM13.800 7l3.200 3.200",
    "file": "M13.5 3.5h-6A1.5 1.5 0 0 0 6 5v14a1.5 1.5 0 0 0 1.5 1.5h9A1.5 1.5 0 0 0 18 19V8zM13.5 3.5V8H18",
    "folder": "M3.5 18V6.5A1.5 1.5 0 0 1 5 5h4.2l2 2.5H19A1.5 1.5 0 0 1 20.5 9v9a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 18z",
    "gear": "M4 7.5h9M17 7.5h3M4 16.5h3M11 16.5h9" + circle(15, 7.5, 2.2) + circle(9, 16.5, 2.2),
    "globe": circle(12, 12, 8.5) + "M3.5 12h17M12 3.5c5 5 5 12 0 17M12 3.5c-5 5-5 12 0 17",
    "hide": EYE + circle(12, 12, 2.7) + "M4.500 4.500l15 15",
    "history": "M4.2 9.5A8.2 8.2 0 1 1 3.8 12M4 5v4.5h4.5M12 7.5V12l3 2",
    "image": box(3.5, 5, 17, 14, 2.5) + circle(9, 10, 1.6) + "M4.5 17l4.8-4 3.2 2.6 3-2.6 4.5 4",
    "leave": "M13.5 4.5H6.5A1.5 1.5 0 0 0 5 6v12a1.5 1.5 0 0 0 1.5 1.5h7M10.5 12H20M16.5 8.5L20 12l-3.5 3.5",
    "link": "M10 14a4 4 0 0 0 5.7 0l3-3A4 4 0 0 0 13 5.3l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3A4 4 0 0 0 11 18.7l1-1",
    "lock": box(5, 10.5, 14, 9.5, 2.5) + "M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5",
    "logo": box(3, 7, 12, 14, 2.5) + "M8.5 3.5H18a3 3 0 0 1 3 3V16M6.8 12h4.4M6.8 16h4.4",
    "more": ("M6 12h.01M12 12h.01M18 12h.01", 2.8),
    "offline": "M4 4l16 16M8.5 15.5a5 5 0 0 1 7 0M5.200 12.200A9.600 9.600 0 0 1 9 9.900M12.5 9.100a9.600 9.600 0 0 1 6.300 3.100M12 19v.01",
    "pause": "M9 6v12M15 6v12",
    "phone": box(7, 3, 10, 18, 2.5) + "M11 18h2",
    "pin": PIN + "M12 14.5V20",
    "pinned": (PIN + "M12 14.5V20", STROKE, PIN),
    "play": "M8 5.5v13l10.5-6.5z",
    "plus": "M12 5v14M5 12h14",
    "scan": "M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16M7.5 12h9",
    "search": circle(10.5, 10.5, 6.5) + "M15.5 15.5l5 5",
    "send": "M4 12L20 4l-5 16-3.5-6.5zM11.5 13.5L20 4",
    "share": circle(6, 12, 2.6) + circle(17.5, 5.8, 2.6) + circle(17.5, 18.2, 2.6) + "M8.4 10.8l6.8-3.7M8.4 13.2l6.8 3.7",
    "show": EYE + circle(12, 12, 2.7),
    "stop": box(6, 6, 12, 12, 2.5),
    "sync": "M20 11a8 8 0 0 0-14.3-4L4 9M4 4v5h5M4 13a8 8 0 0 0 14.3 4L20 15M20 20v-5h-5",
    "text": "M5 7h14M5 12h14M5 17h8",
    "trash": "M5 7h14M9.5 7V4.5h5V7M7 7l.8 12.5h8.4L17 7M10.5 11v5M13.5 11v5",
    "up": "M6 14.500l6-6 6 6",
}


def arc(x1, y1, r, large, sweep, x2, y2):
    """Points of an SVG arc of a circle (rx = ry, no turn)."""
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    half = math.hypot(dx, dy)
    r = max(r, half)
    side = math.sqrt(max(0, r * r - half * half)) / half * (1 if large != sweep else -1)
    cx, cy = (x1 + x2) / 2 + side * dy, (y1 + y2) / 2 - side * dx
    start, end = math.atan2(y1 - cy, x1 - cx), math.atan2(y2 - cy, x2 - cx)
    if sweep and end < start:
        end += 2 * math.pi
    if not sweep and end > start:
        end -= 2 * math.pi
    return [(cx + r * math.cos(start + (end - start) * i / 48), cy + r * math.sin(start + (end - start) * i / 48)) for i in range(1, 49)]


def curve(a, b, c, d):
    return [tuple((1 - s) ** 3 * p + 3 * (1 - s) ** 2 * s * q + 3 * (1 - s) * s * s * u + s ** 3 * v for p, q, u, v in zip(a, b, c, d))
            for s in (i / 48 for i in range(1, 49))]


def lines(path):
    """The path as lists of points."""
    found, here, start, handle = [], (0, 0), (0, 0), None
    for command, rest in re.findall(r"([a-zA-Z])([^a-zA-Z]*)", path):
        numbers = [float(n) for n in re.findall(r"-?(?:\d+\.?\d*|\.\d+)", rest)]
        size = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "a": 7, "z": 0}[command.lower()]
        for at in range(0, len(numbers), size) if size else [0]:
            part, own = numbers[at:at + size], command.islower()
            x, y = here if own else (0, 0)
            kind = command.lower()
            if kind == "m" and not at:
                here = start = (x + part[0], y + part[1])
                found.append([here])
                continue
            if kind in "ml":
                points = [(x + part[0], y + part[1])]
            elif kind == "h":
                points = [(x + part[0], here[1])]
            elif kind == "v":
                points = [(here[0], y + part[0])]
            elif kind in "cs":
                if kind == "s":
                    part = [2 * here[0] - handle[0] - x, 2 * here[1] - handle[1] - y, *part]
                b, c, d = ((x + part[i], y + part[i + 1]) for i in (0, 2, 4))
                points, handle = curve(here, b, c, d), c
            elif kind == "a":
                points = arc(*here, part[0], part[3], part[4], x + part[5], y + part[6])
            else:
                points = [start]
            if kind != "m" and not found[-1]:
                found.append([here])
            found[-1] += points
            here = points[-1]
    return found


def draw(path, width=STROKE, filled=None):
    picture = Image.new("L", (24 * SCALE, 24 * SCALE), 0)
    pen = ImageDraw.Draw(picture)
    if filled:
        for points in lines(filled):
            pen.polygon([(x * SCALE, y * SCALE) for x, y in points], fill=255)
    half = width / 2
    for points in lines(path):
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            pen.line([x1 * SCALE, y1 * SCALE, x2 * SCALE, y2 * SCALE], fill=255, width=round(width * SCALE))
        for x, y in points:
            pen.ellipse([(x - half) * SCALE, (y - half) * SCALE, (x + half) * SCALE, (y + half) * SCALE], fill=255)
    return picture


if __name__ == "__main__":
    for name, shape in ICONS.items():
        mask = draw(*(shape if isinstance(shape, tuple) else (shape,)))
        for density in (1, 2, 3, 4):
            size = 24 * density
            icon = Image.new("RGBA", (size, size), (255, 255, 255, 0))
            icon.putalpha(mask.resize((size, size), Image.LANCZOS))
            icon.save(HERE / f"{name}{'' if density == 1 else f'@{density}x'}.png", optimize=True)
