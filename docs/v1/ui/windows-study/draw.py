"""The mock-up's shapes drawn with Pillow, for the prototypes that are not web pages."""
import pathlib
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

import win

HERE = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent))
ZOOM = 4


def wall(width, height, dark):
    """Soft spots of colour. Drawn small, because nothing in it is sharp."""
    ground, *spots = (win.rgb(color) for color in win.LOOK[dark]["walls"])
    small = (width // 8, height // 8)
    picture = Image.new("RGB", small, ground)
    places = ((.12, .08, .60, .42, .72), (.96, .30, .58, .40, .72), (.08, .74, .70, .46, .74), (.88, .98, .70, .40, .76))
    for color, (x, y, across, down, end) in reversed(list(zip(spots, places))):
        across, down = across * end * small[0], down * end * small[1]
        spot = Image.radial_gradient("L").resize((round(2 * across), round(2 * down)), Image.BILINEAR)
        # The gradient reaches 255 in the corners, so its edge is at 255 / sqrt(2).
        spot = spot.point(lambda value: max(0, 255 - round(value * 1.4142)))
        mask = Image.new("L", small)
        mask.paste(spot, (round(x * small[0] - across), round(y * small[1] - down)))
        picture.paste(color, (0, 0), mask)
    return picture.resize((width, height), Image.BICUBIC)


def _round(size, radius):
    mask = Image.new("L", (size[0] * ZOOM, size[1] * ZOOM))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] * ZOOM - 1, size[1] * ZOOM - 1), radius * ZOOM, fill=255)
    return mask.resize(size, Image.LANCZOS)


def pane(size, radius, fill, dark, rim=True, shadow=True):
    """A tile with room for its shadow: returns the picture and how far it sticks out."""
    look, out = win.LOOK[dark], 8 if shadow else 0
    whole = (size[0] + 2 * out, size[1] + 2 * out)
    shape = _round(size, radius)
    result = Image.new("RGBA", whole, (0, 0, 0, 0))
    if shadow:
        soft = Image.new("L", whole)
        soft.paste(shape, (out, out + 2))
        soft = soft.filter(ImageFilter.GaussianBlur(4))
        inside = Image.new("L", whole)
        inside.paste(shape, (out, out))
        soft = ImageChops.subtract(soft, inside)  # The tile is see-through, so no shadow below it.
        color = look["shadow"]
        result.paste(Image.new("RGBA", whole, color[:3] + (0,)), (0, 0))
        result.putalpha(soft.point(lambda value: value * color[3] // 255))
    body = Image.new("RGBA", size, fill[:3] + (0,))
    body.putalpha(shape.point(lambda value: value * fill[3] // 255))
    if rim:
        inner = Image.new("L", size)
        inner.paste(_round((size[0] - 2, size[1] - 2), max(1, radius - 1)), (1, 1))
        edge = ImageChops.subtract(shape, inner)
        strong, weak, medium = look["rim"]
        slope = Image.new("L", (16, 16))
        for x in range(16):
            for y in range(16):
                at = (x * .42 + y * .58) / 15
                value = strong + (weak - strong) * at / .38 if at < .38 else weak if at < .62 else \
                    weak + (medium - weak) * (at - .62) / .38
                slope.putpixel((x, y), round(value))
        white = Image.new("RGBA", size, (255, 255, 255, 0))
        white.putalpha(ImageChops.multiply(edge, slope.resize(size, Image.BILINEAR)))
        body = Image.alpha_composite(body, white)
    result.alpha_composite(body, (out, out))
    return result, out


def button(size, radius, dark):
    """The accent button: a slope of two blues."""
    look = win.LOOK[dark]
    top, low = win.rgb(look["accent2"]), win.rgb(look["accent"])
    slope = Image.new("RGB", (1, size[1]))
    for y in range(size[1]):
        share = min(1, .5 + .8 * y / size[1])
        slope.putpixel((0, y), tuple(round(a + (b - a) * share) for a, b in zip(top, low)))
    picture = slope.resize(size).convert("RGBA")
    picture.putalpha(_round(size, radius))
    return picture


def icon(name, side, color):
    mask = Image.open(HERE / "icons" / f"{name}.png").getchannel("A").resize((side, side), Image.LANCZOS)
    picture = Image.new("RGBA", (side, side), color + (0,))
    picture.putalpha(mask)
    return picture


def badge(name, dark, side=40):
    """An icon on its soft square."""
    look = win.LOOK[dark]
    blue = win.rgb(look["accent2" if dark else "accent"])
    picture, _ = pane((side, side), 13, blue + (77 if dark else 33,), dark, rim=False, shadow=False)
    picture.alpha_composite(icon(name, 22, win.rgb(look["tint"])), ((side - 22) // 2, (side - 22) // 2))
    return picture


def landscape(size=(64, 48)):
    """Stands for a copied picture."""
    picture = Image.new("RGBA", size, "#ffc78f")
    pen = ImageDraw.Draw(picture)
    pen.ellipse((size[0] * .6, size[1] * .15, size[0] * .8, size[1] * .42), "#fff3b8")
    pen.polygon([(0, size[1] * .4), (size[0], size[1] * .9), (size[0], size[1]), (0, size[1])], "#4fa79c")
    pen.polygon([(0, size[1]), (size[0], size[1] * .45), (size[0], size[1])], "#2e7f86")
    picture.putalpha(_round(size, 12))
    return picture


def ease(at):
    """The mock-up's cubic-bezier(.3, 1.3, .45, 1): a little too far, then back."""
    low, high = 0.0, 1.0
    for _ in range(18):
        t = (low + high) / 2
        x = 3 * (1 - t) ** 2 * t * .3 + 3 * (1 - t) * t * t * .45 + t ** 3
        low, high = (t, high) if x < at else (low, t)
    return 3 * (1 - t) ** 2 * t * 1.3 + 3 * (1 - t) * t * t + t ** 3
