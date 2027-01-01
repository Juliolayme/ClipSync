"""Draws the made-up pictures of the reading trial. The same name always gives the same picture."""
import io
import random
import sys
import zlib

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

import texts

WINDOWS = "C:/Windows/Fonts/"
FONTS = {  # name: (on Windows, on Ubuntu)
    "ui": ("segoeui.ttf", "noto/NotoSans-Regular.ttf"),
    "ui bold": ("segoeuib.ttf", "noto/NotoSans-Bold.ttf"),
    "sans": ("arial.ttf", "liberation/LiberationSans-Regular.ttf"),
    "sans bold": ("arialbd.ttf", "liberation/LiberationSans-Bold.ttf"),
    "serif": ("times.ttf", "liberation/LiberationSerif-Regular.ttf"),
    "serif bold": ("timesbd.ttf", "liberation/LiberationSerif-Bold.ttf"),
    "mono": ("consola.ttf", "liberation/LiberationMono-Regular.ttf"),
    "mono bold": ("consolab.ttf", "liberation/LiberationMono-Bold.ttf"),
    "phone": ("tahoma.ttf", "roboto/unhinted/RobotoTTF/Roboto-Regular.ttf"),
    "phone bold": ("tahomabd.ttf", "roboto/unhinted/RobotoTTF/Roboto-Bold.ttf"),
}


def font(name, size):
    windows, ubuntu = FONTS[name]
    path = WINDOWS + windows if sys.platform == "win32" else "/usr/share/fonts/truetype/" + ubuntu
    return ImageFont.truetype(path, size)


class Sheet:
    """A picture that text is written on from the top down."""

    def __init__(self, width, paper, cleartype=False):
        self.image = Image.new("RGB", (width, 6000), paper)
        self.draw = ImageDraw.Draw(self.image)
        self.cleartype = cleartype
        self.y = 0

    def text(self, x, y, line, face, ink):
        if not self.cleartype:
            self.draw.text((x, y), line, font=face, fill=ink)
            return
        # Coloured edges, as Windows draws text on a flat screen: each colour looks at its own third of a pixel.
        big = face.font_variant(size=face.size * 3)
        width, height = round(big.getlength(line)) + 12, round(face.size * 1.6) * 3
        mask = Image.new("L", (width - width % 3 + 3, height), 0)
        ImageDraw.Draw(mask).text((3, 0), line, font=big, fill=255)
        size = (mask.width // 3, mask.height // 3)
        parts = [ImageChops.offset(mask, 1 - third, 0).resize(size, Image.BOX) for third in range(3)]
        box = (round(x) - 1, round(y), round(x) - 1 + size[0], round(y) + size[1])
        under = self.image.crop(box).split()
        drawn = [Image.composite(Image.new("L", size, ink[i]), under[i], parts[i]) for i in range(3)]
        self.image.paste(Image.merge("RGB", drawn), box)

    def wrap(self, line, face, width):
        lines, current = [], ""
        for word in line.split(" "):
            longer = f"{current} {word}" if current else word
            if current and face.getlength(longer) > width:
                lines.append(current)
                longer = word
            current = longer
        return lines + [current]

    def paragraph(self, x, line, face, ink, width, spacing=1.45):
        for part in self.wrap(line, face, width):
            self.text(x, self.y, part, face, ink)
            self.y += round(face.size * spacing)

    def columns(self, places, cells, face, ink):
        """The first cell starts at the left place, the others end at theirs."""
        for index, (place, cell) in enumerate(zip(places, cells)):
            x = place if index == 0 else place - face.getlength(cell)
            self.text(x, self.y, cell, face, ink)

    def done(self, margin):
        return self.image.crop((0, 0, self.image.width, self.y + margin))


def _places(count, left, right):
    return {1: [left], 2: [left, right], 3: [left, left + (right - left) * 7 // 10, right]}[count]


def screen(lines, size, face="ui", paper=(255, 255, 255), ink=(32, 32, 32), width=None, cleartype=False, spacing=1.6):
    normal, bold = font(face, size), font(face + " bold" if face != "mono" else face, size)
    width = width or size * 46
    sheet = Sheet(width, paper, cleartype)
    left, right = size * 2, width - size * 2
    sheet.y = size * 2
    for index, line in enumerate(lines):
        cells = line.split("|")
        used = bold if index == 0 else normal
        if len(cells) > 1:
            sheet.columns(_places(len(cells), left, right), cells, used, ink)
            sheet.y += round(size * 1.9)
            sheet.draw.line((left, sheet.y - round(size * .35), right, sheet.y - round(size * .35)), fill=(200, 200, 205))
        else:
            indent = (len(line) - len(line.lstrip(" "))) * normal.getlength(" ")
            sheet.paragraph(left + indent, line.lstrip(" "), used, ink, right - left - indent)
            sheet.y += round(size * (spacing - 1.45))
    return sheet.done(size * 2)


def chat(lines, size, face="phone", dark=True, width=None):
    normal = font(face, size)
    width = width or size * 26
    paper, theirs, mine = ((18, 18, 20), (48, 49, 54), (0, 92, 200)) if dark else (
        (255, 255, 255), (236, 236, 240), (0, 120, 240))
    ink = (235, 235, 238) if dark else (25, 25, 28)
    sheet = Sheet(width, paper)
    sheet.y = size
    pad = round(size * .75)
    for line in lines:
        own, words = line[0] == ">", line[1:]
        parts = sheet.wrap(words, normal, width * .68)
        across = max(normal.getlength(part) for part in parts) + 2 * pad
        x = width - size - across if own else size
        down = round(size * 1.4) * len(parts) + 2 * pad - round(size * .15)
        sheet.draw.rounded_rectangle((x, sheet.y, x + across, sheet.y + down), size, fill=mine if own else theirs)
        for index, part in enumerate(parts):
            sheet.text(x + pad, sheet.y + pad + index * round(size * 1.4) - size * .1, part, normal,
                       (255, 255, 255) if own else ink)
        sheet.y += down + round(size * .6)
    return sheet.done(size)


def receipt(lines, size, face="mono"):
    normal, bold = font(face, size), font(face + " bold", size)
    width = size * 30
    sheet = Sheet(width, (250, 250, 248))
    sheet.y = size * 2
    for index, line in enumerate(lines):
        cells = line.split("|")
        used = bold if index == 0 else normal
        if len(cells) > 1:
            sheet.columns(_places(len(cells), size, width - size), cells, used, (35, 35, 35))
            sheet.y += round(size * 1.6)
        else:
            for part in sheet.wrap(line, used, width - 2 * size):
                sheet.text((width - used.getlength(part)) / 2, sheet.y, part, used, (35, 35, 35))
                sheet.y += round(size * 1.6)
    return sheet.done(size * 2)


def page(lines, dots, face="serif"):
    """An A4 page of 12 or 13 point text, as a scanner with this many dots per inch sees it."""
    size = round(dots * 13 / 72)
    normal, bold = font(face, size), font(face + " bold", size)
    width = round(dots * 8.27)
    sheet = Sheet(width, (252, 251, 247))
    left, right = dots, width - round(dots * .8)
    sheet.y = dots
    for line in lines:
        title = line.isupper() or (line is lines[0] and len(line) < 60)
        if title:
            for part in sheet.wrap(line, bold, right - left):
                sheet.text((left + right - bold.getlength(part)) / 2, sheet.y, part, bold, (30, 30, 34))
                sheet.y += round(size * 1.5)
        else:
            sheet.paragraph(left, line, normal, (30, 30, 34), right - left)
        sheet.y += round(size * .5)
    return sheet.done(dots)


def scanned(image, rng, slant=0.6, blur=0.7, noise=9, quality=60):
    paper = image.getpixel((2, 2))
    image = image.rotate(rng.uniform(-slant, slant), Image.BICUBIC, expand=True, fillcolor=paper)
    image = image.filter(ImageFilter.GaussianBlur(blur))
    return as_jpeg(ImageChops.add(image, _grain(image.size, rng, noise * 2), 1, -128), quality)


def _grain(size, rng, strength):
    """Noise around the middle grey, the same for the same rng (Pillow's own cannot be repeated)."""
    even = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    return even.point([round(128 + (level - 128) / 128 * strength * 1.7) for level in range(256)]).convert("RGB")


def as_jpeg(image, quality):
    saved = io.BytesIO()
    image.save(saved, "JPEG", quality=quality)
    return Image.open(saved).convert("RGB")


def photographed(image, rng, slant, blur):
    """Held at an angle, with light from one side."""
    around = Image.new("RGB", (round(image.width * 1.3), round(image.height * 1.3)), (112, 98, 84))
    around.paste(image, ((around.width - image.width) // 2, (around.height - image.height) // 2))
    width, height = around.size
    lean = rng.uniform(.03, .07)
    around = around.transform(around.size, Image.QUAD, (
        width * lean, 0, 0, height, width, height * (1 - lean / 2), width * (1 - lean), height * lean), Image.BICUBIC)
    around = around.rotate(rng.choice((-1, 1)) * slant, Image.BICUBIC, fillcolor=(112, 98, 84))
    light = Image.linear_gradient("L").rotate(rng.choice((0, 90, 180, 270))).resize(around.size)
    light = light.point([110 + level * 145 // 255 for level in range(256)])
    around = ImageChops.multiply(around, Image.merge("RGB", (light,) * 3))
    around = around.filter(ImageFilter.GaussianBlur(blur))
    return as_jpeg(ImageChops.add(around, _grain(around.size, rng, 14), 1, -128), 75)


def expected(lines):
    """What a person would type off the picture."""
    return "\n".join(line.lstrip("<>").replace("|", " ").strip() for line in lines)


def _seed(name):
    return random.Random(zlib.crc32(name.encode()))


SCREEN_LOOKS = {  # What differs between the screenshots. Text of 12 pixels is what Windows shows at 100%.
    "settings": dict(size=12, cleartype=True), "article": dict(size=16, face="sans"),
    "table": dict(size=13, cleartype=True), "email": dict(size=14, cleartype=True),
    "order": dict(size=14, face="sans"), "dialog": dict(size=12),
    "code": dict(size=14, face="mono", paper=(30, 30, 30), ink=(212, 212, 212)),
    "weather": dict(size=18, paper=(24, 78, 140), ink=(255, 255, 255)),
    "english": dict(size=15), "recipe": dict(size=16, face="serif", cleartype=True),
    "phone settings": dict(size=40, face="phone", width=1080), "phone note": dict(size=42, face="phone", width=1080),
    "phone news": dict(size=44, face="phone", width=1080),
    "phone ticket": dict(size=36, face="phone", width=1080, paper=(245, 247, 250)),
    "p files": dict(size=12, cleartype=True), "p blog": dict(size=16), "p stock": dict(size=13, cleartype=True),
    "p phone": dict(size=40, face="phone", width=1080),
}
CHAT_LOOKS = {
    "chat family": dict(size=40), "chat work": dict(size=14, face="ui"), "chat trip": dict(size=42),
    "chat shop": dict(size=13, face="ui"), "chat school": dict(size=38), "chat repair": dict(size=15, face="sans"),
    "chat english": dict(size=14, face="ui"), "chat doctor": dict(size=40),
    "p chat a": dict(size=40), "p chat b": dict(size=14, face="ui"),
}


def _texts(practice=False):
    return texts.PRACTICE if practice else {
        "screens": texts.SCREENS, "chats": texts.CHATS, "receipts": texts.RECEIPTS,
        "pages": texts.PAGES, "photos": texts.PHOTOS}


def what_they_say():
    """(kind, name, the text on it) of each picture, without drawing it."""
    return [(kind, name, expected(lines)) for kind, some in _texts().items() for name, lines in some]


def pictures(practice=False):
    """Yield (kind, name, picture, the text on it)."""
    of = _texts(practice)
    for name, lines in of["screens"]:
        yield "screens", name, screen(lines, **SCREEN_LOOKS[name]), expected(lines)
    for name, lines in of["chats"]:
        yield "chats", name, chat(lines, **CHAT_LOOKS[name]), expected(lines)
    for index, (name, lines) in enumerate(of["receipts"]):
        rng = _seed(name)
        image = receipt(lines, (26, 15, 22)[index % 3], ("mono", "sans", "mono")[index % 3])
        yield "receipts", name, scanned(image, rng, slant=1.2, noise=7) if index % 3 != 1 else image, expected(lines)
    for index, (name, lines) in enumerate(of["pages"]):
        image = page(lines, (150, 200, 300)[index % 3], ("serif", "serif", "sans")[index % 3 if index else 0])
        yield "pages", name, scanned(image, _seed(name)), expected(lines)
    for index, (name, lines) in enumerate(of["photos"]):
        image = screen(lines, 40, face=("sans", "serif")[index % 2], width=1100, spacing=1.8)
        yield "photos", name, photographed(image, _seed(name), slant=2 + index * 2.5, blur=.8 + index * .4), expected(lines)
