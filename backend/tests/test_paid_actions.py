import copy
import base64
import http.client
import io
import socket
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from flask import Flask
from flask_socketio import SocketIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from PIL import Image
from pymongo.errors import DuplicateKeyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import imagememe_files
import routes
from backend.tests.permission_fixtures import configure_role_permissions


class InMemoryUsers:
    def __init__(self, account):
        self.account = copy.deepcopy(account)
        self.lock = threading.Lock()

    def find_one(self, query):
        with self.lock:
            if query.get('_id') != self.account['_id']:
                return None
            return copy.deepcopy(self.account)

    def find_one_and_update(self, query, update, return_document=None):
        with self.lock:
            if query.get('_id') != self.account['_id']:
                return None
            if self.account.get('pending_point_operation'):
                return None
            cost = query['$expr']['$gte'][1]
            if self.account.get('points', 0) < cost:
                return None
            self.account['points'] = self.account.get('points', 0) + update['$inc']['points']
            self.account.update(update['$set'])
            return copy.deepcopy(self.account)

    def update_one(self, query, update):
        with self.lock:
            if query.get('_id') != self.account['_id']:
                return SimpleNamespace(matched_count=0, modified_count=0)
            if 'pending_point_operation' in query:
                if self.account.get('pending_point_operation') != query['pending_point_operation']:
                    return SimpleNamespace(matched_count=0, modified_count=0)
                self.account.pop('pending_point_operation', None)
                return SimpleNamespace(matched_count=1, modified_count=1)
            if isinstance(update, list):
                request_id = query['refunded_action_ids']['$ne']
                refunds = self.account.setdefault('refunded_action_ids', [])
                if request_id in refunds:
                    return SimpleNamespace(matched_count=0, modified_count=0)
                self.account['points'] += update[0]['$set']['points']['$add'][1]
                refunds.append(request_id)
                return SimpleNamespace(matched_count=1, modified_count=1)
            return SimpleNamespace(matched_count=0, modified_count=0)


class InMemoryActions:
    def __init__(self, fail_insert=False):
        self.documents = {}
        self.lock = threading.Lock()
        self.fail_insert = fail_insert

    @staticmethod
    def _key(query):
        return query['user_id'], query['request_id']

    def find_one(self, query):
        with self.lock:
            if '_id' in query:
                return next(
                    (
                        copy.deepcopy(document)
                        for document in self.documents.values()
                        if document.get('_id') == query['_id']
                    ),
                    None,
                )
            document = self.documents.get(self._key(query))
            return copy.deepcopy(document) if document else None

    def find(self, query):
        with self.lock:
            documents = list(self.documents.values())
            comparison = query.get('$expr', {}).get('$gt')
            after = comparison[1] if comparison else None
            if after is not None:
                def bson_sort_key(value):
                    if isinstance(value, ObjectId):
                        return (7, value.binary)
                    if isinstance(value, str):
                        return (2, value)
                    return (0, repr(value))

                documents = [
                    document for document in documents
                    if document.get('_id') is not None
                    and bson_sort_key(document['_id']) > bson_sort_key(after)
                ]
            return InMemoryActionCursor(copy.deepcopy(documents))

    def insert_one(self, document):
        if self.fail_insert:
            raise RuntimeError('simulated action queue failure')
        with self.lock:
            key = document['user_id'], document['request_id']
            if key in self.documents:
                raise DuplicateKeyError('duplicate request')
            stored = copy.deepcopy(document)
            stored.setdefault('_id', ObjectId())
            self.documents[key] = stored

    def update_one(self, query, update):
        with self.lock:
            key = self._key(query)
            document = self.documents.get(key)
            if not document:
                return SimpleNamespace(matched_count=0, modified_count=0)
            if query.get('state') and document.get('state') != query['state']:
                return SimpleNamespace(matched_count=0, modified_count=0)
            document.update(update['$set'])
            return SimpleNamespace(matched_count=1, modified_count=1)


class InMemoryActionCursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, key, direction):
        def sort_key(document):
            value = document[key]
            if isinstance(value, ObjectId):
                return (7, value.binary)
            if isinstance(value, str):
                return (2, value)
            return (0, repr(value))

        self.documents.sort(key=sort_key, reverse=direction < 0)
        return self

    def __iter__(self):
        return iter(self.documents)


class InMemoryMemeArchives:
    def __init__(self):
        self.documents = {}

    def find_one(self, query):
        if '_id' in query:
            return copy.deepcopy(self.documents.get(query['_id']))
        return next(
            (
                copy.deepcopy(document)
                for document in self.documents.values()
                if all(document.get(key) == value for key, value in query.items())
            ),
            None,
        )

    def insert_one(self, document):
        if document['_id'] in self.documents:
            raise DuplicateKeyError('duplicate archive')
        if document.get('source_request_id') and any(
            all(
                existing.get(key) == document.get(key)
                for key in ('user_id', 'source_request_id', 'kind')
            )
            for existing in self.documents.values()
        ):
            raise DuplicateKeyError('duplicate archive identity')
        self.documents[document['_id']] = copy.deepcopy(document)

    def update_one(self, query, update):
        document = self.documents.get(query['_id'])
        if not document:
            return SimpleNamespace(matched_count=0, modified_count=0)
        document.update(update['$set'])
        return SimpleNamespace(matched_count=1, modified_count=1)


class InMemoryTransactions:
    def __init__(self):
        self.documents = {}
        self.fail_update = False

    def find_one(self, query):
        return copy.deepcopy(self.documents.get((query['user_id'], query['request_id'])))

    def update_one(self, query, update, upsert=False):
        if self.fail_update:
            raise RuntimeError('simulated ledger write failure')
        key = query['user_id'], query['request_id']
        if key not in self.documents:
            self.documents[key] = copy.deepcopy(update['$setOnInsert'])
            return SimpleNamespace(matched_count=0, modified_count=1, upserted_id=key)
        return SimpleNamespace(matched_count=1, modified_count=0, upserted_id=None)


class EventSocketRecorder:
    def __init__(self):
        self.handlers = {}
        self.emit = Mock()

    def on(self, event_name):
        def register(handler):
            self.handlers[event_name] = handler
            return handler

        return register


class PaidActionAccountingTests(unittest.TestCase):
    def setUp(self):
        self.user_id = ObjectId()
        self.account = {
            '_id': self.user_id,
            'username': 'points-user',
            'rank': 'User',
            'points': 10,
        }
        self.users = InMemoryUsers(self.account)
        self.actions = InMemoryActions()
        self.transactions = InMemoryTransactions()
        self.ranks = Mock()
        self.permissions = Mock()
        self.pricing = Mock()
        self.pricing.find_one.return_value = None
        self.patch_users = patch.object(routes, 'colusers', self.users)
        self.patch_transactions = patch.object(routes, 'colpointtransactions', self.transactions)
        self.patch_ranks = patch.object(routes, 'colranks', self.ranks)
        self.patch_permissions = patch.object(routes, 'colpermissions', self.permissions)
        self.patch_pricing = patch.object(routes, 'colpricing', self.pricing)
        self.patch_users.start()
        self.patch_transactions.start()
        self.patch_ranks.start()
        self.patch_permissions.start()
        self.patch_pricing.start()
        configure_role_permissions(routes, self.ranks, self.permissions)
        self.addCleanup(self.patch_users.stop)
        self.addCleanup(self.patch_transactions.stop)
        self.addCleanup(self.patch_ranks.stop)
        self.addCleanup(self.patch_permissions.stop)
        self.addCleanup(self.patch_pricing.stop)

    @staticmethod
    def document(action_type='normalmeme'):
        return {
            'action_type': action_type,
            'user': 'server-verified-user',
            'done': True,
        }

    def accept(self, request_id, action_type='normalmeme', account=None):
        return routes.accept_paid_action(
            self.actions,
            account or self.account,
            request_id,
            self.document(action_type),
        )

    def test_duplicate_request_is_charged_once(self):
        request_id = '10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'

        first, first_status = self.accept(request_id)
        second, second_status = self.accept(request_id)

        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual(self.users.account['points'], 5)
        self.assertTrue(second['duplicate'])
        self.assertEqual(len(self.actions.documents), 1)
        self.assertEqual(len(self.transactions.documents), 1)
        transaction = next(iter(self.transactions.documents.values()))
        self.assertEqual(transaction['user_id'], self.user_id)
        self.assertEqual(transaction['amount'], -5)

    def test_deleted_meme_action_cannot_be_charged_again_on_replay(self):
        request_id = '10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        self.assertEqual(self.accept(request_id)[1], 200)
        self.actions.documents.clear()
        result, status = self.accept(request_id)
        self.assertEqual(status, 409)
        self.assertEqual(result['code'], 'action_already_processed')
        self.assertEqual(self.users.account['points'], 5)
        self.assertEqual(len(self.actions.documents), 0)

    def test_per_sound_play_cost_is_reserved_and_charged_for_the_request(self):
        request_id = '20ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'

        result, status = routes.accept_paid_action(
            self.actions,
            self.account,
            request_id,
            self.document('soundmeme'),
            point_cost_override=8,
        )

        self.assertEqual(status, 200)
        self.assertEqual(result['points'], 2)
        action = next(iter(self.actions.documents.values()))
        self.assertEqual(action['point_cost'], 8)
        transaction = next(iter(self.transactions.documents.values()))
        self.assertEqual(transaction['amount'], -8)

    def test_concurrent_requests_cannot_overdraw_the_balance(self):
        self.users.account['points'] = 5
        barrier = threading.Barrier(2)
        request_ids = (
            'a0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            'b0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        )

        def submit(request_id):
            barrier.wait()
            return self.accept(request_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, request_ids))

        self.assertEqual(sum(status == 200 for _, status in results), 1)
        self.assertIn(next(status for _, status in results if status != 200), (402, 409))
        self.assertEqual(self.users.account['points'], 0)
        self.assertGreaterEqual(self.users.account['points'], 0)

    def test_insufficient_balance_does_not_accept_or_charge_action(self):
        self.users.account['points'] = 4

        result, status = self.accept('20ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a')

        self.assertEqual(status, 402)
        self.assertIn('costs 5 points', result['message'])
        self.assertEqual(self.users.account['points'], 4)
        self.assertEqual(
            next(iter(self.actions.documents.values()))['state'],
            'rejected',
        )

    def test_queue_failure_happens_before_any_point_deduction(self):
        actions = InMemoryActions(fail_insert=True)

        with self.assertRaisesRegex(RuntimeError, 'simulated action queue failure'):
            routes.accept_paid_action(
                actions,
                self.account,
                '30ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                self.document(),
            )

        self.assertEqual(self.users.account['points'], 10)
        self.assertNotIn('pending_point_operation', self.users.account)

    def test_admin_usage_is_free(self):
        admin = {**self.account, 'rank': 'Admin'}

        result, status = self.accept(
            '40ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            action_type='tts',
            account=admin,
        )

        self.assertEqual(status, 200)
        self.assertFalse(result['charged'])
        self.assertEqual(self.users.account['points'], 10)
        self.assertEqual(
            next(iter(self.actions.documents.values()))['point_cost'],
            0,
        )

    def test_admin_usage_is_free_with_explicit_send_your_chaos_price(self):
        admin = {**self.account, 'rank': 'Admin'}

        result, status = routes.accept_paid_action(
            self.actions,
            admin,
            '41ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            self.document('running_meme'),
            point_cost_override=25,
        )

        self.assertEqual(status, 200)
        self.assertFalse(result['charged'])
        self.assertEqual(self.users.account['points'], 10)
        self.assertEqual(
            next(iter(self.actions.documents.values()))['point_cost'],
            0,
        )

    def test_seeded_role_permissions_drive_panel_access_and_action_costs(self):
        admin = {**self.account, 'rank': 'Admin'}
        moderator = {**self.account, 'rank': 'Moderator'}
        vip = {**self.account, 'rank': 'VIP'}
        user = {**self.account, 'rank': 'User'}
        greawerling = {**self.account, 'rank': 'Greawerling'}
        greawerling_moderator = {**self.account, 'rank': 'Greawerling Moderator'}

        self.assertTrue(routes.has_permission(admin, 'panel_access'))
        self.assertTrue(routes.has_permission(admin, 'inspect_users'))
        self.assertTrue(routes.has_permission(moderator, 'panel_access'))
        self.assertTrue(routes.has_permission(moderator, 'inspect_users'))
        self.assertEqual(routes.public_usage_cost_fields(admin), {})
        self.assertEqual(routes.get_action_cost('normalmeme', admin), 0)
        self.assertEqual(routes.get_action_cost('normalmeme', vip), 3)
        self.assertEqual(routes.get_action_cost('normalmeme', user), 5)
        self.assertEqual(routes.get_action_cost('normalmeme', greawerling), 3)
        self.assertEqual(routes.get_action_cost('normalmeme', greawerling_moderator), 3)

    def test_vip_sound_action_uses_discounted_cost_once_across_retries(self):
        vip = {**self.account, 'rank': 'VIP'}
        request_id = 'c0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'

        first, first_status = self.accept(
            request_id,
            action_type='soundmeme',
            account=vip,
        )
        retry, retry_status = self.accept(
            request_id,
            action_type='soundmeme',
            account=vip,
        )

        self.assertEqual((first_status, retry_status), (200, 200))
        self.assertEqual(first['points'], 7)
        self.assertEqual(retry['points'], 7)
        self.assertTrue(retry['duplicate'])
        self.assertEqual(self.users.account['points'], 7)
        action = next(iter(self.actions.documents.values()))
        self.assertEqual(action['point_cost'], 3)
        self.assertTrue(action['charged'])
        self.assertEqual(
            [transaction['amount'] for transaction in self.transactions.documents.values()],
            [-3],
        )

    def test_failed_tts_refund_is_idempotent(self):
        request_id = '50ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action = {
            'user_id': self.user_id,
            'request_id': request_id,
            'point_cost': 5,
            'charged': True,
            'state': 'failed',
        }
        self.users.account['points'] = 5
        action_queue = InMemoryActions()
        action_queue.insert_one(action)
        self.transactions.fail_update = True
        with self.assertRaisesRegex(RuntimeError, 'simulated ledger write failure'):
            routes.refund_failed_action(action, action_queue)
        self.assertNotIn('refund_status', next(iter(action_queue.documents.values())))

        self.transactions.fail_update = False
        self.assertTrue(routes.refund_failed_action(action, action_queue))
        self.assertTrue(routes.refund_failed_action(action, action_queue))

        self.assertEqual(self.users.account['points'], 10)
        self.assertEqual(self.users.account['refunded_action_ids'], [request_id])
        self.assertEqual(
            next(iter(action_queue.documents.values()))['refund_status'],
            'refunded',
        )
        self.assertEqual(
            [transaction['amount'] for transaction in self.transactions.documents.values()],
            [5],
        )


class PaidActionRouteTests(unittest.TestCase):
    def setUp(self):
        self.user_id = ObjectId()
        self.account = {
            '_id': self.user_id,
            'username': 'verified-user',
            'rank': 'User',
            'points': 10,
        }
        self.users = InMemoryUsers(self.account)
        self.face_actions = InMemoryActions()
        self.normal_actions = InMemoryActions()
        self.tts_actions = InMemoryActions()
        self.sound_actions = InMemoryActions()
        self.transactions = InMemoryTransactions()
        self.sound_asset = {
            '_id': ObjectId(),
            'name': 'sound-file',
            'file': 'sound-file.mp3',
        }
        self.sound_assets = Mock()
        self.sound_assets.find_one.side_effect = lambda query: (
            self.sound_asset
            if query.get('name') == self.sound_asset['name']
            or query.get('_id') == self.sound_asset['_id']
            else None
        )
        self.asset_ownership = Mock()
        self.asset_ownership.find_one.return_value = {
            'user_id': self.user_id,
            'asset_type': 'sound',
            'asset_id': self.sound_asset['_id'],
        }
        self.pricing = Mock()
        self.pricing.find_one.return_value = None
        self.ranks = Mock()
        self.permissions = Mock()
        self.app = Flask(__name__, static_folder=None)
        self.app.secret_key = 'test-only-secret'
        routes.registerroutes(self.app, None)
        self.client = self.app.test_client()
        self.media_temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_temp_dir.cleanup)
        self.public_dir = Path(self.media_temp_dir.name) / 'public'
        self.public_dir.mkdir()
        self.base_dir = self.public_dir / 'img' / 'meme' / 'imagememe' / 'base'
        self.archive_dir = self.public_dir / 'img' / 'meme' / 'imagememe' / 'archive'
        self.facememe_archive_dir = self.public_dir / 'img' / 'meme' / 'facememe' / 'archive'
        self.facememe_template_path = self.public_dir / 'img' / 'meme' / 'facememe' / 'facememe-template-placeholder.png'
        self.facememe_template_path.parent.mkdir(parents=True)
        Image.new('RGBA', (240, 166), (11, 22, 33, 255)).save(
            self.facememe_template_path,
            format='PNG',
        )
        self.base_dir_patch = patch.object(routes, 'IMAGEMEME_BASE_DIR', str(self.base_dir))
        self.public_dir_patch = patch.object(routes, 'PUBLIC_DIR', str(self.public_dir))
        self.archive_dir_patch = patch.object(
            routes,
            'IMAGEMEME_ARCHIVE_DIR',
            str(self.archive_dir),
        )
        self.facememe_archive_dir_patch = patch.object(
            routes,
            'FACEMEME_ARCHIVE_DIR',
            str(self.facememe_archive_dir),
        )
        self.facememe_template_patch = patch.object(
            routes,
            'FACEMEME_TEMPLATE_PATH',
            str(self.facememe_template_path),
        )
        self.base_dir_patch.start()
        self.public_dir_patch.start()
        self.archive_dir_patch.start()
        self.facememe_archive_dir_patch.start()
        self.facememe_template_patch.start()
        self.addCleanup(self.base_dir_patch.stop)
        self.addCleanup(self.public_dir_patch.stop)
        self.addCleanup(self.archive_dir_patch.stop)
        self.addCleanup(self.facememe_archive_dir_patch.stop)
        self.addCleanup(self.facememe_template_patch.stop)
        self.meme_archives = InMemoryMemeArchives()
        self.patches = [
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colranks', self.ranks),
            patch.object(routes, 'colpermissions', self.permissions),
            patch.object(routes, 'colfacememe', self.face_actions),
            patch.object(routes, 'colimagememe', self.normal_actions),
            patch.object(routes, 'colttsmeme', self.tts_actions),
            patch.object(routes, 'colsoundactions', self.sound_actions),
            patch.object(routes, 'colsounds', self.sound_assets),
            patch.object(routes, 'colassetownership', self.asset_ownership),
            patch.object(routes, 'colpointtransactions', self.transactions),
            patch.object(routes, 'colpricing', self.pricing),
            patch.object(routes, 'colchat', SimpleNamespace(count_documents=lambda _query: 0)),
            patch.object(routes, 'colmemearchives', self.meme_archives),
        ]
        for active_patch in self.patches:
            active_patch.start()
        configure_role_permissions(routes, self.ranks, self.permissions)
        self.addCleanup(self._stop_patches)
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.user_id)

    def _stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def test_tts_queue_includes_the_current_users_rank_color(self):
        message_id = ObjectId()
        rank_id = ObjectId()
        tts_collection = Mock()
        tts_collection.find_one.return_value = {
            '_id': message_id,
            'created': 'yes',
            'done': False,
            'filepath': f'static/sounds/tts/{message_id}_tts.wav',
            'text': 'hello',
            'user': 'verified-user',
        }
        users = Mock()
        users.find_one.return_value = {
            '_id': self.user_id,
            'username': 'verified-user',
            'rank_id': rank_id,
        }
        ranks = Mock()
        ranks.find_one.return_value = {
            '_id': rank_id,
            'rank': 'VIP',
            'color': '#cc33aa',
        }

        with (
            patch.object(routes, 'colttsmeme', tts_collection),
            patch.object(routes, 'colusers', users),
            patch.object(routes, 'colranks', ranks),
        ):
            response = self.client.get('/ttsmeme/next')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {
            'id': str(message_id),
            'filepath': f'/static/sounds/tts/{message_id}_tts.wav',
            'text': 'hello',
            'user': 'verified-user',
            'rank_color': '#cc33aa',
        })

    def test_imagememe_routes_and_legacy_static_asset_paths(self):
        image_meme = {'image': '/img/meme/imagememe/base/current.jpg'}
        with patch.object(routes, 'lastimagememe', return_value=image_meme):
            current_route = self.client.get('/imagememe/next')
            legacy_route = self.client.get('/normalmeme/next')

        self.assertEqual(current_route.status_code, 200)
        self.assertEqual(current_route.get_json(), image_meme)
        self.assertEqual(legacy_route.status_code, 200)
        self.assertEqual(legacy_route.get_json(), image_meme)

        legacy_asset_path = 'img/meme/normalmeme/archive/legacy.jpg'
        current_asset = self.public_dir / 'img' / 'meme' / 'imagememe' / 'archive' / 'legacy.jpg'
        current_asset.parent.mkdir(parents=True, exist_ok=True)
        current_asset.write_bytes(b'legacy media compatibility')
        media_response = self.client.get(f'/static/{legacy_asset_path}')
        self.assertEqual(media_response.status_code, 200)
        self.assertEqual(media_response.data, b'legacy media compatibility')
        media_response.close()

        self.assertEqual(
            imagememe_files.normalize_imagememe_public_path(
                'img/meme/normalmeme/normalmeme-template.avif'
            ),
            'img/meme/imagememe/imagememe-template-placeholder.png',
        )

    def test_form_uses_authenticated_username_not_submitted_username(self):
        response = self.client.post(
            '/handle_post',
            data={
                'request_id': '60ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'user': 'forged-user',
                'top_text_facememe': 'hello',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['points'], 5)
        self.assertEqual(
            response.get_json()['facememe_archive'],
            {
                'request_id': '60ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'toptext': 'hello',
                'bottomtext': '',
            },
        )
        action = next(iter(self.face_actions.documents.values()))
        self.assertEqual(action['user'], 'verified-user')
        self.assertEqual(action['user_id'], self.user_id)

    def test_blank_facememe_submission_clears_display_without_archiving(self):
        request_id = '64ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        response = self.client.post(
            '/handle_post',
            data={
                'request_id': request_id,
                'meme_action_type': 'facemememe',
                'top_text_facememe': '',
                'bottom_text_facememe': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['points'], 5)
        self.assertNotIn('facememe_archive', response.get_json())
        action = next(iter(self.face_actions.documents.values()))
        self.assertEqual(action['toptext'], '')
        self.assertEqual(action['bottomtext'], '')
        self.assertEqual(action['state'], 'accepted')
        self.assertFalse(action['done'])

        archive_response = self.client.post(
            '/facememe/archive',
            data={'request_id': request_id},
        )
        self.assertEqual(archive_response.status_code, 200)
        self.assertTrue(archive_response.get_json()['skipped'])
        self.assertEqual(self.meme_archives.documents, {})

    def test_blank_imagememe_submission_resets_display_without_archiving(self):
        request_id = '63ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        response = self.client.post(
            '/handle_post',
            data={
                'request_id': request_id,
                'meme_action_type': 'normalmeme',
                'image_normalmeme': '',
                'top_text_normalmeme': '',
                'bottom_text_normalmeme': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['points'], 5)
        self.assertNotIn('normalmeme_archive', response.get_json())
        action = next(iter(self.normal_actions.documents.values()))
        self.assertEqual(action['image'], '')
        self.assertEqual(action['toptext'], '')
        self.assertEqual(action['bottomtext'], '')
        self.assertEqual(action['state'], 'accepted')
        self.assertFalse(action['done'])

        archive_response = self.client.post(
            '/imagememe/archive',
            data={'request_id': request_id},
        )
        self.assertEqual(archive_response.status_code, 200)
        self.assertTrue(archive_response.get_json()['skipped'])
        self.assertEqual(self.meme_archives.documents, {})
        self.assertFalse(self.archive_dir.exists())

    def test_normalmeme_and_tts_retries_charge_five_points_once_each(self):
        image = Image.new('RGB', (640, 480), (25, 130, 210))
        source_image_path = Path(self.media_temp_dir.name) / 'representative.png'
        image.save(source_image_path, format='PNG')
        image_url = (
            'data:image/png;base64'
            + ','
            + base64.b64encode(source_image_path.read_bytes()).decode('ascii')
        )
        normal_request = {
            'request_id': '90ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            'image_normalmeme': image_url,
        }
        first_normal = self.client.post('/handle_post', data=normal_request)
        duplicate_normal = self.client.post('/handle_post', data=normal_request)
        changed_image = Image.new('RGB', (640, 480), (210, 45, 20))
        changed_image_data = io.BytesIO()
        changed_image.save(changed_image_data, format='PNG')
        conflicting_normal = self.client.post(
            '/handle_post',
            data={
                **normal_request,
                'image_normalmeme': (
                    'data:image/png;base64,'
                    + base64.b64encode(changed_image_data.getvalue()).decode('ascii')
                ),
            },
        )
        tts = self.client.post(
            '/handle_post',
            data={
                'request_id': 'a0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'text_ttsmeme': 'hello',
                'language': 'en',
            },
        )

        self.assertEqual(first_normal.status_code, 200)
        self.assertEqual(first_normal.get_json()['points'], 5)
        self.assertTrue(duplicate_normal.get_json()['duplicate'])
        self.assertEqual(duplicate_normal.get_json()['points'], 5)
        self.assertEqual(conflicting_normal.status_code, 409)
        self.assertEqual(tts.status_code, 200)
        self.assertEqual(tts.get_json()['points'], 0)
        self.assertEqual(self.users.account['points'], 0)
        self.assertEqual(len(self.normal_actions.documents), 1)
        self.assertEqual(len(self.tts_actions.documents), 1)
        self.assertEqual(
            [transaction['amount'] for transaction in self.transactions.documents.values()],
            [-5, -5],
        )
        base_files = list(self.base_dir.glob('*.jpg'))
        self.assertEqual(len(base_files), 1)
        self.assertEqual(list(self.archive_dir.glob('*.png')), [])

    def test_normalmeme_source_is_saved_only_under_base_and_existing_parent_files_are_preserved(self):
        image = Image.new('RGB', (640, 480), (25, 130, 210))
        source_image_path = Path(self.media_temp_dir.name) / 'representative.png'
        image.save(source_image_path, format='PNG')
        image_url = (
            'data:image/png;base64'
            + ','
            + base64.b64encode(source_image_path.read_bytes()).decode('ascii')
        )
        request_ids = [
            '10ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            '20ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            '30ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        ]
        active_dir = self.public_dir / 'img' / 'meme' / 'imagememe'
        active_dir.mkdir(parents=True)
        existing_parent_file = active_dir / 'existing.jpg'
        existing_parent_file.write_bytes(b'preserve existing source')

        with patch.object(routes, 'get_action_cost', return_value=0):
            for request_id in request_ids:
                response = self.client.post(
                    '/handle_post',
                    data={
                        'request_id': request_id,
                        'image_normalmeme': image_url,
                        'top_text_normalmeme': 'local test',
                    },
                )
                self.assertEqual(response.status_code, 200, response.get_json())
                self.assertEqual(
                    {path.name for path in active_dir.glob('*.jpg')},
                    {'existing.jpg'},
                )

        latest_action = self.normal_actions.find_one({
            'request_id': request_ids[-1],
            'user_id': self.user_id,
        })
        self.assertEqual(
            latest_action['image'],
            f"/img/meme/imagememe/base/{request_ids[-1].replace('-', '')}.jpg",
        )
        with self.client.get('/static' + latest_action['image']) as response:
            self.assertEqual(response.status_code, 200)
            with Image.open(io.BytesIO(response.data)) as active_image:
                self.assertEqual(active_image.format, 'JPEG')
                self.assertEqual(active_image.size, (400, 300))

        text_only = self.client.post(
            '/handle_post',
            data={
                'request_id': '40ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'top_text_normalmeme': 'text-only test',
            },
        )
        self.assertEqual(text_only.status_code, 200, text_only.get_json())
        self.assertEqual(list(active_dir.glob('*.jpg')), [existing_parent_file])
        self.assertEqual(existing_parent_file.read_bytes(), b'preserve existing source')
        base_files = list(self.base_dir.glob('*.jpg'))
        self.assertEqual(len(base_files), 3)
        self.assertEqual(list(self.archive_dir.glob('*.png')), [])
        for path in base_files:
            with Image.open(path) as base_image:
                self.assertEqual(base_image.format, 'JPEG')
                self.assertEqual(base_image.size, (400, 300))

    def test_facememe_archive_saves_linked_transparent_and_template_composite(self):
        request_id = '65ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        sent = self.client.post(
            '/handle_post',
            data={
                'request_id': request_id,
                'top_text_facememe': 'TOP TEXT',
                'bottom_text_facememe': 'BOTTOM TEXT',
            },
        )
        self.assertEqual(sent.status_code, 200, sent.get_json())
        self.assertIn('facememe_archive', sent.get_json())

        rendered = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        rendered.putpixel((240, 160), (255, 255, 255, 255))
        rendered_data = io.BytesIO()
        rendered.save(rendered_data, format='PNG')

        def upload_archive():
            return self.client.post(
                '/facememe/archive',
                data={
                    'request_id': request_id,
                    'image': (io.BytesIO(rendered_data.getvalue()), 'rendered.png'),
                },
                content_type='multipart/form-data',
            )

        first = upload_archive()
        self.assertEqual(first.status_code, 201, first.get_json())
        primary_id = routes.facememe_archive_id(self.user_id, request_id)
        composite_id = routes.facememe_composite_archive_id(primary_id)
        primary = self.meme_archives.documents[primary_id]
        composite = self.meme_archives.documents[composite_id]
        action = self.face_actions.find_one({
            'user_id': self.user_id,
            'request_id': request_id,
        })
        expected_filename = routes._imagememe_archive_filename(action)[:-4] + f'_o{action["_id"]}.png'
        self.assertEqual(primary['filename'], expected_filename)
        self.assertEqual(composite['filename'], expected_filename[:-4] + '_face.png')
        self.assertEqual(primary['related_archive_id'], composite_id)
        self.assertEqual(composite['related_archive_id'], primary_id)
        self.assertEqual(primary['state'], 'complete')
        self.assertEqual(composite['state'], 'complete')

        transparent_path = self.facememe_archive_dir / primary['filename']
        composite_path = self.facememe_archive_dir / composite['filename']
        thumbnail_path = self.facememe_archive_dir / 'thumbnail' / (composite['filename'][:-4] + '.webp')
        with Image.open(thumbnail_path) as thumbnail:
            self.assertEqual((thumbnail.format, thumbnail.size), ('WEBP', (320, 240)))
        self.assertFalse((self.facememe_archive_dir / 'thumbnail' / (primary['filename'][:-4] + '.webp')).exists())
        with Image.open(transparent_path) as transparent_image:
            self.assertEqual(transparent_image.size, (800, 600))
            self.assertEqual(transparent_image.mode, 'RGBA')
            self.assertEqual(transparent_image.getchannel('A').getextrema(), (0, 255))
            self.assertEqual(transparent_image.getpixel((240, 160)), (255, 255, 255, 255))
        with Image.open(composite_path) as composite_image:
            self.assertEqual(composite_image.size, (800, 600))
            self.assertEqual(composite_image.getpixel((0, 0)), (11, 22, 33, 255))
            self.assertEqual(composite_image.getpixel((240, 160)), (255, 255, 255, 255))
            with Image.open(transparent_path) as transparent_image:
                template = Image.open(self.facememe_template_path).convert('RGBA').resize(
                    (800, 600),
                    Image.Resampling.BILINEAR,
                )
                self.assertEqual(
                    list(composite_image.getdata()),
                    list(Image.alpha_composite(template, transparent_image).getdata()),
                )

        duplicate = upload_archive()
        self.assertEqual(duplicate.status_code, 200, duplicate.get_json())
        self.assertTrue(duplicate.get_json()['duplicate'])
        self.assertEqual(len(self.meme_archives.documents), 2)

        composite_path.unlink()
        repaired = upload_archive()
        self.assertEqual(repaired.status_code, 201, repaired.get_json())
        self.assertTrue(composite_path.is_file())
        self.assertEqual(len(self.meme_archives.documents), 2)

    def test_facememe_archive_retry_repairs_output_after_partial_storage_failure(self):
        request_id = '67ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        self.client.post(
            '/handle_post',
            data={'request_id': request_id, 'top_text_facememe': 'TOP TEXT'},
        )
        rendered = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        rendered.putpixel((240, 160), (255, 255, 255, 255))
        rendered_data = io.BytesIO()
        rendered.save(rendered_data, format='PNG')

        def upload_archive():
            return self.client.post(
                '/facememe/archive',
                data={
                    'request_id': request_id,
                    'image': (io.BytesIO(rendered_data.getvalue()), 'rendered.png'),
                },
                content_type='multipart/form-data',
            )

        store_archive = routes.store_facememe_archive_image

        def fail_composite(image_bytes, archive_id, archive_dir, suffix='', filename=None):
            if suffix == '_face':
                raise RuntimeError('simulated composite storage failure')
            return store_archive(image_bytes, archive_id, archive_dir, suffix, filename)

        with patch.object(routes, 'store_facememe_archive_image', side_effect=fail_composite):
            failed = upload_archive()
        self.assertEqual(failed.status_code, 503)
        archive_id = routes.facememe_archive_id(self.user_id, request_id)
        action = self.face_actions.find_one({
            'user_id': self.user_id,
            'request_id': request_id,
        })
        expected_filename = routes._imagememe_archive_filename(action)[:-4] + f'_o{action["_id"]}.png'
        self.assertTrue((self.facememe_archive_dir / expected_filename).is_file())
        self.assertFalse(
            (self.facememe_archive_dir / (expected_filename[:-4] + '_face.png')).exists(),
        )
        self.assertEqual(self.meme_archives.documents, {})

        retried = upload_archive()
        self.assertEqual(retried.status_code, 201, retried.get_json())
        self.assertTrue(
            (self.facememe_archive_dir / (expected_filename[:-4] + '_face.png')).is_file(),
        )
        self.assertEqual(len(self.meme_archives.documents), 2)

    def test_facememe_archive_rejects_missing_transparency(self):
        request_id = '66ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        self.client.post(
            '/handle_post',
            data={'request_id': request_id, 'top_text_facememe': 'TOP TEXT'},
        )
        rendered = Image.new('RGBA', (800, 600), (255, 255, 255, 255))
        rendered_data = io.BytesIO()
        rendered.save(rendered_data, format='PNG')
        response = self.client.post(
            '/facememe/archive',
            data={
                'request_id': request_id,
                'image': (io.BytesIO(rendered_data.getvalue()), 'opaque.png'),
            },
            content_type='multipart/form-data',
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.meme_archives.documents, {})

    def test_facememe_archive_requires_authenticated_session(self):
        with self.client.session_transaction() as session:
            session.clear()
        response = self.client.post('/facememe/archive')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.meme_archives.documents, {})

    def test_rendered_normalmeme_archive_has_stable_record_and_filename(self):
        request_id = '50ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        sent = self.client.post(
            '/handle_post',
            data={'request_id': request_id, 'top_text_normalmeme': 'rendered test'},
        )
        self.assertEqual(sent.status_code, 200, sent.get_json())

        image = Image.new('RGB', (800, 600), (30, 100, 180))
        rendered = io.BytesIO()
        image.save(rendered, format='PNG')
        image_bytes = rendered.getvalue()

        def upload_archive():
            return self.client.post(
                '/imagememe/archive',
                data={
                    'request_id': request_id,
                    'image': (io.BytesIO(image_bytes), 'rendered.png'),
                },
                content_type='multipart/form-data',
            )

        first = upload_archive()
        archive_id = routes.imagememe_archive_id(self.user_id, request_id)
        action = self.normal_actions.find_one({
            'user_id': self.user_id,
            'request_id': request_id,
        })
        expected_filename = routes._imagememe_archive_filename(action)[:-4] + f'_o{action["_id"]}.png'
        archive_path = self.archive_dir / expected_filename
        archive_path.unlink()
        duplicate = upload_archive()

        self.assertEqual(first.status_code, 201, first.get_json())
        self.assertFalse(first.get_json()['duplicate'])
        self.assertEqual(duplicate.status_code, 200, duplicate.get_json())
        self.assertTrue(duplicate.get_json()['duplicate'])
        record = self.meme_archives.documents[archive_id]
        self.assertEqual(record['_id'], archive_id)
        self.assertEqual(record['name'], f'normalmeme_{archive_id}')
        self.assertEqual(record['filename'], expected_filename)
        self.assertTrue(archive_path.is_file())
        with Image.open(self.archive_dir / 'thumbnail' / (expected_filename[:-4] + '.webp')) as thumbnail:
            self.assertEqual((thumbnail.format, thumbnail.size), ('WEBP', (320, 240)))
        self.assertEqual(len(list(self.archive_dir.glob('*.png'))), 1)
        with Image.open(self.archive_dir / record['filename']) as archived:
            self.assertEqual(archived.format, 'PNG')
            self.assertEqual(archived.size, (800, 600))

    def test_thumbnail_failure_is_reported_and_retry_repairs_both_meme_types(self):
        for kind in ('normalmeme', 'facemememe'):
            with self.subTest(kind=kind):
                request_id = str(routes.uuid.uuid4())
                data = {'request_id': request_id}
                if kind == 'normalmeme':
                    data['top_text_normalmeme'] = 'thumbnail retry'
                else:
                    data['top_text_facememe'] = 'thumbnail retry'
                self.assertEqual(self.client.post('/handle_post', data=data).status_code, 200)
                image = Image.new(
                    'RGB' if kind == 'normalmeme' else 'RGBA',
                    (800, 600),
                    (20, 40, 60) if kind == 'normalmeme' else (0, 0, 0, 0),
                )
                if kind == 'facemememe':
                    image.putpixel((10, 10), (255, 255, 255, 255))
                content = io.BytesIO()
                image.save(content, format='PNG')
                url = '/imagememe/archive' if kind == 'normalmeme' else '/facememe/archive'

                def upload():
                    return self.client.post(url, data={
                        'request_id': request_id,
                        'image': (io.BytesIO(content.getvalue()), 'image.png'),
                    }, content_type='multipart/form-data')

                with patch.object(routes, 'store_archive_thumbnail', side_effect=OSError('simulated failure')):
                    failed = upload()
                self.assertEqual(failed.status_code, 503)
                repaired = upload()
                self.assertEqual(repaired.status_code, 200, repaired.get_json())
                archive_id = (
                    routes.imagememe_archive_id(self.user_id, request_id)
                    if kind == 'normalmeme' else
                    routes.facememe_composite_archive_id(routes.facememe_archive_id(self.user_id, request_id))
                )
                directory = self.archive_dir if kind == 'normalmeme' else self.facememe_archive_dir
                filename = self.meme_archives.documents[archive_id]['filename']
                self.assertTrue((directory / 'thumbnail' / (filename[:-4] + '.webp')).is_file())

    def test_normalmeme_archive_rejects_wrong_dimensions(self):
        request_id = '60ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        self.client.post(
            '/handle_post',
            data={'request_id': request_id, 'top_text_normalmeme': 'rendered test'},
        )
        image = Image.new('RGB', (400, 300), (30, 100, 180))
        rendered = io.BytesIO()
        image.save(rendered, format='PNG')
        response = self.client.post(
            '/normalmeme/archive',
            data={
                'request_id': request_id,
                'image': (io.BytesIO(rendered.getvalue()), 'rendered.png'),
            },
            content_type='multipart/form-data',
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.meme_archives.documents, {})

    def test_normalmeme_archive_requires_authenticated_session(self):
        with self.client.session_transaction() as session:
            session.clear()

        response = self.client.post('/normalmeme/archive')

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.meme_archives.documents, {})

    def test_remote_download_failure_uses_template_for_archive_not_base(self):
        request_id = '70ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        with patch.object(
            routes,
            'prepare_imagememe_image',
            side_effect=routes.ImageMemeDownloadError('download failed'),
        ):
            response = self.client.post(
                '/handle_post',
                data={
                    'request_id': request_id,
                    'image_normalmeme': 'https://example.com/image.jpg',
                    'top_text_normalmeme': 'fallback',
                },
            )

        self.assertEqual(response.status_code, 200, response.get_json())
        archive = response.get_json()['normalmeme_archive']
        self.assertEqual(
            archive['image'],
            '/img/meme/imagememe/imagememe-template-placeholder.png',
        )
        action = self.normal_actions.find_one({
            'user_id': self.user_id,
            'request_id': request_id,
        })
        self.assertEqual(action['image'], 'https://example.com/image.jpg')
        self.assertFalse(self.base_dir.exists())

    def test_normalmeme_rejects_unsafe_paths_without_charging_or_writing(self):
        response = self.client.post(
            '/handle_post',
            data={
                'request_id': '40ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'image_normalmeme': '../../outside.jpg',
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.users.account['points'], 10)
        self.assertEqual(self.normal_actions.documents, {})
        self.assertEqual(list(Path(self.media_temp_dir.name).rglob('*.jpg')), [])

    def test_paid_form_requires_authenticated_session(self):
        with self.client.session_transaction() as session:
            session.clear()

        response = self.client.post(
            '/handle_post',
            data={
                'request_id': '70ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'top_text_facememe': 'hello',
            },
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.users.account['points'], 10)
        self.assertEqual(self.face_actions.documents, {})

    def test_sound_event_uses_authenticated_identity_and_charges_once(self):
        events = EventSocketRecorder()
        sound_actions = InMemoryActions()
        routes.registersocketiohandlers(events)
        with (
            patch.object(routes, 'colsoundactions', sound_actions),
            patch.object(routes, 'socket_users', {
                'socket-id': {'user_id': str(self.user_id), 'username': 'verified-user'},
            }),
            patch.object(routes, 'request', SimpleNamespace(sid='socket-id')),
            patch.object(routes.os.path, 'isfile', return_value=True),
        ):
            sound_request = {
                'file': 'sound-file',
                'request_id': '80ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
                'user': 'forged-user',
            }
            result = events.handlers['playsound'](sound_request)
            duplicate = events.handlers['playsound'](sound_request)

        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['points'], 0)
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(duplicate['points'], 0)
        self.assertEqual(self.users.account['points'], 0)
        self.assertEqual(
            [transaction['amount'] for transaction in routes.colpointtransactions.documents.values()],
            [-10],
        )
        action = next(iter(sound_actions.documents.values()))
        self.assertEqual(action['file'], 'sound-file.mp3')
        self.assertEqual(action['user_id'], self.user_id)
        events.emit.assert_any_call(
            'playsound',
            {'file': 'sound-file', 'loudness': 1.0},
            include_self=True,
        )
        self.assertEqual(
            sum(call.args[0] == 'playsound' for call in events.emit.call_args_list),
            1,
        )

    def _enable_admin_console(self):
        self.users.account['rank'] = 'Admin'
        with self.client.session_transaction() as session:
            session['admin_user_id'] = str(self.user_id)

    def test_historical_normalmeme_filename_helpers_use_action_id_and_timestamp(self):
        action_id = ObjectId('0123456789abcdef01234567')
        timestamp = datetime(2024, 6, 1, 2, 3, 4, 123000, tzinfo=timezone.utc)

        self.assertEqual(
            routes._historical_imagememe_source_id({'_id': action_id}),
            str(action_id),
        )
        self.assertEqual(
            routes._historical_imagememe_source_id({'_id': 120}),
            '120',
        )
        self.assertEqual(
            routes._imagememe_archive_filename({'timestamp': timestamp}),
            '2024-06-01T02_03_04.123.png',
        )

    def test_gelbooru_download_sends_image_headers_and_referer(self):
        response_bytes = b'\xff\xd8\xfftest'
        captured = {}

        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def getheader(self, name, default=''):
                return 'image/jpeg' if name == 'Content-Type' else default

            def read(self, limit):
                return response_bytes

        class FakeConnection:
            def __init__(self, *args, **kwargs):
                pass

            def request(self, method, path, headers):
                captured.update(headers)

            def getresponse(self):
                return FakeResponse()

            def close(self):
                pass

        with (
            patch.object(
                imagememe_files.socket,
                'getaddrinfo',
                return_value=[(
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    '',
                    ('8.8.8.8', 80),
                )],
            ),
            patch.object(http.client, 'HTTPConnection', FakeConnection),
        ):
            content, content_type = imagememe_files._download_public_image(
                'http://img4.gelbooru.com/sample.jpg',
                include_content_type=True,
            )

        self.assertEqual((content, content_type), (response_bytes, 'image/jpeg'))
        self.assertIn('image/*', captured['Accept'])
        self.assertEqual(captured['Referer'], 'https://gelbooru.com/')

    def test_historical_normalmeme_backfill_uses_template_for_unavailable_remote_and_is_idempotent(self):
        self._enable_admin_console()
        request_id = '90ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId()
        self.normal_actions.documents[(self.user_id, request_id)] = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'normalmeme',
            'state': 'accepted',
            'image': 'https://example.com/unavailable.jpg',
            'toptext': 'top line',
            'bottomtext': 'bottom line',
            'timestamp': datetime(2024, 6, 1, 2, 3, 4, 123000, tzinfo=timezone.utc),
        }
        prepared_sources = []

        def read_source(image, public_dir):
            prepared_sources.append(image)
            if image == 'https://example.com/unavailable.jpg':
                raise routes.ImageMemeDownloadError('remote source unavailable')
            raise AssertionError('The AVIF template should not be downloaded')

        with patch.object(routes, 'read_historical_imagememe_source', side_effect=read_source):
            next_item = self.client.get(
                '/admin/meme-archives/backfill/next?kind=normalmeme',
            )

        self.assertEqual(next_item.status_code, 200, next_item.get_json())
        payload = next_item.get_json()
        self.assertTrue(payload['item']['fallback'])
        self.assertEqual(
            payload['item']['image'],
            '/img/meme/imagememe/imagememe-template-placeholder.png',
        )
        self.assertEqual(payload['item']['toptext'], 'top line')
        self.assertEqual(prepared_sources, ['https://example.com/unavailable.jpg'])
        self.assertFalse((self.base_dir / f'{routes.uuid.UUID(request_id).hex}.jpg').exists())

        rendered = Image.new('RGB', (800, 600), (15, 50, 90))
        rendered_bytes = io.BytesIO()
        rendered.save(rendered_bytes, format='PNG')
        saved = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'normalmeme',
                'action_id': str(action_id),
                'image': (io.BytesIO(rendered_bytes.getvalue()), 'archive.png'),
            },
            content_type='multipart/form-data',
        )
        rerun = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme',
        )

        archive_id = routes.imagememe_archive_id(self.user_id, request_id)
        archive_filename = routes._imagememe_archive_filename(
            self.normal_actions.find_one({'_id': action_id}),
        )[:-4] + f'_o{action_id}.png'
        self.assertEqual(saved.status_code, 201, saved.get_json())
        self.assertEqual(rerun.status_code, 200, rerun.get_json())
        self.assertIsNone(rerun.get_json()['item'])
        self.assertFalse(rerun.get_json()['done'])
        self.assertEqual(rerun.get_json()['skipped'], 1)
        self.assertEqual(set(self.meme_archives.documents), {archive_id})
        self.assertTrue((self.archive_dir / archive_filename).is_file())
        self.assertEqual(
            self.meme_archives.documents[archive_id]['filename'],
            archive_filename,
        )
        self.assertTrue((self.archive_dir / 'thumbnail' / (archive_filename[:-4] + '.webp')).is_file())

    def test_historical_normalmeme_backfill_preserves_bmp_source_from_link(self):
        self._enable_admin_console()
        request_id = 'f0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = 120
        self.normal_actions.documents[(self.user_id, request_id)] = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'normalmeme',
            'state': 'accepted',
            'image': 'https://example.com/source.bmp',
            'normalmeme_archive_image': '/img/meme/imagememe/imagememe-template-placeholder.png',
            'timestamp': datetime(2024, 6, 2, 3, 4, 5, tzinfo=timezone.utc),
        }
        source = Image.new('RGB', (160, 120), (24, 80, 160))
        source_bytes = io.BytesIO()
        source.save(source_bytes, format='BMP')
        source_bytes = source_bytes.getvalue()

        with patch.object(
            routes,
            'read_historical_imagememe_source',
            return_value=(source_bytes, 'image/bmp', 'bmp'),
        ):
            result = self.client.get(
                '/admin/meme-archives/backfill/next?kind=normalmeme',
            )

        payload = result.get_json()
        self.assertEqual(result.status_code, 200, payload)
        self.assertTrue(payload['item']['image'].endswith('.bmp'))
        self.assertFalse(payload['item']['fallback'])
        stored_path = self.public_dir / payload['item']['image'].lstrip('/')
        self.assertEqual(stored_path.name, f'{action_id}.bmp')
        self.assertEqual(stored_path.read_bytes(), source_bytes)

    def test_historical_normalmeme_backfill_renames_legacy_base_by_action_id(self):
        self._enable_admin_console()
        request_id = 'a0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId('0123456789abcdef01234567')
        self.normal_actions.documents[(self.user_id, request_id)] = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'normalmeme',
            'state': 'accepted',
            'image': 'https://example.com/unavailable.jpg',
            'timestamp': datetime(2024, 6, 6, 7, 8, 9, tzinfo=timezone.utc),
        }
        source = Image.new('RGB', (160, 120), (24, 80, 160))
        source_bytes = io.BytesIO()
        source.save(source_bytes, format='BMP')
        source_bytes = source_bytes.getvalue()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        legacy_path = self.base_dir / f'{routes.uuid.UUID(request_id).hex}.bmp'
        legacy_path.write_bytes(source_bytes)

        result = self.client.get('/admin/meme-archives/backfill/next?kind=normalmeme')

        payload = result.get_json()
        expected_path = self.base_dir / f'{action_id}.bmp'
        self.assertEqual(result.status_code, 200, payload)
        self.assertIn('image', payload['item'], payload)
        self.assertEqual(
            payload['item']['image'],
            f'/img/meme/imagememe/base/{action_id}.bmp',
        )
        self.assertTrue(expected_path.is_file())
        self.assertEqual(expected_path.read_bytes(), source_bytes)
        self.assertEqual(legacy_path.read_bytes(), source_bytes)

    def test_historical_normalmeme_backfill_renames_existing_archive_without_removing_it(self):
        self._enable_admin_console()
        request_id = 'e0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId()
        timestamp = datetime(2024, 6, 5, 6, 7, 8, 456000, tzinfo=timezone.utc)
        action = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'normalmeme',
            'state': 'accepted',
            'image': '/img/meme/imagememe/imagememe-template-placeholder.png',
            'timestamp': timestamp,
        }
        self.normal_actions.documents[(self.user_id, request_id)] = action
        archive_id = routes.imagememe_archive_id(self.user_id, request_id)
        legacy_filename = f'{archive_id}.png'
        rendered = io.BytesIO()
        Image.new('RGB', (800, 600), (15, 50, 90)).save(rendered, format='PNG')
        archive_bytes = imagememe_files.encode_imagememe_archive(
            rendered.getvalue(),
        )
        imagememe_files.store_imagememe_archive_image(
            archive_bytes,
            archive_id,
            self.archive_dir,
        )
        self.meme_archives.documents[archive_id] = {
            '_id': archive_id,
            'archive_id': archive_id,
            'name': f'normalmeme_{archive_id}',
            'kind': 'normalmeme',
            'user_id': self.user_id,
            'source_request_id': request_id,
            'source_action_id': action_id,
            'filename': legacy_filename,
        }

        result = self.client.get('/admin/meme-archives/backfill/next?kind=normalmeme')

        timestamp_filename = routes._imagememe_archive_filename(action)[:-4] + f'_o{action_id}.png'
        self.assertEqual(result.status_code, 200, result.get_json())
        self.assertFalse(result.get_json()['done'])
        self.assertEqual(result.get_json()['skipped'], 1)
        self.assertEqual(self.meme_archives.documents[archive_id]['filename'], timestamp_filename)
        self.assertEqual((self.archive_dir / legacy_filename).read_bytes(), archive_bytes)
        self.assertEqual((self.archive_dir / timestamp_filename).read_bytes(), archive_bytes)

    def test_historical_normalmeme_backfill_skips_invalid_timestamp_file_without_overwriting(self):
        self._enable_admin_console()
        request_id = 'e1ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId('000000000000000000000004')
        action = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'normalmeme',
            'state': 'accepted',
            'image': '/img/meme/imagememe/imagememe-template-placeholder.png',
            'timestamp': datetime(2024, 6, 11, 12, 13, 14, tzinfo=timezone.utc),
        }
        self.normal_actions.documents[(self.user_id, request_id)] = action
        archive_id = routes.imagememe_archive_id(self.user_id, request_id)
        bad_filename = routes._imagememe_archive_filename(action)
        bad_image = io.BytesIO()
        Image.new('RGB', (400, 300), (20, 40, 60)).save(bad_image, format='PNG')
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        bad_path = self.archive_dir / bad_filename
        bad_path.write_bytes(bad_image.getvalue())
        self.meme_archives.documents[archive_id] = {
            '_id': archive_id,
            'archive_id': archive_id,
            'name': f'normalmeme_{archive_id}',
            'kind': 'normalmeme',
            'user_id': self.user_id,
            'source_request_id': request_id,
            'source_action_id': action_id,
            'filename': bad_filename,
        }

        result = self.client.get('/admin/meme-archives/backfill/next?kind=normalmeme')

        payload = result.get_json()
        self.assertEqual(result.status_code, 200, payload)
        self.assertIn('image', payload['item'], payload)
        self.assertEqual(bad_path.read_bytes(), bad_image.getvalue())
        rendered = io.BytesIO()
        Image.new('RGB', (800, 600), (90, 60, 30)).save(rendered, format='PNG')
        saved = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'normalmeme',
                'action_id': str(action_id),
                'image': (io.BytesIO(rendered.getvalue()), 'rendered.png'),
            },
            content_type='multipart/form-data',
        )

        timestamp_filename = bad_filename[:-4] + f'_o{action_id}.png'
        self.assertEqual(saved.status_code, 201, saved.get_json())
        self.assertEqual(
            self.meme_archives.documents[archive_id]['filename'],
            timestamp_filename,
        )
        self.assertTrue((self.archive_dir / timestamp_filename).is_file())
        self.assertEqual(bad_path.read_bytes(), bad_image.getvalue())

    def test_existing_collision_suffixed_imagememe_is_preserved_and_migrated(self):
        self._enable_admin_console()
        action_id = ObjectId('000000000000000000000012')
        request_id = str(routes.uuid.UUID(int=42))
        action = {
            '_id': action_id, 'user_id': self.user_id, 'request_id': request_id,
            'action_type': 'normalmeme', 'state': 'accepted',
            'toptext': 'legacy collision', 'timestamp': datetime(2024, 6, 11),
        }
        self.normal_actions.documents[(self.user_id, request_id)] = action
        archive_id = routes.imagememe_archive_id(self.user_id, request_id)
        old_name = routes._imagememe_archive_filename(action)[:-4] + f'_{action_id}.png'
        output = io.BytesIO()
        Image.new('RGB', (800, 600), (15, 50, 90)).save(output, format='PNG')
        content = routes.encode_imagememe_archive(output.getvalue())
        routes.store_imagememe_archive_image(content, archive_id, self.archive_dir, filename=old_name)
        self.meme_archives.documents[archive_id] = {
            '_id': archive_id, 'archive_id': archive_id, 'name': f'normalmeme_{archive_id}',
            'kind': 'normalmeme', 'user_id': self.user_id, 'source_request_id': request_id,
            'source_action_id': action_id, 'filename': old_name,
        }
        response = self.client.get('/admin/meme-archives/backfill/next?kind=normalmeme')
        new_name = routes._imagememe_archive_filename(action)[:-4] + f'_o{action_id}.png'
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['skipped'], 1)
        self.assertEqual(self.meme_archives.documents[archive_id]['filename'], new_name)
        self.assertEqual((self.archive_dir / old_name).read_bytes(), content)
        self.assertEqual((self.archive_dir / new_name).read_bytes(), content)

    def test_historical_image_reader_preserves_linked_bmp_and_animated_gif(self):
        bmp = Image.new('RGB', (32, 24), (10, 20, 30))
        bmp_bytes = io.BytesIO()
        bmp.save(bmp_bytes, format='BMP')

        first_frame = Image.new('RGB', (32, 24), (10, 20, 30))
        second_frame = Image.new('RGB', (32, 24), (200, 30, 40))
        gif_bytes = io.BytesIO()
        first_frame.save(
            gif_bytes,
            format='GIF',
            save_all=True,
            append_images=[second_frame],
            duration=100,
            loop=0,
        )

        for url, content, expected_mime, expected_extension in (
            ('https://example.com/source.bmp', bmp_bytes.getvalue(), 'image/bmp', 'bmp'),
            ('https://example.com/source.gif', gif_bytes.getvalue(), 'image/gif', 'gif'),
        ):
            with self.subTest(extension=expected_extension), patch.object(
                imagememe_files,
                '_download_public_image',
                return_value=(content, expected_mime),
            ) as download:
                rendered_source = imagememe_files.read_historical_imagememe_source(
                    url,
                    self.public_dir,
                )
                download.assert_called_once_with(url, include_content_type=True)
                self.assertEqual(rendered_source, (content, expected_mime, expected_extension))

        with Image.open(io.BytesIO(gif_bytes.getvalue())) as decoded_gif:
            self.assertEqual(decoded_gif.n_frames, 2)

    def test_historical_facememe_backfill_creates_linked_outputs_and_is_idempotent(self):
        self._enable_admin_console()
        request_id = 'a0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId()
        self.face_actions.documents[(self.user_id, request_id)] = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'facemememe',
            'state': 'accepted',
            'toptext': 'face top',
            'bottomtext': 'face bottom',
            'timestamp': datetime(2024, 6, 7, 8, 9, 10, tzinfo=timezone.utc),
        }
        archive_id = routes.facememe_archive_id(self.user_id, request_id)
        composite_id = routes.facememe_composite_archive_id(archive_id)
        initial_transparent = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        for y in range(120, 180):
            for x in range(120, 420):
                initial_transparent.putpixel((x, y), (255, 255, 255, 255))
        initial_rendered = io.BytesIO()
        initial_transparent.save(initial_rendered, format='PNG')
        initial_transparent_bytes = routes.encode_facememe_archive(initial_rendered.getvalue())
        routes.store_facememe_archive_image(
            initial_transparent_bytes,
            archive_id,
            self.facememe_archive_dir,
        )

        next_item = self.client.get(
            '/admin/meme-archives/backfill/next?kind=facemememe',
        )
        self.assertEqual(next_item.status_code, 200, next_item.get_json())
        self.assertEqual(next_item.get_json()['item']['toptext'], 'face top')

        transparent = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        for y in range(350, 430):
            for x in range(480, 700):
                transparent.putpixel((x, y), (255, 255, 255, 255))
        rendered_bytes = io.BytesIO()
        transparent.save(rendered_bytes, format='PNG')
        saved = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'facemememe',
                'action_id': str(action_id),
                'image': (io.BytesIO(rendered_bytes.getvalue()), 'archive.png'),
            },
            content_type='multipart/form-data',
        )
        repeated_save = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'facemememe',
                'action_id': str(action_id),
                'image': (io.BytesIO(rendered_bytes.getvalue()), 'archive.png'),
            },
            content_type='multipart/form-data',
        )
        rerun = self.client.get(
            '/admin/meme-archives/backfill/next?kind=facemememe',
        )

        archive_id = routes.facememe_archive_id(self.user_id, request_id)
        composite_id = routes.facememe_composite_archive_id(archive_id)
        self.assertEqual(saved.status_code, 201, saved.get_json())
        self.assertEqual(repeated_save.status_code, 200, repeated_save.get_json())
        self.assertTrue(repeated_save.get_json()['duplicate'])
        self.assertEqual(rerun.status_code, 200, rerun.get_json())
        self.assertIsNone(rerun.get_json()['item'])
        self.assertEqual(set(self.meme_archives.documents), {archive_id, composite_id})
        archive_filename = routes._imagememe_archive_filename(
            self.face_actions.find_one({'_id': action_id}),
        )[:-4] + f'_o{action_id}.png'
        self.assertEqual(
            (self.facememe_archive_dir / archive_filename).read_bytes(),
            initial_transparent_bytes,
        )
        self.assertTrue(
            (self.facememe_archive_dir / (archive_filename[:-4] + '_face.png')).is_file(),
        )
        self.assertTrue(
            (self.facememe_archive_dir / 'thumbnail' / (archive_filename[:-4] + '_face.webp')).is_file(),
        )
        self.assertEqual(
            self.meme_archives.documents[archive_id]['filename'],
            archive_filename,
        )
        self.assertEqual(
            self.meme_archives.documents[archive_id]['related_archive_id'],
            composite_id,
        )
        self.assertEqual(
            self.meme_archives.documents[composite_id]['related_archive_id'],
            archive_id,
        )

    def test_historical_facememe_timestamp_collisions_get_stable_action_suffixes(self):
        self._enable_admin_console()
        timestamp = datetime(2024, 6, 9, 10, 11, 12, tzinfo=timezone.utc)
        actions = [
            (
                ObjectId('000000000000000000000001'),
                'b0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            ),
            (
                ObjectId('000000000000000000000002'),
                'c0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            ),
        ]
        for action_id, request_id in actions:
            self.face_actions.documents[(self.user_id, request_id)] = {
                '_id': action_id,
                'user_id': self.user_id,
                'request_id': request_id,
                'action_type': 'facemememe',
                'state': 'accepted',
                'toptext': 'same-time face',
                'timestamp': timestamp,
            }

        rendered = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        rendered.putpixel((20, 20), (255, 255, 255, 255))
        output = io.BytesIO()
        rendered.save(output, format='PNG')
        cursor = ''
        archive_names = []
        for action_id, _ in actions:
            query = '/admin/meme-archives/backfill/next?kind=facemememe'
            if cursor:
                query += f'&after={cursor}'
            item_response = self.client.get(query)
            self.assertEqual(item_response.status_code, 200, item_response.get_json())
            item = item_response.get_json()
            self.assertIn('toptext', item['item'])
            saved = self.client.post(
                '/admin/meme-archives/backfill/save',
                data={
                    'kind': 'facemememe',
                    'action_id': str(action_id),
                    'image': (io.BytesIO(output.getvalue()), 'face.png'),
                },
                content_type='multipart/form-data',
            )
            self.assertEqual(saved.status_code, 201, saved.get_json())
            cursor = item['cursor']
            archive_id = routes.facememe_archive_id(
                self.user_id,
                self.face_actions.find_one({'_id': action_id})['request_id'],
            )
            archive_names.append(self.meme_archives.documents[archive_id]['filename'])

        base_name = routes._imagememe_archive_filename({'timestamp': timestamp})
        self.assertEqual(archive_names[0], base_name[:-4] + f'_o{actions[0][0]}.png')
        self.assertEqual(
            archive_names[1],
            base_name[:-4] + f'_o{actions[1][0]}.png',
        )
        self.assertEqual(len(set(archive_names)), 2)

    def test_historical_facememe_with_no_text_saves_transparent_empty_overlay(self):
        self._enable_admin_console()
        request_id = 'd1ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId('000000000000000000000005')
        self.face_actions.documents[(self.user_id, request_id)] = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'facemememe',
            'state': 'accepted',
            'toptext': '',
            'bottomtext': '',
            'timestamp': datetime(2024, 6, 12, 13, 14, 15, tzinfo=timezone.utc),
        }
        next_result = self.client.get('/admin/meme-archives/backfill/next?kind=facemememe')
        item = next_result.get_json()['item']
        self.assertNotIn('error', item)
        transparent = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        rendered = io.BytesIO()
        transparent.save(rendered, format='PNG')

        saved = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'facemememe',
                'action_id': str(action_id),
                'image': (io.BytesIO(rendered.getvalue()), 'empty-overlay.png'),
            },
            content_type='multipart/form-data',
        )

        archive_id = routes.facememe_archive_id(self.user_id, request_id)
        archive_filename = routes._imagememe_archive_filename(
            self.face_actions.find_one({'_id': action_id}),
        )
        composite_filename = archive_filename[:-4] + '_face.png'
        self.assertEqual(saved.status_code, 201, saved.get_json())
        with Image.open(self.facememe_archive_dir / archive_filename) as archived:
            self.assertEqual(archived.getchannel('A').getextrema(), (0, 0))
        with Image.open(self.facememe_archive_dir / composite_filename) as composite:
            self.assertEqual(composite.size, (800, 600))
            self.assertEqual(composite.getpixel((0, 0)), (11, 22, 33, 255))
        self.assertEqual(
            self.meme_archives.documents[archive_id]['filename'],
            archive_filename,
        )

    def test_existing_id_named_facememe_archives_migrate_to_timestamp_names(self):
        self._enable_admin_console()
        request_id = 'd0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        action_id = ObjectId('000000000000000000000003')
        action = {
            '_id': action_id,
            'user_id': self.user_id,
            'request_id': request_id,
            'action_type': 'facemememe',
            'state': 'accepted',
            'toptext': 'legacy face',
            'timestamp': datetime(2024, 6, 10, 11, 12, 13, tzinfo=timezone.utc),
        }
        self.face_actions.documents[(self.user_id, request_id)] = action
        archive_id = routes.facememe_archive_id(self.user_id, request_id)
        composite_id = routes.facememe_composite_archive_id(archive_id)
        transparent = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        transparent.putpixel((40, 50), (255, 255, 255, 255))
        transparent_output = io.BytesIO()
        transparent.save(transparent_output, format='PNG')
        transparent_bytes = routes.encode_facememe_archive(transparent_output.getvalue())
        composite_bytes = routes.compose_facememe_archive(
            transparent_bytes,
            self.facememe_template_path,
        )
        routes.store_facememe_archive_image(
            transparent_bytes,
            archive_id,
            self.facememe_archive_dir,
        )
        routes.store_facememe_archive_image(
            composite_bytes,
            archive_id,
            self.facememe_archive_dir,
            suffix='_face',
        )
        self.meme_archives.documents[archive_id] = {
            '_id': archive_id,
            'archive_id': archive_id,
            'name': f'facememe_{archive_id}',
            'kind': 'facememe_transparent',
            'user_id': self.user_id,
            'source_request_id': request_id,
            'source_action_id': action_id,
            'filename': f'{archive_id}.png',
            'related_archive_id': composite_id,
            'state': 'complete',
        }
        self.meme_archives.documents[composite_id] = {
            '_id': composite_id,
            'archive_id': composite_id,
            'name': f'facememe_{archive_id}_face',
            'kind': 'facememe_face',
            'user_id': self.user_id,
            'source_request_id': request_id,
            'source_action_id': action_id,
            'filename': f'{archive_id}_face.png',
            'related_archive_id': archive_id,
            'state': 'complete',
        }

        result = self.client.get('/admin/meme-archives/backfill/next?kind=facemememe')

        filename = routes._imagememe_archive_filename(action)[:-4] + f'_o{action_id}.png'
        self.assertEqual(result.status_code, 200, result.get_json())
        self.assertIsNone(result.get_json()['item'])
        self.assertEqual(result.get_json()['skipped'], 1)
        self.assertEqual(self.meme_archives.documents[archive_id]['filename'], filename)
        self.assertEqual(
            self.meme_archives.documents[composite_id]['filename'],
            filename[:-4] + '_face.png',
        )
        self.assertTrue((self.facememe_archive_dir / f'{archive_id}.png').is_file())
        self.assertTrue((self.facememe_archive_dir / filename).is_file())
        self.assertTrue(
            (self.facememe_archive_dir / (filename[:-4] + '_face.png')).is_file(),
        )

    def test_historical_backfill_supports_string_action_ids(self):
        self._enable_admin_console()
        normal_action_id = 'legacy-normal-action'
        face_action_id = 'legacy-face-action'
        self.normal_actions.documents[(self.user_id, 'd0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a')] = {
            '_id': normal_action_id,
            'user_id': self.user_id,
            'request_id': 'd0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            'action_type': 'normalmeme',
            'state': 'accepted',
            'image': '/img/meme/imagememe/imagememe-template-placeholder.png',
            'top_text': 'legacy normal top',
            'bottom_text': 'legacy normal bottom',
            'timestamp': datetime(2024, 6, 3, 4, 5, 6, tzinfo=timezone.utc),
        }
        self.normal_actions.documents[(self.user_id, 'f0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a')] = {
            '_id': ObjectId('f0ce68ad1df74d18a9f47458'),
            'user_id': self.user_id,
            'request_id': 'f0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            'action_type': 'normalmeme',
            'state': 'rejected',
        }
        self.face_actions.documents[(self.user_id, 'e0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a')] = {
            '_id': face_action_id,
            'user_id': self.user_id,
            'request_id': 'e0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
            'action_type': 'facemememe',
            'state': 'accepted',
            'top_text': 'legacy face top',
            'bottom_text': 'legacy face bottom',
            'timestamp': datetime(2024, 6, 8, 9, 10, 11, tzinfo=timezone.utc),
        }

        normal_item = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme',
        ).get_json()
        self.assertEqual(normal_item['item']['id'][:6], 'bson1.')
        self.assertEqual(normal_item['item']['toptext'], 'legacy normal top')
        self.assertEqual(normal_item['item']['bottomtext'], 'legacy normal bottom')
        normal_image = Image.new('RGB', (800, 600), (15, 50, 90))
        normal_bytes = io.BytesIO()
        normal_image.save(normal_bytes, format='PNG')
        normal_saved = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'normalmeme',
                'action_id': normal_item['item']['id'],
                'image': (io.BytesIO(normal_bytes.getvalue()), 'archive.png'),
            },
            content_type='multipart/form-data',
        )
        normal_rerun = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme'
            f'&after={normal_item["cursor"]}',
        )

        face_item = self.client.get(
            '/admin/meme-archives/backfill/next?kind=facemememe',
        ).get_json()
        self.assertEqual(face_item['item']['id'][:6], 'bson1.')
        self.assertEqual(face_item['item']['toptext'], 'legacy face top')
        self.assertEqual(face_item['item']['bottomtext'], 'legacy face bottom')
        face_image = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
        for y in range(120, 180):
            for x in range(120, 420):
                face_image.putpixel((x, y), (255, 255, 255, 255))
        face_bytes = io.BytesIO()
        face_image.save(face_bytes, format='PNG')
        face_saved = self.client.post(
            '/admin/meme-archives/backfill/save',
            data={
                'kind': 'facemememe',
                'action_id': face_item['item']['id'],
                'image': (io.BytesIO(face_bytes.getvalue()), 'archive.png'),
            },
            content_type='multipart/form-data',
        )
        face_rerun = self.client.get(
            '/admin/meme-archives/backfill/next?kind=facemememe'
            f'&after={face_item["cursor"]}',
        )

        self.assertEqual(normal_saved.status_code, 201, normal_saved.get_json())
        self.assertEqual(normal_rerun.status_code, 200, normal_rerun.get_json())
        self.assertTrue(normal_rerun.get_json()['done'])
        self.assertEqual(normal_rerun.get_json()['skipped'], 1)
        self.assertEqual(face_saved.status_code, 201, face_saved.get_json())
        self.assertEqual(face_rerun.status_code, 200, face_rerun.get_json())
        self.assertTrue(face_rerun.get_json()['done'])

    def test_historical_meme_backfill_keeps_processing_after_an_invalid_item(self):
        self._enable_admin_console()
        invalid_id = ObjectId('000000000000000000000001')
        valid_id = ObjectId('000000000000000000000002')
        invalid_request_id = 'b0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        valid_request_id = 'c0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a'
        for action_id, request_id, image in (
            (
                invalid_id,
                invalid_request_id,
                '/img/meme/imagememe/imagememe-template-placeholder.png',
            ),
            (valid_id, valid_request_id, '/img/meme/imagememe/imagememe-template-placeholder.png'),
        ):
            self.normal_actions.documents[(self.user_id, request_id)] = {
                '_id': action_id,
                'user_id': self.user_id,
                'request_id': request_id,
                'action_type': 'normalmeme',
                'state': 'accepted',
                'image': image,
                'timestamp': datetime(2024, 6, 4, 5, 6, 7, tzinfo=timezone.utc),
            }
        conflicting_archive_id = routes.imagememe_archive_id(
            self.user_id,
            invalid_request_id,
        )
        self.meme_archives.documents[conflicting_archive_id] = {
            '_id': conflicting_archive_id,
            'archive_id': conflicting_archive_id,
            'kind': 'normalmeme',
            'source_action_id': ObjectId(),
            'filename': f'{conflicting_archive_id}.png',
        }

        failed = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme',
        )
        following = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme'
            f'&after={failed.get_json()["cursor"]}',
        )

        self.assertEqual(failed.status_code, 200)
        self.assertTrue(failed.get_json()['item']['id'].startswith('bson1.'))
        self.assertEqual(
            routes._decode_backfill_id(failed.get_json()['item']['id']),
            invalid_id,
        )
        self.assertIn('error', failed.get_json()['item'])
        self.assertEqual(following.status_code, 200)
        self.assertEqual(
            routes._decode_backfill_id(following.get_json()['item']['id']),
            valid_id,
        )
        self.assertTrue(following.get_json()['item']['fallback'])

    def test_historical_meme_scan_is_bounded_and_resumable(self):
        self._enable_admin_console()
        for index in range(1, 102):
            action_id = ObjectId(f'{index:024x}')
            request_id = str(routes.uuid.UUID(int=index))
            self.normal_actions.documents[(self.user_id, request_id)] = {
                '_id': action_id,
                'user_id': self.user_id,
                'request_id': request_id,
                'action_type': 'normalmeme',
                'state': 'rejected',
            }

        first_page = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme',
        )
        second_page = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme'
            f'&after={first_page.get_json()["cursor"]}',
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertIsNone(first_page.get_json()['item'])
        self.assertFalse(first_page.get_json()['done'])
        self.assertEqual(first_page.get_json()['skipped'], 100)
        self.assertTrue(first_page.get_json()['cursor'].startswith('bson1.'))
        self.assertEqual(second_page.status_code, 200)
        self.assertIsNone(second_page.get_json()['item'])
        self.assertTrue(second_page.get_json()['done'])
        self.assertEqual(second_page.get_json()['skipped'], 1)

    def test_completed_backfill_items_are_processed_one_at_a_time_for_each_kind(self):
        self._enable_admin_console()
        for kind in ('normalmeme', 'facemememe'):
            with self.subTest(kind=kind):
                actions = self.normal_actions if kind == 'normalmeme' else self.face_actions
                image = Image.new(
                    'RGB' if kind == 'normalmeme' else 'RGBA',
                    (800, 600),
                    (30, 60, 90) if kind == 'normalmeme' else (0, 0, 0, 0),
                )
                if kind == 'facemememe':
                    image.putpixel((10, 10), (255, 255, 255, 255))
                content = io.BytesIO()
                image.save(content, format='PNG')
                for index in (1, 2):
                    action_id = ObjectId(f'{index:024x}')
                    request_id = str(routes.uuid.UUID(int=index))
                    actions.documents[(self.user_id, request_id)] = {
                        '_id': action_id,
                        'user_id': self.user_id,
                        'request_id': request_id,
                        'action_type': kind,
                        'state': 'accepted',
                        'toptext': 'archive test',
                        'timestamp': datetime(2024, 6, 1, tzinfo=timezone.utc),
                    }
                    saved = self.client.post(
                        '/admin/meme-archives/backfill/save',
                        data={
                            'kind': kind,
                            'action_id': str(action_id),
                            'image': (io.BytesIO(content.getvalue()), 'image.png'),
                        },
                        content_type='multipart/form-data',
                    )
                    self.assertEqual(saved.status_code, 201, saved.get_json())
                first_request = str(routes.uuid.UUID(int=1))
                first_id = (
                    routes.imagememe_archive_id(self.user_id, first_request)
                    if kind == 'normalmeme' else
                    routes.facememe_composite_archive_id(routes.facememe_archive_id(self.user_id, first_request))
                )
                directory = self.archive_dir if kind == 'normalmeme' else self.facememe_archive_dir
                thumbnail = directory / 'thumbnail' / (self.meme_archives.documents[first_id]['filename'][:-4] + '.webp')
                thumbnail.unlink()
                first = self.client.get(f'/admin/meme-archives/backfill/next?kind={kind}').get_json()
                self.assertIsNone(first['item'])
                self.assertFalse(first['done'])
                self.assertEqual(first['skipped'], 1)
                self.assertTrue(thumbnail.is_file())
                second = self.client.get(
                    f'/admin/meme-archives/backfill/next?kind={kind}&after={first["cursor"]}',
                ).get_json()
                self.assertIsNone(second['item'])
                self.assertFalse(second['done'])
                self.assertEqual(second['skipped'], 1)
                self.assertNotEqual(first['cursor'], second['cursor'])
                end = self.client.get(
                    f'/admin/meme-archives/backfill/next?kind={kind}&after={second["cursor"]}',
                ).get_json()
                self.assertTrue(end['done'])

    def test_archive_names_distinguish_typed_action_ids_and_convert_to_utc(self):
        timestamp = datetime.fromisoformat('2024-06-01T04:03:04.123+02:00')
        ids = (ObjectId('0123456789abcdef01234567'), '0123456789abcdef01234567', 120, '120')
        names = [
            routes._timestamped_meme_archive_filename(
                {'_id': action_id, 'timestamp': timestamp}, 'normalmeme', self.archive_dir,
            )
            for action_id in ids
        ]
        self.assertEqual(len(set(names)), len(ids))
        self.assertTrue(all(name.startswith('2024-06-01T02_03_04.123_') for name in names))
        self.assertEqual(names[0], '2024-06-01T02_03_04.123_o0123456789abcdef01234567.png')
        self.assertEqual(
            names,
            [
                routes._timestamped_meme_archive_filename(
                    {'_id': action_id, 'timestamp': timestamp}, 'normalmeme', self.archive_dir,
                )
                for action_id in ids
            ],
        )

    def test_historical_meme_backfill_requires_admin_capability(self):
        response = self.client.get(
            '/admin/meme-archives/backfill/next?kind=normalmeme',
        )

        self.assertEqual(response.status_code, 403)


class PaidSoundSocketTransportTests(unittest.TestCase):
    def test_authenticated_socket_acknowledges_charged_sound_once(self):
        user_id = ObjectId()
        users = InMemoryUsers({
            '_id': user_id,
            'username': 'verified-user',
            'rank': 'User',
            'points': 10,
        })
        actions = InMemoryActions()
        sound_asset_id = ObjectId()
        sound_assets = Mock()
        sound_assets.find_one.return_value = {
            '_id': sound_asset_id,
            'name': 'sound-file',
            'file': 'sound-file.mp3',
        }
        asset_ownership = Mock()
        asset_ownership.find_one.return_value = {
            'user_id': user_id,
            'asset_type': 'sound',
            'asset_id': sound_asset_id,
        }
        ranks = Mock()
        permissions = Mock()
        app = Flask(__name__)
        app.secret_key = 'test-only-secret'
        socketio = SocketIO(app, async_mode='threading')
        flask_client = app.test_client()
        with flask_client.session_transaction() as session:
            session['user_id'] = str(user_id)
        patches = [
            patch.object(routes, 'colusers', users),
            patch.object(routes, 'colsoundactions', actions),
            patch.object(routes, 'colsounds', sound_assets),
            patch.object(routes, 'colassetownership', asset_ownership),
            patch.object(routes, 'colranks', ranks),
            patch.object(routes, 'colpermissions', permissions),
            patch.object(routes, 'colpointtransactions', InMemoryTransactions()),
            patch.object(routes, 'colpricing', Mock(find_one=Mock(return_value=None))),
            patch.object(routes, 'colsettings', SimpleNamespace(find_one=lambda _query: None)),
            patch.object(routes, 'socket_users', {}),
            patch.object(routes, 'onlineusers', set()),
            patch.object(routes, 'get_online_user_ranks', return_value={}),
            patch.object(routes, 'add_current_ranks', return_value=[]),
            patch.object(routes.os.path, 'isfile', return_value=True),
        ]
        for active_patch in patches:
            active_patch.start()
        self.addCleanup(lambda: [active_patch.stop() for active_patch in reversed(patches)])
        configure_role_permissions(routes, ranks, permissions)
        routes.registersocketiohandlers(socketio)

        client = socketio.test_client(app, flask_test_client=flask_client)
        self.addCleanup(client.disconnect)
        request = {
            'file': 'sound-file',
            'request_id': 'b0ce68ad-d1f7-4d18-a9f4-7458a6d8ed4a',
        }
        first_ack = client.emit('playsound', request, callback=True)
        retry_ack = client.emit('playsound', request, callback=True)
        played_sounds = [
            event for event in client.get_received()
            if event['name'] == 'playsound'
        ]

        self.assertEqual(first_ack['status'], 'ok')
        self.assertEqual(first_ack['points'], 0)
        self.assertTrue(retry_ack['duplicate'])
        self.assertEqual(retry_ack['points'], 0)
        self.assertEqual(users.account['points'], 0)
        self.assertEqual(len(actions.documents), 1)
        self.assertEqual(len(played_sounds), 1)


if __name__ == '__main__':
    unittest.main()
