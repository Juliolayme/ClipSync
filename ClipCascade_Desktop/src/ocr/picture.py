"""Get a picture ready for reading: dark letters on white, large enough and upright."""
from PIL import Image, ImageChops, ImageFilter, ImageStat

from utils.upright import upright

# Tesseract reads best when a capital letter is about 30 pixels high. The usual text on a screen has 9 to 12,
# so a part of a screen is made three times as large, and a whole one at least half as large again.
FULL_WIDTH = 2200
MIN_SCALE, MAX_SCALE = 1.5, 3
MAX_PIXELS = 12_000_000  # More than an A4 page at 300 dots per inch. Beyond it reading only gets slower.
MAX_SIDE = 30_000  # Tesseract refuses more than 32,767.
MAX_SLANT = 15
FAINTEST = 24  # Of 255. Anything closer to its surroundings is no letter.
FEWEST_POINTS = 20


def is_see_through(image):
    return image.mode in ("LA", "PA", "RGBA") or "transparency" in image.info


def flatten(image, behind="white"):
    """The picture in grey, with this colour behind what is see-through."""
    if is_see_through(image):
        image = Image.alpha_composite(Image.new("RGBA", image.size, behind), image.convert("RGBA"))
    return image.convert("L")


def scale_for(width, height):
    scale = max(MIN_SCALE, min(MAX_SCALE, FULL_WIDTH / width))
    return min(scale, (MAX_PIXELS / (width * height)) ** 0.5, MAX_SIDE / max(width, height))


def _resized(image, scale):
    return image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)


def on_white(image, one_surface=False):
    """Keep only how far each point is from what surrounds it, as dark on white.

    That makes light letters on dark dark ones, also where a picture has both, and takes away shadows.
    `one_surface` compares with the most common grey instead, for letters so large that they surround themselves.
    """
    if one_surface:
        levels = image.histogram()
        surface = Image.new("L", image.size, levels.index(max(levels)))
    else:
        # Letters cover less than half of a surface, so the middle value around a point is the surface.
        step = max(1, round(max(image.size) / 500))
        few = image.resize((max(1, image.width // step), max(1, image.height // step)), Image.NEAREST)
        surface = few.filter(ImageFilter.MedianFilter(15)).resize(image.size, Image.BILINEAR)
    apart = ImageChops.difference(image, surface)
    levels = apart.histogram()
    # The grain of a photo or a scan is everywhere, letters are not. On a screenshot it is 0.
    grain = 3 * _level_reached_by(levels, sum(levels) / 2)
    floor = max(FAINTEST, grain)
    standing_out = sum(levels[floor:])
    if standing_out < FEWEST_POINTS:
        return None  # One even surface.
    strongest = _level_reached_by(levels, standing_out / 10)
    grain = min(grain, strongest // 2)
    return apart.point([
        255 - max(0, min(255, (level - grain) * 255 // (strongest - grain))) for level in range(256)])


def _level_reached_by(levels, count):
    """The highest level that this many points have or are above."""
    for level in range(255, 0, -1):
        count -= levels[level]
        if count <= 0:
            return level
    return 0


def slant(image):
    """By how many degrees the lines of text lean: upright lines leave the clearest gaps between them."""
    small = ImageChops.invert(image)
    small.thumbnail((600, 600), Image.BOX)

    def gaps(angle):
        turned = small.rotate(angle, Image.BILINEAR)
        rows = turned.resize((1, turned.height), Image.BOX)
        return ImageStat.Stat(rows).var[0]

    best = max(range(-MAX_SLANT, MAX_SLANT + 1), key=gaps)
    best = max((best + tenth / 10 for tenth in range(-10, 11, 2)), key=gaps)
    # A few words can look a little better askew by chance.
    return best if gaps(best) > 1.15 * gaps(0) else 0


def prepare(image, one_surface=False):
    """Return the picture to read, or None if there is nothing on it. See on_white for `one_surface`."""
    image = upright(image)
    ready = _prepare(flatten(image), one_surface)
    if ready is None and is_see_through(image):  # White letters, made for a dark page.
        ready = _prepare(flatten(image, "black"), one_surface)
    return ready


def _prepare(image, one_surface):
    if scale_for(*image.size) < 1:  # A photo from a new phone. The rest is quicker on what will be read anyway.
        image = _resized(image, scale_for(*image.size))
    image = on_white(image, one_surface)
    if image is None:
        return None
    angle = slant(image)
    if angle:
        image = image.rotate(angle, Image.BICUBIC, expand=True, fillcolor=255)
    scale = scale_for(*image.size)
    return _resized(image, scale) if abs(scale - 1) > 0.05 else image
