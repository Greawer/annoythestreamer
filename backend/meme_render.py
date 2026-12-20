"""Server-side Image Meme renderer.

Draws the Image Meme caption (top and bottom text) onto a still or animated
base image, so the live page, previews and the archive all show the same text.

The text uses the two self-hosted fonts in ``public/fonts``:

* ``AntonMeme-Regular.ttf``  - the white fill
* ``AntonMeme-Outline.ttf``  - a baked black outline of the same glyphs,
  drawn underneath the fill (and used for the drop shadow)

The browser draws the very same two fonts as two stacked text layers
(``components/meme-overlay-text.tsx``), so neither side depends on
``-webkit-text-stroke`` or on a locally installed Impact.  Layout follows the
CSS in that component: 8cqw text, 0.25cqw letter spacing, line-height 1.1,
2cqw padding, ``pre-wrap`` and ``overflow-wrap: anywhere``.

Characters the Anton fonts do not contain fall back to DejaVu Sans Bold, which
the browser loads as the same fallback web font.
"""
import io
import math
import os
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageSequence

MEME_SIZE = (800, 600)
SUPERSAMPLE = 4
MAX_FRAMES = 120
MAX_GIF_BYTES = 7 * 1024 * 1024 + 512 * 1024
MAX_SOURCE_PIXELS = 40_000_000

FONT_DIR = Path(
    os.environ.get('ATS_MEME_FONT_DIR')
    or Path(__file__).resolve().parent.parent / 'public' / 'fonts'
)
FILL_FONT = 'AntonMeme-Regular.ttf'
OUTLINE_FONT = 'AntonMeme-Outline.ttf'
FALLBACK_FONT = 'DejaVuSans-Bold.ttf'

SHADOW_COPIES = 2          # the CSS stacks two identical text-shadows
SHADOW_SIGMA_CQW = 0.5     # text-shadow: 0.5cqw 0.5cqw 1cqw (blur radius 1cqw = sigma 0.5cqw)
SHADOW_OFFSET_CQW = 0.5


class MemeRenderError(ValueError):
    pass


class _Metrics:
    """Exact (unhinted) advances and GPOS pair kerning, like the browser uses."""

    def __init__(self, path):
        font = TTFont(str(path))
        self.units = font['head'].unitsPerEm
        self.cmap = font.getBestCmap()
        self.advances = {name: metrics[0] for name, metrics in font['hmtx'].metrics.items()}
        self.lookups = self._kerning_lookups(font)
        self._pair_cache = {}

    @staticmethod
    def _kerning_lookups(font):
        if 'GPOS' not in font:
            return []
        gpos = font['GPOS'].table
        if not gpos.FeatureList or not gpos.LookupList:
            return []
        indexes = sorted({
            index
            for record in gpos.FeatureList.FeatureRecord if record.FeatureTag == 'kern'
            for index in record.Feature.LookupListIndex
        })
        lookups = []
        for index in indexes:
            lookup = gpos.LookupList.Lookup[index]
            subtables = []
            for subtable in lookup.SubTable:
                if lookup.LookupType == 9:
                    subtable = subtable.ExtSubTable
                if getattr(subtable, 'LookupType', 2) == 2 or hasattr(subtable, 'Coverage'):
                    if hasattr(subtable, 'PairSet') or hasattr(subtable, 'Class1Record'):
                        subtables.append(subtable)
            lookups.append(subtables)
        return lookups

    def glyph(self, character):
        return self.cmap.get(ord(character))

    def advance(self, character):
        name = self.glyph(character)
        return self.advances.get(name, 0) if name else 0

    def kerning(self, left, right):
        key = (left, right)
        if key in self._pair_cache:
            return self._pair_cache[key]
        first, second = self.glyph(left), self.glyph(right)
        total = 0
        if first and second:
            for subtables in self.lookups:
                for subtable in subtables:
                    if first not in subtable.Coverage.glyphs:
                        continue
                    value = None
                    if subtable.Format == 1:
                        index = subtable.Coverage.glyphs.index(first)
                        for record in subtable.PairSet[index].PairValueRecord:
                            if record.SecondGlyph == second:
                                value = record.Value1
                                break
                    else:
                        class1 = subtable.ClassDef1.classDefs.get(first, 0)
                        class2 = subtable.ClassDef2.classDefs.get(second, 0)
                        value = subtable.Class1Record[class1].Class2Record[class2].Value1
                        if value is not None and not getattr(value, 'XAdvance', 0):
                            value = None
                    if value is not None:
                        total += getattr(value, 'XAdvance', 0) or 0
                        break
        self._pair_cache[key] = total
        return total


class _Fonts:
    def __init__(self):
        cqw = MEME_SIZE[0] / 100.0
        size = round(8 * cqw * SUPERSAMPLE)
        try:
            self.fill = ImageFont.truetype(str(FONT_DIR / FILL_FONT), size)
            self.outline = ImageFont.truetype(str(FONT_DIR / OUTLINE_FONT), size)
            self.fallback = ImageFont.truetype(str(FONT_DIR / FALLBACK_FONT), size)
            self.metrics = _Metrics(FONT_DIR / FILL_FONT)
            self.fallback_metrics = _Metrics(FONT_DIR / FALLBACK_FONT)
            self.codepoints = set(self.metrics.cmap)
        except (OSError, KeyError) as error:
            raise MemeRenderError('The meme fonts could not be loaded') from error
        self.size = size
        self.ascent, self.descent = self.fill.getmetrics()

    def layout_face(self, character):
        return self.fill if ord(character) in self.codepoints else self.fallback

    def metrics_for(self, character):
        return self.metrics if ord(character) in self.codepoints else self.fallback_metrics

    def draw_face(self, character, layer):
        if ord(character) not in self.codepoints:
            return self.fallback
        return self.fill if layer == 'fill' else self.outline


@lru_cache(maxsize=1)
def _fonts():
    return _Fonts()


def _advances(fonts, text, spacing):
    advances = []
    for index, character in enumerate(text):
        metrics = fonts.metrics_for(character)
        units = metrics.advance(character)
        if index + 1 < len(text) and fonts.metrics_for(text[index + 1]) is metrics:
            units += metrics.kerning(character, text[index + 1])
        advances.append(units * fonts.size / metrics.units + spacing)
    return advances


def _wrap(fonts, text, spacing, max_width):
    """Greedy wrap like ``white-space: pre-wrap; overflow-wrap: anywhere``."""
    lines = []
    for hard_line in text.split('\n'):
        current = ''
        current_width = 0.0
        tokens, buffer = [], ''
        for character in hard_line:
            if buffer and (character == ' ') != (buffer[0] == ' '):
                tokens.append(buffer)
                buffer = ''
            buffer += character
        if buffer:
            tokens.append(buffer)
        for token in tokens:
            token_width = sum(_advances(fonts, token, spacing))
            if token[0] == ' ':
                current += token  # trailing spaces hang and stay on the line
                current_width += token_width
                continue
            if current_width + token_width <= max_width:
                current += token
                current_width += token_width
                continue
            if current:
                # Wrap before the word. Spaces already on the line hang there, so a
                # long run of leading spaces leaves an empty line, like Chrome.
                lines.append(current.rstrip(' '))
                current, current_width = '', 0.0
            if token_width > max_width:
                piece, piece_width = '', 0.0
                for character, advance in zip(token, _advances(fonts, token, spacing)):
                    if piece_width + advance > max_width and piece:
                        lines.append(piece)
                        piece, piece_width = '', 0.0
                    piece += character
                    piece_width += advance
                current, current_width = piece, piece_width
            else:
                current, current_width = token, token_width
        lines.append(current)
    return lines


def _baseline(fonts, line_top, line_height):
    """Baseline (supersampled px) of a line box, snapped to whole CSS pixels like Chrome.

    Chrome rounds the font's ascent and descent to whole pixels, centres the
    glyph box in the line-height and floors the resulting baseline.
    """
    ascent = round(fonts.ascent / SUPERSAMPLE)
    descent = round(fonts.descent / SUPERSAMPLE)
    css_top = line_top / SUPERSAMPLE
    css_height = line_height / SUPERSAMPLE
    return math.floor(css_top + (css_height - (ascent + descent)) / 2 + ascent) * SUPERSAMPLE


def _layout(fonts, top_text, bottom_text):
    """Return glyph positions as (character, x, baseline) in supersampled pixels."""
    width, height = MEME_SIZE
    cqw = width / 100.0
    font_size = 8 * cqw
    spacing = 0.25 * cqw * SUPERSAMPLE
    line_height = font_size * 1.1 * SUPERSAMPLE
    padding = 2 * cqw * SUPERSAMPLE
    content_width = width * SUPERSAMPLE - 2 * padding
    glyphs = []

    def block(text, position):
        lines = []
        for part in text.upper().split('\n'):
            lines.extend(_wrap(fonts, part or '\u00a0', spacing, content_width))
        count = len(lines)
        box_height = count * line_height + 2 * padding
        if position == 'top':
            y0 = 0
        else:
            y0 = height * SUPERSAMPLE - box_height + max(0, count - 3) * line_height
        for index, line in enumerate(lines):
            advances = _advances(fonts, line, spacing)
            # Trailing spaces that fit count towards centring; ones that overflow hang
            # and the line then starts at the left edge, like Chrome.
            x = padding + (content_width - min(sum(advances), content_width)) / 2
            baseline = _baseline(fonts, y0 + padding + index * line_height, line_height)
            for character, advance in zip(line, advances):
                if character != ' ':
                    glyphs.append((character, x, baseline))
                x += advance

    if top_text:
        block(top_text, 'top')
    if bottom_text:
        block(bottom_text, 'bottom')
    return glyphs


def _glyph_mask(fonts, glyphs, layer):
    width, height = MEME_SIZE
    mask = Image.new('L', (width * SUPERSAMPLE, height * SUPERSAMPLE), 0)
    draw = ImageDraw.Draw(mask)
    for character, x, baseline in glyphs:
        draw.text((x, baseline), character, font=fonts.draw_face(character, layer), fill=255, anchor='ls')
    return mask


def render_overlay(top_text, bottom_text):
    """Return the caption as an 800 x 600 RGBA layer (transparent where there is no text)."""
    top_text = top_text if isinstance(top_text, str) else ''
    bottom_text = bottom_text if isinstance(bottom_text, str) else ''
    width, height = MEME_SIZE
    transparent = Image.new('RGBA', MEME_SIZE, (0, 0, 0, 0))
    if not top_text and not bottom_text:
        return transparent
    fonts = _fonts()
    glyphs = _layout(fonts, top_text, bottom_text)
    if not glyphs:
        return transparent
    fill = _glyph_mask(fonts, glyphs, 'fill')
    outline = _glyph_mask(fonts, glyphs, 'outline')
    bounds = outline.getbbox() or fill.getbbox()
    if bounds is None:
        return transparent
    cqw = width / 100.0
    margin = int(24 * SUPERSAMPLE)
    box = (
        max(0, bounds[0] - margin), max(0, bounds[1] - margin),
        min(fill.width, bounds[2] + margin), min(fill.height, bounds[3] + margin),
    )
    fill_crop = fill.crop(box)
    outline_crop = outline.crop(box)
    offset = round(SHADOW_OFFSET_CQW * cqw * SUPERSAMPLE)
    shifted = Image.new('L', outline_crop.size, 0)
    shifted.paste(outline_crop, (offset, offset))  # clipped shift; ImageChops.offset would wrap around
    shadow = shifted.filter(ImageFilter.GaussianBlur(SHADOW_SIGMA_CQW * cqw * SUPERSAMPLE))
    layer = Image.new('RGBA', fill_crop.size, (0, 0, 0, 0))
    shadow_layer = Image.merge('RGBA', (Image.new('L', fill_crop.size, 0),) * 3 + (shadow,))
    for _ in range(SHADOW_COPIES):
        layer = Image.alpha_composite(layer, shadow_layer)
    layer.paste((0, 0, 0, 255), mask=outline_crop)
    layer.paste((255, 255, 255, 255), mask=fill_crop)
    full = Image.new('RGBA', (width * SUPERSAMPLE, height * SUPERSAMPLE), (0, 0, 0, 0))
    full.paste(layer, box[:2])
    return full.resize(MEME_SIZE, Image.Resampling.BOX)


def _fit_frame(frame):
    rgba = frame.convert('RGBA')
    if rgba.size != MEME_SIZE:
        rgba = rgba.resize(MEME_SIZE, Image.Resampling.LANCZOS)
    background = Image.new('RGBA', MEME_SIZE, (0, 0, 0, 255))
    background.alpha_composite(rgba)
    return background


def _iter_frames(content):
    """Yield ``(rgba_frame_800x600, duration_ms)`` one frame at a time.

    A still image yields a single frame with ``duration_ms`` of ``None``.
    Animations longer than ``MAX_FRAMES`` are thinned, adding the dropped
    frames' delays to the frame that is kept.
    """
    try:
        with Image.open(io.BytesIO(content)) as source:
            width, height = source.size
            if width <= 0 or height <= 0 or width * height > MAX_SOURCE_PIXELS:
                raise MemeRenderError('The image dimensions are too large')
            frame_count = getattr(source, 'n_frames', 1)
            if frame_count < 2:
                source.load()
                yield _fit_frame(ImageOps.exif_transpose(source)), None
                return
            step = max(1, math.ceil(frame_count / MAX_FRAMES))
            kept, kept_duration = None, 0
            for index, frame in enumerate(ImageSequence.Iterator(source)):
                delay = frame.info.get('duration', 100) or 0
                delay = delay if delay > 10 else 100  # browsers play 0-10 ms GIF delays at 100 ms
                if index % step == 0:
                    if kept is not None:
                        yield kept, kept_duration
                    kept, kept_duration = _fit_frame(frame), delay
                else:
                    kept_duration += delay
            if kept is not None:
                yield kept, kept_duration
    except MemeRenderError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise MemeRenderError('The image could not be decoded') from error


def is_animated(content):
    try:
        with Image.open(io.BytesIO(content)) as source:
            return getattr(source, 'n_frames', 1) > 1
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return False


def _quantize(frame):
    return frame.convert('RGB').quantize(colors=256, method=Image.Quantize.MEDIANCUT)


def encode_gif(palette_frames, durations):
    """Encode palette frames as a looping GIF, dropping every second frame until it fits."""
    frames = list(palette_frames)
    durations = list(durations)
    while True:
        output = io.BytesIO()
        frames[0].save(
            output,
            format='GIF',
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=0,
            optimize=False,
            disposal=1,
        )
        data = output.getvalue()
        if len(data) <= MAX_GIF_BYTES or len(frames) <= 2:
            return data
        durations = [
            durations[index] + (durations[index + 1] if index + 1 < len(durations) else 0)
            for index in range(0, len(durations), 2)
        ]
        frames = frames[::2]


def normalize_animated_base(content):
    """Return an 800 x 600 looping GIF of an animated source, or None for stills."""
    if not is_animated(content):
        return None
    frames, durations = [], []
    for frame, duration in _iter_frames(content):
        frames.append(_quantize(frame))
        durations.append(duration)
    if not frames:
        return None
    return encode_gif(frames, durations)


def render_archive(content, top_text, bottom_text):
    """Render a finished meme: ``(bytes, 'png')`` for stills, ``(bytes, 'gif')`` for animations."""
    overlay = render_overlay(top_text, bottom_text)
    frames, durations = [], []
    for frame, duration in _iter_frames(content):
        composed = Image.alpha_composite(frame, overlay)
        if duration is None:
            output = io.BytesIO()
            composed.convert('RGB').save(output, format='PNG')
            return output.getvalue(), 'png'
        frames.append(_quantize(composed))
        durations.append(duration)
    if not frames:
        raise MemeRenderError('The image has no frames')
    return encode_gif(frames, durations), 'gif'
