"""Image helpers: fix rotation, strip junk, make thumbnails."""
import io

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 80_000_000  # big enough for phone cameras, small enough to dodge decompression bombs


def normalize_jpeg(data: bytes, max_side: int = 4096, quality: int = 88) -> bytes:
    """Apply EXIF rotation, cap the size, re-encode as JPEG (also drops GPS and other EXIF)."""
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    im.thumbnail((max_side, max_side))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def make_thumb(data: bytes, side: int = 360) -> bytes:
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((side, side))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=75)
    return out.getvalue()


def clean_signature(data: bytes, max_side: int = 1200) -> bytes:
    """A drawn signature: any image in, small RGBA PNG out (transparent strokes stay transparent)."""
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.mode not in ("RGBA", "LA", "RGB", "L"):
        im = im.convert("RGBA")
    im.thumbnail((max_side, max_side))
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()
