"""Uploaded pictures for picture questions: decoded with Pillow and stored again, small and without metadata.

A photo straight from a phone is often 4000 px wide, 5-12 MB, stored sideways with a flag that says which way is
up, and full of EXIF metadata: the camera, the time and often the GPS position where it was taken. None of that
should reach the TV. So every picture is decoded and written anew:

- turned the right way up (the EXIF orientation), then the metadata is left behind: no EXIF, XMP or comments,
- scaled down to fit MAX_SIDE x MAX_SIDE, enough for a 1080p TV,
- saved as JPEG, or as PNG if it has transparent parts. An animated GIF keeps its first frame.

Only the JPEG, PNG, WebP and GIF decoders are used (Pillow knows many more formats, each one more code that
reads untrusted bytes), and the size in pixels is checked from the header before anything is decoded, so a
small file that unpacks to gigabytes (a "decompression bomb") is refused. SVG is never accepted: it is a
document that can run scripts, not a picture.
"""

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from audio import MediaError

MAX_IMAGE_MB = 20  # per upload; a phone photo is 2-12 MB
MAX_IMAGE_UPLOAD = MAX_IMAGE_MB * 1024 * 1024  # bytes
MAX_PIXELS = 60_000_000  # in the uploaded file, before scaling: a 9000 x 6600 photo
MAX_SIDE = 1920  # stored pictures fit in MAX_SIDE x MAX_SIDE
JPEG_QUALITY = 85
DECODERS = ("JPEG", "PNG", "WEBP", "GIF")


class ImageError(MediaError):
    """Not a picture kviss can use."""


@dataclass(frozen=True)
class ImageFormat:
    ext: str    # the extension the file is stored with, one of schemas.IMAGE_TYPES
    label: str  # shown in the builder, e.g. "JPEG, 1920 × 1440"


NOT_AN_IMAGE = "Filen er ikke et bilde kviss kan bruke. Bruk JPEG, PNG, WebP eller GIF."


def _has_transparency(im):
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        alpha = im.convert("RGBA").getchannel("A")
        return alpha.getextrema()[0] < 255  # an alpha channel that is opaque everywhere doesn't count
    return False


def prepare(path):
    """Decode the picture at path and write it back, converted (see the module's docstring).
    Returns its ImageFormat. Raises ImageError, with a message for the user, if it can't be used."""
    path = Path(path)
    try:
        with Image.open(path, formats=DECODERS) as im:
            width, height = im.size
            if width * height > MAX_PIXELS:
                raise ImageError(f"Bildet er for stort ({width} × {height} piksler). "
                                 f"Gjør det mindre enn {MAX_PIXELS // 1_000_000} megapiksler.")
            source_mode = im.mode
            icc = im.info.get("icc_profile")
            if im.format == "JPEG":
                # Lets the decoder skip detail that is scaled away anyway: less memory for big photos.
                im.draft("RGB", (MAX_SIDE, MAX_SIDE))
            im.seek(0)  # an animated GIF or WebP: its first frame
            im = ImageOps.exif_transpose(im)  # loads it, and turns it the right way up
    except ImageError:
        raise
    except Image.DecompressionBombError:  # Pillow's own limit, far above MAX_PIXELS, hit while opening
        raise ImageError(f"Bildet er for stort. Gjør det mindre enn {MAX_PIXELS // 1_000_000} megapiksler.") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError):
        raise ImageError(NOT_AN_IMAGE) from None

    transparent = _has_transparency(im)
    im = im.convert("RGBA" if transparent else "RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    im.info = {}  # no EXIF, XMP or comments in what is saved
    # The colour profile (e.g. Display P3 from an iPhone) is kept: without it the colours shift. Only an RGB one,
    # which still describes the converted pixels.
    options = {"icc_profile": icc} if icc and source_mode in ("RGB", "RGBA") else {}
    if transparent:
        fmt, kind, options = ImageFormat(".png", "PNG"), "PNG", {**options, "optimize": True}
    else:
        fmt, kind = ImageFormat(".jpg", "JPEG"), "JPEG"
        options.update(quality=JPEG_QUALITY, optimize=True, progressive=True)

    fd, out = tempfile.mkstemp(dir=path.parent, prefix=".convert-")
    try:
        with os.fdopen(fd, "wb") as f:
            im.save(f, kind, **options)
        os.replace(out, path)
    finally:
        Path(out).unlink(missing_ok=True)
    return ImageFormat(fmt.ext, f"{fmt.label}, {im.width} × {im.height}")
