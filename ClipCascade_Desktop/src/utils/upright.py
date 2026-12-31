"""Turn a picture the way it is meant to be seen."""
from PIL import ImageOps

_ORIENTATION = 0x0112  # In the Exif data. A phone held upright saves the photo lying down, with a note in here.


def upright(image):
    """The same image if it has no such note, or one that cannot be read."""
    try:
        if image.getexif().get(_ORIENTATION, 1) == 1:
            return image
        turned = ImageOps.exif_transpose(image)
    except Exception:  # Whatever the decoder says about damaged data beside the picture.
        return image
    turned.format = image.format
    return turned
