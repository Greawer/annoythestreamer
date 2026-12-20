import copy
import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask
from PIL import Image
from werkzeug.datastructures import FileStorage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import testing_env  # noqa: F401  (must come before the backend imports)
from memory_db import isolate_routes_collections
import routes
from permission_fixtures import configure_role_permissions


class MemoryCursor(list):
    def sort(self, key, direction=1):
        return MemoryCursor(
            sorted(self, key=lambda item: item.get(key), reverse=direction < 0),
        )


class MemoryCollection:
    def __init__(self, documents=()):
        self.documents = [copy.deepcopy(item) for item in documents]

    def find_one(self, query, *_args, **_kwargs):
        return next(
            (
                item for item in self.documents
                if all(item.get(key) == value for key, value in query.items())
            ),
            None,
        )

    def find(self, query=None, *_args, **_kwargs):
        query = query or {}
        return MemoryCursor(
            item for item in self.documents
            if all(item.get(key) == value for key, value in query.items())
        )

    def insert_one(self, document):
        stored_document = copy.deepcopy(document)
        stored_document.setdefault('_id', ObjectId())
        if self.find_one({'_id': stored_document['_id']}):
            raise ValueError('duplicate identity')
        self.documents.append(stored_document)
        return SimpleNamespace(inserted_id=stored_document['_id'])

    def update_one(self, query, update, upsert=False, **_kwargs):
        document = self.find_one(query)
        if document is None and upsert:
            document = copy.deepcopy(update.get('$setOnInsert', {}))
            document.update(query)
            document.setdefault('_id', ObjectId())
            self.documents.append(document)
        if document is None:
            return SimpleNamespace(matched_count=0, modified_count=0)
        document.update(copy.deepcopy(update.get('$set', {})))
        return SimpleNamespace(matched_count=1, modified_count=1)


class RunningMemeFoundationTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-only-secret'
        self.socketio = Mock()
        routes.registerroutes(self.app, self.socketio)
        self.client = self.app.test_client()
        self.admin = {
            '_id': ObjectId(),
            'username': 'run-admin',
            'rank': 'Admin',
            'points': 1000,
        }
        self.user = {
            '_id': ObjectId(),
            'username': 'run-user',
            'rank': 'User',
            'points': 1000,
        }
        self.users = MemoryCollection([self.admin, self.user])
        self.ranks = Mock()
        self.permissions = Mock()
        self.assets = MemoryCollection()
        self.items = MemoryCollection()
        self.ownership = MemoryCollection()
        self.settings = MemoryCollection()
        self.pricing = MemoryCollection([{
            '_id': routes.POINT_PRICING_ID,
            'schema_version': 1,
            'pricing': copy.deepcopy(routes.DEFAULT_POINT_PRICING),
        }])
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.public_dir = Path(self.temporary_directory.name) / 'public'
        self.run_dir = self.public_dir / 'img' / 'run'
        self.patches = [
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colranks', self.ranks),
            patch.object(routes, 'colpermissions', self.permissions),
            patch.object(routes, 'colrunningmemeassets', self.assets),
            patch.object(routes, 'colrunningmemes', self.items),
            patch.object(routes, 'colassetownership', self.ownership),
            patch.object(routes, 'colpricing', self.pricing),
            patch.object(routes, 'colsettings', self.settings),
            patch.object(routes, 'PUBLIC_DIR', str(self.public_dir)),
            patch.object(routes, 'RUNNING_MEME_DIR', str(self.run_dir)),
            patch.object(routes, 'emit_chat_activity'),
        ]
        for active_patch in self.patches:
            active_patch.start()
        configure_role_permissions(routes, self.ranks, self.permissions)
        self.addCleanup(self.stop_patches)

    def stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temporary_directory.cleanup()

    def login_as(self, account, admin_session=False):
        with self.client.session_transaction() as session:
            session['user_id'] = str(account['_id'])
            if admin_session:
                session['admin_user_id'] = str(account['_id'])
            else:
                session.pop('admin_user_id', None)

    @staticmethod
    def image_bytes(image_format='GIF', animated=False):
        output = io.BytesIO()
        image = Image.new('RGBA', (4, 3), (255, 0, 0, 255))
        if animated:
            second = Image.new('RGBA', (4, 3), (0, 255, 0, 255))
            image.save(
                output,
                format=image_format,
                save_all=True,
                append_images=[second],
                duration=100,
                loop=0,
            )
        else:
            image.save(output, format=image_format)
        return output.getvalue()

    def upload(self, contents=None, filename='run-image.dat'):
        return self.client.post(
            '/admin/running-memes/assets',
            data={'file': (io.BytesIO(contents or self.image_bytes()), filename)},
            content_type='multipart/form-data',
        )

    def create_position(self, asset_id, display_name='First Run'):
        return self.client.post(
            '/admin/running-memes',
            json={
                'asset_id': asset_id,
                'display_name': display_name,
            },
        )

    def update_position(self, position_id, display_name='Updated Run'):
        return self.client.put(
            '/admin/running-memes',
            json={
                'position_id': position_id,
                'display_name': display_name,
            },
        )

    def test_admin_upload_and_position_creation_keep_states_and_identity_separate(self):
        self.login_as(self.admin, admin_session=True)
        uploaded = self.upload(self.image_bytes(animated=True), 'animated-image.bin')

        self.assertEqual(uploaded.status_code, 201)
        asset = uploaded.get_json()['asset']
        self.assertTrue(asset['animated'])
        self.assertEqual(asset['format'], 'gif')
        self.assertRegex(asset['filename'], r'^[0-9a-f]{32}\.gif$')
        self.assertEqual(Path(asset['url'].lstrip('/')).name, asset['filename'])
        self.assertEqual(Path(routes.running_meme_asset_path(asset['filename'])).parent, self.run_dir)
        self.assertEqual(len(self.items.documents), 0)
        self.assertEqual(self.client.get('/running-memes/catalog').get_json()['items'], [])

        reserved_random = self.create_position(asset['asset_id'], 'Random')
        created = self.create_position(asset['asset_id'])

        self.assertEqual(reserved_random.status_code, 400)
        self.assertEqual(created.status_code, 201)
        item = created.get_json()['item']
        stored_item = self.items.documents[0]
        self.assertRegex(item['id'], r'^[0-9a-f]{24}$')
        self.assertNotEqual(item['id'], asset['asset_id'])
        self.assertEqual(item['filename'], asset['filename'])
        self.assertEqual(item['purchase_price'], 100)
        self.assertEqual(item['use_price'], 10)
        self.assertTrue(item['available_for_purchase'])
        self.assertEqual(stored_item['asset_id'], ObjectId(asset['asset_id']))

        catalog = self.client.get('/running-memes/catalog').get_json()
        self.assertEqual(len(catalog['items']), 1)
        self.assertFalse(catalog['items'][0]['owned'])
        self.assertTrue(catalog['items'][0]['available_for_purchase'])
        self.assertEqual(catalog['items'][0]['id'], item['id'])
        self.assertEqual(catalog['random']['id'], 'random')
        self.assertFalse(catalog['random']['purchasable'])
        self.assertEqual(catalog['random']['purchase_price'], -1)
        self.assertNotIn('random', [entry['id'] for entry in catalog['items']])

        self.ownership.insert_one({
            'user_id': self.user['_id'],
            'asset_type': 'running_meme',
            'asset_id': ObjectId(item['id']),
        })
        self.login_as(self.user)
        owned_catalog = self.client.get('/running-memes/catalog').get_json()
        self.assertTrue(owned_catalog['items'][0]['owned'])

    def test_purchase_price_controls_shop_availability_and_duplicates_are_rejected(self):
        self.login_as(self.admin, admin_session=True)
        uploaded = self.upload()
        asset_id = uploaded.get_json()['asset']['asset_id']

        created = self.create_position(asset_id, 'Not Listed')
        duplicate_asset = self.create_position(asset_id, 'Not Listed')
        duplicate_name_asset = self.upload(self.image_bytes('PNG'), 'second.png')
        duplicate_name = self.create_position(
            duplicate_name_asset.get_json()['asset']['asset_id'],
            'not listed',
        )

        self.assertEqual(created.status_code, 201)
        self.assertTrue(created.get_json()['item']['available_for_purchase'])
        self.pricing.documents[0]['pricing']['catalog']['running_meme']['purchase_items'][
            created.get_json()['item']['id']
        ] = -1
        self.assertFalse(self.client.get('/running-memes/catalog').get_json()['items'][0]['available_for_purchase'])
        self.assertEqual(duplicate_asset.status_code, 200)
        self.assertTrue(duplicate_asset.get_json()['duplicate'])
        self.assertEqual(
            duplicate_asset.get_json()['item']['id'],
            created.get_json()['item']['id'],
        )
        self.assertEqual(duplicate_name.status_code, 409)
        self.assertEqual(len(self.items.documents), 1)

    def test_running_meme_add_and_edit_emit_chat_activity(self):
        self.login_as(self.admin, admin_session=True)
        uploaded = self.upload()
        routes.emit_chat_activity.reset_mock()

        created = self.create_position(uploaded.get_json()['asset']['asset_id'])
        updated = self.update_position(created.get_json()['item']['id'], 'Updated Run')

        self.assertEqual(created.status_code, 201)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            [call.args[1] for call in routes.emit_chat_activity.call_args_list],
            [
                'Added running meme: First Run.',
                'Updated running meme: Updated Run.',
            ],
        )

    def test_repeated_upload_returns_the_existing_asset(self):
        self.login_as(self.admin, admin_session=True)
        image_bytes = self.image_bytes('PNG')

        first = self.upload(image_bytes, 'first.png')
        retry = self.upload(image_bytes, 'retry.png')

        self.assertEqual(first.status_code, 201)
        self.assertEqual(retry.status_code, 200)
        self.assertTrue(retry.get_json()['duplicate'])
        self.assertEqual(
            first.get_json()['asset']['asset_id'],
            retry.get_json()['asset']['asset_id'],
        )
        self.assertEqual(len(self.assets.documents), 1)
        self.assertEqual(len(list(self.run_dir.iterdir())), 1)

    def test_upload_deduplicates_an_existing_legacy_asset(self):
        self.login_as(self.admin, admin_session=True)
        image_bytes = self.image_bytes('PNG')
        self.run_dir.mkdir(parents=True)
        filename = 'legacy-run.png'
        (self.run_dir / filename).write_bytes(image_bytes)
        legacy_asset = {
            '_id': ObjectId(),
            'filename': filename,
            'format': 'png',
            'width': 4,
            'height': 3,
            'animated': False,
            'size_bytes': len(image_bytes),
            'asset_ref': f'img/run/{filename}',
        }
        self.assets.insert_one(legacy_asset)

        uploaded = self.upload(image_bytes, 'retry.png')

        self.assertEqual(uploaded.status_code, 200)
        self.assertTrue(uploaded.get_json()['duplicate'])
        self.assertEqual(uploaded.get_json()['asset']['asset_id'], str(legacy_asset['_id']))
        self.assertEqual(len(self.assets.documents), 1)
        self.assertEqual(
            self.assets.documents[0]['content_sha256'],
            hashlib.sha256(image_bytes).hexdigest(),
        )

    def test_upload_accepts_a_source_url_via_the_existing_secure_fetcher(self):
        self.login_as(self.admin, admin_session=True)
        image_bytes = self.image_bytes('PNG')
        fetched_upload = FileStorage(
            stream=io.BytesIO(image_bytes),
            filename='remote.png',
        )
        with patch.object(
            routes,
            'fetch_admin_asset_url',
            return_value=fetched_upload,
        ) as fetch:
            response = self.client.post(
                '/admin/running-memes/assets',
                data={'source_url': 'https://assets.example/image.png'},
                content_type='multipart/form-data',
            )

        self.assertEqual(response.status_code, 201)
        fetch.assert_called_once_with('https://assets.example/image.png', 'running_meme')
        self.assertEqual(len(self.assets.documents), 1)

    def test_position_edits_preserve_assets_prices_and_ownership(self):
        self.login_as(self.admin, admin_session=True)
        uploaded = self.upload()
        created = self.create_position(uploaded.get_json()['asset']['asset_id'])
        position_id = created.get_json()['item']['id']
        stored = self.items.documents[0]
        stored['purchase_price'] = 250
        stored['use_price'] = 25
        self.ownership.insert_one({
            'user_id': self.user['_id'],
            'asset_type': 'running_meme',
            'asset_id': ObjectId(position_id),
        })

        updated = self.update_position(position_id, display_name='Updated Run')

        self.assertEqual(updated.status_code, 200)
        item = updated.get_json()['item']
        self.assertEqual(item['display_name'], 'Updated Run')
        self.assertEqual(item['asset_id'], uploaded.get_json()['asset']['asset_id'])
        self.assertEqual(stored['purchase_price'], 250)
        self.assertEqual(stored['use_price'], 25)
        self.assertEqual(len(self.ownership.documents), 1)

    def test_position_edit_is_admin_only_and_global_speed_is_validated(self):
        self.login_as(self.admin, admin_session=True)
        uploaded = self.upload()
        created = self.create_position(uploaded.get_json()['asset']['asset_id'])
        position_id = created.get_json()['item']['id']
        for invalid_speed in (-0.1, 10.1, True, '2'):
            response = self.client.put(
                '/admin/running-memes/settings',
                json={'speed_modifier': invalid_speed},
            )
            self.assertEqual(response.status_code, 400)
        self.login_as(self.user)
        unauthorized = self.client.put(
            '/admin/running-memes/settings',
            json={'speed_modifier': 2},
        )

        self.assertEqual(unauthorized.status_code, 403)
        self.assertEqual(self.settings.documents, [])

    def test_global_speed_settings_default_and_persist(self):
        self.login_as(self.admin, admin_session=True)
        self.assertEqual(
            self.client.get('/admin/running-memes/settings').get_json()['speed_modifier'],
            1.0,
        )
        updated = self.client.put(
            '/admin/running-memes/settings',
            json={'speed_modifier': 0},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()['speed_modifier'], 0)
        self.assertEqual(self.settings.documents[0]['speed_modifier'], 0)

    def test_legacy_availability_does_not_prevent_owner_playback(self):
        self.login_as(self.admin, admin_session=True)
        uploaded = self.upload()
        created = self.create_position(uploaded.get_json()['asset']['asset_id'])
        position_id = created.get_json()['item']['id']
        self.items.documents[0]['available'] = False
        self.items.documents[0]['available_for_purchase'] = False
        self.ownership.insert_one({
            'user_id': self.user['_id'],
            'asset_type': 'running_meme',
            'asset_id': ObjectId(position_id),
        })
        self.login_as(self.user)
        response = self.client.get('/running-memes/list')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()['items']), 1)

    def test_existing_public_files_are_safely_registered_once_and_random_is_excluded(self):
        self.run_dir.mkdir(parents=True)
        (self.run_dir / 'baba.png').write_bytes(self.image_bytes('PNG'))
        (self.run_dir / 'random.png').write_bytes(self.image_bytes('PNG'))
        (self.run_dir / 'broken.png').write_bytes(b'not an image')

        first = routes.register_existing_running_meme_assets()
        second = routes.register_existing_running_meme_assets()

        self.assertEqual(first, {'assets': 1, 'positions': 1})
        self.assertEqual(second, {'assets': 1, 'positions': 1})
        self.assertEqual([asset['filename'] for asset in self.assets.documents], ['baba.png'])
        self.assertEqual([item['display_name'] for item in self.items.documents], ['Baba'])
        self.assertEqual(self.items.documents[0]['asset_id'], self.assets.documents[0]['_id'])
        self.assertEqual(routes.running_meme_asset_path('baba.png'), str(self.run_dir / 'baba.png'))
        with self.assertRaises(ValueError):
            routes.running_meme_asset_path('../baba.png')

    def test_existing_position_legacy_availability_and_speed_fields_are_preserved(self):
        defaulted_id = ObjectId()
        configured_id = ObjectId()
        self.items.insert_one({'_id': defaulted_id, 'display_name': 'Legacy'})
        self.items.insert_one({
            '_id': configured_id,
            'display_name': 'Configured',
            'available': False,
            'speed_modifier': 3.5,
        })

        routes.register_existing_running_meme_assets()

        defaulted = self.items.find_one({'_id': defaulted_id})
        configured = self.items.find_one({'_id': configured_id})
        self.assertNotIn('available', defaulted)
        self.assertNotIn('speed_modifier', defaulted)
        self.assertFalse(configured['available'])
        self.assertEqual(configured['speed_modifier'], 3.5)

    def test_price_updates_keep_position_price_fields_in_sync_with_shared_pricing(self):
        item_id = ObjectId()
        self.items.insert_one({
            '_id': item_id,
            'purchase_price': 100,
            'use_price': 10,
        })
        pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        pricing['catalog']['running_meme'].update({
            'purchase_default': 200,
            'purchase_items': {str(item_id): 75},
            'use_default': 20,
            'use_items': {str(item_id): 4},
        })

        routes.sync_running_meme_price_fields(pricing)

        self.assertEqual(self.items.documents[0]['purchase_price'], 75)
        self.assertEqual(self.items.documents[0]['use_price'], 4)

    def test_non_admin_cannot_upload_or_create_positions(self):
        self.login_as(self.user)

        upload = self.upload()
        create = self.create_position(str(ObjectId()))

        self.assertEqual(upload.status_code, 403)
        self.assertEqual(create.status_code, 403)
        self.assertEqual(len(self.assets.documents), 0)
        self.assertEqual(len(self.items.documents), 0)

    def test_malformed_unsupported_oversized_and_unsafe_uploads_are_rejected(self):
        self.login_as(self.admin, admin_session=True)

        malformed = self.upload(b'not an image', 'malformed.png')
        unsupported = self.upload(b'<svg></svg>', 'vector.svg')
        unsafe_upload = FileStorage(
            stream=io.BytesIO(self.image_bytes()),
            filename=r'..\outside.gif',
        )
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            routes.validate_running_meme_upload(unsafe_upload)
        with patch.object(routes, 'MAX_RUNNING_MEME_FILE_BYTES', 8):
            oversized = self.upload(b'123456789', 'large.dat')

        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(unsupported.status_code, 400)
        self.assertEqual(oversized.status_code, 400)
        self.assertEqual(len(self.assets.documents), 0)
        self.assertEqual(list(self.run_dir.glob('*')) if self.run_dir.exists() else [], [])

    def test_upload_request_limit_rejects_large_multipart_request(self):
        self.login_as(self.admin, admin_session=True)
        with patch.object(routes, 'MAX_RUNNING_MEME_REQUEST_BYTES', 128):
            response = self.upload(b'x' * 256, 'large.dat')

        self.assertEqual(response.status_code, 413)
        self.assertEqual(len(self.assets.documents), 0)

    def test_filename_collision_does_not_overwrite_existing_file(self):
        self.login_as(self.admin, admin_session=True)
        self.run_dir.mkdir(parents=True)
        filename = 'f' * 32 + '.gif'
        existing_file = self.run_dir / filename
        existing_file.write_bytes(b'preserve existing file')
        with patch.object(routes.uuid, 'uuid4', return_value=SimpleNamespace(hex='f' * 32)):
            response = self.upload()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(existing_file.read_bytes(), b'preserve existing file')
        self.assertEqual(len(self.assets.documents), 0)


if __name__ == '__main__':
    unittest.main()
