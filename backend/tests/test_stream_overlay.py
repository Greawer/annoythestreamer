import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bson import ObjectId
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
from flask import Flask
from memory_db import isolate_routes_collections
import routes
import stream_overlay


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def frame_image():
    """200x100 transparent frame: one bordered box with an enclosed transparent window."""
    frame = Image.new('RGBA', (200, 100), (0, 0, 0, 0))
    draw = ImageDraw.Draw(frame)
    draw.rectangle((20, 20, 120, 80), fill=(20, 20, 20, 255))
    draw.rectangle((30, 30, 110, 70), fill=(0, 0, 0, 0))
    draw.text((140, 40), 'hi', fill=(255, 255, 255, 255))  # white label text must stay
    return frame


class RenderTests(unittest.TestCase):
    def test_enclosed_windows_are_cut_and_the_outside_keeps_the_picture(self):
        base = Image.new('RGB', (400, 200), (200, 0, 0))
        out = Image.open(io.BytesIO(stream_overlay.render_overlay(png(base), png(frame_image()))))
        self.assertEqual(out.size, (200, 100))
        self.assertEqual(out.getpixel((70, 50))[3], 0)  # inside the window: transparent
        self.assertEqual(out.getpixel((5, 5)), (200, 0, 0, 255))  # outside the frame: picture
        self.assertEqual(out.getpixel((25, 25)), (20, 20, 20, 255))  # the border itself
        self.assertEqual(stream_overlay.box_mask(frame_image()).sum(), 81 * 41)

    def test_without_a_frame_the_whole_picture_is_used(self):
        base = Image.new('RGB', (64, 32), (1, 2, 3))
        out = Image.open(io.BytesIO(stream_overlay.render_overlay(png(base))))
        self.assertEqual(out.size, (64, 32))
        self.assertEqual(out.getpixel((10, 10)), (1, 2, 3, 255))


class OverlayRouteTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        for name, value in (('OVERLAY_DIR', str(self.dir)), ('OVERLAY_BASE_DIR', str(self.dir / 'base'))):
            patcher = patch.object(routes, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(routes, 'get_admin_user', return_value={'username': 'admin'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = Flask(__name__)
        self.app.secret_key = 'test'
        routes.registerroutes(self.app, None)
        self.client = self.app.test_client()
        admin = {'username': 'admin', 'password_hash': 'x'}
        routes.colusers.insert_one(admin)
        with self.client.session_transaction() as session:
            session['user_id'] = str(admin['_id'])

    def add_frame(self, name='Overlay'):
        response = self.client.post('/admin/overlay-frames', data={
            'name': name, 'file': (io.BytesIO(png(frame_image())), 'f.png'),
        }, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['frame']

    def create(self, name, frame_id=None):
        data = {'name': name, 'base': (io.BytesIO(png(Image.new('RGB', (400, 200), 'red'))), 'b.png')}
        if frame_id:
            data['frame_id'] = frame_id
        return self.client.post('/admin/overlays', data=data, content_type='multipart/form-data')

    def test_frames_are_managed_on_their_own_and_shared_by_overlays(self):
        frame = self.add_frame()
        self.assertTrue((self.dir / 'overlay-no-bg.png').exists())
        first = self.create('Silent Hill f', frame['id'])
        self.assertEqual(first.status_code, 200, first.get_json())
        first = first.get_json()['overlay']
        self.assertEqual(first['frame_name'], 'Overlay')
        self.assertTrue((self.dir / 'base' / 'silent-hill-f.png').exists())
        self.assertTrue((self.dir / 'silent-hill-f.png').exists())
        second = self.create('Coffin', frame['id']).get_json()['overlay']
        listing = self.client.get('/admin/overlays').get_json()
        self.assertEqual(listing['frames'][0]['used_by'], 2)

        self.assertEqual(self.client.delete(f"/admin/overlay-frames/{frame['id']}").status_code, 409)
        self.client.delete(f"/admin/overlays/{first['id']}")
        self.client.delete(f"/admin/overlays/{second['id']}")
        self.assertTrue((self.dir / 'overlay-no-bg.png').exists())  # deleting overlays keeps the frame
        self.assertFalse((self.dir / 'silent-hill-f.png').exists())
        self.assertEqual(self.client.delete(f"/admin/overlay-frames/{frame['id']}").status_code, 200)
        self.assertFalse((self.dir / 'overlay-no-bg.png').exists())

    def test_select_and_hide_on_stream(self):
        overlay = self.create('Plain').get_json()['overlay']
        self.assertIsNone(overlay['frame_id'])
        self.assertIsNone(self.client.get('/stream-overlay/active').get_json()['overlay'])
        self.assertEqual(self.client.put('/admin/overlays/active', json={'id': overlay['id']}).status_code, 200)
        active = self.client.get('/stream-overlay/active').get_json()['overlay']
        self.assertRegex(active['rendered_url'], r'^/img/overlay/plain\.png\?v=\d+$')
        self.client.delete(f"/admin/overlays/{overlay['id']}")
        self.assertIsNone(self.client.get('/stream-overlay/active').get_json()['overlay'])

    def test_rename(self):
        frame = self.add_frame('Old')
        overlay = self.create('A', frame['id']).get_json()['overlay']
        self.create('B')
        self.assertEqual(self.client.patch(f"/admin/overlay-frames/{frame['id']}", json={'name': 'Normal'}).status_code, 200)
        self.assertEqual(self.client.patch(f"/admin/overlays/{overlay['id']}/name", json={'name': 'B'}).status_code, 409)
        self.assertEqual(self.client.patch(f"/admin/overlays/{overlay['id']}/name", json={'name': 'C'}).status_code, 200)
        listed = self.client.get('/admin/overlays').get_json()
        self.assertEqual([o['name'] for o in listed['overlays']], ['B', 'C'])
        self.assertEqual(listed['overlays'][1]['frame_name'], 'Normal')
        self.assertTrue((self.dir / 'normal-no-bg.png').exists())
        self.assertFalse((self.dir / 'old-no-bg.png').exists())
        self.assertTrue((self.dir / 'c.png').exists() and (self.dir / 'base' / 'c.png').exists())
        self.assertFalse((self.dir / 'a.png').exists() or (self.dir / 'base' / 'a.png').exists())
        self.assertRegex(listed['overlays'][1]['rendered_url'], r'^/img/overlay/c\.png\?v=')

    def test_bad_requests(self):
        self.create('Dup')
        self.assertEqual(self.create('Dup').status_code, 409)
        self.add_frame('F')
        self.assertEqual(self.client.post('/admin/overlay-frames', data={
            'name': 'F', 'file': (io.BytesIO(png(frame_image())), 'f.png')}, content_type='multipart/form-data').status_code, 409)
        bad = self.client.post('/admin/overlays', data={
            'name': 'Bad', 'base': (io.BytesIO(b'not an image'), 'b.png'),
        }, content_type='multipart/form-data')
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.create('Missing frame', str(ObjectId())).status_code, 404)

if __name__ == '__main__':
    unittest.main()
