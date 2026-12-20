"""Stream overlay rendering: a background picture, optionally framed by a
"-no-bg" PNG whose enclosed transparent boxes are cut out of the picture."""
import io

import numpy as np
from PIL import Image, ImageOps

# The frame's windows are transparent areas enclosed by the frame. The
# transparent area that reaches the image edge is the background around it.
TRANSPARENT_LEVEL = 128


def box_mask(frame):
    """Boolean mask of the frame's enclosed transparent windows (to cut out of the picture)."""
    alpha = np.asarray(frame.convert('RGBA'))[..., 3]
    clear = alpha < TRANSPARENT_LEVEL
    outside = np.zeros_like(clear)
    outside[0, :], outside[-1, :], outside[:, 0], outside[:, -1] = clear[0, :], clear[-1, :], clear[:, 0], clear[:, -1]
    while True:  # grow the edge-connected transparent area until it stops changing
        grown = outside.copy()
        grown[1:, :] |= outside[:-1, :]
        grown[:-1, :] |= outside[1:, :]
        grown[:, 1:] |= grown[:, :-1]
        grown[:, :-1] |= grown[:, 1:]
        grown &= clear
        if (grown == outside).all():
            return clear & ~outside
        outside = grown


def render_overlay(base_bytes, frame_bytes=None):
    """Return PNG bytes of the rendered overlay."""
    with Image.open(io.BytesIO(base_bytes)) as source:
        base = ImageOps.exif_transpose(source).convert('RGBA')
    if frame_bytes is not None:
        with Image.open(io.BytesIO(frame_bytes)) as source:
            frame = source.convert('RGBA')
        base = ImageOps.fit(base, frame.size, Image.Resampling.LANCZOS)
        out = Image.alpha_composite(base, frame)
        pixels = np.array(out)
        pixels[box_mask(frame), 3] = 0  # cut the windows out of the picture
        out = Image.fromarray(pixels, 'RGBA')
    else:
        out = base
    buffer = io.BytesIO()
    out.save(buffer, 'PNG', optimize=True)
    return buffer.getvalue()


def normalize_png(data):
    """Validate an uploaded image and return it as PNG bytes."""
    with Image.open(io.BytesIO(data)) as source:
        source.load()
        image = ImageOps.exif_transpose(source)
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
    return buffer.getvalue()
