import copy
import sys
import threading
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask
from pymongo.errors import DuplicateKeyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
from memory_db import isolate_routes_collections
import routes
from permission_fixtures import configure_role_permissions


class MemoryCollection:
    def __init__(self, documents=()):
        self.documents = [copy.deepcopy(document) for document in documents]
        self.lock = threading.Lock()

    @staticmethod
    def matches(document, query):
        for key, expected in query.items():
            actual = document.get(key)
            if isinstance(expected, dict):
                if '$in' in expected and actual not in expected['$in']:
                    return False
                if '$exists' in expected and (key in document) != expected['$exists']:
                    return False
                if '$ne' in expected and actual == expected['$ne']:
                    return False
            elif actual != expected:
                return False
        return True

    def find_one(self, query, *_args, **_kwargs):
        with self.lock:
            result = next((item for item in self.documents if self.matches(item, query)), None)
            return copy.deepcopy(result) if result else None

    def find(self, query=None, *_args, **_kwargs):
        with self.lock:
            return MemoryCursor(
                copy.deepcopy(item)
                for item in self.documents
                if self.matches(item, query or {})
            )

    def insert_one(self, document):
        with self.lock:
            new_document = copy.deepcopy(document)
            new_document.setdefault('_id', ObjectId())
            if any(
                item.get('user_id') == new_document.get('user_id')
                and item.get('asset_type') == new_document.get('asset_type')
                and item.get('asset_id') == new_document.get('asset_id')
                for item in self.documents
            ):
                raise DuplicateKeyError('duplicate ownership')
            self.documents.append(new_document)
            document.setdefault('_id', new_document['_id'])

    def update_one(self, query, update, **_kwargs):
        with self.lock:
            item = next((value for value in self.documents if self.matches(value, query)), None)
            if not item:
                return SimpleNamespace(matched_count=0, modified_count=0)
            item.update(copy.deepcopy(update.get('$set', {})))
            for key in update.get('$unset', {}):
                item.pop(key, None)
            return SimpleNamespace(matched_count=1, modified_count=1)

    def find_one_and_update(self, query, update, **_kwargs):
        with self.lock:
            item = next((value for value in self.documents if value.get('_id') == query.get('_id')), None)
            if not item or item.get('pending_point_operation') is not None:
                return None
            cost = query['$expr']['$gte'][1]
            if item.get('points', 0) < cost:
                return None
            item['points'] = item.get('points', 0) + update['$inc']['points']
            item.update(copy.deepcopy(update['$set']))
            item.setdefault('shop_purchase_ids', [])
            for value in update.get('$addToSet', {}).values():
                if value not in item['shop_purchase_ids']:
                    item['shop_purchase_ids'].append(value)
            return copy.deepcopy(item)


class MemoryAssetCollection(MemoryCollection):
    pass


class MemoryCursor(list):
    def sort(self, key, direction=1):
        return MemoryCursor(sorted(
            self,
            key=lambda item: item.get(key),
            reverse=direction < 0,
        ))


class MemoryShopPurchases(MemoryCollection):
    def insert_one(self, document):
        with self.lock:
            if any(
                item.get('user_id') == document.get('user_id')
                and item.get('asset_type') == document.get('asset_type')
                and item.get('asset_id') == document.get('asset_id')
                for item in self.documents
            ) or any(
                item.get('user_id') == document.get('user_id')
                and item.get('request_id') == document.get('request_id')
                for item in self.documents
            ):
                raise DuplicateKeyError('duplicate purchase')
            document.setdefault('_id', ObjectId())
            self.documents.append(copy.deepcopy(document))

    def update_one(self, query, update, **_kwargs):
        with self.lock:
            item = next((value for value in self.documents if self.matches(value, query)), None)
            if not item:
                return SimpleNamespace(matched_count=0, modified_count=0)
            item.update(copy.deepcopy(update.get('$set', {})))
            return SimpleNamespace(matched_count=1, modified_count=1)


class MemorySoundFavorites(MemoryCollection):
    def insert_one(self, document):
        with self.lock:
            if any(
                item.get('user_id') == document.get('user_id')
                and item.get('asset_type') == document.get('asset_type')
                and item.get('asset_id') == document.get('asset_id')
                for item in self.documents
            ):
                raise DuplicateKeyError('duplicate asset favorite')
            new_document = copy.deepcopy(document)
            new_document.setdefault('_id', ObjectId())
            self.documents.append(new_document)

    def delete_one(self, query):
        with self.lock:
            item = next((value for value in self.documents if self.matches(value, query)), None)
            if item is None:
                return SimpleNamespace(deleted_count=0)
            self.documents.remove(item)
            return SimpleNamespace(deleted_count=1)


class MemoryUsers(MemoryCollection):
    def update_one(self, query, update, **kwargs):
        result = super().update_one(query, update, **kwargs)
        if result.matched_count and 'pending_point_operation' in update.get('$unset', {}):
            with self.lock:
                user = next((item for item in self.documents if item.get('_id') == query['_id']), None)
                if user and user.get('pending_point_operation') == query.get('pending_point_operation'):
                    user.pop('pending_point_operation', None)
        return result


class MemoryTransactions:
    def __init__(self):
        self.documents = {}
        self.fail_next = False

    def update_one(self, query, update, upsert=False):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError('simulated point ledger failure')
        key = (query['user_id'], query['request_id'])
        self.documents.setdefault(key, copy.deepcopy(update['$setOnInsert']))
        return SimpleNamespace(matched_count=1, modified_count=0, upserted_id=None)


class PointShopTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        self.user_id = ObjectId()
        self.sound_id = ObjectId()
        self.other_sound_id = ObjectId()
        self.emoji_id = ObjectId()
        self.theme_id = ObjectId()
        self.unavailable_theme_id = ObjectId()
        self.running_meme_id = ObjectId()
        self.unavailable_running_meme_id = ObjectId()
        self.running_meme_asset_id = ObjectId()
        self.unavailable_running_meme_asset_id = ObjectId()
        self.favorite_running_meme_id = ObjectId()
        self.remaining_running_meme_id = ObjectId()
        self.running_meme_filename = 'a' * 32 + '.png'
        self.unavailable_running_meme_filename = 'b' * 32 + '.png'
        self.favorite_running_meme_filename = 'c' * 32 + '.png'
        self.remaining_running_meme_filename = 'd' * 32 + '.png'
        self.favorite_running_meme_asset_id = ObjectId()
        self.remaining_running_meme_asset_id = ObjectId()
        self.asset_temp_dir = tempfile.TemporaryDirectory()
        self.public_dir = Path(self.asset_temp_dir.name) / 'public'
        self.running_meme_dir = self.public_dir / 'img' / 'run'
        self.running_meme_dir.mkdir(parents=True)
        (self.running_meme_dir / self.running_meme_filename).write_bytes(b'test image')
        (self.running_meme_dir / self.unavailable_running_meme_filename).write_bytes(b'test image')
        (self.running_meme_dir / self.favorite_running_meme_filename).write_bytes(b'test image')
        (self.running_meme_dir / self.remaining_running_meme_filename).write_bytes(b'test image')
        self.running_memes = MemoryAssetCollection([
            {
                '_id': self.running_meme_id,
                'asset_id': self.running_meme_asset_id,
                'filename': self.running_meme_filename,
                'display_name': 'Run Zulu',
                'available_for_purchase': True,
            },
            {
                '_id': self.unavailable_running_meme_id,
                'asset_id': self.unavailable_running_meme_asset_id,
                'filename': self.unavailable_running_meme_filename,
                'display_name': 'Run Alpha',
                'available_for_purchase': False,
            },
            {
                '_id': self.favorite_running_meme_id,
                'asset_id': self.favorite_running_meme_asset_id,
                'filename': self.favorite_running_meme_filename,
                'display_name': 'Run Beta',
                'available_for_purchase': True,
            },
            {
                '_id': self.remaining_running_meme_id,
                'asset_id': self.remaining_running_meme_asset_id,
                'filename': self.remaining_running_meme_filename,
                'display_name': 'Run Charlie',
                'available_for_purchase': True,
            },
        ])
        self.running_meme_assets = MemoryAssetCollection([
            {'_id': self.running_meme_asset_id, 'filename': self.running_meme_filename},
            {'_id': self.unavailable_running_meme_asset_id, 'filename': self.unavailable_running_meme_filename},
            {'_id': self.favorite_running_meme_asset_id, 'filename': self.favorite_running_meme_filename},
            {'_id': self.remaining_running_meme_asset_id, 'filename': self.remaining_running_meme_filename},
        ])
        self.themes = MemoryAssetCollection([
            {
                '_id': routes.STANDARD_THEME_ID,
                'name': 'Streamerling',
                'primary_color': '#f472b6',
                'accent_color': '#ec4899',
                'background_image_exists': False,
                'background_opacity': 0,
                'background_image_name': None,
                'is_standard': True,
            },
            {
                '_id': self.theme_id,
                'name': 'Sample Theme',
                'primary_color': '#38bdf8',
                'accent_color': '#14b8a6',
                'background_image_exists': False,
                'background_opacity': 0,
                'background_image_name': None,
                'is_standard': False,
            },
            {
                '_id': self.unavailable_theme_id,
                'name': 'Unavailable Theme',
                'primary_color': '#111111',
                'accent_color': '#eeeeee',
                'background_image_exists': False,
                'background_opacity': 0,
                'background_image_name': None,
                'is_standard': False,
            },
        ])
        self.user = {
            '_id': self.user_id,
            'username': 'shop-user',
            'rank': 'User',
            'points': 250,
        }
        self.users = MemoryUsers([self.user])
        self.sounds = MemoryAssetCollection([
            {'_id': self.sound_id, 'name': 'sound', 'pricing_name': 'sound', 'file': 'sound.mp3'},
            {'_id': self.other_sound_id, 'name': 'unavailable', 'pricing_name': 'unavailable', 'file': 'unavailable.mp3'},
        ])
        self.emojis = MemoryAssetCollection([
            {'_id': self.emoji_id, 'name': 'party', 'pricing_name': 'party', 'file': 'party.png'},
        ])
        self.ownership = MemoryCollection()
        self.purchases = MemoryShopPurchases()
        self.favorites = MemorySoundFavorites()
        self.transactions = MemoryTransactions()
        self.obs_filter_presets = MemoryAssetCollection()
        self.obs_videos = MemoryCollection([
            {
                'slug': 'shown-video',
                'display_name': 'Shown video',
                'target': {
                    'scene_name': 'Main',
                    'scene_item_id': 1,
                    'source_name': 'Shown video',
                    'input_kind': 'ffmpeg_source',
                },
                'visible': True,
                'available': True,
                'created_at': datetime.now(timezone.utc),
            },
            {
                'slug': 'hidden-video',
                'display_name': 'Hidden video',
                'target': {
                    'scene_name': 'Main',
                    'scene_item_id': 2,
                    'source_name': 'Hidden video',
                    'input_kind': 'ffmpeg_source',
                },
                'visible': False,
                'available': True,
                'created_at': datetime.now(timezone.utc),
            },
        ])
        self.pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        self.pricing['catalog']['sound']['items']['unavailable'] = -1
        self.pricing['catalog']['emoji']['items']['party'] = 35
        self.pricing['catalog']['theme']['items'][str(self.unavailable_theme_id)] = -1
        self.pricing['catalog']['running_meme']['purchase_items'][str(self.running_meme_id)] = 75
        self.pricing['catalog']['running_meme']['purchase_items'][
            str(self.unavailable_running_meme_id)
        ] = -1
        self.ranks = Mock()
        self.permissions = Mock()
        self.patches = [
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colsounds', self.sounds),
            patch.object(routes, 'colemojis', self.emojis),
            patch.object(routes, 'colthemes', self.themes),
            patch.object(routes, 'colrunningmemes', self.running_memes),
            patch.object(routes, 'colrunningmemeassets', self.running_meme_assets),
            patch.object(routes, 'colassetownership', self.ownership),
            patch.object(routes, 'colshoppurchases', self.purchases),
            patch.object(routes, 'colsoundfavorites', self.favorites),
            patch.object(routes, 'colpointtransactions', self.transactions),
            patch.object(routes, 'colranks', self.ranks),
            patch.object(routes, 'colpermissions', self.permissions),
            patch.object(routes, 'colobsvideos', self.obs_videos),
            patch.object(routes, 'colobsfilterpresets', self.obs_filter_presets),
            patch.object(routes, 'load_point_pricing', side_effect=lambda: copy.deepcopy(self.pricing)),
            patch.object(routes, 'PUBLIC_DIR', str(self.public_dir)),
            patch.object(routes, 'RUNNING_MEME_DIR', str(self.running_meme_dir)),
        ]
        for active_patch in self.patches:
            active_patch.start()
        configure_role_permissions(routes, self.ranks, self.permissions)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-only-secret'
        routes.registerroutes(self.app, None)
        self.client = self.app.test_client()
        self.addCleanup(self.stop_patches)
        self.addCleanup(self.asset_temp_dir.cleanup)

    def stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def buy(
        self,
        asset_type='sound',
        asset_id=None,
        request_id='10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        expected_price=None,
    ):
        return routes.purchase_catalog_asset(
            self.user,
            asset_type,
            str(asset_id or self.sound_id),
            request_id,
            expected_price,
        )

    def test_catalog_uses_defaults_and_marks_unavailable_exceptions(self):
        catalog = routes.list_shop_assets(self.user)

        sound_by_name = {asset['name']: asset for asset in catalog['sound']}
        self.assertEqual(sound_by_name['sound']['price'], 100)
        self.assertEqual(sound_by_name['sound']['status'], 'available')
        self.assertEqual(sound_by_name['unavailable']['price'], -1)
        self.assertEqual(sound_by_name['unavailable']['status'], 'unavailable')
        self.assertEqual(catalog['emoji'][0]['price'], 35)
        theme_by_name = {asset['name']: asset for asset in catalog['theme']}
        self.assertEqual(theme_by_name['Streamerling']['status'], 'owned')
        self.assertEqual(theme_by_name['Sample Theme']['price'], 10000)
        self.assertEqual(theme_by_name['Sample Theme']['status'], 'available')
        self.assertEqual(theme_by_name['Unavailable Theme']['status'], 'unavailable')

    def test_catalog_includes_current_video_visibility(self):
        catalog = routes.list_shop_assets(self.user)
        videos_by_slug = {video['slug']: video for video in catalog['obs_videos']}
        rewards_by_id = {reward['id']: reward for reward in catalog['obs_rewards']}

        self.assertTrue(videos_by_slug['shown-video']['visible'])
        self.assertFalse(videos_by_slug['hidden-video']['visible'])
        self.assertEqual(rewards_by_id['video_show_all']['price'], 100)
        self.assertEqual(rewards_by_id['video_hide_all']['price'], 100)
        self.assertEqual(rewards_by_id['video_show_all']['status'], 'available')
        self.assertEqual(rewards_by_id['video_hide_all']['status'], 'available')

    def test_catalog_groups_purchasable_owned_then_unavailable_alphabetically(self):
        available_sound_id = ObjectId()
        owned_sound_id = ObjectId()
        available_emoji_id = ObjectId()
        unavailable_emoji_id = ObjectId()
        self.sounds.documents.extend([
            {'_id': available_sound_id, 'name': 'a-available', 'pricing_name': 'a-available', 'file': 'a.mp3'},
            {'_id': owned_sound_id, 'name': 'z-owned', 'pricing_name': 'z-owned', 'file': 'z.mp3'},
        ])
        self.emojis.documents.extend([
            {'_id': available_emoji_id, 'name': 'a-available', 'pricing_name': 'a-available', 'file': 'a.png'},
            {'_id': unavailable_emoji_id, 'name': 'z-unavailable', 'pricing_name': 'z-unavailable', 'file': 'z.png'},
        ])
        self.pricing['catalog']['emoji']['items']['z-unavailable'] = -1
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'sound',
            'asset_id': self.sound_id,
        })
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'sound',
            'asset_id': owned_sound_id,
        })
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'emoji',
            'asset_id': self.emoji_id,
        })

        catalog = routes.list_shop_assets(self.user)

        self.assertEqual(
            [asset['name'] for asset in catalog['sound']],
            ['a-available', 'sound', 'z-owned', 'unavailable'],
        )
        self.assertEqual(
            [asset['status'] for asset in catalog['sound']],
            ['available', 'owned', 'owned', 'unavailable'],
        )
        self.assertEqual(
            [asset['name'] for asset in catalog['emoji']],
            ['a-available', 'party', 'z-unavailable'],
        )
        self.assertEqual(
            [asset['status'] for asset in catalog['emoji']],
            ['available', 'owned', 'unavailable'],
        )

    def test_catalog_sorts_numeric_asset_names_naturally(self):
        numeric_names = ['21', '6', '67', '7']
        self.sounds.documents.extend(
            {
                '_id': ObjectId(),
                'name': name,
                'pricing_name': name,
                'file': f'{name}.mp3',
            }
            for name in numeric_names
        )
        self.emojis.documents.extend(
            {
                '_id': ObjectId(),
                'name': name,
                'pricing_name': name,
                'file': f'{name}.png',
            }
            for name in numeric_names
        )
        for item, name in zip(self.running_memes.documents, numeric_names):
            item['display_name'] = name

        catalog = routes.list_shop_assets(self.user)

        self.assertEqual(
            [asset['name'] for asset in catalog['sound'] if asset['name'].isdigit()],
            ['6', '7', '21', '67'],
        )
        self.assertEqual(
            [asset['name'] for asset in catalog['emoji'] if asset['name'].isdigit()],
            ['6', '7', '21', '67'],
        )
        self.assertEqual(
            [asset['name'] for asset in catalog['running_meme']],
            ['6', '7', '21', '67'],
        )

    def test_purchase_debits_once_and_grants_stable_id_ownership(self):
        first, first_status = self.buy()
        second, second_status = self.buy()

        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual(first['points'], 150)
        self.assertTrue(second['duplicate'])
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 150)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(self.ownership.documents[0]['asset_id'], self.sound_id)
        self.assertEqual(len(self.transactions.documents), 1)
        transaction = next(iter(self.transactions.documents.values()))
        self.assertEqual(transaction['action_type'], 'shop_purchase')
        self.assertEqual(transaction['amount'], -100)
        catalog = routes.list_shop_assets(self.user)
        self.assertEqual(
            next(asset for asset in catalog['sound'] if asset['asset_id'] == str(self.sound_id))['status'],
            'owned',
        )

    def test_archive_purchases_are_separate_permanent_and_not_discounted_for_vip(self):
        self.pricing['archive'].update({
            'facememe_access': 60, 'facememe_download': 40,
            'imagememe_access': 75, 'imagememe_download': 25,
        })
        with patch.object(routes, 'role_permissions', return_value={
            'capabilities': {'admin_console': False, 'discount_percent': 50},
        }):
            result, status = self.buy('archive', 'facememe_download', expected_price=40)
            self.assertEqual((status, result['code']), (403, 'archive_access_required'))
            access, status = self.buy('archive', 'facememe_access', expected_price=60)
            self.assertEqual((status, access['points']), (200, 190))
            self.assertTrue(routes.has_archive_entitlement(self.user, 'facememe'))
            self.assertFalse(routes.has_archive_entitlement(self.user, 'imagememe'))
            self.assertFalse(routes.has_archive_entitlement(self.user, 'facememe', 'download'))
            duplicate, status = self.buy('archive', 'facememe_access', expected_price=60)
            self.assertEqual((status, duplicate['points'], duplicate['duplicate']), (200, 190, True))
            download, status = self.buy(
                'archive', 'facememe_download',
                request_id='10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4b', expected_price=40,
            )
            self.assertEqual((status, download['points']), (200, 150))
            self.assertTrue(routes.has_archive_entitlement(self.user, 'facememe', 'download'))
            self.assertFalse(routes.has_archive_entitlement(self.user, 'imagememe', 'download'))
        self.assertEqual(len(self.transactions.documents), 2)

    def test_archive_purchase_rejects_stale_unavailable_and_insufficient_prices(self):
        self.pricing['archive']['facememe_access'] = 300
        result, status = self.buy('archive', 'facememe_access', expected_price=100)
        self.assertEqual((status, result['code']), (409, 'price_changed'))
        result, status = self.buy('archive', 'facememe_access', expected_price=300)
        self.assertEqual((status, result['code']), (402, 'insufficient_points'))
        self.assertFalse(self.ownership.documents)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.pricing['archive']['imagememe_access'] = -1
        result, status = self.buy(
            'archive', 'imagememe_access',
            request_id='10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4b', expected_price=0,
        )
        self.assertEqual((status, result['code']), (403, 'asset_unavailable'))

    def test_archive_concurrent_purchase_charges_once(self):
        self.pricing['archive']['facememe_access'] = 60
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(
                lambda request_id: self.buy('archive', 'facememe_access', request_id, 60),
                ('10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                 '10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4b'),
            ))
        self.assertTrue(all(status == 200 for _, status in results))
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 190)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(len(self.transactions.documents), 1)
    def test_archive_status_is_per_account_and_admin_must_unlock_for_free(self):
        self.pricing['archive']['facememe_access'] = 60
        self.assertEqual(self.client.get('/archive/status').status_code, 401)
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)
        with patch.object(routes, 'role_permissions', return_value={
            'capabilities': {'admin_console': False, 'discount_percent': 50},
        }):
            section = self.client.get('/archive/status').json['sections']['facememe']
            self.assertEqual(section['access_price'], 60)
            self.assertFalse(section['access'])
            self.assertFalse(section['download'])
        with patch.object(routes, 'has_permission', return_value=True):
            section = self.client.get('/archive/status').json['sections']['facememe']
            self.assertEqual(section['access_price'], 0)
            self.assertFalse(section['access'])
            self.assertFalse(section['download'])
            denied, status = self.buy('archive', 'facememe_download', expected_price=0)
            self.assertEqual((status, denied['code']), (403, 'archive_access_required'))
            access, status = self.buy('archive', 'facememe_access', expected_price=0)
            self.assertEqual((status, access['points']), (200, 250))
            section = self.client.get('/archive/status').json['sections']['facememe']
            self.assertTrue(section['access'])
            self.assertFalse(section['download'])
            download, status = self.buy(
                'archive', 'facememe_download',
                request_id='10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4b', expected_price=0,
            )
            self.assertEqual((status, download['points']), (200, 250))
            section = self.client.get('/archive/status').json['sections']['facememe']
            self.assertTrue(section['access'])
            self.assertTrue(section['download'])
            self.assertFalse(self.client.get('/archive/status').json['sections']['imagememe']['access'])
            self.assertEqual(len(self.transactions.documents), 0)

    def test_archive_status_finishes_a_purchase_after_a_ledger_failure(self):
        self.pricing['archive']['facememe_access'] = 60
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)
        self.transactions.fail_next = True
        response = self.client.post('/archive/purchase', json={
            'asset_id': 'facememe_access',
            'expected_price': 60,
            'request_id': '10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        })
        self.assertEqual(response.status_code, 503)
        self.assertTrue(self.users.find_one({'_id': self.user_id}).get('pending_point_operation'))
        status = self.client.get('/archive/status')
        self.assertEqual(status.status_code, 200)
        self.assertTrue(status.json['sections']['facememe']['access'])
        self.assertFalse(self.users.find_one({'_id': self.user_id}).get('pending_point_operation'))
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 190)
        self.assertEqual(len(self.transactions.documents), 1)

    def test_running_meme_catalog_uses_database_positions_and_effective_prices(self):
        catalog = routes.list_shop_assets(self.user)
        run_items = {asset['name']: asset for asset in catalog['running_meme']}

        self.assertEqual(run_items['Run Zulu']['price'], 75)
        self.assertEqual(run_items['Run Zulu']['status'], 'available')
        self.assertTrue(run_items['Run Zulu']['asset_exists'])
        self.assertEqual(run_items['Run Alpha']['status'], 'unavailable')
        self.assertFalse(run_items['Run Alpha']['owned'])
        self.assertNotIn('Random', run_items)

    def test_obs_send_your_chaos_prices_use_rank_discounts_and_admin_exemption(self):
        rank_profiles = (
            (
                {'capabilities': {'admin_console': False, 'discount_percent': 50}},
                50,
            ),
            (
                {'capabilities': {'admin_console': True, 'discount_percent': 0}},
                0,
            ),
        )
        for profile, expected_price in rank_profiles:
            with self.subTest(expected_price=expected_price), patch.object(
                routes,
                'role_permissions',
                return_value=profile,
            ):
                rewards = routes.list_shop_assets(self.user)['obs_rewards']

                self.assertTrue(rewards)
                self.assertTrue(all(
                    reward['price'] == expected_price
                    for reward in rewards
                ))

    def test_running_meme_purchase_is_not_discounted_and_uses_stable_position_identity(self):
        with patch.object(
            routes,
            'role_permissions',
            return_value={'capabilities': {'admin_console': False, 'discount_percent': 50}},
        ):
            result, status = self.buy(
                'running_meme',
                self.running_meme_id,
                request_id='110ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
                expected_price=75,
            )

        self.assertEqual(status, 200)
        self.assertEqual(result['points'], 175)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 175)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(self.ownership.documents[0]['asset_type'], 'running_meme')
        self.assertEqual(self.ownership.documents[0]['asset_id'], self.running_meme_id)
        transaction = next(iter(self.transactions.documents.values()))
        self.assertEqual(transaction['amount'], -75)

    def test_running_meme_purchase_rejects_stale_client_price_without_charging(self):
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)
        response = self.client.post('/shop/purchase', json={
            'asset_type': 'running_meme',
            'asset_id': str(self.running_meme_id),
            'request_id': '120ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
            'expected_price': 1,
        })
        result = response.get_json()
        status = response.status_code

        self.assertEqual(status, 409)
        self.assertEqual(result['code'], 'price_changed')
        self.assertEqual(result['price'], 75)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(self.ownership.documents, [])

    def test_running_meme_insufficient_balance_does_not_create_purchase_or_ownership(self):
        self.users.update_one({'_id': self.user_id}, {'$set': {'points': 20}})

        result, status = self.buy(
            'running_meme',
            self.running_meme_id,
            request_id='170ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        self.assertEqual(status, 402)
        self.assertEqual(result['code'], 'insufficient_points')
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 20)
        self.assertEqual(self.ownership.documents, [])
        self.assertEqual(len(self.transactions.documents), 0)

    def test_running_meme_purchase_rejects_unavailable_and_random_without_charge(self):
        unavailable, unavailable_status = self.buy(
            'running_meme',
            self.unavailable_running_meme_id,
            request_id='130ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
        )
        random, random_status = self.buy(
            'running_meme',
            '65f0a0000000000000000000',
            request_id='140ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        self.assertEqual((unavailable_status, random_status), (403, 404))
        self.assertEqual(unavailable['code'], 'asset_unavailable')
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(self.ownership.documents, [])

    def test_running_meme_purchase_ignores_legacy_availability_fields(self):
        self.running_memes.update_one(
            {'_id': self.running_meme_id},
            {'$set': {
                'available': False,
                'available_for_purchase': False,
            }},
        )

        result, status = self.buy(
            'running_meme',
            self.running_meme_id,
            request_id='140ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        self.assertEqual(status, 200)
        self.assertEqual(result['points'], 175)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 175)
        self.assertEqual(len(self.ownership.documents), 1)

    def test_running_meme_duplicate_and_concurrent_purchases_charge_once(self):
        request_ids = (
            '150ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
            '160ce68a-d1f7-4d18-a9f4-7458a6d8ed4a',
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda request_id: self.buy(
                    'running_meme',
                    self.running_meme_id,
                    request_id=request_id,
                ),
                request_ids,
            ))

        self.assertEqual([status for _, status in results], [200, 200])
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 175)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(len(self.transactions.documents), 1)

    def test_running_meme_favorites_require_ownership_and_sort_oldest_then_name(self):
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)
        denied = self.client.post('/running-memes/favorites', json={
            'asset_id': str(self.running_meme_id),
            'favorite': True,
        })
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'running_meme',
            'asset_id': self.running_meme_id,
        })
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'running_meme',
            'asset_id': self.favorite_running_meme_id,
        })
        self.favorites.insert_one({
            'user_id': self.user_id,
            'asset_type': 'running_meme',
            'asset_id': self.favorite_running_meme_id,
            'created_at': datetime.now(timezone.utc) - timedelta(minutes=1),
        })
        added = self.client.post('/running-memes/favorites', json={
            'asset_id': str(self.running_meme_id),
            'favorite': True,
        })
        catalog = self.client.get('/shop/catalog')
        removed = self.client.post('/running-memes/favorites', json={
            'asset_id': str(self.running_meme_id),
            'favorite': False,
        })

        self.assertEqual(denied.status_code, 403)
        self.assertEqual(added.get_json()['favorite'], True)
        self.assertTrue(next(
            item for item in catalog.get_json()['running_meme']
            if item['asset_id'] == str(self.running_meme_id)
        )['favorite'])
        self.assertEqual(
            [item['name'] for item in catalog.get_json()['running_meme']],
            ['Run Beta', 'Run Zulu', 'Run Alpha', 'Run Charlie'],
        )
        self.assertEqual(removed.get_json()['favorite'], False)
        self.assertFalse(any(
            favorite.get('asset_type') == 'running_meme'
            for favorite in self.favorites.documents
            if favorite.get('asset_id') == self.running_meme_id
        ))

    def test_theme_purchase_uses_stable_id_ownership_and_debits_once(self):
        self.users.update_one(
            {'_id': self.user_id},
            {'$set': {'points': 20000}},
        )
        request_id = '70ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'

        first, first_status = self.buy(
            'theme',
            self.theme_id,
            request_id=request_id,
            expected_price=10000,
        )
        duplicate, duplicate_status = self.buy(
            'theme',
            self.theme_id,
            request_id=request_id,
            expected_price=10000,
        )

        self.assertEqual((first_status, duplicate_status), (200, 200))
        self.assertEqual(first['points'], 10000)
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 10000)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(self.ownership.documents[0]['asset_type'], 'theme')
        self.assertEqual(self.ownership.documents[0]['asset_id'], self.theme_id)
        self.assertEqual(len(self.transactions.documents), 1)

    def test_unavailable_theme_is_visible_but_cannot_be_purchased(self):
        catalog = routes.list_shop_assets(self.user)
        unavailable = next(
            asset for asset in catalog['theme']
            if asset['asset_id'] == str(self.unavailable_theme_id)
        )

        result, status = self.buy(
            'theme',
            self.unavailable_theme_id,
            request_id='80ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        self.assertEqual(unavailable['status'], 'unavailable')
        self.assertEqual(unavailable['price'], -1)
        self.assertEqual(status, 403)
        self.assertEqual(result['code'], 'asset_unavailable')
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(self.ownership.documents, [])

    def test_theme_preference_requires_ownership_and_persists(self):
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)

        initial = self.client.get('/account/theme')
        denied = self.client.put('/account/theme', json={'theme_id': str(self.theme_id)})
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'theme',
            'asset_id': self.theme_id,
        })
        saved = self.client.put('/account/theme', json={'theme_id': str(self.theme_id)})
        retrieved = self.client.get('/account/theme')

        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.get_json()['selected_theme_id'], str(routes.STANDARD_THEME_ID))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(retrieved.get_json()['selected_theme_id'], str(self.theme_id))
        self.assertEqual(
            self.users.find_one({'_id': self.user_id})['theme_id'],
            str(self.theme_id),
        )

    def test_concurrent_purchase_requests_for_same_asset_charge_once(self):
        request_ids = (
            '50ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            '60ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda request_id: self.buy(request_id=request_id),
                request_ids,
            ))

        self.assertEqual([status for _, status in results], [200, 200])
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 150)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(len(self.transactions.documents), 1)

    def test_zero_price_is_free_but_minus_one_is_unavailable(self):
        self.pricing['catalog']['emoji']['items']['party'] = 0
        free, free_status = self.buy('emoji', self.emoji_id)
        unavailable, unavailable_status = self.buy(
            'sound',
            self.other_sound_id,
            request_id='30ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        self.assertEqual(free_status, 200)
        self.assertEqual(free['points'], 250)
        self.assertEqual(unavailable_status, 403)
        self.assertEqual(unavailable['code'], 'asset_unavailable')
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(len(self.ownership.documents), 1)
        self.assertEqual(self.transactions.documents, {})

    def test_minus_one_exception_is_unavailable_to_buy_but_admin_can_still_use_asset(self):
        self.pricing['catalog']['emoji']['items']['party'] = -1

        catalog = routes.list_shop_assets(self.user)
        unavailable = next(asset for asset in catalog['emoji'] if asset['name'] == 'party')
        purchase, status = self.buy('emoji', self.emoji_id)

        self.assertEqual(unavailable['status'], 'unavailable')
        self.assertEqual(unavailable['price'], -1)
        self.assertEqual(status, 403)
        self.assertEqual(purchase['code'], 'asset_unavailable')
        admin = {'_id': ObjectId(), 'rank': 'Admin'}
        with patch.object(routes, 'has_permission', return_value=True):
            usable_emojis = routes.list_usable_assets(admin, 'emoji')
        self.assertEqual([asset['name'] for asset in usable_emojis], ['party'])

    def test_stale_displayed_price_is_rejected_before_charging(self):
        response, status = self.buy(expected_price=99)

        self.assertEqual(status, 409)
        self.assertEqual(response['code'], 'price_changed')
        self.assertEqual(response['price'], 100)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(self.ownership.documents, [])

    def test_minus_one_default_is_unavailable(self):
        self.pricing['catalog']['sound']['default'] = -1

        response, status = self.buy(expected_price=100)

        self.assertEqual(status, 403)
        self.assertEqual(response['code'], 'asset_unavailable')
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(self.ownership.documents, [])

    def test_insufficient_balance_can_be_retried_after_balance_changes(self):
        self.users.documents[0]['points'] = 50
        response, status = self.buy()
        self.assertEqual(status, 402)
        self.assertEqual(response['code'], 'insufficient_points')
        self.assertEqual(self.ownership.documents, [])

        self.users.documents[0]['points'] = 150
        retried, retry_status = self.buy(request_id='20ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a')

        self.assertEqual(retry_status, 200)
        self.assertEqual(retried['points'], 50)
        self.assertEqual(len(self.ownership.documents), 1)

    def test_request_id_cannot_be_reused_for_a_different_asset(self):
        self.buy()
        conflict, status = self.buy(
            asset_id=self.other_sound_id,
            request_id='10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        self.assertEqual(status, 409)
        self.assertEqual(conflict['code'], 'request_id_conflict')
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 150)

    def test_retry_completes_pending_ledger_without_second_debit(self):
        self.transactions.fail_next = True
        first, first_status = self.buy()
        retry, retry_status = self.buy()

        self.assertEqual(first_status, 503)
        self.assertEqual(retry_status, 200)
        self.assertEqual(retry['points'], 150)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 150)
        self.assertEqual(len(self.transactions.documents), 1)
        self.assertNotIn('pending_point_operation', self.users.find_one({'_id': self.user_id}))

    def test_admin_capability_blocks_shop_purchase(self):
        with patch.object(routes, 'has_permission', return_value=True):
            result, status = self.buy()

        self.assertEqual(status, 403)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 250)
        self.assertEqual(self.ownership.documents, [])

    def test_shop_routes_use_authenticated_account_and_return_catalog(self):
        self.assertEqual(self.client.get('/shop/catalog').status_code, 401)
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)

        catalog = self.client.get('/shop/catalog')
        response = self.client.post('/shop/purchase', json={
            'asset_type': 'sound',
            'asset_id': str(self.sound_id),
            'request_id': '40ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            'expected_price': 100,
            'username': 'not-the-session-user',
            'user_id': str(ObjectId()),
        })

        self.assertEqual(catalog.status_code, 200)
        self.assertEqual(len(catalog.get_json()['sound']), 2)
        self.assertEqual(len(catalog.get_json()['theme']), 3)
        self.assertEqual(len(catalog.get_json()['running_meme']), 4)
        self.assertIn(
            'PS3 Filter',
            [
                preset['name']
                for preset in catalog.get_json()['obs_filter_presets']
            ],
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.ownership.documents[0]['user_id'], self.user_id)
        self.assertEqual(self.users.find_one({'_id': self.user_id})['points'], 150)

    def test_soundboard_sorts_numeric_names_naturally(self):
        for name in ('21', '6', '67', '7'):
            asset_id = ObjectId()
            self.sounds.documents.append({
                '_id': asset_id,
                'name': name,
                'file': f'{name}.mp3',
            })
            self.ownership.insert_one({
                'user_id': self.user_id,
                'asset_type': 'sound',
                'asset_id': asset_id,
            })
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)

        response = self.client.get('/soundboardlist')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [asset['name'] for asset in response.get_json()],
            ['6', '7', '21', '67'],
        )

    def test_soundboard_lists_favorites_oldest_first_then_other_sounds_alphabetically(self):
        alpha_id = ObjectId()
        zulu_id = ObjectId()
        self.sounds.documents.extend([
            {'_id': alpha_id, 'name': 'alpha', 'file': 'alpha.mp3'},
            {'_id': zulu_id, 'name': 'zulu', 'file': 'zulu.mp3'},
        ])
        for asset_id in (self.sound_id, self.other_sound_id, alpha_id, zulu_id):
            self.ownership.insert_one({
                'user_id': self.user_id,
                'asset_type': 'sound',
                'asset_id': asset_id,
            })
        added_at = datetime.now(timezone.utc)
        self.favorites.insert_one({
            'user_id': self.user_id,
            'asset_type': 'sound',
            'asset_id': self.other_sound_id,
            'created_at': added_at,
        })
        self.favorites.insert_one({
            'user_id': self.user_id,
            'asset_type': 'sound',
            'asset_id': self.sound_id,
            'created_at': added_at - timedelta(minutes=1),
        })
        self.favorites.insert_one({
            'user_id': ObjectId(),
            'asset_type': 'sound',
            'asset_id': zulu_id,
            'created_at': added_at - timedelta(days=1),
        })
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)

        response = self.client.get('/soundboardlist')

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(
            [asset['name'] for asset in result],
            ['sound', 'unavailable', 'alpha', 'zulu'],
        )
        self.assertEqual([asset['favorite'] for asset in result], [True, True, False, False])
        self.assertEqual([asset['play_cost'] for asset in result], [10, 10, 10, 10])

    def test_favorite_endpoint_requires_login_and_owned_sound_then_persists_toggle(self):
        self.assertEqual(
            self.client.post('/soundboard/favorites', json={
                'asset_id': str(self.sound_id),
                'favorite': True,
            }).status_code,
            401,
        )
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)

        denied = self.client.post('/soundboard/favorites', json={
            'asset_id': str(self.sound_id),
            'favorite': True,
        })
        self.assertEqual(denied.status_code, 403)
        self.ownership.insert_one({
            'user_id': self.user_id,
            'asset_type': 'sound',
            'asset_id': self.sound_id,
        })

        added = self.client.post('/soundboard/favorites', json={
            'asset_id': str(self.sound_id),
            'favorite': True,
        })
        removed = self.client.post('/soundboard/favorites', json={
            'asset_id': str(self.sound_id),
            'favorite': False,
        })

        self.assertEqual(added.get_json()['favorite'], True)
        self.assertEqual(removed.get_json()['favorite'], False)
        self.assertEqual(self.favorites.documents, [])


if __name__ == '__main__':
    unittest.main()
