import io
import os
import socket
import sys
import tempfile
import unittest
import uuid
import zipfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from flask import Flask
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import archive_gallery
import imagememe_files
import routes


class ImageUrlConnectionTests(unittest.TestCase):
    def test_prefers_ipv4_and_falls_back_to_ipv6(self):
        addresses = [
            (socket.AF_INET6, socket.SOCK_STREAM, 0, '', ('2001:4860:4860::8888', 80, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('8.8.8.8', 80)),
        ]
        for ipv4_fails in (False, True):
            with self.subTest(ipv4_fails=ipv4_fails):
                ipv4_socket, ipv6_socket = Mock(), Mock()
                if ipv4_fails:
                    ipv4_socket.connect.side_effect = OSError('unreachable')
                response = MagicMock(status=200)
                response.__enter__.return_value = response
                response.getheader.return_value = 'image/png'
                response.read.return_value = b'image'
                with (
                    patch.object(imagememe_files.socket, 'getaddrinfo', return_value=addresses),
                    patch.object(imagememe_files.socket, 'socket', side_effect=[ipv4_socket, ipv6_socket]) as sockets,
                    patch.object(imagememe_files.http.client.HTTPConnection, 'request',
                                 new=lambda connection, *args, **kwargs: connection.connect()),
                    patch.object(imagememe_files.http.client.HTTPConnection, 'getresponse', return_value=response),
                ):
                    result = imagememe_files._download_public_image('http://example.test/image.png')
                self.assertEqual(result, b'image')
                self.assertEqual(sockets.call_args_list[0].args[0], socket.AF_INET)
                self.assertEqual(sockets.call_count, 2 if ipv4_fails else 1)
                if ipv4_fails:
                    ipv6_socket.connect.assert_called_once_with(addresses[0][4])

    def test_rejects_mixed_public_and_private_addresses(self):
        addresses = [
            (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('8.8.8.8', 80)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, '', ('127.0.0.1', 80)),
        ]
        with (
            patch.object(imagememe_files.socket, 'getaddrinfo', return_value=addresses),
            patch.object(imagememe_files.socket, 'socket') as create_socket,
        ):
            with self.assertRaisesRegex(ValueError, 'only to public addresses'):
                imagememe_files._download_public_image('http://example.test/image.png')
        create_socket.assert_not_called()


class MemoryCursor(list):
    def limit(self, count):
        return self[:count]

    def sort(self, key, direction):
        super().sort(key=lambda document: document[key], reverse=direction < 0)
        return self


class MemoryCollection:
    def __init__(self, documents=()):
        self.documents = {doc['_id']: dict(doc) for doc in documents}

    def find(self, query, *_args):
        return MemoryCursor(
            doc for doc in self.documents.values()
            if all(doc.get(key) == value for key, value in query.items())
        )

    def find_one(self, query):
        return next(iter(self.find(query)), None)

    def delete_one(self, query):
        doc = self.find_one(query)
        if doc:
            del self.documents[doc['_id']]

    def update_one(self, query, update):
        doc = self.documents.get(query['_id'])
        if not doc or 'deletion_base_names' in doc:
            return SimpleNamespace(matched_count=0)
        doc.update(update['$set'])
        return SimpleNamespace(matched_count=1)


class ArchiveGalleryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / 'img' / 'meme' / 'imagememe' / 'archive'
        self.face = self.root / 'img' / 'meme' / 'facememe' / 'archive'
        self.base = self.root / 'img' / 'meme' / 'imagememe' / 'base'
        self.image.mkdir(parents=True)
        self.face.mkdir(parents=True)
        self.base.mkdir(parents=True)
        for directory in (self.image, self.face):
            for name in ('2026-01-02T03_04_05.000_face.png', '2025-01-02T03_04_05.000_face.png',
                         'b_face.png', 'a_face.png', 'ignored.png', '.gitkeep'):
                (directory / name).write_bytes(name.encode())
        os.symlink(self.root / 'outside.png', self.face / 'link_face.png')
        (self.root / 'outside.png').write_bytes(b'outside')
        patches = (
            patch.object(routes, 'PUBLIC_DIR', str(self.root)),
            patch.object(routes, 'IMAGEMEME_ARCHIVE_DIR', str(self.image)),
            patch.object(routes, 'IMAGEMEME_BASE_DIR', str(self.base)),
            patch.object(routes, 'FACEMEME_ARCHIVE_DIR', str(self.face)),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.app = Flask(__name__, static_folder=None)
        self.app.secret_key = 'test'
        routes.registerroutes(self.app, None)
        self.client = self.app.test_client()

    def test_listing_orders_dated_then_legacy_and_filters_variants_and_symlinks(self):
        self.assertEqual(archive_gallery.archive_files(self.face, 'facememe'), [
            '2026-01-02T03_04_05.000_face.png', '2025-01-02T03_04_05.000_face.png',
            'a_face.png', 'b_face.png',
        ])

    def test_images_listing_and_download_require_login_including_legacy_alias(self):
        for path in ('/archive/facememe/files',
                     '/archive/facememe/thumbnail/a_face.png',
                     '/img/meme/facememe/archive/a_face.png',
                     '/img/meme/normalmeme/archive/ignored.png',
                     '/static/img/meme/imagememe/archive/ignored.png'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
        response = self.client.get('/archive/facememe/download')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/?returnTo=%2Farchive')

    def test_jumpscare_preview_validates_authenticated_uploaded_image(self):
        image = io.BytesIO()
        Image.new('RGB', (32, 24), 'blue').save(image, format='PNG')
        content = image.getvalue()
        self.assertEqual(self.client.post(
            '/jumpscare/preview', data={'file': (io.BytesIO(content), 'archive.png')},
        ).status_code, 401)

        user = {'_id': routes.ObjectId()}
        with self.client.session_transaction() as session:
            session['user_id'] = str(user['_id'])
        with patch.object(routes, 'colusers', SimpleNamespace(find_one=lambda query: user)):
            response = self.client.post(
                '/jumpscare/preview', data={'file': (io.BytesIO(content), 'archive.png')},
            )
            invalid = self.client.post(
                '/jumpscare/preview', data={'file': (io.BytesIO(b'not an image'), 'archive.png')},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/png')
        self.assertEqual(response.data, content)
        self.assertEqual(invalid.status_code, 400)

    def test_authenticated_listing_image_and_download(self):
        user = {'_id': routes.ObjectId()}
        with self.client.session_transaction() as session:
            session['user_id'] = str(user['_id'])
        with patch.object(routes, 'colusers', SimpleNamespace(find_one=lambda query: user)), \
                patch.object(routes, 'colassetownership', SimpleNamespace(find_one=lambda query: query)), \
                patch.object(routes, 'has_permission', return_value=True):
            listing = self.client.get('/archive/facememe/files')
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(listing.json['files'], archive_gallery.archive_files(self.face, 'facememe'))
            with self.client.get('/img/meme/facememe/archive/a_face.png') as image:
                self.assertEqual(image.status_code, 200)
                self.assertEqual(image.data, b'a_face.png')
                self.assertEqual(image.headers['Cache-Control'], 'private, no-store')
            self.assertEqual(self.client.get('/img/meme/facememe/archive/link_face.png').status_code, 404)
            response = self.client.get('/archive/facememe/download')
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                self.assertEqual(archive.namelist(), listing.json['files'])
                self.assertEqual(archive.read('a_face.png'), b'a_face.png')
            self.assertEqual(self.client.get('/archive/unknown/files').status_code, 404)

    def test_thumbnail_generation_and_authenticated_access(self):
        source = io.BytesIO()
        Image.new('RGBA', (800, 600), (50, 100, 150, 128)).save(source, format='PNG')
        name = 'a_face.png'
        (self.face / 'thumbnail').mkdir()
        self.assertTrue(imagememe_files.store_archive_thumbnail(source.getvalue(), self.face, name))
        path = self.face / 'thumbnail' / 'a_face.webp'
        before = path.read_bytes()
        self.assertFalse(imagememe_files.store_archive_thumbnail(source.getvalue(), self.face, name))
        self.assertEqual(path.read_bytes(), before)
        with Image.open(path) as image:
            self.assertEqual((image.format, image.size), ('WEBP', (320, 240)))
            self.assertEqual(image.getpixel((0, 0))[3], 128)

        user = {'_id': routes.ObjectId()}
        with self.client.session_transaction() as session:
            session['user_id'] = str(user['_id'])
        with patch.object(routes, 'colusers', SimpleNamespace(find_one=lambda query: user)), \
                patch.object(routes, 'colassetownership', SimpleNamespace(find_one=lambda query: query)), \
                patch.object(routes, 'has_permission', return_value=True):
            with self.client.get('/archive/facememe/thumbnail/a_face.png') as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.mimetype, 'image/webp')
                self.assertEqual(response.data, before)
                self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
            self.assertEqual(self.client.get('/archive/facememe/thumbnail/ignored.png').status_code, 404)
            self.assertEqual(self.client.get('/archive/imagememe/thumbnail/missing.png').status_code, 404)
            self.assertEqual(self.client.get('/img/meme/facememe/archive/thumbnail/a_face.webp').status_code, 404)
        with self.client.session_transaction() as session:
            session.clear()
        self.assertEqual(self.client.get('/archive/facememe/thumbnail/a_face.png').status_code, 401)

    def test_entitlements_protect_lists_images_thumbnails_and_downloads_independently(self):
        user = {'_id': routes.ObjectId()}
        ownership = MemoryCollection()
        with self.client.session_transaction() as session:
            session['user_id'] = str(user['_id'])
        with patch.object(routes, 'colusers', SimpleNamespace(find_one=lambda query: user)), \
                patch.object(routes, 'colassetownership', ownership), \
                patch.object(routes, 'has_permission', return_value=False):
            for path in ('/archive/facememe/files', '/archive/facememe/thumbnail/a_face.png',
                         '/img/meme/facememe/archive/a_face.png',
                         '/img/meme/normalmeme/archive/ignored.png',
                         '/static/img/meme/imagememe/archive/ignored.png'):
                with self.subTest(path=path):
                    self.assertEqual(self.client.get(path).status_code, 403)
            self.assertEqual(self.client.get('/archive/facememe/download').location, '/archive')
            ownership.documents['face-access'] = {
                '_id': 'face-access', 'user_id': user['_id'],
                'asset_type': 'archive', 'asset_id': 'facememe_access',
            }
            self.assertEqual(self.client.get('/archive/facememe/files').status_code, 200)
            with self.client.get('/img/meme/facememe/archive/a_face.png') as image:
                self.assertEqual(image.status_code, 200)
            self.assertEqual(self.client.get('/archive/imagememe/files').status_code, 403)
            self.assertEqual(self.client.get('/archive/facememe/download').location, '/archive')
            ownership.documents['face-download'] = {
                '_id': 'face-download', 'user_id': user['_id'],
                'asset_type': 'archive', 'asset_id': 'facememe_download',
            }
            response = self.client.get('/archive/facememe/download')
            self.assertEqual(response.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                self.assertIn('a_face.png', archive.namelist())

    def test_thumbnail_conflicts_and_symlinks_are_not_overwritten(self):
        source = io.BytesIO()
        Image.new('RGB', (800, 600), (10, 20, 30)).save(source, format='PNG')
        imagememe_files.store_archive_thumbnail(source.getvalue(), self.image, 'ignored.png')
        path = self.image / 'thumbnail' / 'ignored.webp'
        before = path.read_bytes()
        other = io.BytesIO()
        Image.new('RGB', (800, 600), (20, 30, 40)).save(other, format='PNG')
        with self.assertRaises(ValueError):
            imagememe_files.store_archive_thumbnail(other.getvalue(), self.image, 'ignored.png')
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(ValueError):
            imagememe_files.store_archive_thumbnail(source.getvalue(), self.image, '../ignored.png')
        path.unlink()
        os.symlink(self.root / 'outside.png', path)
        with self.assertRaises(ValueError):
            imagememe_files.store_archive_thumbnail(source.getvalue(), self.image, 'ignored.png')
        self.assertEqual((self.root / 'outside.png').read_bytes(), b'outside')

    def test_file_open_rejects_traversal_and_symlinks(self):
        with self.assertRaises(ValueError):
            archive_gallery.open_archive_file(self.face, '../outside.png')
        with self.assertRaises(OSError):
            archive_gallery.open_archive_file(self.face, 'link_face.png')

    def _delete_test_context(self, archives, actions, admin=True):
        stack = ExitStack()
        self.addCleanup(stack.close)
        user = {'_id': routes.ObjectId()}
        stack.enter_context(patch.object(routes, 'colusers', SimpleNamespace(find_one=lambda query: user)))
        stack.enter_context(patch.object(routes, 'has_permission', return_value=admin))
        stack.enter_context(patch.object(routes, 'colmemearchives', archives))
        stack.enter_context(patch.object(routes, 'colimagememe', actions))
        stack.enter_context(patch.object(routes, 'colfacememe', actions))
        with self.client.session_transaction() as session:
            session['user_id'] = str(user['_id'])

    def test_clear_requires_admin_and_login(self):
        url = '/archive/imagememe/files/ignored.png/clear'
        self.assertEqual(self.client.post(url).status_code, 401)
        self._delete_test_context(MemoryCollection(), MemoryCollection(), admin=False)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertTrue((self.image / 'ignored.png').is_file())

    def test_clear_removes_only_image_and_thumbnail_and_keeps_records_and_base(self):
        archive = {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'}
        archives = MemoryCollection([archive])
        actions = MemoryCollection([{'_id': 'action', 'image': '/img/meme/imagememe/base/keep.jpg'}])
        self._delete_test_context(archives, actions)
        (self.base / 'keep.jpg').write_bytes(b'base')
        thumbs = self.image / 'thumbnail'
        thumbs.mkdir()
        for name in ('ignored.webp', 'other.webp'):
            (thumbs / name).write_bytes(b'thumbnail')
        response = self.client.post('/archive/imagememe/files/ignored.png/clear')
        self.assertEqual(response.status_code, 200)
        self.assertFalse((self.image / 'ignored.png').exists())
        self.assertFalse((thumbs / 'ignored.webp').exists())
        self.assertTrue((thumbs / 'other.webp').exists())
        self.assertTrue((self.image / 'a_face.png').exists())
        self.assertTrue((self.base / 'keep.jpg').is_file())
        self.assertEqual(archives.documents, {'archive': archive})
        self.assertIn('action', actions.documents)
        # clearing again reports the image as gone and changes nothing
        self.assertEqual(self.client.post('/archive/imagememe/files/ignored.png/clear').status_code, 404)
        self.assertEqual(archives.documents, {'archive': archive})

    def test_clear_requires_record_and_source_action_and_removes_nothing_otherwise(self):
        self._delete_test_context(MemoryCollection(), MemoryCollection())
        self.assertEqual(self.client.post('/archive/imagememe/files/ignored.png/clear').status_code, 409)
        self.assertTrue((self.image / 'ignored.png').is_file())
        archive = {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'missing'}
        self._delete_test_context(MemoryCollection([archive]), MemoryCollection())
        self.assertEqual(self.client.post('/archive/imagememe/files/ignored.png/clear').status_code, 409)
        self.assertTrue((self.image / 'ignored.png').is_file())

    def test_clear_rejects_bad_names(self):
        self._delete_test_context(MemoryCollection(), MemoryCollection())
        for url in (
            '/archive/other/files/a.png/clear',
            '/archive/imagememe/files/a.txt/clear',
            '/archive/facememe/files/ignored.png/clear',
            '/archive/imagememe/files/..%2Foutside.png/clear',
        ):
            self.assertEqual(self.client.post(url).status_code, 404, url)
        self.assertTrue((self.root / 'outside.png').is_file())

    def test_clear_face_pair_removes_both_variants_and_thumbnails_and_keeps_records(self):
        archives = MemoryCollection([
            {'_id': 'face', 'kind': 'facememe_face', 'filename': 'a_face.png',
             'source_action_id': 'action', 'related_archive_id': 'transparent'},
            {'_id': 'transparent', 'kind': 'facememe_transparent', 'filename': 'a.png',
             'source_action_id': 'action', 'related_archive_id': 'face'},
        ])
        before = {key: dict(value) for key, value in archives.documents.items()}
        actions = MemoryCollection([{'_id': 'action'}])
        self._delete_test_context(archives, actions)
        (self.face / 'a.png').write_bytes(b'transparent')
        thumbs = self.face / 'thumbnail'
        thumbs.mkdir()
        for name in ('a_face.webp', 'a.webp', 'b_face.webp'):
            (thumbs / name).write_bytes(b'thumbnail')
        response = self.client.post('/archive/facememe/files/a_face.png/clear')
        self.assertEqual(response.status_code, 200)
        for path in (self.face / 'a_face.png', self.face / 'a.png', thumbs / 'a_face.webp', thumbs / 'a.webp'):
            self.assertFalse(path.exists(), path)
        self.assertTrue((thumbs / 'b_face.webp').exists())
        self.assertTrue((self.face / 'b_face.png').is_file())
        self.assertEqual(archives.documents, before)
        self.assertIn('action', actions.documents)

    def test_clear_is_retryable_and_keeps_primary_image_until_last(self):
        archives = MemoryCollection([
            {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'},
        ])
        self._delete_test_context(archives, MemoryCollection([{'_id': 'action'}]))
        thumbs = self.image / 'thumbnail'
        thumbs.mkdir()
        (thumbs / 'ignored.webp').write_bytes(b'thumbnail')
        unlink = os.unlink

        def fail_thumbnail(name, *args, **kwargs):
            if name == 'ignored.webp':
                raise OSError('simulated failure')
            return unlink(name, *args, **kwargs)

        with patch.object(archive_gallery.os, 'unlink', side_effect=fail_thumbnail):
            self.assertEqual(self.client.post('/archive/imagememe/files/ignored.png/clear').status_code, 503)
        self.assertTrue((self.image / 'ignored.png').is_file())
        self.assertEqual(self.client.post('/archive/imagememe/files/ignored.png/clear').status_code, 200)
        self.assertFalse((self.image / 'ignored.png').exists())
        self.assertFalse((thumbs / 'ignored.webp').exists())

    def test_clear_rejects_symlinked_thumbnail_before_removing_anything(self):
        archives = MemoryCollection([
            {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'},
        ])
        self._delete_test_context(archives, MemoryCollection([{'_id': 'action'}]))
        thumbs = self.image / 'thumbnail'
        thumbs.mkdir()
        os.symlink(self.root / 'outside.png', thumbs / 'ignored.webp')
        self.assertEqual(self.client.post('/archive/imagememe/files/ignored.png/clear').status_code, 409)
        self.assertTrue((self.image / 'ignored.png').is_file())
        self.assertEqual((self.root / 'outside.png').read_bytes(), b'outside')

    def test_delete_requires_admin(self):
        url = '/archive/imagememe/files/ignored.png'
        self.assertEqual(self.client.delete(url).status_code, 401)
        self._delete_test_context(MemoryCollection(), MemoryCollection(), admin=False)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.assertTrue((self.image / 'ignored.png').is_file())

    def test_delete_removes_image_thumbnail_and_database_records(self):
        archive = {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'}
        archives = MemoryCollection([archive])
        actions = MemoryCollection([{'_id': 'action'}])
        self._delete_test_context(archives, actions)
        thumbs = self.image / 'thumbnail'
        thumbs.mkdir()
        for name in ('ignored.webp', 'other.webp'):
            (thumbs / name).write_bytes(b'thumbnail')
        response = self.client.delete('/archive/imagememe/files/ignored.png')
        self.assertEqual(response.status_code, 200)
        self.assertFalse((self.image / 'ignored.png').exists())
        self.assertFalse((thumbs / 'ignored.webp').exists())
        self.assertTrue((thumbs / 'other.webp').exists())
        self.assertEqual(archives.documents, {})
        self.assertEqual(actions.documents, {})
        with patch.object(routes, 'get_admin_user', return_value={'_id': 'admin'}):
            scan = self.client.get('/admin/meme-archives/backfill/next?kind=normalmeme')
        self.assertTrue(scan.json['done'])

    def test_delete_removes_base_variants_but_preserves_shared_bases(self):
        request_id = str(uuid.uuid4())
        archive = {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'}
        actions = MemoryCollection([
            {'_id': 'action', 'request_id': request_id},
            {'_id': 'other', 'image': '/img/meme/normalmeme/base/action.jpg'},
        ])
        self._delete_test_context(MemoryCollection([archive]), actions)
        own_base = self.base / (uuid.UUID(request_id).hex + '.jpg')
        historical_base = self.base / 'action.png'
        shared_base = self.base / 'action.jpg'
        unrelated_base = self.base / 'unrelated.jpg'
        for path in (own_base, historical_base, shared_base, unrelated_base):
            path.write_bytes(b'base')
        self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 200)
        self.assertFalse(own_base.exists())
        self.assertFalse(historical_base.exists())
        self.assertTrue(shared_base.exists())
        self.assertTrue(unrelated_base.exists())
        self.assertIn('other', actions.documents)

    def test_delete_recovers_base_cleanup_when_source_action_was_already_removed(self):
        request_id = str(uuid.uuid4())
        archives = MemoryCollection([
            {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'},
        ])
        actions = MemoryCollection([{'_id': 'action', 'request_id': request_id}])
        self._delete_test_context(archives, actions)
        base = self.base / (uuid.UUID(request_id).hex + '.jpg')
        base.write_bytes(b'base')
        with patch.object(archives, 'delete_one', side_effect=routes.PyMongoError('simulated failure')):
            self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 503)
        self.assertFalse(base.exists())
        self.assertNotIn('action', actions.documents)
        self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 200)
        self.assertEqual(archives.documents, {})

    def test_delete_rejects_symlinked_base_without_removing_archive(self):
        archive = {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'}
        self._delete_test_context(MemoryCollection([archive]), MemoryCollection([{'_id': 'action'}]))
        os.symlink(self.root / 'outside.png', self.base / 'action.jpg')
        self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 409)
        self.assertTrue((self.image / 'ignored.png').exists())
        self.assertEqual((self.root / 'outside.png').read_bytes(), b'outside')

    def test_delete_without_source_record_preserves_image(self):
        self._delete_test_context(MemoryCollection(), MemoryCollection())
        self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 409)
        self.assertTrue((self.image / 'ignored.png').exists())

    def test_delete_face_pair_is_retryable_after_file_error(self):
        archives = MemoryCollection([
            {'_id': 'face', 'kind': 'facememe_face', 'filename': 'a_face.png',
             'source_action_id': 'action', 'related_archive_id': 'transparent'},
            {'_id': 'transparent', 'kind': 'facememe_transparent', 'filename': 'a.png',
             'source_action_id': 'action', 'related_archive_id': 'face'},
        ])
        actions = MemoryCollection([{'_id': 'action'}])
        self._delete_test_context(archives, actions)
        (self.face / 'a.png').write_bytes(b'transparent')
        thumbs = self.face / 'thumbnail'
        thumbs.mkdir()
        (thumbs / 'a_face.webp').write_bytes(b'thumbnail')
        unlink = os.unlink

        def fail_thumbnail(name, *args, **kwargs):
            if name == 'a_face.webp':
                raise OSError('simulated failure')
            return unlink(name, *args, **kwargs)

        with patch.object(archive_gallery.os, 'unlink', side_effect=fail_thumbnail):
            self.assertEqual(self.client.delete('/archive/facememe/files/a_face.png').status_code, 503)
        self.assertEqual(len(archives.documents), 2)
        self.assertIn('action', actions.documents)
        self.assertEqual(self.client.delete('/archive/facememe/files/a_face.png').status_code, 200)
        self.assertFalse((self.face / 'a_face.png').exists())
        self.assertFalse((self.face / 'a.png').exists())
        self.assertFalse((thumbs / 'a_face.webp').exists())
        self.assertEqual(archives.documents, {})
        self.assertEqual(actions.documents, {})
        self.assertTrue((self.face / 'b_face.png').is_file())

    def test_delete_rejects_symlink_before_removing_any_file(self):
        self._delete_test_context(
            MemoryCollection([{'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'}]),
            MemoryCollection([{'_id': 'action'}]),
        )
        thumbs = self.image / 'thumbnail'
        thumbs.mkdir()
        os.symlink(self.root / 'outside.png', thumbs / 'ignored.webp')
        self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 409)
        self.assertTrue((self.image / 'ignored.png').is_file())
        self.assertEqual((self.root / 'outside.png').read_bytes(), b'outside')

    def test_paid_meme_with_missing_transaction_is_not_deleted(self):
        archives = MemoryCollection([
            {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'},
        ])
        actions = MemoryCollection([
            {'_id': 'action', 'action_type': 'normalmeme', 'charged': True, 'point_cost': 5,
             'user_id': 'user', 'request_id': 'request'},
        ])
        self._delete_test_context(archives, actions)
        with patch.object(routes, 'colpointtransactions', MemoryCollection()):
            response = self.client.delete('/archive/imagememe/files/ignored.png')
        self.assertEqual(response.status_code, 409)
        self.assertTrue((self.image / 'ignored.png').is_file())
        self.assertEqual(len(archives.documents), 1)
        self.assertEqual(len(actions.documents), 1)

    def test_database_failure_after_file_removal_can_be_retried(self):
        archives = MemoryCollection([
            {'_id': 'archive', 'kind': 'normalmeme', 'filename': 'ignored.png', 'source_action_id': 'action'},
        ])
        actions = MemoryCollection([{'_id': 'action'}])
        self._delete_test_context(archives, actions)
        with patch.object(actions, 'delete_one', side_effect=routes.PyMongoError('simulated failure')):
            self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 503)
        self.assertIn('archive', archives.documents)
        self.assertIn('action', actions.documents)
        self.assertEqual(self.client.delete('/archive/imagememe/files/ignored.png').status_code, 200)
        self.assertEqual(archives.documents, {})
        self.assertEqual(actions.documents, {})


if __name__ == '__main__':
    unittest.main()
