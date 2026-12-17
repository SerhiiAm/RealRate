"""Uploaded photos: check the file and turn it into a small JPEG.

Every photo is saved the same way, whatever was uploaded:
- turned the right way up (phones store the rotation in EXIF),
- shrunk to fit a square, 512x512 by default (proportions kept),
- saved as JPEG; EXIF is not copied, so the GPS location of the photo
  doesn't leak to other users.
"""

from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps
from rest_framework import serializers

MAX_PHOTO_SIZE = 5 * 1024 * 1024  # 5 MB
# A small file can unpack into a huge picture ("decompression bomb") and use
# all the memory; a real photo is far below this
MAX_PHOTO_PIXELS = 40_000_000
PHOTO_MAX_SIDE = 512
JPEG_QUALITY = 85
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

INVALID_IMAGE_MESSAGE = _("Upload a JPEG, PNG or WebP image")
INVALID_IMAGE_CODE = "invalid_image"
PHOTO_TOO_LARGE_MESSAGE = _("The photo must be at most 5 MB")
PHOTO_TOO_LARGE_CODE = "photo_too_large"


def _invalid_image():
    return serializers.ValidationError(INVALID_IMAGE_MESSAGE, code=INVALID_IMAGE_CODE)


def _on_white(image):
    """Transparent parts become white (JPEG has no transparency)."""
    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        return background
    return image.convert("RGB")


def prepare_photo(file, max_side=PHOTO_MAX_SIDE):
    """Check the uploaded file and return the photo to save (JPEG bytes).

    The size is checked first: it is free, opening the image is not.
    The format is taken from the content, not from the file name.
    """
    if file.size > MAX_PHOTO_SIZE:
        raise serializers.ValidationError(
            PHOTO_TOO_LARGE_MESSAGE, code=PHOTO_TOO_LARGE_CODE
        )

    try:
        # open() reads only the header: format and size are known before
        # the pixels are unpacked
        with Image.open(file) as image:
            if image.format not in ALLOWED_FORMATS:
                raise _invalid_image()
            if image.width * image.height > MAX_PHOTO_PIXELS:
                raise _invalid_image()

            image.load()  # unpacks the pixels: a broken file fails here
            image = ImageOps.exif_transpose(image)
            image.thumbnail((max_side, max_side))  # only shrinks
            image = _on_white(image)

            output = BytesIO()
            image.save(output, "JPEG", quality=JPEG_QUALITY)
    except serializers.ValidationError:
        raise
    except Exception:
        # Pillow has many errors for a bad file (not an image, cut off,
        # a bomb bigger than its own limit...): for the user it is one case
        raise _invalid_image() from None

    return ContentFile(output.getvalue())


def delete_photo_file_on_commit(name):
    """Delete the file only when the database change is saved.

    If the change is rolled back, the database still points to this file,
    so it must stay. If deleting fails (e.g. S3 doesn't answer), the change
    is already saved: the error is only logged, the user still gets 200.
    """
    if name:
        transaction.on_commit(lambda: default_storage.delete(name), robust=True)
