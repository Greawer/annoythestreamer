import copy
import io
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
from memory_db import isolate_routes_collections
import routes


class InMemoryJobs:
    def __init__(self):
        self.job = None

    def find_one(self, query):
        if self.job is None:
            return None
        if (
            self.job.get('user_id') == query.get('user_id')
            and self.job.get('request_id') == query.get('request_id')
        ):
            return copy.deepcopy(self.job)
        if self.job.get('_id') == query.get('_id'):
            return copy.deepcopy(self.job)
        if 'reward.type' in query:
            if self.job.get('reward', {}).get('type') != query['reward.type']:
                return None
            states = query.get('execution_state', {}).get('$in')
            if states is not None and self.job.get('execution_state') not in states:
                return None
            return copy.deepcopy(self.job)
        return None


class InMemoryVideos:
    def __init__(self):
        self.documents = []

    def find_one(self, query):
        return next(
            (
                copy.deepcopy(video)
                for video in self.documents
                if video.get('slug') == query.get('slug')
            ),
            None,
        )

    def insert_one(self, document):
        stored = copy.deepcopy(document)
        stored['_id'] = ObjectId()
        self.documents.append(stored)
        document['_id'] = stored['_id']

    def delete_one(self, query):
        before = len(self.documents)
        self.documents = [
            video for video in self.documents
            if video.get('_id') != query.get('_id')
        ]
        return SimpleNamespace(deleted_count=before - len(self.documents))


class InMemoryJumpscarePresets:
    def __init__(self):
        self.documents = []

    def find(self, _query):
        return InMemoryPresetCursor(copy.deepcopy(self.documents))

    def find_one(self, query):
        return next(
            (
                copy.deepcopy(preset)
                for preset in self.documents
                if all(preset.get(key) == value for key, value in query.items())
            ),
            None,
        )

    def insert_one(self, document):
        stored = copy.deepcopy(document)
        stored['_id'] = ObjectId()
        self.documents.append(stored)
        document['_id'] = stored['_id']

    def update_one(self, query, update):
        preset = next(
            (item for item in self.documents if item.get('_id') == query.get('_id')),
            None,
        )
        if preset:
            preset.update(copy.deepcopy(update.get('$set', {})))

    def delete_one(self, query):
        before = len(self.documents)
        self.documents = [
            item for item in self.documents
            if item.get('_id') != query.get('_id')
        ]
        return SimpleNamespace(deleted_count=before - len(self.documents))


class InMemoryFilterPresets:
    def __init__(self):
        self.documents = []

    def find(self, _query):
        return InMemoryPresetCursor(copy.deepcopy(self.documents))

    def find_one(self, query):
        return next(
            (
                copy.deepcopy(preset)
                for preset in self.documents
                if preset.get('name') == query.get('name')
            ),
            None,
        )

    def update_one(self, query, update, upsert=False):
        preset = next(
            (item for item in self.documents if item.get('name') == query.get('name')),
            None,
        )
        inserted = preset is None and upsert
        if preset is None and upsert:
            preset = copy.deepcopy(update.get('$setOnInsert', {}))
            self.documents.append(preset)
        if preset is not None:
            preset.update(copy.deepcopy(update.get('$set', {})))
        return SimpleNamespace(upserted_id=ObjectId() if inserted else None)

    def delete_one(self, query):
        before = len(self.documents)
        self.documents = [item for item in self.documents if item.get('name') != query.get('name')]
        return SimpleNamespace(deleted_count=before - len(self.documents))


class InMemoryPresetCursor(list):
    def sort(self, key, direction=1):
        super().sort(
            key=lambda preset: preset.get(key, datetime.min.replace(tzinfo=timezone.utc)),
            reverse=direction < 0,
        )
        return self


class SocketHandlerRegistry:
    def __init__(self):
        self.handlers = {}

    def on(self, event_name):
        def register(handler):
            self.handlers[event_name] = handler
            return handler
        return register


class OBSRewardRouteTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-only-secret'
        self.socketio = Mock()
        routes.registerroutes(self.app, self.socketio)
        self.client = self.app.test_client()
        self.account = {
            '_id': ObjectId(),
            'username': 'obs-reward-user',
            'points': 900,
        }
        self.target = {
            'scene_name': 'Main',
            'scene_item_id': 3,
            'source_name': 'Camera',
        }
        self.jobs = InMemoryJobs()
        self.users = Mock()
        self.users.find_one.return_value = self.account
        self.settings = Mock()
        self.settings.find_one.return_value = None
        self.pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        self.patches = [
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsrewardjobs', self.jobs),
            patch.object(routes, 'colsettings', self.settings),
            patch.object(routes, 'obs_target_document', return_value=self.target),
            patch.object(routes, 'load_point_pricing', return_value=self.pricing),
            patch.object(routes, 'get_scene_item_state', return_value=({'scaleX': 1}, True)),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='test-lock'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(routes, 'emit_chat_activity', return_value=True),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.addCleanup(self.stop_patches)

    def stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def login(self):
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.account['_id'])

    def test_selecting_camera_resets_old_effects_and_cancels_pending_camera_jobs(self):
        self.login()
        new_target = {'scene_name': 'Other', 'scene_item_id': 4, 'source_name': 'New Camera'}
        self.settings.find_one.return_value = {
            'target': self.target,
            'baseline_transform': {'scaleX': 1},
            'baseline_enabled': True,
            'active_effects': [{'job_id': ObjectId()}],
            'active_camera_filter': {'job_id': ObjectId(), 'target': self.target,
                                     'baseline_filter': {'enabled': False, 'settings': {}}},
        }
        jobs = Mock()
        jobs.find_one.return_value = None
        order = Mock()
        with (
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'list_camera_items', return_value=[{**new_target, 'input_kind': 'dshow_input'}]),
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'set_scene_item_state', side_effect=order.restore),
            patch.object(routes, 'get_camera_filter_state'),
            patch.object(routes, 'reset_camera_filter', side_effect=order.reset_filter),
        ):
            response = self.client.put('/admin/obs/target', json=new_target)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['target'], new_target)
        self.assertEqual([call[0] for call in order.mock_calls], ['restore', 'reset_filter'])
        self.assertEqual(jobs.update_many.call_args.args[0], {
            'action_type': {'$in': ['obs_reward', 'obs_camera_filter']},
            'execution_state': 'pending',
        })
        self.assertEqual(jobs.update_many.call_args.args[1]['$set']['refund_status'], 'pending')
        self.assertEqual(self.settings.update_one.call_args.args[1]['$set']['target'], new_target)

    def test_camera_selection_keeps_old_target_if_reset_fails(self):
        self.login()
        new_target = {'scene_name': 'Other', 'scene_item_id': 4, 'source_name': 'New Camera'}
        self.settings.find_one.return_value = {
            'target': self.target,
            'active_camera_filter': {'job_id': ObjectId(), 'target': self.target,
                                     'baseline_filter': {'enabled': False, 'settings': {}}},
        }
        jobs = Mock()
        jobs.find_one.return_value = None
        with (
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'list_camera_items', return_value=[new_target]),
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'get_camera_filter_state'),
            patch.object(routes, 'reset_camera_filter', side_effect=routes.OBSRequestError('failure')),
        ):
            response = self.client.put('/admin/obs/target', json=new_target)

        self.assertEqual(response.status_code, 503)
        self.settings.update_one.assert_not_called()
        jobs.update_many.assert_not_called()

    def test_selecting_current_camera_does_not_reset_or_cancel(self):
        self.login()
        jobs = Mock()
        with (
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'list_camera_items', return_value=[{**self.target, 'input_kind': 'dshow_input'}]),
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'reset_camera_filter') as reset,
        ):
            response = self.client.put('/admin/obs/target', json=self.target)
        self.assertEqual(response.status_code, 200)
        reset.assert_not_called()
        jobs.update_many.assert_not_called()

    def test_selecting_camera_waits_only_for_processing_camera_jobs(self):
        self.login()
        new_target = {'scene_name': 'Other', 'scene_item_id': 4, 'source_name': 'New Camera'}
        jobs = Mock()
        jobs.find_one.return_value = {'execution_state': 'processing'}
        with (
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'list_camera_items', return_value=[new_target]),
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'reset_camera_filter') as reset,
        ):
            response = self.client.put('/admin/obs/target', json=new_target)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(jobs.find_one.call_args.args[0], {
            'action_type': {'$in': ['obs_reward', 'obs_camera_filter']},
            'execution_state': 'processing',
        })
        reset.assert_not_called()

    def test_catalog_uses_the_duration_for_each_camera_category(self):
        self.pricing['obs_rewards']['camera_effect_durations'] = {
            'zoom': -1, 'flip': 10, 'rotate': 20, 'power': 30, 'filter': 40,
        }
        asset_collection, ownership, running, videos = Mock(), Mock(), Mock(), Mock()
        asset_collection.find.return_value = []
        ownership.find.return_value = []
        running.find.return_value = []
        videos.find.return_value.sort.return_value = []
        with (
            patch.object(routes, 'asset_collection', return_value=asset_collection),
            patch.object(routes, 'colassetownership', ownership),
            patch.object(routes, 'colrunningmemes', running),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'running_meme_favorite_order', return_value={}),
            patch.object(routes, 'role_permissions', return_value={}),
            patch.object(routes, 'load_obs_filter_presets', return_value=[]),
            patch.object(routes, 'load_jumpscare_presets', return_value=[]),
        ):
            rewards = routes.list_shop_assets(self.account)['obs_rewards']
        durations = {reward['id']: reward['duration_seconds'] for reward in rewards}
        self.assertEqual(
            {key: durations[key] for key in ('resize', 'flip_horizontal', 'flip_vertical',
                                             'rotate', 'camera_on', 'camera_off', 'camera_filter')},
            {'resize': -1, 'flip_horizontal': 10, 'flip_vertical': 10, 'rotate': 20,
             'camera_on': 30, 'camera_off': 30, 'camera_filter': 40},
        )

    def test_camera_state_requires_login(self):
        response = self.client.get('/shop/obs/camera-state')

        self.assertEqual(response.status_code, 401)

    def test_camera_state_reports_current_obs_state(self):
        self.login()
        with patch.object(routes, 'get_scene_item_enabled', return_value=False) as get_enabled:
            response = self.client.get('/shop/obs/camera-state')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {'enabled': False})
        get_enabled.assert_called_once_with(self.target, routes.CAMERA_INPUT_KINDS)

    def test_camera_state_reports_obs_connection_error(self):
        self.login()
        with patch.object(
            routes,
            'get_scene_item_enabled',
            side_effect=routes.OBSConnectionError('offline'),
        ):
            response = self.client.get('/shop/obs/camera-state')

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json()['message'],
            'OBS camera state could not be loaded',
        )

    def make_job(self, reward, execution_state='pending'):
        return {
            '_id': ObjectId(),
            'user_id': self.account['_id'],
            'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            'action_type': 'obs_reward',
            'reward': reward,
            'target': self.target,
            'duration_seconds': 60,
            'execution_state': execution_state,
            'state': 'accepted',
            'point_cost': 100,
            'charged': True,
            'timestamp': datetime.now(timezone.utc),
        }

    def test_purchase_is_authorized_charged_and_applied_by_flask(self):
        self.login()
        self.pricing['obs_rewards']['prices']['flip_horizontal'] = 250
        self.pricing['obs_rewards']['prices']['flip_vertical'] = 900
        self.pricing['obs_rewards']['camera_effect_durations']['flip'] = -1
        job = self.make_job({'type': 'flip_vertical'})

        def accept(*_args, **_kwargs):
            self.jobs.job = copy.deepcopy(job)
            return {'status': 'ok', 'points': 900, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job['execution_state'] = 'applied'
            return 'applied'

        with (
            patch.object(routes, 'accept_paid_action', side_effect=accept) as accept_action,
            patch.object(routes, 'process_obs_reward_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'flip_vertical',
                'expected_price': 250,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['execution_state'], 'applied')
        self.assertEqual(response.get_json()['points'], 900)
        self.assertEqual(accept_action.call_args.kwargs['point_cost_override'], 250)
        self.assertEqual(accept_action.call_args.args[3]['duration_seconds'], -1)
        routes.get_scene_item_state.assert_called_once_with(self.target)
        routes.emit_chat_activity.assert_not_called()

    def test_camera_change_during_purchase_preflight_does_not_charge(self):
        self.login()
        changed_target = {'scene_name': 'Other', 'scene_item_id': 4, 'source_name': 'New Camera'}
        with (
            patch.object(routes, 'obs_target_document', side_effect=[self.target, changed_target]),
            patch.object(routes, 'accept_paid_action') as accept,
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'flip_horizontal',
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })
        self.assertEqual(response.status_code, 409)
        accept.assert_not_called()
        routes.release_obs_effect_lock.assert_called_once_with('test-lock')

    def test_send_your_chaos_obs_reward_uses_rank_discount(self):
        self.login()
        self.account['rank'] = 'VIP'
        job = self.make_job({'type': 'flip_horizontal'})

        def accept(*_args, **_kwargs):
            self.jobs.job = copy.deepcopy(job)
            return {'status': 'ok', 'points': 950, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job['execution_state'] = 'applied'
            return 'applied'

        with (
            patch.object(routes, 'role_permissions', return_value={
                'capabilities': {
                    'admin_console': False,
                    'discount_percent': 50,
                },
            }),
            patch.object(routes, 'accept_paid_action', side_effect=accept) as accept_action,
            patch.object(routes, 'process_obs_reward_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'flip_horizontal',
                'expected_price': 50,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(accept_action.call_args.kwargs['point_cost_override'], 50)

    def test_camera_on_uses_the_camera_off_price(self):
        self.login()
        job = self.make_job({'type': 'camera_on'})

        def accept(*_args, **_kwargs):
            self.jobs.job = copy.deepcopy(job)
            return {'status': 'ok', 'points': 800, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job['execution_state'] = 'applied'
            return 'applied'

        with (
            patch.object(routes, 'accept_paid_action', side_effect=accept) as accept_action,
            patch.object(routes, 'process_obs_reward_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'camera_on',
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            accept_action.call_args.args[3]['reward'],
            {'type': 'camera_on'},
        )
        self.assertEqual(accept_action.call_args.kwargs['point_cost_override'], 100)

    def test_camera_on_waits_for_a_pending_camera_off_reward(self):
        self.login()
        self.jobs.job = self.make_job(
            {'type': 'camera_off'},
            execution_state='pending',
        )

        with patch.object(routes, 'accept_paid_action') as accept_action:
            response = self.client.post('/shop/obs/reward', json={
                'type': 'camera_on',
                'expected_price': 100,
                'request_id': 'bc8c2f19-86df-455a-bd04-61ce8a6ca935',
            })

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()['code'], 'camera_off_busy')
        accept_action.assert_not_called()

    def test_uncertain_purchase_reports_points_returned_after_refund(self):
        self.login()
        job = self.make_job({'type': 'flip_horizontal'})

        def accept(*_args, **_kwargs):
            self.jobs.job = copy.deepcopy(job)
            return {'status': 'ok', 'points': 800, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job.update({
                'execution_state': 'uncertain',
                'refund_status': 'refunded',
            })
            return 'uncertain'

        with (
            patch.object(routes, 'accept_paid_action', side_effect=accept),
            patch.object(routes, 'process_obs_reward_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'flip_horizontal',
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['execution_state'], 'uncertain')
        self.assertEqual(response.get_json()['points'], 900)
        self.assertFalse(response.get_json()['charged'])
        self.assertTrue(response.get_json()['message'].endswith(
            'Your points have been returned.',
        ))

    def test_uncertain_purchase_does_not_claim_refund_while_refund_is_pending(self):
        self.login()
        job = self.make_job({'type': 'flip_horizontal'})

        def accept(*_args, **_kwargs):
            self.jobs.job = copy.deepcopy(job)
            return {'status': 'ok', 'points': 800, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job.update({
                'execution_state': 'uncertain',
                'refund_status': 'pending',
            })
            return 'uncertain'

        with (
            patch.object(routes, 'accept_paid_action', side_effect=accept),
            patch.object(routes, 'process_obs_reward_job', side_effect=process),
            patch.object(routes, 'refund_uncertain_obs_reward', return_value='pending'),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'flip_horizontal',
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertIn('refund will be retried', response.get_json()['message'])
        self.assertTrue(response.get_json()['charged'])

    def test_retry_returns_saved_outcome_without_rechecking_obs_or_replaying(self):
        self.login()
        self.pricing['obs_rewards']['prices']['flip_horizontal'] = 250
        self.jobs.job = self.make_job({'type': 'flip_horizontal'}, 'applied')

        with (
            patch.object(routes, 'accept_paid_action', return_value=(
                {'status': 'ok', 'points': 900, 'charged': True, 'duplicate': True},
                200,
            )) as accept_action,
            patch.object(routes, 'process_obs_reward_job') as process,
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'flip_horizontal',
                'expected_price': 250,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['execution_state'], 'applied')
        self.assertEqual(accept_action.call_args.kwargs['point_cost_override'], 100)
        self.assertNotIn('execution_state', accept_action.call_args.args[3])
        routes.get_scene_item_state.assert_not_called()
        process.assert_not_called()
        routes.emit_chat_activity.assert_not_called()

    def test_unauthenticated_purchase_does_not_contact_obs(self):
        response = self.client.post('/shop/obs/reward', json={
            'type': 'flip_horizontal',
            'expected_price': 100,
            'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
        })

        self.assertEqual(response.status_code, 401)
        routes.get_scene_item_state.assert_not_called()

    def test_resize_ratio_is_validated_before_obs_or_charging(self):
        self.login()
        with patch.object(routes, 'accept_paid_action') as accept_action:
            response = self.client.post('/shop/obs/reward', json={
                'type': 'resize',
                'x_ratio': 5.1,
                'y_ratio': 2,
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 400)
        accept_action.assert_not_called()
        routes.get_scene_item_state.assert_not_called()

    def test_resize_accepts_independent_width_and_height_ratios(self):
        self.login()

        def accept(*args, **_kwargs):
            self.jobs.job = self.make_job(copy.deepcopy(args[3]['reward']))
            return {'status': 'ok', 'points': 800, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job['execution_state'] = 'applied'
            return 'applied'

        with (
            patch.object(routes, 'accept_paid_action', side_effect=accept) as accept_action,
            patch.object(routes, 'process_obs_reward_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'resize',
                'x_ratio': 2.5,
                'y_ratio': 0.5,
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            accept_action.call_args.args[3]['reward'],
            {'type': 'resize', 'x_ratio': 2.5, 'y_ratio': 0.5},
        )

    def test_resize_requires_both_ratios_in_the_supported_range(self):
        self.login()
        with patch.object(routes, 'accept_paid_action') as accept_action:
            response = self.client.post('/shop/obs/reward', json={
                'type': 'resize',
                'x_ratio': 2,
                'y_ratio': 0.4,
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 400)
        accept_action.assert_not_called()
        routes.get_scene_item_state.assert_not_called()

    def test_manual_camera_filter_is_validated_and_charged_at_shop_price(self):
        self.login()
        self.pricing['obs_rewards']['prices']['camera_filter_preset'] = 125
        self.pricing['obs_rewards']['prices']['camera_filter_custom'] = 300
        filter_settings = {
            'gamma': 1.5,
            'contrast': -2,
            'brightness': 0.25,
            'saturation': 3,
            'hue_shift': 180,
            'opacity': 0.75,
            'color': '#abcdef',
            'color_add': '#123456',
        }

        def accept(*args, **_kwargs):
            self.jobs.job = {
                **copy.deepcopy(args[3]),
                '_id': ObjectId(),
                'user_id': self.account['_id'],
                'request_id': args[2],
                'point_cost': 100,
                'execution_state': 'pending',
            }
            return {'status': 'ok', 'points': 800, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job['execution_state'] = 'applied'
            return 'applied'

        with (
            patch.object(routes, 'get_camera_filter_state', return_value={
                'AnnoyTheStreamer': False,
                'Default': True,
            }) as get_filter_state,
            patch.object(routes, 'accept_paid_action', side_effect=accept) as accept_action,
            patch.object(routes, 'process_obs_camera_filter_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'camera_filter',
                'filter_settings': filter_settings,
                'expected_price': 300,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['execution_state'], 'applied')
        self.assertEqual(accept_action.call_args.kwargs['point_cost_override'], 300)
        self.assertEqual(
            accept_action.call_args.args[3]['filter_settings'],
            {**filter_settings, 'color': '#ABCDEF', 'color_add': '#123456'},
        )
        self.assertEqual(accept_action.call_args.args[3]['duration_seconds'], 60)
        get_filter_state.assert_called_once_with(self.target)

    def test_camera_filter_rejects_out_of_range_values_before_obs_or_charge(self):
        self.login()
        filter_settings = copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)
        filter_settings['hue_shift'] = 181
        with (
            patch.object(routes, 'get_camera_filter_state') as get_filter_state,
            patch.object(routes, 'accept_paid_action') as accept_action,
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'camera_filter',
                'filter_settings': filter_settings,
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 400)
        accept_action.assert_not_called()
        get_filter_state.assert_not_called()

    def test_camera_filter_parameter_bounds_and_hash_colors(self):
        bounds = {
            'gamma': (-3, 3),
            'contrast': (-4, 4),
            'brightness': (-1, 1),
            'saturation': (-1, 5),
            'hue_shift': (-180, 180),
            'opacity': (0, 1),
        }
        for field, (minimum, maximum) in bounds.items():
            for value in (minimum, maximum):
                settings = copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)
                settings[field] = value
                self.assertEqual(
                    routes.validate_obs_filter_parameters(settings)[field],
                    float(value),
                )
            settings = copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)
            settings[field] = maximum + 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                routes.validate_obs_filter_parameters(settings)

        invalid_color = copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)
        invalid_color['color'] = 'FFFFFF'
        with self.assertRaises(ValueError):
            routes.validate_obs_filter_parameters(invalid_color)
        self.assertEqual(routes.DEFAULT_POINT_PRICING['obs_rewards']['duration_seconds'], 60)
        self.assertEqual(routes.DEFAULT_POINT_PRICING['obs_rewards']['prices']['camera_filter'], 100)

    def test_camera_filter_purchase_overrides_an_active_filter(self):
        self.login()
        self.settings.find_one.return_value = {
            '_id': 'obs_rewards',
            'active_camera_filter': {
                'job_id': ObjectId(),
                'expires_at': datetime.now(timezone.utc) + timedelta(seconds=30),
                'target': self.target,
            },
        }
        job = self.make_job({'type': 'camera_filter'})

        def accept(*_args, **_kwargs):
            self.jobs.job = copy.deepcopy(job)
            return {'status': 'ok', 'points': 900, 'charged': True}, 200

        def process(_job_id, *_args):
            self.jobs.job['execution_state'] = 'applied'
            return 'applied'

        with (
            patch.object(routes, 'get_camera_filter_state') as get_filter_state,
            patch.object(routes, 'accept_paid_action', side_effect=accept) as accept_action,
            patch.object(routes, 'process_obs_camera_filter_job', side_effect=process),
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'camera_filter',
                'filter_settings': routes.DEFAULT_OBS_FILTER_SETTINGS,
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['execution_state'], 'applied')
        get_filter_state.assert_called_once()
        accept_action.assert_called_once()

    def test_admin_presets_keep_the_exact_name_and_can_be_updated(self):
        self.login()
        presets = InMemoryFilterPresets()
        settings = copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsfilterpresets', presets),
            patch.object(routes, 'get_admin_user', return_value=self.account),
        ):
            first = self.client.post('/admin/obs/filter-presets', json={
                'name': 'PS3 Filter (Test)',
                'settings': settings,
            })
            updated_settings = {**settings, 'gamma': 0.46, 'brightness': -0.0158, 'hue_shift': -31.23}
            second = self.client.post('/admin/obs/filter-presets', json={
                'name': 'PS3 Filter (Test)',
                'settings': updated_settings,
            })
            reloaded = self.client.get('/admin/obs/filter-presets')

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.get_json()['preset']['name'], 'PS3 Filter (Test)')
        self.assertEqual(len(presets.documents), 1)
        self.assertEqual(presets.documents[0]['name'], 'PS3 Filter (Test)')
        self.assertEqual(presets.documents[0]['settings'], updated_settings)
        saved = next(preset for preset in reloaded.get_json()['presets'] if preset['name'] == 'PS3 Filter (Test)')
        self.assertEqual(saved['settings'], updated_settings)
        self.assertEqual(
            [call.args[1] for call in routes.emit_chat_activity.call_args_list],
            [
                'Added camera filter preset: PS3 Filter (Test).',
                'Updated camera filter preset: PS3 Filter (Test).',
            ],
        )

    def test_admin_can_rename_and_remove_a_stored_preset(self):
        self.login()
        presets = InMemoryFilterPresets()
        settings = copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)
        presets.documents.append({'name': 'Old Name', 'settings': settings})
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsfilterpresets', presets),
            patch.object(routes, 'get_admin_user', return_value=self.account),
        ):
            renamed = self.client.patch('/admin/obs/filter-presets/Old%20Name', json={
                'name': 'New Name',
                'settings': {**settings, 'contrast': -2},
            })
            missing = self.client.delete('/admin/obs/filter-presets/Old%20Name')
            removed = self.client.delete('/admin/obs/filter-presets/New%20Name')

        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.get_json()['preset']['name'], 'New Name')
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(presets.documents, [])
        self.assertEqual(
            [call.args[1] for call in routes.emit_chat_activity.call_args_list],
            [
                'Updated camera filter preset: New Name.',
                'Removed camera filter preset: New Name.',
            ],
        )

    def test_default_filter_preset_is_persisted_editable_and_protected(self):
        self.login()
        presets = InMemoryFilterPresets()
        settings = copy.deepcopy(routes.DEFAULT_OBS_FILTER_PRESET['settings'])
        with (
            patch.object(routes, 'colobsfilterpresets', presets),
            patch.object(routes, 'get_admin_user', return_value=self.account),
        ):
            first_seed = routes.ensure_default_obs_filter_preset()
            presets.documents[0]['settings']['gamma'] = 1.0
            second_seed = routes.ensure_default_obs_filter_preset()
            loaded = routes.load_obs_filter_presets()
            updated = self.client.patch('/admin/obs/filter-presets/Default', json={
                'name': 'Default',
                'settings': {**settings, 'gamma': 2},
            })
            renamed = self.client.patch('/admin/obs/filter-presets/Default', json={
                'name': 'New Default',
                'settings': settings,
            })
            removed = self.client.delete('/admin/obs/filter-presets/Default')
            added = self.client.post('/admin/obs/filter-presets', json={
                'name': 'Default',
                'settings': settings,
            })

        self.assertIsNotNone(first_seed.upserted_id)
        self.assertIsNone(second_seed.upserted_id)
        self.assertEqual(loaded[0]['name'], 'Default')
        self.assertEqual(presets.documents[0]['settings']['gamma'], 2.0)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(renamed.status_code, 400)
        self.assertEqual(removed.status_code, 400)
        self.assertEqual(added.status_code, 400)
        self.assertEqual(len(presets.documents), 1)

    def test_admin_reset_uses_the_camera_effect_reset_path(self):
        self.login()
        with (
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'reset_obs_camera_effects', return_value='ok') as reset,
        ):
            response = self.client.post('/admin/obs/filter/reset')

        self.assertEqual(response.status_code, 200)
        reset.assert_called_once_with()


class OBSRewardJobTests(unittest.TestCase):
    def setUp(self):
        self.job = {
            '_id': ObjectId(),
            'target': {
                'scene_name': 'Main',
                'scene_item_id': 3,
                'source_name': 'Camera',
            },
            'reward': {'type': 'camera_off'},
            'duration_seconds': 60,
            'execution_state': 'pending',
            'user_id': ObjectId(),
            'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            'point_cost': 100,
            'charged': True,
        }
        self.settings = Mock()
        self.settings.find_one.return_value = {'_id': 'obs_rewards', 'active_effects': []}
        self.jobs = Mock()
        self.jobs.find_one_and_update.return_value = copy.deepcopy(self.job)
        self.jobs.find_one.return_value = copy.deepcopy(self.job)
        self.patches = [
            patch.object(routes, 'colsettings', self.settings),
            patch.object(routes, 'colobsrewardjobs', self.jobs),
            patch.object(routes, 'obs_target_document', return_value=self.job['target']),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='test-lock'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(routes, 'get_scene_item_state', return_value=({'scaleX': 1}, True)),
            patch.object(routes, 'get_camera_filter_state'),
            patch.object(routes, 'load_point_pricing', return_value=routes.DEFAULT_POINT_PRICING),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.addCleanup(self.stop_patches)

    def stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def test_job_persists_effect_before_applying_and_marks_applied(self):
        with patch.object(routes, 'set_scene_item_state') as set_state:
            result = routes.process_obs_reward_job(self.job['_id'])

        self.assertEqual(result, 'applied')
        stored_effects = self.settings.update_one.call_args_list[0].args[1]['$set']['active_effects']
        self.assertEqual(stored_effects[0]['job_id'], self.job['_id'])
        self.assertIsInstance(stored_effects[0]['expires_at'], datetime)
        set_state.assert_called_once()
        self.assertEqual(
            self.jobs.update_one.call_args.args[1]['$set']['execution_state'],
            'applied',
        )

    def test_camera_on_replaces_active_off_effect_and_has_its_own_expiry(self):
        off_job_id = ObjectId()
        self.job['reward'] = {'type': 'camera_on'}
        self.jobs.find_one_and_update.return_value = copy.deepcopy(self.job)
        self.settings.find_one.return_value = {
            '_id': 'obs_rewards',
            'target': self.job['target'],
            'baseline_transform': {'scaleX': 1.0, 'scaleY': 1.0},
            'baseline_enabled': True,
            'active_effects': [{
                'job_id': off_job_id,
                'reward': {'type': 'camera_off'},
                'expires_at': datetime.now(timezone.utc) + timedelta(seconds=30),
            }],
            'minimum_x_ratio': 0.5,
            'maximum_x_ratio': 5.0,
            'minimum_y_ratio': 0.5,
            'maximum_y_ratio': 5.0,
        }

        with patch.object(routes, 'set_scene_item_state') as set_state:
            result = routes.process_obs_reward_job(self.job['_id'])

        self.assertEqual(result, 'applied')
        set_state.assert_called_once_with(
            self.job['target'],
            {'scaleX': 1.0, 'scaleY': 1.0},
            True,
        )
        settings_update = self.settings.update_one.call_args
        effects = settings_update.args[1]['$set']['active_effects']
        self.assertEqual(len(effects), 1)
        self.assertEqual(effects[0]['reward']['type'], 'camera_on')
        self.assertIsInstance(effects[0]['expires_at'], datetime)
        self.assertEqual(
            self.jobs.update_one.call_args_list[-2].args[1]['$set']['execution_state'],
            'expired',
        )
        self.assertEqual(
            self.jobs.update_one.call_args_list[-1].args[1]['$set']['execution_state'],
            'applied',
        )

    def test_camera_on_temporarily_enables_a_disabled_baseline(self):
        self.job['reward'] = {'type': 'camera_on'}
        self.jobs.find_one_and_update.return_value = copy.deepcopy(self.job)
        routes.get_scene_item_state.return_value = ({'scaleX': 1}, False)
        with patch.object(routes, 'set_scene_item_state') as set_state:
            self.assertEqual(routes.process_obs_reward_job(self.job['_id']), 'applied')
        self.assertTrue(set_state.call_args.args[2])
        self.assertFalse(self.settings.update_one.call_args.args[1]['$set']['baseline_enabled'])

    def test_expired_power_effect_restores_disabled_baseline(self):
        state = {
            'target': self.job['target'],
            'baseline_transform': {'scaleX': 1, 'scaleY': 1},
            'baseline_enabled': False,
            'active_effects': [{
                'job_id': self.job['_id'],
                'reward': {'type': 'camera_on'},
                'expires_at': datetime.now(timezone.utc) - timedelta(seconds=1),
            }],
        }
        self.settings.find_one.return_value = state
        with patch.object(routes, 'set_scene_item_state') as restore:
            routes.restore_expired_obs_effects()
        restore.assert_called_once_with(self.job['target'], state['baseline_transform'], False)
        self.assertIn('active_effects', self.settings.update_one.call_args.args[1]['$unset'])
        self.assertEqual(self.jobs.update_one.call_args.args[1]['$set']['execution_state'], 'expired')

    def test_unlimited_effect_stays_active_until_reset(self):
        self.job['duration_seconds'] = -1
        self.jobs.find_one_and_update.return_value = copy.deepcopy(self.job)
        with patch.object(routes, 'set_scene_item_state'):
            self.assertEqual(routes.process_obs_reward_job(self.job['_id']), 'applied')
        effect = self.settings.update_one.call_args.args[1]['$set']['active_effects'][0]
        self.assertIsNone(effect['expires_at'])
        self.assertTrue(routes.obs_effect_is_active(effect, datetime.now(timezone.utc)))
        self.assertFalse(routes.obs_effect_is_active({'expires_at': None}, datetime.now(timezone.utc)))
        self.settings.find_one.return_value = {'active_effects': [effect]}
        with patch.object(routes, 'set_scene_item_state') as restore:
            routes.restore_expired_obs_effects()
        restore.assert_not_called()

    def test_reset_restores_baseline_and_filter_and_expires_jobs(self):
        effect_id, filter_id = ObjectId(), ObjectId()
        state = {
            'target': self.job['target'],
            'baseline_transform': {'scaleX': 1, 'rotation': 0},
            'baseline_enabled': True,
            'active_effects': [{'job_id': effect_id, 'no_time_limit': True, 'expires_at': None}],
            'active_camera_filter': {'job_id': filter_id, 'target': self.job['target']},
        }
        self.settings.find_one.return_value = state
        self.jobs.find_one.return_value = None
        with (
            patch.object(routes, 'set_scene_item_state') as restore,
            patch.object(routes, 'reset_camera_filter') as reset_filter,
        ):
            self.assertEqual(routes.reset_obs_camera_effects(), 'ok')
        restore.assert_called_once_with(self.job['target'], state['baseline_transform'], True)
        reset_filter.assert_called_once_with(self.job['target'], None)
        self.assertIn('active_effects', self.settings.update_one.call_args.args[1]['$unset'])
        self.assertEqual({call.args[0]['_id'] for call in self.jobs.update_one.call_args_list}, {effect_id, filter_id})

    def test_reset_does_not_run_while_camera_jobs_are_pending(self):
        self.jobs.find_one.return_value = self.job
        with patch.object(routes, 'set_scene_item_state') as restore, patch.object(routes, 'reset_camera_filter') as reset_filter:
            self.assertEqual(routes.reset_obs_camera_effects(), 'busy')
        restore.assert_not_called()
        reset_filter.assert_not_called()

    def test_reset_checks_filters_before_changing_transform(self):
        self.settings.find_one.return_value = {
            'target': self.job['target'],
            'baseline_transform': {'scaleX': 1},
            'baseline_enabled': True,
            'active_effects': [{'job_id': self.job['_id']}],
            'active_camera_filter': {'job_id': ObjectId(), 'target': self.job['target']},
        }
        self.jobs.find_one.return_value = None
        with (
            patch.object(routes, 'get_camera_filter_state', side_effect=routes.OBSRequestError('missing')),
            patch.object(routes, 'set_scene_item_state') as restore,
            patch.object(routes, 'reset_camera_filter') as reset_filter,
        ):
            self.assertEqual(routes.reset_obs_camera_effects(), 'error')
        restore.assert_not_called()
        reset_filter.assert_not_called()
        self.settings.update_one.assert_not_called()

    def test_reset_does_not_expire_uncertain_jobs_with_pending_refunds(self):
        self.settings.find_one.return_value = {
            'target': self.job['target'],
            'baseline_transform': {'scaleX': 1},
            'baseline_enabled': True,
            'active_effects': [{'job_id': self.job['_id']}],
        }
        self.jobs.find_one.return_value = None
        with patch.object(routes, 'set_scene_item_state'), patch.object(routes, 'reset_camera_filter'):
            self.assertEqual(routes.reset_obs_camera_effects(), 'ok')
        query = self.jobs.update_one.call_args.args[0]
        self.assertIn(
            {'execution_state': 'uncertain', 'refund_status': {'$in': ['refunded', 'not_required']}},
            query['$or'],
        )

    def test_ambiguous_obs_failure_is_marked_uncertain_without_replay(self):
        with patch.object(
            routes,
            'set_scene_item_state',
            side_effect=routes.OBSConnectionError('test connection interruption'),
        ) as set_state:
            with patch.object(
                routes,
                'refund_failed_action',
                return_value=True,
            ) as refund:
                result = routes.process_obs_reward_job(self.job['_id'])

        self.assertEqual(result, 'uncertain')
        self.assertEqual(set_state.call_count, 1)
        uncertainty_update = next(
            call for call in self.jobs.update_one.call_args_list
            if call.args[1].get('$set', {}).get('execution_state') == 'uncertain'
        )
        self.assertEqual(
            uncertainty_update.args[1]['$set']['refund_status'],
            'pending',
        )
        refund.assert_called_once_with(self.job, self.jobs, None)
        self.assertIn(
            'will not be replayed automatically',
            uncertainty_update.args[1]['$set']['outcome'],
        )

    def test_uncertain_reward_refund_uses_idempotent_paid_action_refund(self):
        with patch.object(
            routes,
            'refund_failed_action',
            return_value=True,
        ) as refund:
            result = routes.refund_uncertain_obs_reward(self.job)

        self.assertEqual(result, 'refunded')
        refund.assert_called_once_with(self.job, self.jobs, None)
        self.assertEqual(
            self.jobs.update_one.call_args.args[1]['$set']['refund_status'],
            'refunded',
        )


class OBSCameraFilterExpiryTests(unittest.TestCase):
    def test_unlimited_filter_does_not_expire(self):
        state = {'_id': 'obs_rewards', 'active_camera_filter': {
            'job_id': ObjectId(), 'target': {'source_name': 'Camera'},
            'expires_at': None, 'no_time_limit': True,
        }}
        settings = Mock()
        settings.find_one.return_value = state
        with patch.object(routes, 'colsettings', settings), patch.object(routes, 'reset_camera_filter') as reset:
            self.assertTrue(routes.restore_expired_obs_camera_filter())
        reset.assert_not_called()

    def test_filter_job_persists_expiry_and_applies_to_the_selected_camera(self):
        job = {
            '_id': ObjectId(),
            'target': {
                'scene_name': 'Main',
                'scene_item_id': 3,
                'source_name': 'Camera',
            },
            'filter_settings': copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS),
            'duration_seconds': 60,
        }
        jobs = Mock()
        jobs.find_one_and_update.return_value = copy.deepcopy(job)
        settings = Mock()
        settings.find_one.return_value = {'_id': 'obs_rewards'}

        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colsettings', settings),
            patch.object(routes, 'obs_target_document', return_value=job['target']),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='lock-owner'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(routes, 'get_camera_filter_state', return_value={'enabled': False, 'settings': {}}),
            patch.object(routes, 'set_camera_filter') as apply_filter,
        ):
            result = routes.process_obs_camera_filter_job(job['_id'])

        self.assertEqual(result, 'applied')
        apply_filter.assert_called_once_with(job['target'], job['filter_settings'])
        active_filter = settings.update_one.call_args.args[1]['$set']['active_camera_filter']
        self.assertEqual(active_filter['job_id'], job['_id'])
        self.assertEqual(active_filter['target'], job['target'])
        self.assertAlmostEqual(
            (active_filter['expires_at'] - datetime.now(timezone.utc)).total_seconds(),
            60,
            delta=1,
        )

    def test_filter_job_can_be_unlimited(self):
        target = {'scene_name': 'Main', 'scene_item_id': 3, 'source_name': 'Camera'}
        job = {'_id': ObjectId(), 'target': target, 'duration_seconds': -1,
               'filter_settings': copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)}
        jobs, settings = Mock(), Mock()
        jobs.find_one_and_update.return_value = job
        settings.find_one.return_value = {'_id': 'obs_rewards'}
        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colsettings', settings),
            patch.object(routes, 'obs_target_document', return_value=target),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='lock-owner'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(routes, 'get_camera_filter_state', return_value={'enabled': False, 'settings': {}}),
            patch.object(routes, 'set_camera_filter'),
        ):
            self.assertEqual(routes.process_obs_camera_filter_job(job['_id']), 'applied')
        active = settings.update_one.call_args.args[1]['$set']['active_camera_filter']
        self.assertIsNone(active['expires_at'])
        self.assertTrue(active['no_time_limit'])

    def test_replacing_active_filter_preserves_original_baseline(self):
        target = {'scene_name': 'Main', 'scene_item_id': 3, 'source_name': 'Camera'}
        baseline = {'enabled': False, 'settings': {'gamma': 0.46, 'brightness': -0.0158}}
        job = {'_id': ObjectId(), 'target': target, 'duration_seconds': 60,
               'filter_settings': copy.deepcopy(routes.DEFAULT_OBS_FILTER_SETTINGS)}
        jobs, settings = Mock(), Mock()
        jobs.find_one_and_update.return_value = job
        settings.find_one.return_value = {'active_camera_filter': {
            'job_id': ObjectId(), 'target': target, 'baseline_filter': baseline,
            'expires_at': datetime.now(timezone.utc) + timedelta(seconds=30),
        }}
        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colsettings', settings),
            patch.object(routes, 'obs_target_document', return_value=target),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='lock-owner'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(routes, 'get_camera_filter_state') as read_filter,
            patch.object(routes, 'set_camera_filter'),
        ):
            self.assertEqual(routes.process_obs_camera_filter_job(job['_id']), 'applied')
        self.assertEqual(settings.update_one.call_args.args[1]['$set']['active_camera_filter']['baseline_filter'], baseline)
        read_filter.assert_not_called()

    def test_expired_filter_restores_default_and_marks_the_job_expired(self):
        job_id = ObjectId()
        settings = Mock()
        settings.find_one.return_value = {
            '_id': 'obs_rewards',
            'active_camera_filter': {
                'job_id': job_id,
                'target': {
                    'scene_name': 'Main',
                    'scene_item_id': 3,
                    'source_name': 'Camera',
                },
                'expires_at': datetime.now(timezone.utc) - timedelta(seconds=1),
            },
        }
        jobs = Mock()
        jobs.find_one.return_value = None

        with (
            patch.object(routes, 'colsettings', settings),
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='lock-owner'),
            patch.object(routes, 'release_obs_effect_lock') as release,
            patch.object(routes, 'reset_camera_filter') as reset,
        ):
            restored = routes.restore_expired_obs_camera_filter()

        self.assertTrue(restored)
        reset.assert_called_once_with({
            'scene_name': 'Main',
            'scene_item_id': 3,
            'source_name': 'Camera',
        }, None)
        self.assertEqual(
            settings.update_one.call_args_list[0].args[1],
            {'$unset': {'active_camera_filter': ''}},
        )
        self.assertEqual(
            jobs.update_one.call_args.args[1]['$set']['execution_state'],
            'expired',
        )
        release.assert_called_once_with('lock-owner')


class OBSMediaRewardTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = 'test-only-secret'
        self.socketio = Mock()
        routes.registerroutes(self.app, self.socketio)
        self.client = self.app.test_client()
        self.account = {
            '_id': ObjectId(),
            'username': 'obs-reward-user',
            'points': 900,
        }
        self.users = Mock()
        self.users.find_one.return_value = self.account
        self.jobs = InMemoryJobs()

    def login(self):
        with self.client.session_transaction() as session:
            session['user_id'] = str(self.account['_id'])

    @staticmethod
    def make_png():
        buffer = io.BytesIO()
        Image.new('RGB', (2, 2), 'red').save(buffer, format='PNG')
        return buffer.getvalue()

    def test_jumpscare_presets_are_sorted_alphabetically(self):
        presets = InMemoryJumpscarePresets()
        presets.documents.extend([
            {'name': 'zulu'},
            {'name': 'Alpha'},
            {'name': 'beta'},
        ])
        with (
            patch.object(routes, 'colobsjumpscarepresets', presets),
            patch.object(
                routes, 'serialize_jumpscare_preset',
                side_effect=lambda preset, obs_pricing=None: preset,
            ),
            patch.object(routes, 'load_point_pricing', return_value=routes.DEFAULT_POINT_PRICING),
        ):
            result = routes.load_jumpscare_presets()
        self.assertEqual([item['name'] for item in result], ['Alpha', 'beta', 'zulu'])

    def test_jumpscare_url_uses_extended_download_timeout(self):
        content = self.make_png()
        with patch.object(
            routes, 'read_historical_imagememe_source',
            return_value=(content, 'image/png', 'png'),
        ) as download:
            result, extension, _ = routes.read_jumpscare_photo(None, 'https://example.com/image.png')
        self.assertEqual(result, content)
        self.assertEqual(extension, 'png')
        download.assert_called_once_with('https://example.com/image.png', routes.PUBLIC_DIR, timeout=30)

    def pricing_state(self):
        state = {'pricing': copy.deepcopy(routes.DEFAULT_POINT_PRICING)}

        def save(pricing):
            state['pricing'] = routes.validate_point_pricing(copy.deepcopy(pricing))
            return state['pricing']

        return state, (
            patch.object(routes, 'load_point_pricing', side_effect=lambda: copy.deepcopy(state['pricing'])),
            patch.object(routes, 'save_jumpscare_use_items', side_effect=save),
        )

    def test_jumpscare_hold_fade_and_use_price_per_item(self):
        self.login()
        presets = InMemoryJumpscarePresets()
        state, (load_patch, save_patch) = self.pricing_state()
        state['pricing']['obs_rewards']['jumpscare_hold_seconds'] = 4
        state['pricing']['obs_rewards']['jumpscare_fade_seconds'] = 2
        state['pricing']['obs_rewards']['prices']['jumpscare_preset'] = 1000
        with tempfile.TemporaryDirectory() as temporary_dir:
            public_dir = Path(temporary_dir, 'public')
            jumpscare_dir = public_dir / 'img' / 'jumpscare'
            with (
                patch.object(routes, 'colusers', self.users),
                patch.object(routes, 'colobsjumpscarepresets', presets),
                patch.object(routes, 'get_admin_user', return_value=self.account),
                patch.object(routes, 'PUBLIC_DIR', str(public_dir)),
                patch.object(routes, 'JUMPSCARE_DIR', str(jumpscare_dir)),
                patch.object(routes, 'emit_chat_activity'),
                load_patch,
                save_patch,
            ):
                blank = self.client.post('/admin/obs/jumpscare-presets', data={
                    'name': 'Plain',
                    'hold_seconds': '', 'fade_seconds': '', 'use_price': '',
                    'file': (io.BytesIO(self.make_png()), 'photo.png'),
                }, content_type='multipart/form-data')
                self.assertEqual(blank.status_code, 201)
                plain = blank.get_json()['preset']
                self.assertEqual(
                    (plain['hold_seconds'], plain['fade_seconds'], plain['use_price'], plain['use_price_exception']),
                    (4, 2, 1000, False),
                )
                self.assertEqual(state['pricing']['obs_rewards']['jumpscare_use_items'], {})

                added = self.client.post('/admin/obs/jumpscare-presets', data={
                    'name': 'Long Gif',
                    'hold_seconds': '10', 'fade_seconds': '5', 'use_price': '2500',
                    'file': (io.BytesIO(self.make_png()), 'photo.png'),
                }, content_type='multipart/form-data')
                self.assertEqual(added.status_code, 201)
                preset = added.get_json()['preset']
                self.assertEqual(
                    (preset['hold_seconds'], preset['fade_seconds'], preset['use_price'], preset['use_price_exception']),
                    (10, 5, 2500, True),
                )
                self.assertEqual(
                    state['pricing']['obs_rewards']['jumpscare_use_items'], {'longgif.png': 2500},
                )

                renamed = self.client.patch(
                    '/admin/obs/jumpscare-presets/Long%20Gif',
                    data={'name': 'Longer Gif', 'hold_seconds': '10', 'fade_seconds': '5'},
                    content_type='multipart/form-data',
                )
                self.assertEqual(renamed.status_code, 200)
                self.assertEqual(
                    state['pricing']['obs_rewards']['jumpscare_use_items'], {'longergif.png': 2500},
                )

                changed = self.client.patch(
                    '/admin/obs/jumpscare-presets/Longer%20Gif',
                    data={'name': 'Longer Gif', 'hold_seconds': '', 'fade_seconds': '7', 'use_price': '300'},
                    content_type='multipart/form-data',
                )
                self.assertEqual(changed.status_code, 200)
                self.assertEqual(changed.get_json()['preset']['hold_seconds'], 4)
                self.assertEqual(changed.get_json()['preset']['fade_seconds'], 7)
                self.assertEqual(changed.get_json()['preset']['use_price'], 300)

                invalid = self.client.patch(
                    '/admin/obs/jumpscare-presets/Longer%20Gif',
                    data={'name': 'Longer Gif', 'fade_seconds': '31'},
                    content_type='multipart/form-data',
                )
                self.assertEqual(invalid.status_code, 400)

                cleared = self.client.patch(
                    '/admin/obs/jumpscare-presets/Longer%20Gif',
                    data={'name': 'Longer Gif', 'use_price': ''},
                    content_type='multipart/form-data',
                )
                self.assertEqual(cleared.status_code, 200)
                self.assertEqual(cleared.get_json()['preset']['use_price'], 1000)
                self.assertEqual(state['pricing']['obs_rewards']['jumpscare_use_items'], {})

                self.client.patch(
                    '/admin/obs/jumpscare-presets/Longer%20Gif',
                    data={'name': 'Longer Gif', 'use_price': '99'},
                    content_type='multipart/form-data',
                )
                removed = self.client.delete('/admin/obs/jumpscare-presets/Longer%20Gif')
                self.assertEqual(removed.status_code, 200)
                self.assertEqual(state['pricing']['obs_rewards']['jumpscare_use_items'], {})

    def test_jumpscare_use_items_accept_legacy_pricing_and_reject_bad_prices(self):
        legacy = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        del legacy['obs_rewards']['jumpscare_use_items']
        self.assertEqual(
            routes.validate_point_pricing(legacy)['obs_rewards']['jumpscare_use_items'], {},
        )
        for bad in (-1, 1.5, True, '5'):
            invalid = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
            invalid['obs_rewards']['jumpscare_use_items'] = {'thing.png': bad}
            with self.assertRaises(ValueError):
                routes.validate_point_pricing(invalid)

    def test_jumpscare_hold_and_fade_accept_one_decimal(self):
        for good, expected in ((0, 0), (0.5, 0.5), (1.5, 1.5), (1.2, 1.2), (30, 30), ('2.5', 2.5), ('4', 4)):
            self.assertEqual(routes.parse_optional_jumpscare_fade(good), expected)
        self.assertEqual(routes.parse_optional_jumpscare_hold('60'), 60)
        self.assertEqual(routes.parse_optional_jumpscare_hold('0.5'), 0.5)
        self.assertIsNone(routes.parse_optional_jumpscare_fade(''))
        for bad in (-0.1, 30.1, 1.25, '1.25', 'abc', True, float('nan')):
            with self.assertRaises(ValueError):
                routes.parse_optional_jumpscare_fade(bad)
        for bad in (60.1, '2.25', -1):
            with self.assertRaises(ValueError):
                routes.parse_optional_jumpscare_hold(bad)
        pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        pricing['obs_rewards']['jumpscare_fade_seconds'] = 0
        pricing['obs_rewards']['jumpscare_hold_seconds'] = 0.5
        normalized = routes.validate_point_pricing(pricing)['obs_rewards']
        self.assertEqual((normalized['jumpscare_fade_seconds'], normalized['jumpscare_hold_seconds']), (0, 0.5))
        pricing['obs_rewards']['jumpscare_fade_seconds'] = 1.25
        with self.assertRaises(ValueError):
            routes.validate_point_pricing(pricing)
        resolved = routes.resolve_jumpscare_preset_settings(
            {'name': 'a', 'name_key': 'a', 'filename': 'a.png', 'fade_seconds': 0, 'hold_seconds': 0.5},
            routes.DEFAULT_POINT_PRICING['obs_rewards'],
        )
        self.assertEqual((resolved['fade_seconds'], resolved['hold_seconds']), (0, 0.5))

    def test_preset_without_stored_timing_uses_defaults_and_exception_beats_default_price(self):
        obs = copy.deepcopy(routes.DEFAULT_POINT_PRICING['obs_rewards'])
        obs['prices']['jumpscare_preset'] = 1000
        obs['jumpscare_use_items'] = {'special.gif': 40}
        plain = routes.resolve_jumpscare_preset_settings({'name': 'a', 'name_key': 'a', 'filename': 'a.png'}, obs)
        self.assertEqual((plain['hold_seconds'], plain['fade_seconds'], plain['use_price']), (3, 1, 1000))
        special = routes.resolve_jumpscare_preset_settings(
            {'name': 'Special', 'name_key': 'special', 'filename': 'special.gif', 'hold_seconds': 8, 'fade_seconds': 2},
            obs,
        )
        self.assertEqual(
            (special['hold_seconds'], special['fade_seconds'], special['use_price'], special['use_price_exception']),
            (8, 2, 40, True),
        )

    def test_jumpscare_purchase_uses_item_price_hold_and_fade(self):
        self.login()
        pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        pricing['obs_rewards']['prices']['jumpscare_preset'] = 1000
        pricing['obs_rewards']['jumpscare_use_items'] = {'savedphoto.png': 40}
        presets = InMemoryJumpscarePresets()
        jobs = Mock()
        request_id = 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f'
        jobs.find_one.side_effect = [None, {
            '_id': ObjectId(), 'user_id': self.account['_id'], 'request_id': request_id,
            'action_type': 'obs_jumpscare', 'execution_state': 'pending',
        }]
        with tempfile.TemporaryDirectory() as temporary_dir:
            public_dir = Path(temporary_dir, 'public')
            photo_dir = public_dir / 'img' / 'jumpscare'
            photo_dir.mkdir(parents=True)
            (photo_dir / 'savedphoto.png').write_bytes(self.make_png())
            presets.documents.append({
                'name': 'Saved photo', 'name_key': 'savedphoto', 'filename': 'savedphoto.png',
                'hold_seconds': 9, 'fade_seconds': 6, '_id': ObjectId(),
            })
            with (
                patch.object(routes, 'colusers', self.users),
                patch.object(routes, 'colobsjumpscarepresets', presets),
                patch.object(routes, 'colobsrewardjobs', jobs),
                patch.object(routes, 'load_point_pricing', return_value=pricing),
                patch.object(routes, 'PUBLIC_DIR', str(public_dir)),
                patch.object(routes, 'JUMPSCARE_DIR', str(photo_dir)),
                patch.object(routes, 'jumpscare_overlay_clients', {'test-overlay'}),
                patch.object(routes, 'accept_paid_action', return_value=({'status': 'ok'}, 200)) as accept,
                patch.object(routes, 'finish_obs_media_action', return_value={'status': 'ok'}),
            ):
                stale = self.client.post('/shop/obs/jumpscare', data={
                    'preset_name': 'Saved photo', 'expected_price': '1000', 'request_id': request_id,
                })
                self.assertEqual(stale.status_code, 409)
                response = self.client.post('/shop/obs/jumpscare', data={
                    'preset_name': 'Saved photo', 'expected_price': '40', 'request_id': request_id,
                })
            self.assertEqual(response.status_code, 200)
            document = accept.call_args.args[3]
            self.assertEqual((document['hold_seconds'], document['fade_seconds']), (9, 6))
            self.assertEqual(accept.call_args.kwargs['point_cost_override'], 40)

    def test_admin_can_add_rename_and_remove_jumpscare_preset(self):
        self.login()
        presets = InMemoryJumpscarePresets()
        state, (load_patch, save_patch) = self.pricing_state()
        with tempfile.TemporaryDirectory() as temporary_dir:
            public_dir = Path(temporary_dir, 'public')
            jumpscare_dir = public_dir / 'img' / 'jumpscare'
            with (
                load_patch,
                save_patch,
                patch.object(routes, 'colusers', self.users),
                patch.object(routes, 'colobsjumpscarepresets', presets),
                patch.object(routes, 'get_admin_user', return_value=self.account),
                patch.object(routes, 'PUBLIC_DIR', str(public_dir)),
                patch.object(routes, 'JUMPSCARE_DIR', str(jumpscare_dir)),
                patch.object(routes, 'emit_chat_activity') as chat_activity,
            ):
                added = self.client.post('/admin/obs/jumpscare-presets', data={
                    'name': 'My Jumpscare',
                    'file': (io.BytesIO(self.make_png()), 'photo.png'),
                }, content_type='multipart/form-data')
                self.assertEqual(added.status_code, 201)
                self.assertEqual(
                    added.get_json()['preset']['url'],
                    '/img/jumpscare/myjumpscare.png',
                )
                self.assertEqual(presets.documents[0]['filename'], 'myjumpscare.png')
                self.assertTrue((jumpscare_dir / presets.documents[0]['filename']).is_file())
                renamed = self.client.patch(
                    '/admin/obs/jumpscare-presets/My%20Jumpscare',
                    data={'name': 'Renamed Jumpscare'},
                    content_type='multipart/form-data',
                )
                self.assertEqual(renamed.status_code, 200)
                self.assertEqual(renamed.get_json()['preset']['name'], 'Renamed Jumpscare')
                self.assertEqual(presets.documents[0]['filename'], 'renamedjumpscare.png')
                self.assertFalse((jumpscare_dir / 'myjumpscare.png').exists())
                removed = self.client.delete('/admin/obs/jumpscare-presets/Renamed%20Jumpscare')

            self.assertEqual(removed.status_code, 200)
            self.assertEqual(presets.documents, [])
            self.assertEqual(list(jumpscare_dir.iterdir()), [])
        self.assertEqual(
            [call.args[1] for call in chat_activity.call_args_list],
            [
                'Added jumpscare preset: My Jumpscare.',
                'Updated jumpscare preset: Renamed Jumpscare.',
                'Removed jumpscare preset: Renamed Jumpscare.',
            ],
        )

    def test_jumpscare_purchase_accepts_saved_preset_image(self):
        self.login()
        pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        pricing['obs_rewards']['prices']['jumpscare_preset'] = 150
        pricing['obs_rewards']['prices']['jumpscare_custom'] = 350
        presets = InMemoryJumpscarePresets()
        jobs = Mock()
        request_id = 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f'
        accepted_job = {
            '_id': ObjectId(),
            'user_id': self.account['_id'],
            'request_id': request_id,
            'action_type': 'obs_jumpscare',
            'execution_state': 'pending',
        }
        jobs.find_one.side_effect = [None, accepted_job]
        with tempfile.TemporaryDirectory() as temporary_dir:
            public_dir = Path(temporary_dir, 'public')
            photo_dir = public_dir / 'img' / 'jumpscare'
            photo_dir.mkdir(parents=True)
            filename = 'savedphoto.png'
            (photo_dir / filename).write_bytes(self.make_png())
            presets.documents.append({
                'name': 'Saved photo',
                'name_key': 'savedphoto',
                'filename': filename,
                '_id': ObjectId(),
            })
            with (
                patch.object(routes, 'colusers', self.users),
                patch.object(routes, 'colobsjumpscarepresets', presets),
                patch.object(routes, 'colobsrewardjobs', jobs),
                patch.object(routes, 'load_point_pricing', return_value=pricing),
                patch.object(routes, 'PUBLIC_DIR', str(public_dir)),
                patch.object(routes, 'JUMPSCARE_DIR', str(photo_dir)),
                patch.object(routes, 'jumpscare_overlay_clients', {'test-overlay'}),
                patch.object(routes, 'accept_paid_action', return_value=({'status': 'ok'}, 200)) as accept,
                patch.object(routes, 'finish_obs_media_action', return_value={'status': 'ok'}),
            ):
                response = self.client.post('/shop/obs/jumpscare', data={
                    'preset_name': 'Saved photo',
                    'expected_price': '150',
                    'request_id': request_id,
                })

            self.assertEqual(response.status_code, 200)
            accepted_document = accept.call_args.args[3]
            self.assertEqual(accepted_document['reward']['type'], 'jumpscare')
            self.assertEqual(accept.call_args.kwargs['point_cost_override'], 150)
            self.assertTrue((photo_dir / accepted_document['image_filename']).is_file())

    def test_custom_jumpscare_uses_custom_price(self):
        self.login()
        pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        pricing['obs_rewards']['prices']['jumpscare_preset'] = 150
        pricing['obs_rewards']['prices']['jumpscare_custom'] = 350
        jobs = Mock()
        request_id = 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f'
        accepted_job = {
            '_id': ObjectId(),
            'user_id': self.account['_id'],
            'request_id': request_id,
            'action_type': 'obs_jumpscare',
            'execution_state': 'pending',
        }
        jobs.find_one.side_effect = [None, accepted_job]
        with tempfile.TemporaryDirectory() as temporary_dir:
            public_dir = Path(temporary_dir, 'public')
            photo_dir = public_dir / 'img' / 'jumpscare'
            photo_dir.mkdir(parents=True)
            with (
                patch.object(routes, 'colusers', self.users),
                patch.object(routes, 'colobsrewardjobs', jobs),
                patch.object(routes, 'load_point_pricing', return_value=pricing),
                patch.object(routes, 'PUBLIC_DIR', str(public_dir)),
                patch.object(routes, 'JUMPSCARE_DIR', str(photo_dir)),
                patch.object(routes, 'jumpscare_overlay_clients', {'test-overlay'}),
                patch.object(
                    routes,
                    'read_jumpscare_photo',
                    return_value=(self.make_png(), 'png', 'a' * 64),
                ),
                patch.object(routes, 'accept_paid_action', return_value=({'status': 'ok'}, 200)) as accept,
                patch.object(routes, 'finish_obs_media_action', return_value={'status': 'ok'}),
            ):
                response = self.client.post('/shop/obs/jumpscare', data={
                    'source_url': 'https://example.test/photo.png',
                    'expected_price': '350',
                    'request_id': request_id,
                })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(accept.call_args.kwargs['point_cost_override'], 350)

    def test_jumpscare_requires_connected_admin_overlay_before_download_or_charge(self):
        self.login()
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'load_point_pricing', return_value=routes.DEFAULT_POINT_PRICING),
            patch.object(routes, 'accept_paid_action') as accept_action,
            patch.object(routes, 'read_jumpscare_photo') as read_photo,
            patch.object(routes, 'jumpscare_overlay_clients', set()),
        ):
            response = self.client.post('/shop/obs/jumpscare', data={
                'source_url': 'https://example.com/photo.jpg',
                'expected_price': '100',
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['code'], 'overlay_unavailable')
        accept_action.assert_not_called()
        read_photo.assert_not_called()

    def test_socket_overlay_join_allows_dedicated_browser_source_without_token(self):
        handlers = SocketHandlerRegistry()
        connected_overlays = set()
        with (
            patch.object(routes, 'jumpscare_overlay_clients', connected_overlays),
            patch.object(routes, 'request', SimpleNamespace(sid='obs-overlay-sid')),
            patch.object(routes, 'join_room') as add_to_room,
        ):
            routes.registersocketiohandlers(handlers)
            accepted = handlers.handlers['join_jumpscare_overlay']()

        self.assertEqual(accepted['status'], 'ok')
        self.assertIn('obs-overlay-sid', connected_overlays)
        add_to_room.assert_called_once_with('jumpscare_overlay')

    def test_admin_video_registration_saves_the_matched_obs_target(self):
        self.login()
        videos = InMemoryVideos()
        target = {
            'scene_name': 'Main',
            'scene_item_id': 7,
            'source_name': 'Subway Surfers',
            'input_kind': 'ffmpeg_source',
        }
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'colobsrewardjobs', self.jobs),
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'find_video_items_by_slug', return_value=[target]),
            patch.object(routes, 'get_scene_item_enabled', return_value=False),
            patch.object(routes, 'emit_chat_activity', return_value=True),
        ):
            response = self.client.post('/admin/obs/videos', json={
                'name': 'Subway Surfers',
            })

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()['video']['slug'], 'subway-surfers')
        self.assertEqual(videos.documents[0]['target'], target)
        self.assertEqual(videos.documents[0]['visible'], False)

    def test_admin_video_removal_only_removes_website_configuration(self):
        self.login()
        videos = InMemoryVideos()
        videos.insert_one({
            'slug': 'subway-surfers',
            'display_name': 'Subway Surfers',
            'target': {'scene_name': 'Main', 'scene_item_id': 7, 'source_name': 'Subway Surfers'},
            'visible': True,
        })
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'colobsrewardjobs', self.jobs),
            patch.object(routes, 'get_admin_user', return_value=self.account),
            patch.object(routes, 'get_scene_item_enabled') as get_visibility,
            patch.object(routes, 'set_scene_item_enabled') as set_visibility,
        ):
            response = self.client.delete('/admin/obs/videos/subway-surfers')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {'status': 'ok'})
        self.assertEqual(videos.documents, [])
        get_visibility.assert_not_called()
        set_visibility.assert_not_called()

    def test_admin_video_removal_requires_admin_permission(self):
        self.login()
        videos = InMemoryVideos()
        videos.insert_one({
            'slug': 'subway-surfers',
            'display_name': 'Subway Surfers',
            'target': {},
        })
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'get_admin_user', return_value=None),
        ):
            response = self.client.delete('/admin/obs/videos/subway-surfers')

        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(videos.documents), 1)

    def test_admin_video_removal_waits_for_active_reward(self):
        self.login()
        videos = InMemoryVideos()
        videos.insert_one({
            'slug': 'subway-surfers',
            'display_name': 'Subway Surfers',
            'target': {},
        })
        active_jobs = Mock()
        active_jobs.find_one.return_value = {'execution_state': 'processing'}
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'colobsrewardjobs', active_jobs),
            patch.object(routes, 'get_admin_user', return_value=self.account),
        ):
            response = self.client.delete('/admin/obs/videos/subway-surfers')

        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(videos.documents), 1)

    def test_video_reward_does_not_charge_when_obs_is_unavailable(self):
        self.login()
        target = {
            'scene_name': 'Main',
            'scene_item_id': 7,
            'source_name': 'Subway Surfers',
            'input_kind': 'ffmpeg_source',
        }
        video = {
            '_id': ObjectId(),
            'slug': 'subway-surfers',
            'display_name': 'Subway Surfers',
            'target': target,
        }
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsvideos') as videos,
            patch.object(routes, 'colobsrewardjobs', InMemoryJobs()),
            patch.object(routes, 'load_point_pricing', return_value=routes.DEFAULT_POINT_PRICING),
            patch.object(routes, 'get_scene_item_enabled', side_effect=routes.OBSConnectionError('offline')),
            patch.object(routes, 'accept_paid_action') as accept_action,
        ):
            videos.find_one.return_value = video
            response = self.client.post('/shop/obs/reward', json={
                'type': 'video_show',
                'video_slug': 'subway-surfers',
                'expected_price': 100,
                'request_id': 'a92107f2-4c63-4e8e-9e90-0c1a8da42d0f',
            })

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['code'], 'obs_unavailable')
        accept_action.assert_not_called()

    def test_bulk_video_reward_uses_server_snapshot_and_configured_price(self):
        self.login()
        request_id = 'e80c5c6e-7691-4de5-b11c-791cc8927731'
        videos = [
            {
                'slug': 'shown-video',
                'display_name': 'Shown video',
                'target': {
                    'scene_name': 'Main',
                    'scene_item_id': 1,
                    'source_name': 'Shown',
                    'input_kind': 'ffmpeg_source',
                },
            },
            {
                'slug': 'hidden-video',
                'display_name': 'Hidden video',
                'target': {
                    'scene_name': 'Main',
                    'scene_item_id': 2,
                    'source_name': 'Hidden',
                    'input_kind': 'ffmpeg_source',
                },
            },
        ]
        job = {
            '_id': ObjectId(),
            'action_type': 'obs_video_bulk_reward',
            'reward': {'type': 'video_show_all'},
            'execution_state': 'pending',
        }
        jobs = Mock()
        request_reads = [0]

        def find_job(query):
            if query.get('request_id') == request_id:
                request_reads[0] += 1
                return copy.deepcopy(job) if request_reads[0] > 1 else None
            if query.get('_id') == job['_id']:
                return copy.deepcopy(job)
            return None

        jobs.find_one.side_effect = find_job
        video_collection = Mock()
        video_collection.find.return_value.sort.return_value = videos
        accept_action = Mock(return_value=({'points': 800, 'charged': True}, 200))
        with (
            patch.object(routes, 'colusers', self.users),
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colobsvideos', video_collection),
            patch.object(routes, 'load_point_pricing', return_value=routes.DEFAULT_POINT_PRICING),
            patch.object(routes, 'get_scene_item_enabled', side_effect=[False, True]),
            patch.object(routes, 'accept_paid_action', accept_action),
            patch.object(routes, 'process_obs_video_bulk_reward_job', return_value='applied') as process,
        ):
            response = self.client.post('/shop/obs/reward', json={
                'type': 'video_show_all',
                'expected_price': 100,
                'request_id': request_id,
            })

        self.assertEqual(response.status_code, 200, response.get_json())
        accepted_document = accept_action.call_args.args[3]
        self.assertEqual(accepted_document['action_type'], 'obs_video_bulk_reward')
        self.assertEqual(accepted_document['desired_enabled'], True)
        self.assertEqual(accepted_document['video_targets'], [
            {
                'video_slug': 'shown-video',
                'target': videos[0]['target'],
                'previous_enabled': False,
            },
            {
                'video_slug': 'hidden-video',
                'target': videos[1]['target'],
                'previous_enabled': True,
            },
        ])
        self.assertEqual(accept_action.call_args.kwargs['point_cost_override'], 100)
        process.assert_called_once_with(job['_id'], self.socketio)

    def test_jumpscare_marks_applied_only_after_overlay_playback_ack(self):
        job = {
            '_id': ObjectId(),
            'image_filename': f"{'a' * 64}.jpg",
            'hold_seconds': 2,
            'fade_seconds': 1,
        }
        jobs = Mock()
        jobs.find_one_and_update.return_value = copy.deepcopy(job)
        socketio = Mock()
        def emit(*_args, **kwargs):
            callback = kwargs.get('callback')
            if callback:
                callback({'played': True})

        socketio.emit.side_effect = emit

        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'jumpscare_photo_path', return_value='photo.jpg'),
            patch.object(routes.os.path, 'isfile', return_value=True),
            patch.object(routes, 'jumpscare_overlay_clients', {'obs-sid'}),
        ):
            result = routes.process_obs_jumpscare_job(job['_id'], socketio)

        self.assertEqual(result, 'applied')
        self.assertEqual(socketio.emit.call_count, 2)
        self.assertEqual(socketio.emit.call_args_list[0].args[0], 'jumpscare')
        self.assertEqual(socketio.emit.call_args_list[0].kwargs['to'], 'obs-sid')
        self.assertEqual(socketio.emit.call_args_list[1].args[0], 'jumpscare_local_audio')
        self.assertEqual(
            socketio.emit.call_args_list[1].args[1],
            {'job_id': str(job['_id'])},
        )
        self.assertEqual(
            jobs.update_one.call_args_list[-1].args[1]['$set']['execution_state'],
            'applied',
        )

    def test_jumpscare_sends_to_every_connected_overlay_and_accepts_any_display_ack(self):
        job = {
            '_id': ObjectId(),
            'image_filename': f"{'b' * 64}.jpg",
            'hold_seconds': 2,
            'fade_seconds': 1,
        }
        jobs = Mock()
        jobs.find_one_and_update.return_value = copy.deepcopy(job)
        socketio = Mock()

        def emit(*_args, **kwargs):
            callback = kwargs.get('callback')
            if callback:
                callback({'played': kwargs['to'] == 'obs-overlay-sid'})

        socketio.emit.side_effect = emit
        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'jumpscare_photo_path', return_value='photo.jpg'),
            patch.object(routes.os.path, 'isfile', return_value=True),
            patch.object(
                routes,
                'jumpscare_overlay_clients',
                {'browser-tab-sid', 'obs-overlay-sid'},
            ),
        ):
            result = routes.process_obs_jumpscare_job(job['_id'], socketio)

        self.assertEqual(result, 'applied')
        dispatched = [
            call for call in socketio.emit.call_args_list
            if call.args and call.args[0] == 'jumpscare'
        ]
        self.assertEqual({call.kwargs['to'] for call in dispatched}, {
            'browser-tab-sid',
            'obs-overlay-sid',
        })
        self.assertTrue(any(
            call.args[0] == 'jumpscare_local_audio'
            for call in socketio.emit.call_args_list
        ))

    def test_video_reward_confirms_visibility_before_marking_applied(self):
        target = {
            'scene_name': 'Main',
            'scene_item_id': 7,
            'source_name': 'Subway Surfers',
            'input_kind': 'ffmpeg_source',
        }
        job = {
            '_id': ObjectId(),
            'video_slug': 'subway-surfers',
            'target': target,
            'desired_enabled': True,
            'execution_state': 'pending',
        }
        jobs = Mock()
        jobs.find_one_and_update.return_value = copy.deepcopy(job)
        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colobsvideos', Mock()),
            patch.object(routes, 'obs_video_target_document', return_value=target),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='test-lock'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(routes, 'get_scene_item_enabled', side_effect=[False, True]) as get_enabled,
            patch.object(routes, 'set_scene_item_enabled') as set_enabled,
        ):
            result = routes.process_obs_video_reward_job(job['_id'])

        self.assertEqual(result, 'applied')
        self.assertEqual(get_enabled.call_count, 2)
        set_enabled.assert_called_once_with(target, True)
        self.assertEqual(
            jobs.update_one.call_args.args[1]['$set']['execution_state'],
            'applied',
        )

    def test_bulk_video_reward_updates_and_confirms_each_video(self):
        targets = {
            'shown-video': {
                'scene_name': 'Main',
                'scene_item_id': 1,
                'source_name': 'Shown',
            },
            'hidden-video': {
                'scene_name': 'Main',
                'scene_item_id': 2,
                'source_name': 'Hidden',
            },
        }
        job = {
            '_id': ObjectId(),
            'action_type': 'obs_video_bulk_reward',
            'video_targets': [
                {
                    'video_slug': 'shown-video',
                    'target': targets['shown-video'],
                    'previous_enabled': False,
                },
                {
                    'video_slug': 'hidden-video',
                    'target': targets['hidden-video'],
                    'previous_enabled': True,
                },
            ],
            'desired_enabled': True,
            'execution_state': 'pending',
        }
        jobs = Mock()
        jobs.find_one_and_update.return_value = copy.deepcopy(job)
        videos = Mock()
        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'obs_video_target_document', side_effect=targets.get),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='test-lock'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(
                routes,
                'get_scene_item_enabled',
                side_effect=[False, True, False, True, True, True],
            ) as get_enabled,
            patch.object(routes, 'set_scene_item_enabled') as set_enabled,
        ):
            result = routes.process_obs_video_bulk_reward_job(job['_id'])

        self.assertEqual(result, 'applied')
        self.assertEqual(get_enabled.call_count, 6)
        set_enabled.assert_called_once_with(targets['shown-video'], True)
        self.assertEqual(videos.update_one.call_count, 2)
        self.assertEqual(
            jobs.update_one.call_args.args[1]['$set']['execution_state'],
            'applied',
        )

    def test_bulk_video_reward_rolls_back_partial_visibility_changes(self):
        targets = {
            'first-video': {
                'scene_name': 'Main',
                'scene_item_id': 1,
                'source_name': 'First',
            },
            'second-video': {
                'scene_name': 'Main',
                'scene_item_id': 2,
                'source_name': 'Second',
            },
        }
        job = {
            '_id': ObjectId(),
            'action_type': 'obs_video_bulk_reward',
            'video_targets': [
                {
                    'video_slug': 'first-video',
                    'target': targets['first-video'],
                    'previous_enabled': False,
                },
                {
                    'video_slug': 'second-video',
                    'target': targets['second-video'],
                    'previous_enabled': False,
                },
            ],
            'desired_enabled': True,
            'execution_state': 'pending',
        }
        jobs = Mock()
        jobs.find_one_and_update.return_value = copy.deepcopy(job)
        jobs.find_one.return_value = copy.deepcopy(job)
        videos = Mock()
        with (
            patch.object(routes, 'colobsrewardjobs', jobs),
            patch.object(routes, 'colobsvideos', videos),
            patch.object(routes, 'obs_video_target_document', side_effect=targets.get),
            patch.object(routes, 'acquire_obs_effect_lock', return_value='test-lock'),
            patch.object(routes, 'release_obs_effect_lock'),
            patch.object(
                routes,
                'get_scene_item_enabled',
                side_effect=[False, False, False, True, False, False, False, True, False],
            ),
            patch.object(
                routes,
                'set_scene_item_enabled',
                side_effect=[None, routes.OBSRequestError('OBS timeout'), None],
            ) as set_enabled,
            patch.object(routes, 'refund_uncertain_obs_reward') as refund,
            patch.object(routes.logger, 'exception'),
        ):
            result = routes.process_obs_video_bulk_reward_job(job['_id'])

        self.assertEqual(result, 'uncertain')
        self.assertEqual(set_enabled.call_count, 3)
        self.assertEqual(set_enabled.call_args_list[-1].args, (targets['first-video'], False))
        self.assertEqual(videos.update_one.call_count, 3)
        self.assertEqual(
            videos.update_one.call_args_list[-1].args[1]['$set']['visible'],
            False,
        )
        self.assertEqual(
            jobs.update_one.call_args.args[1]['$set']['execution_state'],
            'uncertain',
        )
        self.assertIn('visibility was restored', jobs.update_one.call_args.args[1]['$set']['outcome'])
        refund.assert_called_once()


if __name__ == '__main__':
    unittest.main()
