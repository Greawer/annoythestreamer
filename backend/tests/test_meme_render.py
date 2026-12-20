import io
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import imagememe_files
import meme_render


def _png(size=(320, 240), color=(40, 90, 160)):
    output = io.BytesIO()
    Image.new('RGB', size, color).save(output, format='PNG')
    return output.getvalue()


def _gif(frame_count=6, duration=70, size=(160, 120)):
    frames = [Image.new('RGB', size, (index * 30, 60, 255 - index * 30)) for index in range(frame_count)]
    output = io.BytesIO()
    frames[0].save(output, format='GIF', save_all=True, append_images=frames[1:], duration=duration, loop=0)
    return output.getvalue()


class MemeFontTests(unittest.TestCase):
    def test_fonts_are_bundled_with_licences(self):
        for name in (
            meme_render.FILL_FONT,
            meme_render.OUTLINE_FONT,
            meme_render.FALLBACK_FONT,
            'OFL.txt',
            'DejaVu-LICENSE.txt',
            'README.md',
        ):
            self.assertTrue((meme_render.FONT_DIR / name).is_file(), name)

    def test_polish_letters_use_the_meme_font(self):
        codepoints = meme_render._fonts().codepoints
        for character in 'ĄĆĘŁŃÓŚŹŻąćęłńóśźż':
            self.assertIn(ord(character), codepoints, character)

    def test_outline_font_has_the_same_glyphs_and_advances(self):
        from fontTools.ttLib import TTFont
        fill = TTFont(str(meme_render.FONT_DIR / meme_render.FILL_FONT))
        outline = TTFont(str(meme_render.FONT_DIR / meme_render.OUTLINE_FONT))
        self.assertEqual(fill.getBestCmap(), outline.getBestCmap())
        for name in fill.getGlyphOrder():
            self.assertEqual(fill['hmtx'][name][0], outline['hmtx'][name][0], name)


class MemeLayoutTests(unittest.TestCase):
    def test_kerning_is_applied_to_pairs(self):
        fonts = meme_render._fonts()
        pair = meme_render._advances(fonts, 'AV', 0)[0]
        alone = meme_render._advances(fonts, 'A', 0)[0]
        self.assertLess(pair, alone)

    def test_long_words_wrap_anywhere(self):
        fonts = meme_render._fonts()
        lines = meme_render._wrap(fonts, 'W' * 60, 0, 700)
        self.assertGreater(len(lines), 1)
        self.assertEqual(''.join(lines), 'W' * 60)

    def test_leading_spaces_wrap_the_word_to_its_own_centred_line(self):
        fonts = meme_render._fonts()
        self.assertEqual(meme_render._wrap(fonts, ' ' * 60 + 'BARTENDER', 0, 2800), ['', 'BARTENDER'])

    def test_overflowing_trailing_spaces_hang_and_the_line_starts_at_the_left_edge(self):
        fonts = meme_render._fonts()
        glyphs = meme_render._layout(fonts, 'bartender' + ' ' * 60, '')
        self.assertEqual(glyphs[0][1], 2 * 8 * meme_render.SUPERSAMPLE)  # 2cqw padding

    def test_trailing_spaces_that_fit_still_count_for_centring(self):
        fonts = meme_render._fonts()
        plain = meme_render._layout(fonts, 'give me a drink', '')[0][1]
        padded = meme_render._layout(fonts, 'give me a drink' + ' ' * 8, '')[0][1]
        self.assertLess(padded, plain)

    def test_overlay_is_transparent_without_text_and_visible_with_it(self):
        empty = meme_render.render_overlay('', '')
        self.assertEqual(empty.size, (800, 600))
        self.assertIsNone(empty.getchannel('A').getbbox())
        overlay = meme_render.render_overlay('Zażółć gęślą jaźń', 'dół')
        self.assertIsNotNone(overlay.getchannel('A').getbbox())

    def test_text_outside_the_font_falls_back_instead_of_failing(self):
        overlay = meme_render.render_overlay('ПРИВЕТ', 'ΑΒΓ')
        self.assertIsNotNone(overlay.getchannel('A').getbbox())

    def test_shadow_does_not_wrap_around_the_canvas(self):
        overlay = meme_render.render_overlay('', 'a\nb\nc\nd\ne\nf\ng')
        top_rows = overlay.getchannel('A').crop((0, 0, 800, 40)).getbbox()
        self.assertIsNone(top_rows)


class FaceMemeTests(unittest.TestCase):
    def test_transparent_image_is_rendered_by_the_server(self):
        content = imagememe_files.render_facememe_transparent('Top', 'Dół')
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual((image.format, image.size, image.mode), ('PNG', (800, 600), 'RGBA'))
        self.assertEqual(imagememe_files.encode_facememe_archive(content), content)


class MemeRenderTests(unittest.TestCase):
    def test_still_image_renders_an_800_by_600_png(self):
        content, extension = meme_render.render_archive(_png(), 'TOP', 'bottom')
        self.assertEqual(extension, 'png')
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual((image.format, image.size), ('PNG', (800, 600)))
        plain, _ = meme_render.render_archive(_png(), '', '')
        self.assertNotEqual(content, plain)

    def test_animated_gif_stays_animated_with_its_timing(self):
        content, extension = meme_render.render_archive(_gif(frame_count=6, duration=70), 'GIF', 'ŻÓŁW')
        self.assertEqual(extension, 'gif')
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual((image.format, image.size, image.n_frames), ('GIF', (800, 600), 6))
            self.assertEqual(image.info.get('loop'), 0)
            self.assertEqual(image.info.get('duration'), 70)

    def test_text_is_on_every_gif_frame(self):
        content, _ = meme_render.render_archive(_gif(frame_count=4), 'HELLO', '')
        with Image.open(io.BytesIO(content)) as image:
            for index in range(image.n_frames):
                image.seek(index)
                white = image.convert('RGB').crop((0, 0, 800, 120)).getextrema()
                self.assertEqual(white[0][1], 255, index)

    def test_very_long_animations_are_thinned_but_keep_their_length(self):
        source = _gif(frame_count=300, duration=40, size=(80, 60))
        content, _ = meme_render.render_archive(source, 'x', 'y')
        with Image.open(io.BytesIO(content)) as image:
            self.assertLessEqual(image.n_frames, meme_render.MAX_FRAMES)
            total = 0
            for index in range(image.n_frames):
                image.seek(index)
                total += image.info['duration']
            self.assertEqual(total, 300 * 40)

    def test_broken_input_raises_a_render_error(self):
        with self.assertRaises(meme_render.MemeRenderError):
            meme_render.render_archive(b'not an image', 'a', 'b')


class ImageMemeFilesGifTests(unittest.TestCase):
    def test_animated_upload_is_kept_as_a_gif_base(self):
        with tempfile.TemporaryDirectory() as public_dir:
            gif = _gif()
            import base64
            data_uri = 'data:image/gif;base64,' + base64.b64encode(gif).decode()
            request_id = '12345678-1234-5678-1234-567812345678'
            prepared = imagememe_files.prepare_imagememe_image(data_uri, request_id, public_dir)
            self.assertEqual((prepared.extension, prepared.mimetype), ('gif', 'image/gif'))
            self.assertTrue(prepared.active_url.endswith('.gif'))
            with Image.open(io.BytesIO(prepared.content)) as image:
                self.assertEqual((image.size, image.n_frames), ((800, 600), 6))
            self.assertTrue(imagememe_files.create_active_imagememe_image(prepared, request_id, public_dir))
            base = Path(public_dir) / 'img/meme/imagememe/base' / f'{request_id.replace("-", "")}.gif'
            self.assertTrue(base.is_file())
            self.assertTrue(imagememe_files.is_managed_active_imagememe_image(prepared.active_url, request_id))
            imagememe_files.remove_active_imagememe_image(request_id, public_dir)
            self.assertFalse(base.exists())

    def test_still_upload_is_still_a_jpeg_base(self):
        with tempfile.TemporaryDirectory() as public_dir:
            import base64
            data_uri = 'data:image/png;base64,' + base64.b64encode(_png()).decode()
            prepared = imagememe_files.prepare_imagememe_image(
                data_uri, '12345678-1234-5678-1234-567812345678', public_dir,
            )
            self.assertEqual((prepared.extension, prepared.mimetype), ('jpg', 'image/jpeg'))
            self.assertTrue(prepared.active_url.endswith('.jpg'))

    def test_gif_archive_is_validated_and_kept_byte_for_byte(self):
        content, _ = meme_render.render_archive(_gif(), 'a', 'b')
        self.assertEqual(imagememe_files.encode_imagememe_archive(content), content)
        small = _gif(size=(100, 100))
        with self.assertRaises(ValueError):
            imagememe_files.encode_imagememe_archive(small)

    def test_gif_archive_gets_a_still_thumbnail(self):
        content, _ = meme_render.render_archive(_gif(), 'a', 'b')
        with tempfile.TemporaryDirectory() as archive_dir:
            name = '2026-12-19T10_00_00.000_o0123456789abcdef01234567.gif'
            self.assertTrue(imagememe_files.store_archive_thumbnail(content, archive_dir, name))
            thumbnail = Path(archive_dir) / 'thumbnail' / '2026-12-19T10_00_00.000_o0123456789abcdef01234567.webp'
            with Image.open(thumbnail) as image:
                self.assertEqual((image.format, image.size), ('WEBP', (320, 240)))

    def test_gif_archive_filename_is_accepted(self):
        content, _ = meme_render.render_archive(_gif(), 'a', 'b')
        with tempfile.TemporaryDirectory() as archive_dir:
            name = '2026-12-19T10_00_00.000_o0123456789abcdef01234567.gif'
            archive_id = 'a' * 64
            self.assertTrue(imagememe_files.store_imagememe_archive_image(content, archive_id, archive_dir, filename=name))
            self.assertTrue((Path(archive_dir) / name).is_file())


if __name__ == '__main__':
    unittest.main()
