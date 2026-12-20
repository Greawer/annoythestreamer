import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
from memory_db import isolate_routes_collections
import routes


class PublicAssetRouteTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        self.app = Flask(__name__, static_folder=None)
        routes.registerroutes(self.app, None)
        self.client = self.app.test_client()
        self.public_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.public_dir.cleanup)
        self.emoji_path = Path(self.public_dir.name) / 'img' / 'emoji'
        self.emoji_path.mkdir(parents=True)
        (self.emoji_path / 'sample.png').write_bytes(b'png emoji')
        (self.emoji_path / 'sample.jpg').write_bytes(b'jpg emoji')
        (self.emoji_path / 'not-an-emoji.txt').write_text('ignored')
        self.emoji_dir_patch = patch.object(routes, 'EMOJIDIR', str(self.emoji_path))
        self.emoji_dir_patch.start()
        self.addCleanup(self.emoji_dir_patch.stop)
        self.public_dir_patch = patch.object(routes, 'PUBLIC_DIR', self.public_dir.name)
        self.public_dir_patch.start()
        self.addCleanup(self.public_dir_patch.stop)
        self.soundboard_path = Path(self.public_dir.name) / 'sounds' / 'soundboard'
        self.soundboard_path.mkdir(parents=True)

    def test_emoji_api_lists_and_resolves_public_assets(self):
        response = self.client.get('/api/list-emojis')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.get_json()), {'sample'})

        public_assets = self.client.get('/public-emojis')
        self.assertEqual(public_assets.status_code, 200)
        listed = public_assets.get_json()
        self.assertEqual([item['name'] for item in listed], ['sample'])
        self.assertRegex(listed[0]['url'], r'^/img/emoji/sample\.jpg\?v=\d+$')

        response = self.client.get('/emoji/sample')
        self.assertRegex(response.get_json()['url'], r'^/img/emoji/sample\.jpg\?v=\d+$')

    def test_emoji_static_route_serves_shared_public_directory(self):
        with self.client.get('/img/emoji/sample.png') as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, b'png emoji')

    def test_tts_playback_urls_serve_generated_public_audio(self):
        tts_folder = Path(self.public_dir.name) / 'sounds' / 'tts'
        tts_folder.mkdir(parents=True)
        for extension, audio in (('mp3', b'legacy audio'), ('wav', b'piper audio')):
            with self.subTest(extension=extension):
                filename = f'generated_tts.{extension}'
                (tts_folder / filename).write_bytes(audio)
                with self.client.get(f'/sounds/tts/{filename}') as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.data, audio)

    def test_soundboard_listing_requires_login_and_static_route_uses_public_directory(self):
        sound_path = self.soundboard_path / 'sample.mp3'
        sound_path.write_bytes(b'test audio')
        with patch.object(routes, 'SOUNDDIR', str(self.soundboard_path)):
            with self.client.get('/soundboardlist') as listing:
                self.assertEqual(listing.status_code, 401)

        with self.client.get('/sounds/soundboard/sample.mp3') as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, b'test audio')

if __name__ == '__main__':
    unittest.main()
