import copy
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import routes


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
        stored = copy.deepcopy(document)
        stored.setdefault('_id', ObjectId())
        self.documents.append(stored)
        return SimpleNamespace(inserted_id=stored['_id'])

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
        for key in update.get('$unset', {}):
            document.pop(key, None)
        return SimpleNamespace(matched_count=1, modified_count=1)

    def find_one_and_update(self, query, update, **_kwargs):
        document = self.find_one({'_id': query['_id']})
        if not document or document.get('pending_point_operation'):
            return None
        cost = query['$expr']['$gte'][1]
        if document.get('points', 0) < cost:
            return None
        document['points'] -= cost
        document.update(copy.deepcopy(update.get('$set', {})))
        return copy.deepcopy(document)


class SocketHandlers:
    def __init__(self):
        self.handlers = {}
        self.events = []

    def on(self, name):
        def register(handler):
            self.handlers[name] = handler
            return handler
        return register

    def emit(self, name, data, **kwargs):
        self.events.append((name, data, kwargs))

    def start_background_task(self, *_args, **_kwargs):
        pass


class RunningMemePlaybackTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.public_dir = Path(self.temp_dir.name) / 'public'
        self.run_dir = self.public_dir / 'img' / 'run'
        self.run_dir.mkdir(parents=True)
        self.user = {
            '_id': ObjectId(),
            'username': 'running-user',
            'rank': 'User',
            'points': 1000,
        }
        self.admin = {
            '_id': ObjectId(),
            'username': 'running-admin',
            'rank': 'Admin',
            'points': 1000,
        }
        self.users = MemoryCollection([self.user, self.admin])
        self.items = MemoryCollection()
        self.assets = MemoryCollection()
        self.ownership = MemoryCollection()
        self.favorites = MemoryCollection()
        self.actions = MemoryCollection()
        self.transactions = MemoryCollection()
        self.settings = MemoryCollection()
        self.pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        self.positions = {}

        for name in ('Zulu', 'Beta', 'Charlie', 'Alpha'):
            filename = f'{name.casefold()}.png'
            (self.run_dir / filename).write_bytes(b'test image')
            asset_id = ObjectId()
            position_id = ObjectId()
            self.assets.insert_one({
                '_id': asset_id,
                'filename': filename,
            })
            self.items.insert_one({
                '_id': position_id,
                'display_name': f'Run {name}',
                'name_key': f'run {name}'.casefold(),
                'asset_id': asset_id,
                'filename': filename,
                'available_for_purchase': True,
            })
            self.positions[name] = position_id

        self.socket = SocketHandlers()
        self.app = Flask(__name__)
        self.app.secret_key = 'test-only-secret'
        routes.registerroutes(self.app, self.socket)
        self.client = self.app.test_client()
        self.patches = [
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colrunningmemes', self.items),
            patch.object(routes, 'colrunningmemeassets', self.assets),
            patch.object(routes, 'colassetownership', self.ownership),
            patch.object(routes, 'colsoundfavorites', self.favorites),
            patch.object(routes, 'colsoundactions', self.actions),
            patch.object(routes, 'colpointtransactions', self.transactions),
            patch.object(routes, 'colsettings', self.settings),
            patch.object(routes, 'load_point_pricing', side_effect=lambda: copy.deepcopy(self.pricing)),
            patch.object(routes, 'PUBLIC_DIR', str(self.public_dir)),
            patch.object(routes, 'RUNNING_MEME_DIR', str(self.run_dir)),
            patch.object(routes, 'role_permissions', side_effect=self.role_permissions),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.addCleanup(self.stop_patches)

    def stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def role_permissions(account):
        return {
            'capabilities': {
                'admin_console': account.get('rank') == 'Admin',
                'discount_percent': 50 if account.get('rank') == 'User' else 0,
            },
        }

    def own(self, account, *names):
        for name in names:
            self.ownership.insert_one({
                'user_id': account['_id'],
                'asset_type': 'running_meme',
                'asset_id': self.positions[name],
            })

    def login_as(self, account):
        with self.client.session_transaction() as session:
            session['user_id'] = str(account['_id'])

    def test_usable_list_filters_ownership_and_orders_oldest_favorites_then_names(self):
        self.own(self.user, 'Zulu', 'Beta', 'Charlie', 'Alpha')
        now = datetime.now(timezone.utc)
        self.favorites.insert_one({
            'user_id': self.user['_id'],
            'asset_type': 'running_meme',
            'asset_id': self.positions['Beta'],
            'created_at': now,
        })
        self.favorites.insert_one({
            'user_id': self.user['_id'],
            'asset_type': 'running_meme',
            'asset_id': self.positions['Zulu'],
            'created_at': now - timedelta(minutes=1),
        })
        self.login_as(self.user)

        response = self.client.get('/running-memes/list')

        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(
            [item['display_name'] for item in result['items']],
            ['Run Zulu', 'Run Beta', 'Run Alpha', 'Run Charlie'],
        )
        self.assertEqual(
            [item['favorite'] for item in result['items']],
            [True, True, False, False],
        )
        self.assertEqual(
            [item['effective_use_price'] for item in result['items']],
            [5, 5, 5, 5],
        )
        self.assertTrue(result['random']['available'])
        self.assertEqual(result['random']['effective_use_price'], 4)
        self.assertTrue(result['random_favorite']['available'])
        self.assertEqual(result['random']['icon'], '/img/run/random.png')

    def test_usable_list_sorts_numeric_names_naturally(self):
        names = {
            'Zulu': '21',
            'Beta': '6',
            'Charlie': '67',
            'Alpha': '7',
        }
        self.own(self.user, *names)
        for item in self.items.documents:
            item['display_name'] = names[next(
                key for key, position_id in self.positions.items()
                if position_id == item['_id']
            )]
        self.login_as(self.user)

        response = self.client.get('/running-memes/list')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item['display_name'] for item in response.get_json()['items']],
            ['6', '7', '21', '67'],
        )

    def test_random_is_hidden_until_two_eligible_items_and_admin_uses_same_threshold(self):
        self.own(self.user, 'Alpha')
        self.login_as(self.user)

        ordinary_user = self.client.get('/running-memes/list').get_json()

        self.assertEqual(len(ordinary_user['items']), 1)
        self.assertFalse(ordinary_user['random']['available'])
        self.own(self.admin, 'Zulu', 'Beta')
        self.login_as(self.admin)
        admin_result = self.client.get('/running-memes/list').get_json()
        self.assertEqual(len(admin_result['items']), 4)
        self.assertTrue(admin_result['random']['available'])
        self.assertTrue(all(
            item['effective_use_price'] == 0
            for item in admin_result['items']
        ))
        self.assertEqual(admin_result['random']['effective_use_price'], 0)

    def test_socket_play_requires_ownership_and_charges_configured_discounted_price(self):
        self.own(self.user, 'Alpha')
        self.settings.insert_one({'_id': 'running_meme_settings', 'speed_modifier': 0.75})
        self.pricing['catalog']['running_meme']['use_items'][
            str(self.positions['Alpha'])
        ] = 20
        routes.registersocketiohandlers(self.socket)
        accept = Mock(return_value=({'status': 'ok', 'points': 990}, 200))
        with (
            patch.object(routes, 'accept_paid_action', accept),
            patch.object(
                routes,
                'socket_users',
                {'socket-1': {'user_id': str(self.user['_id'])}},
            ),
            patch.object(routes, 'request', SimpleNamespace(sid='socket-1')),
        ):
            result = self.socket.handlers['run_running_meme']({
                'asset_id': str(self.positions['Alpha']),
                'request_id': 'a2bfed89-9d8e-4e31-bf3a-37d1b3d18e44',
            })
            denied = self.socket.handlers['run_running_meme']({
                'asset_id': str(self.positions['Zulu']),
                'request_id': 'b2bfed89-9d8e-4e31-bf3a-37d1b3d18e44',
            })

        self.assertEqual(result['status'], 'ok')
        self.assertEqual(accept.call_args.kwargs['point_cost_override'], 10)
        self.assertEqual(self.socket.events[0][0], 'runningmeme')
        self.assertEqual(self.socket.events[0][1]['asset_ref'], 'img/run/alpha.png')
        self.assertEqual(self.socket.events[0][1]['speed_modifier'], 0.75)
        self.assertEqual(denied['code'], 'asset_not_owned')
        self.assertEqual(accept.call_count, 1)

    def test_random_use_is_deterministic_per_request_and_uses_random_price(self):
        self.own(self.user, 'Alpha', 'Zulu')
        self.pricing['catalog']['running_meme']['use_items'][
            str(self.positions['Alpha'])
        ] = 100
        self.pricing['catalog']['running_meme']['use_default'] = 30
        self.pricing['catalog']['running_meme']['random']['discount_percent'] = 0
        routes.registersocketiohandlers(self.socket)
        accept = Mock(side_effect=[
            ({'status': 'ok', 'points': 985}, 200),
            ({'status': 'ok', 'points': 985, 'duplicate': True}, 200),
        ])
        request_id = 'c2bfed89-9d8e-4e31-bf3a-37d1b3d18e44'
        request_data = {'asset_id': 'random', 'request_id': request_id}
        with (
            patch.object(routes, 'accept_paid_action', accept),
            patch.object(
                routes,
                'socket_users',
                {'socket-1': {'user_id': str(self.user['_id'])}},
            ),
            patch.object(routes, 'request', SimpleNamespace(sid='socket-1')),
        ):
            first = self.socket.handlers['run_running_meme'](request_data)
            self.socket.events.clear()
            second = self.socket.handlers['run_running_meme'](request_data)

        selected_ids = {
            str(self.positions['Alpha']),
            str(self.positions['Zulu']),
        }
        self.assertEqual(first['status'], 'ok')
        self.assertEqual(second['status'], 'ok')
        self.assertEqual(accept.call_args.kwargs['point_cost_override'], 15)
        first_position_id = accept.call_args_list[0].args[3]['position_id']
        second_position_id = accept.call_args_list[1].args[3]['position_id']
        self.assertEqual(
            first_position_id,
            second_position_id,
        )
        self.assertIn(str(first_position_id), selected_ids)
        self.assertEqual(self.socket.events, [])

    def test_random_favorite_requires_two_and_selects_only_favorites(self):
        self.own(self.user, 'Alpha', 'Beta', 'Charlie', 'Zulu')
        self.login_as(self.user)
        self.assertFalse(self.client.get('/running-memes/list').get_json()['random_favorite']['available'])
        for name in ('Alpha', 'Beta'):
            self.favorites.insert_one({
                'user_id': self.user['_id'],
                'asset_type': 'running_meme',
                'asset_id': self.positions[name],
                'created_at': datetime.now(timezone.utc),
            })
            if name == 'Alpha':
                self.assertFalse(self.client.get('/running-memes/list').get_json()['random_favorite']['available'])
        result = self.client.get('/running-memes/list').get_json()
        self.assertTrue(result['random_favorite']['available'])
        self.assertEqual(result['random_favorite']['effective_use_price'], 5)

        routes.registersocketiohandlers(self.socket)
        accept = Mock(return_value=({'status': 'ok', 'points': 995}, 200))
        with (
            patch.object(routes, 'accept_paid_action', accept),
            patch.object(routes, 'socket_users', {'socket-1': {'user_id': str(self.user['_id'])}}),
            patch.object(routes, 'request', SimpleNamespace(sid='socket-1')),
        ):
            response = self.socket.handlers['run_running_meme']({
                'asset_id': 'random_favorite',
                'request_id': 'b1bfed89-9d8e-4e31-bf3a-37d1b3d18e44',
            })
        self.assertEqual(response['status'], 'ok')
        self.assertEqual(accept.call_args.kwargs['point_cost_override'], 5)
        self.assertIn(accept.call_args.args[3]['position_id'], {
            self.positions['Alpha'], self.positions['Beta'],
        })

    def test_running_meme_use_debits_once_and_records_point_ledger_entry(self):
        self.own(self.user, 'Alpha')
        self.pricing['catalog']['running_meme']['use_items'][
            str(self.positions['Alpha'])
        ] = 20
        routes.registersocketiohandlers(self.socket)
        request_id = 'd2bfed89-9d8e-4e31-bf3a-37d1b3d18e44'
        request_data = {
            'asset_id': str(self.positions['Alpha']),
            'request_id': request_id,
        }
        with (
            patch.object(
                routes,
                'socket_users',
                {'socket-1': {'user_id': str(self.user['_id'])}},
            ),
            patch.object(routes, 'request', SimpleNamespace(sid='socket-1')),
        ):
            first = self.socket.handlers['run_running_meme'](request_data)
            second = self.socket.handlers['run_running_meme'](request_data)

        self.assertEqual(first['status'], 'ok')
        self.assertEqual(first['points'], 990)
        self.assertTrue(second['duplicate'])
        self.assertEqual(self.users.find_one({'_id': self.user['_id']})['points'], 990)
        self.assertEqual(len(self.transactions.documents), 1)
        transaction = self.transactions.documents[0]
        self.assertEqual(transaction['action_type'], 'running_meme')
        self.assertEqual(transaction['amount'], -10)
        self.assertEqual(transaction['state'], 'applied')
        self.assertEqual(
            [event[0] for event in self.socket.events].count('runningmeme'),
            1,
        )


if __name__ == '__main__':
    unittest.main()
