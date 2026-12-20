import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import obs_control


class FakeConnection:
    def __init__(self):
        self.received = [
            json.dumps({
                'op': 0,
                'd': {
                    'rpcVersion': 1,
                    'authentication': {
                        'salt': 'salt',
                        'challenge': 'challenge',
                    },
                },
            }),
            json.dumps({'op': 2, 'd': {'negotiatedRpcVersion': 1}}),
        ]
        self.sent = []
        self.closed = False

    @property
    def request_id(self):
        request = json.loads(self.sent[-1])
        return request['d']['requestId']

    def recv(self):
        if self.received:
            return self.received.pop(0)
        return json.dumps({
            'op': 7,
            'd': {
                'requestId': self.request_id,
                'requestStatus': {'result': True},
                'responseData': {'scenes': []},
            },
        })

    def send(self, value):
        self.sent.append(value)

    def close(self):
        self.closed = True


class OBSControlTests(unittest.TestCase):
    def test_frame_batch_checks_results_and_uses_serial_frame(self):
        connection = Mock()
        client = obs_control.OBSWebSocket({'host': 'localhost', 'port': 1, 'password': 'test'})
        client.connection = connection

        def response():
            request_id = json.loads(connection.send.call_args.args[0])['d']['requestId']
            return json.dumps({'op': 9, 'd': {
                'requestId': request_id,
                'results': [{'requestStatus': {'result': True}}],
            }})

        connection.recv.side_effect = response
        client.request_frame_batch([('SetSceneItemTransform', {'sceneName': 'Main'})])
        payload = json.loads(connection.send.call_args.args[0])['d']
        self.assertEqual(payload['executionType'], 1)
        self.assertTrue(payload['haltOnFailure'])
        self.assertEqual(payload['requests'][0]['requestType'], 'SetSceneItemTransform')

        connection.recv.side_effect = lambda: json.dumps({'op': 9, 'd': {
            'requestId': json.loads(connection.send.call_args.args[0])['d']['requestId'],
            'results': [],
        }})
        with self.assertRaises(obs_control.OBSRequestError):
            client.request_frame_batch([('SetSceneItemTransform', {})])

    def test_v5_connection_authenticates_and_sends_request(self):
        connection = FakeConnection()
        config = {'host': '192.0.2.10', 'port': 4455, 'password': 'private-test'}
        with patch.object(obs_control.websocket, 'create_connection', return_value=connection) as create:
            with obs_control.OBSWebSocket(config) as obs:
                self.assertEqual(obs.request('GetSceneList'), {'scenes': []})

        create.assert_called_once_with(
            'ws://192.0.2.10:4455',
            timeout=5,
            enable_multithread=True,
        )
        identify = json.loads(connection.sent[0])
        secret = base64.b64encode(
            hashlib.sha256(b'private-testsalt').digest(),
        ).decode('ascii')
        expected_auth = base64.b64encode(
            hashlib.sha256(f'{secret}challenge'.encode('ascii')).digest(),
        ).decode('ascii')
        self.assertEqual(identify['op'], 1)
        self.assertEqual(identify['d']['authentication'], expected_auth)
        self.assertNotIn('private-test', connection.sent[0])
        self.assertEqual(json.loads(connection.sent[1])['d']['requestType'], 'GetSceneList')
        self.assertTrue(connection.closed)

    def test_get_scene_item_enabled_accepts_camera_input_kind_when_requested(self):
        obs = Mock()
        obs.request.side_effect = [
            {'sceneItems': [{
                'sceneItemId': 3,
                'sourceName': 'Camera',
                'inputKind': 'dshow_input',
            }]},
            {'sceneItemEnabled': True},
        ]
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            enabled = obs_control.get_scene_item_enabled({
                'scene_name': 'Main',
                'scene_item_id': 3,
                'source_name': 'Camera',
            }, obs_control.CAMERA_INPUT_KINDS)

        self.assertTrue(enabled)
        self.assertEqual(
            [call.args[0] for call in obs.request.call_args_list],
            ['GetSceneItemList', 'GetSceneItemEnabled'],
        )

    def test_get_scene_item_enabled_keeps_video_input_default(self):
        obs = Mock()
        obs.request.return_value = {'sceneItems': [{
            'sceneItemId': 3,
            'sourceName': 'Camera',
            'inputKind': 'dshow_input',
        }]}
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            with self.assertRaises(obs_control.OBSRequestError):
                obs_control.get_scene_item_enabled({
                    'scene_name': 'Main',
                    'scene_item_id': 3,
                    'source_name': 'Camera',
                })

        obs.request.assert_called_once_with('GetSceneItemList', {'sceneName': 'Main'})

    def test_video_lookup_matches_name_to_supported_local_filename(self):
        obs = Mock()
        obs.request.side_effect = [
            {'scenes': [{'sceneName': 'Main'}]},
            {'sceneItems': [
                {
                    'sceneItemId': 7,
                    'sourceName': 'Subway Surfers',
                    'inputKind': 'ffmpeg_source',
                },
                {
                    'sceneItemId': 8,
                    'sourceName': 'Unsupported Clip',
                    'inputKind': 'ffmpeg_source',
                },
            ]},
            {'inputSettings': {'local_file': r'C:\OBS\media\subway-surfers.mkv'}},
            {'inputSettings': {'local_file': r'C:\OBS\media\unsupported-clip.mov'}},
        ]
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            matches = obs_control.find_video_items_by_slug('subway-surfers')

        self.assertEqual(matches, [{
            'scene_name': 'Main',
            'scene_item_id': 7,
            'source_name': 'Subway Surfers',
            'input_kind': 'ffmpeg_source',
        }])

    def test_camera_filter_settings_are_set_before_the_filter_is_enabled(self):
        obs = Mock()
        obs.request.side_effect = [
            {'sceneItems': [{
                'sceneItemId': 3,
                'sourceName': 'Camera',
                'inputKind': 'dshow_input',
            }]},
            {'filters': [
                {'filterName': 'Default', 'filterKind': 'color_filter_v2', 'filterEnabled': False},
                {'filterName': 'PS3 Filter', 'filterKind': 'color_filter_v2', 'filterEnabled': False},
            ]},
            {},
            {},
            {'sceneItems': [{
                'sceneItemId': 3,
                'sourceName': 'Camera',
                'inputKind': 'dshow_input',
            }]},
            {'filters': [
                {'filterName': 'Default', 'filterKind': 'color_filter_v2', 'filterEnabled': True},
                {'filterName': 'PS3 Filter', 'filterKind': 'color_filter_v2', 'filterEnabled': False},
            ]},
        ]
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)
        settings = {
            'gamma': 0,
            'contrast': 0,
            'brightness': 0,
            'saturation': 0,
            'hue_shift': 0,
            'opacity': 1,
            'color': '#FF0000',
            'color_add': '#0000FF',
        }

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            obs_control.set_camera_filter({
                'scene_name': 'Main',
                'scene_item_id': 3,
                'source_name': 'Camera',
            }, settings)

        requests = [call.args[0] for call in obs.request.call_args_list]
        self.assertEqual(requests, [
            'GetSceneItemList',
            'GetSourceFilterList',
            'SetSourceFilterSettings',
            'SetSourceFilterEnabled',
            'GetSceneItemList',
            'GetSourceFilterList',
        ])
        filter_settings = obs.request.call_args_list[2].args[1]['filterSettings']
        self.assertNotIn('color', filter_settings)
        self.assertEqual(filter_settings['color_multiply'], 0xFF0000FF)
        self.assertEqual(filter_settings['color_add'], 0xFFFF0000)
        self.assertEqual(
            obs.request.call_args_list[2].args[1]['filterName'],
            'Default',
        )
        self.assertEqual(
            obs.request.call_args_list[3].args[1],
            {
                'sourceName': 'Camera',
                'filterName': 'Default',
                'filterEnabled': True,
            },
        )

    def test_camera_filter_reset_restores_original_settings_and_enabled_state(self):
        obs = Mock()
        obs.request.side_effect = [
            {'sceneItems': [{
                'sceneItemId': 3,
                'sourceName': 'Camera',
                'inputKind': 'dshow_input',
            }]},
            {'filters': [
                {'filterName': 'Default', 'filterKind': 'color_filter_v2', 'filterEnabled': True},
                {'filterName': 'PS3 Filter', 'filterKind': 'color_filter_v2', 'filterEnabled': False},
            ]},
            {},
            {},
            {'sceneItems': [{
                'sceneItemId': 3,
                'sourceName': 'Camera',
                'inputKind': 'dshow_input',
            }]},
            {'filters': [
                {'filterName': 'Default', 'filterKind': 'color_filter_v2',
                 'filterEnabled': False, 'filterSettings': {'gamma': 0.46}},
                {'filterName': 'PS3 Filter', 'filterKind': 'color_filter_v2', 'filterEnabled': False},
            ]},
        ]
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            obs_control.reset_camera_filter({
                'scene_name': 'Main',
                'scene_item_id': 3,
                'source_name': 'Camera',
            }, {'enabled': False, 'settings': {'gamma': 0.46}})

        self.assertEqual(
            obs.request.call_args_list[2].args[1],
            {'sourceName': 'Camera', 'filterName': 'Default',
             'filterSettings': {'gamma': 0.46}, 'overlay': False},
        )
        self.assertEqual(
            obs.request.call_args_list[3].args[1]['filterEnabled'],
            False,
        )

    def test_combined_effects_preserve_bounds_and_asymmetric_crop(self):
        baseline = {
            'sourceWidth': 1920,
            'sourceHeight': 1080,
            'width': 1520,
            'height': 1020,
            'positionX': 100.0,
            'positionY': 200.0,
            'alignment': 5,
            'cropLeft': 100,
            'cropRight': 300,
            'cropTop': 40,
            'cropBottom': 20,
            'scaleX': 1.0,
            'scaleY': 1.0,
            'rotation': 5.0,
        }
        transformed, enabled = obs_control.compute_scene_item_state(
            baseline,
            True,
            [
                {'reward': {'type': 'resize', 'x_ratio': 2}},
                {'reward': {'type': 'flip_horizontal'}},
                {'reward': {'type': 'rotate', 'degrees': 90}},
                {'reward': {'type': 'camera_off'}},
            ],
            3.0,
        )
        self.assertEqual(transformed['cropLeft'], 100)
        self.assertEqual(transformed['cropRight'], 300)
        self.assertEqual(transformed['cropLeft'] - transformed['cropRight'], -200)
        self.assertEqual(transformed['scaleX'], -1.0)
        self.assertEqual(transformed['_ats_frame_resize'], {'x_ratio': 2, 'y_ratio': 1})
        self.assertEqual(transformed['rotation'], 95.0)
        self.assertFalse(enabled)
        self.assertEqual(baseline['cropLeft'], 100)
        self.assertEqual(baseline['cropRight'], 300)

    def test_resize_applies_independent_width_and_height_ratios(self):
        baseline = {
            'sourceWidth': 1920,
            'sourceHeight': 1080,
            'width': 1520,
            'height': 1020,
            'positionX': 100.0,
            'positionY': 200.0,
            'alignment': 0,
            'scaleX': 1.0,
            'scaleY': 1.0,
            'rotation': 0.0,
            'cropLeft': 100,
            'cropRight': 300,
            'cropTop': 40,
            'cropBottom': 20,
            'boundsType': 'OBS_BOUNDS_NONE',
        }

        transformed, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [{'reward': {'type': 'resize', 'x_ratio': 2, 'y_ratio': 3}}],
            5.0,
        )

        self.assertEqual(transformed['cropLeft'], 100)
        self.assertEqual(transformed['cropRight'], 300)
        self.assertEqual(transformed['cropTop'], 40)
        self.assertEqual(transformed['cropBottom'], 20)
        self.assertEqual(transformed['scaleX'], 1.0)
        self.assertEqual(transformed['scaleY'], 1.0)
        self.assertEqual(transformed['positionX'], 100.0)
        self.assertEqual(transformed['positionY'], 200.0)
        crop, scale, pad = obs_control._camera_frame_filter_settings(transformed)
        self.assertEqual(crop, {'relative': True, 'left': 480, 'right': 680, 'top': 380, 'bottom': 360})
        self.assertEqual(scale['resolution'], '1520x1020')
        self.assertEqual(pad, {'relative': True, 'left': -100, 'right': -300, 'top': -40, 'bottom': -20})

    def test_resize_respects_configured_minimum_and_maximum_y_ratios(self):
        baseline = {
            'sourceWidth': 1000,
            'sourceHeight': 1000,
            'width': 1000,
            'height': 1000,
            'positionX': 0,
            'positionY': 0,
            'alignment': 0,
            'scaleX': 1.0,
            'scaleY': 1.0,
            'rotation': 0.0,
            'cropLeft': 0,
            'cropRight': 0,
            'cropTop': 0,
            'cropBottom': 0,
            'boundsType': 'OBS_BOUNDS_NONE',
        }

        maximum, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [{'reward': {'type': 'resize', 'y_ratio': 4}}],
            5.0,
            3.0,
            0.5,
            1.5,
        )
        minimum, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [{'reward': {'type': 'resize', 'y_ratio': 0.1}}],
            5.0,
            3.0,
            0.5,
            1.5,
        )

        self.assertEqual(maximum['_ats_frame_resize']['y_ratio'], 3.0)
        self.assertEqual(minimum['_ats_frame_resize']['y_ratio'], 1.5)

    def test_flips_and_rotation_keep_scene_item_frame_center(self):
        baseline = {
            'sourceWidth': 200.0,
            'sourceHeight': 100.0,
            'width': 200.0,
            'height': 100.0,
            'positionX': 100.0,
            'positionY': 200.0,
            'alignment': 5,
            'scaleX': 1.0,
            'scaleY': 1.0,
            'rotation': 0.0,
        }

        transformed, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [
                {'reward': {'type': 'flip_horizontal'}},
                {'reward': {'type': 'flip_vertical'}},
                {'reward': {'type': 'rotate', 'degrees': 90}},
            ],
            5.0,
        )

        center_x, center_y, frame_width, frame_height = (
            obs_control._scene_item_frame_center(baseline)
        )
        self.assertEqual(transformed['positionX'], center_x)
        self.assertEqual(transformed['positionY'], center_y)
        self.assertEqual(transformed['alignment'], 0)
        self.assertEqual(transformed['width'], baseline['width'])
        self.assertEqual(transformed['height'], baseline['height'])
        self.assertEqual(transformed['rotation'], 90.0)
        self.assertEqual(transformed['scaleX'], -1.0)
        self.assertEqual(transformed['scaleY'], -1.0)
        self.assertEqual(transformed['boundsType'], 'OBS_BOUNDS_SCALE_OUTER')
        self.assertEqual(transformed['boundsWidth'], frame_height)
        self.assertEqual(transformed['boundsHeight'], frame_width)
        self.assertTrue(transformed['cropToBounds'])

    def test_flip_centers_on_cropped_frame_not_disabled_bounds(self):
        baseline = {
            'sourceWidth': 400.0, 'sourceHeight': 300.0,
            'width': 200.0, 'height': 150.0,
            'positionX': 50.0, 'positionY': 60.0, 'alignment': 5,
            'scaleX': 0.5, 'scaleY': 0.5, 'rotation': 0.0,
            'cropLeft': 40, 'cropRight': 60, 'cropTop': 30, 'cropBottom': 20,
            'boundsType': 'OBS_BOUNDS_NONE', 'boundsWidth': 200.0, 'boundsHeight': 150.0,
        }
        transformed, _ = obs_control.compute_scene_item_state(
            baseline, True, [{'reward': {'type': 'flip_horizontal'}}], 5.0,
        )
        self.assertEqual(transformed['positionX'], 125.0)
        self.assertEqual(transformed['positionY'], 122.5)
        self.assertEqual(transformed['alignment'], 0)
        self.assertEqual(transformed['cropLeft'], 40)
        self.assertEqual(transformed['cropRight'], 60)

    def test_flipped_cropped_frame_center_accounts_for_negative_scale(self):
        baseline = {
            'sourceWidth': 400.0, 'sourceHeight': 300.0,
            'width': -200.0, 'height': 150.0,
            'positionX': 200.0, 'positionY': 60.0, 'alignment': 5,
            'scaleX': -0.5, 'scaleY': 0.5, 'rotation': 0.0,
            'cropLeft': 40, 'cropRight': 60, 'cropTop': 30, 'cropBottom': 20,
            'boundsType': 'OBS_BOUNDS_NONE', 'boundsWidth': 200.0, 'boundsHeight': 150.0,
        }
        self.assertEqual(obs_control._scene_item_frame_center(baseline), (125.0, 122.5, 150.0, 125.0))

    def test_flip_keeps_scene_item_position_and_frame_with_asymmetric_crop(self):
        baseline = {
            'width': -545.0,
            'height': 409.0,
            'positionX': 1911.0,
            'positionY': 713.0,
            'alignment': 5,
            'scaleX': -0.8515625,
            'scaleY': 0.8520833253860474,
            'rotation': 0.0,
            'cropLeft': 48,
            'cropRight': 70,
            'cropTop': 96,
            'cropBottom': 0,
            'boundsWidth': 444.5,
            'boundsHeight': 327.0,
        }

        transformed, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [{'reward': {'type': 'flip_horizontal'}}],
            5.0,
        )

        center_x, center_y, frame_width, frame_height = (
            obs_control._scene_item_frame_center(baseline)
        )
        self.assertEqual(transformed['positionX'], center_x)
        self.assertEqual(transformed['positionY'], center_y)
        self.assertEqual(transformed['alignment'], 0)
        self.assertEqual(transformed['width'], baseline['width'])
        self.assertEqual(transformed['height'], baseline['height'])
        self.assertEqual(transformed['scaleX'], 0.8515625)
        self.assertEqual(transformed['cropLeft'], baseline['cropLeft'])
        self.assertEqual(transformed['cropRight'], baseline['cropRight'])
        self.assertEqual(transformed['boundsWidth'], frame_width)
        self.assertEqual(transformed['boundsHeight'], frame_height)

    def test_rotation_keeps_position_and_uses_fixed_outer_frame(self):
        baseline = {
            'width': -545.0,
            'height': 409.0,
            'positionX': 1911.0,
            'positionY': 713.0,
            'alignment': 5,
            'scaleX': -0.8515625,
            'scaleY': 0.8520833253860474,
            'rotation': 0.0,
            'cropLeft': 48,
            'cropRight': 70,
            'cropTop': 96,
            'cropBottom': 0,
            'boundsWidth': 444.5,
            'boundsHeight': 327.0,
        }

        transformed, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [{'reward': {'type': 'rotate', 'degrees': 90}}],
            5.0,
        )

        center_x, center_y, frame_width, frame_height = (
            obs_control._scene_item_frame_center(baseline)
        )
        self.assertEqual(transformed['positionX'], center_x)
        self.assertEqual(transformed['positionY'], center_y)
        self.assertEqual(transformed['alignment'], 0)
        self.assertEqual(transformed['width'], baseline['width'])
        self.assertEqual(transformed['height'], baseline['height'])
        self.assertEqual(transformed['rotation'], 90.0)
        self.assertEqual(transformed['boundsType'], 'OBS_BOUNDS_SCALE_OUTER')
        self.assertEqual(transformed['boundsWidth'], frame_height)
        self.assertEqual(transformed['boundsHeight'], frame_width)
        self.assertEqual(transformed['boundsAlignment'], 0)
        self.assertTrue(transformed['cropToBounds'])

    def test_subunit_ratios_keep_scene_item_position(self):
        baseline = {
            'sourceWidth': 200.0,
            'sourceHeight': 100.0,
            'width': 200.0,
            'height': 100.0,
            'positionX': 100.0,
            'positionY': 200.0,
            'alignment': 5,
            'scaleX': 1.0,
            'scaleY': 1.0,
            'rotation': 0.0,
            'boundsType': 'OBS_BOUNDS_NONE',
        }

        transformed, _ = obs_control.compute_scene_item_state(
            baseline,
            True,
            [{'reward': {'type': 'resize', 'x_ratio': 0.5, 'y_ratio': 0.5}}],
            5.0,
        )

        self.assertEqual(transformed['scaleX'], 1.0)
        self.assertEqual(transformed['scaleY'], 1.0)
        self.assertEqual(transformed['positionX'], baseline['positionX'])
        self.assertEqual(transformed['positionY'], baseline['positionY'])
        crop, scale, pad = obs_control._camera_frame_filter_settings(transformed)
        self.assertEqual(crop, {'relative': True, 'left': 0, 'right': 0, 'top': 0, 'bottom': 0})
        self.assertEqual(scale['resolution'], '100x50')
        self.assertEqual(pad, {'relative': True, 'left': -50, 'right': -50, 'top': -25, 'bottom': -25})

    def test_expired_effect_list_restores_baseline_state(self):
        baseline = {'scaleX': 1.25, 'scaleY': 0.75, 'rotation': 15}
        transformed, enabled = obs_control.compute_scene_item_state(
            baseline,
            False,
            [],
            3.0,
        )
        self.assertEqual(transformed, baseline)
        self.assertFalse(enabled)

    def test_set_scene_item_state_omits_response_only_transform_dimensions(self):
        target = {
            'scene_name': 'Main',
            'scene_item_id': 3,
            'source_name': 'Camera',
        }
        transform = {
            'positionX': 12.0,
            'positionY': 24.0,
            'rotation': 90.0,
            'scaleX': 1.5,
            'scaleY': -1.0,
            'cropLeft': 10,
            'cropRight': 20,
            'cropTop': 30,
            'cropBottom': 40,
            'alignment': 5,
            'boundsAlignment': 0,
            'boundsType': 'OBS_BOUNDS_STRETCH',
            'boundsWidth': 640.0,
            'boundsHeight': 480.0,
            'cropToBounds': True,
            'width': 640.0,
            'height': 480.0,
            'sourceWidth': 640.0,
            'sourceHeight': 480.0,
        }
        obs = FakeConnection()
        obs.request_frame_batch = Mock()
        obs.request = Mock(side_effect=[
            {'sceneItems': [{
                'sceneItemId': target['scene_item_id'],
                'sourceName': target['source_name'],
                'inputKind': 'dshow_input',
            }]},
            {'sceneItemEnabled': True},
            {'filters': []},
        ])
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            obs_control.set_scene_item_state(target, transform, True)

        sent_transform, data = obs.request_frame_batch.call_args.args[0][-1]
        self.assertEqual(sent_transform, 'SetSceneItemTransform')
        sent_values = data['sceneItemTransform']
        self.assertEqual(set(sent_values), obs_control.SET_SCENE_ITEM_TRANSFORM_FIELDS)
        self.assertEqual(sent_values['scaleX'], 1.5)
        self.assertEqual(sent_values['rotation'], 90.0)
        self.assertFalse({
            'width',
            'height',
            'sourceWidth',
            'sourceHeight',
        } & set(sent_values))

    def test_set_scene_item_state_omits_zero_bounds_when_bounds_are_disabled(self):
        target = {
            'scene_name': 'Main',
            'scene_item_id': 3,
            'source_name': 'Camera',
        }
        obs = FakeConnection()
        obs.request_frame_batch = Mock()
        obs.request = Mock(side_effect=[
            {'sceneItems': [{
                'sceneItemId': target['scene_item_id'],
                'sourceName': target['source_name'],
                'inputKind': 'dshow_input',
            }]},
            {'sceneItemEnabled': True},
            {'filters': []},
        ])
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)
        transform = {
            'boundsType': 'OBS_BOUNDS_NONE',
            'boundsWidth': 0.0,
            'boundsHeight': 0.0,
            'positionX': 0.0,
            'positionY': 0.0,
            'rotation': 0.0,
            'scaleX': 1.0,
            'scaleY': 1.0,
        }

        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            obs_control.set_scene_item_state(target, transform, True)

        sent_values = obs.request_frame_batch.call_args.args[0][-1][1]['sceneItemTransform']
        self.assertEqual(sent_values, {
            'boundsType': 'OBS_BOUNDS_NONE',
            'positionX': 0.0,
            'positionY': 0.0,
            'rotation': 0.0,
            'scaleX': 1.0,
            'scaleY': 1.0,
        })

    def test_reset_batches_filter_disable_with_transform(self):
        target = {'scene_name': 'Main', 'scene_item_id': 3, 'source_name': 'Camera'}
        obs = Mock()
        obs.request.side_effect = [
            {'sceneItems': [{'sceneItemId': 3, 'sourceName': 'Camera', 'inputKind': 'dshow_input'}]},
            {'sceneItemEnabled': True},
            {'filters': [
                {'filterName': name, 'filterKind': kind, 'filterEnabled': True}
                for name, kind in obs_control.CAMERA_FRAME_FILTERS
            ]},
        ]
        client = Mock()
        client.__enter__ = Mock(return_value=obs)
        client.__exit__ = Mock(return_value=False)
        with patch.object(obs_control, 'OBSWebSocket', return_value=client):
            obs_control.set_scene_item_state(
                target, {'boundsType': 'OBS_BOUNDS_NONE', 'positionX': 12}, True,
            )
        batch = obs.request_frame_batch.call_args.args[0]
        self.assertEqual([name for name, _ in batch], [
            'SetSourceFilterEnabled', 'SetSourceFilterEnabled',
            'SetSourceFilterEnabled', 'SetSceneItemTransform',
        ])
        self.assertTrue(all(not data['filterEnabled'] for _, data in batch[:-1]))

    def test_set_scene_item_state_fades_camera_visibility_in_both_directions(self):
        target = {
            'scene_name': 'Main',
            'scene_item_id': 3,
            'source_name': 'Camera',
        }
        transform = {
            'boundsType': 'OBS_BOUNDS_NONE',
            'positionX': 0.0,
            'positionY': 0.0,
            'rotation': 0.0,
            'scaleX': 1.0,
            'scaleY': 1.0,
        }

        for current_enabled, desired_enabled, expected_opacities in (
            (True, False, [1.0, 0.5, 0.0]),
            (False, True, [0.0, 0.5, 1.0]),
        ):
            with self.subTest(current_enabled=current_enabled, desired_enabled=desired_enabled):
                filter_created = False
                obs = Mock()

                def request(request_type, request_data=None):
                    nonlocal filter_created
                    if request_type == 'GetSceneItemList':
                        return {'sceneItems': [{
                            'sceneItemId': target['scene_item_id'],
                            'sourceName': target['source_name'],
                            'inputKind': 'dshow_input',
                        }]}
                    if request_type == 'GetSceneItemEnabled':
                        return {'sceneItemEnabled': current_enabled}
                    if request_type == 'GetSourceFilterList':
                        filters = [{
                            'filterName': obs_control.CAMERA_POWER_FADE_FILTER_NAME,
                            'filterKind': obs_control.CAMERA_POWER_FADE_FILTER_KIND,
                            'filterEnabled': True,
                        }] if filter_created else []
                        return {'filters': filters}
                    if request_type == 'CreateSourceFilter':
                        filter_created = True
                    return {}

                obs.request.side_effect = request
                client = Mock()
                client.__enter__ = Mock(return_value=obs)
                client.__exit__ = Mock(return_value=False)

                with (
                    patch.object(obs_control, 'OBSWebSocket', return_value=client),
                    patch.object(obs_control, 'CAMERA_POWER_FADE_DURATION_SECONDS', 0),
                    patch.object(obs_control, 'CAMERA_POWER_FADE_STEPS', 2),
                    patch.object(obs_control.time, 'sleep') as sleep,
                ):
                    obs_control.set_scene_item_state(target, transform, desired_enabled)

                opacity_calls = [
                    call.args[1]['filterSettings']['opacity']
                    for call in obs.request.call_args_list
                    if call.args[0] == 'SetSourceFilterSettings'
                ]
                self.assertEqual(opacity_calls, expected_opacities)
                create_filter_call = next(
                    call for call in obs.request.call_args_list
                    if call.args[0] == 'CreateSourceFilter'
                )
                self.assertEqual(
                    create_filter_call.args[1],
                    {
                        'sourceName': target['source_name'],
                        'filterName': obs_control.CAMERA_POWER_FADE_FILTER_NAME,
                        'filterKind': obs_control.CAMERA_POWER_FADE_FILTER_KIND,
                        'filterSettings': {'opacity': 1.0},
                    },
                )
                self.assertEqual(
                    next(
                        call.args[1]['sceneItemEnabled']
                        for call in obs.request.call_args_list
                        if call.args[0] == 'SetSceneItemEnabled'
                    ),
                    desired_enabled,
                )
                request_names = [call.args[0] for call in obs.request.call_args_list]
                visibility_index = request_names.index('SetSceneItemEnabled')
                animated_opacity_indices = [
                    index for index, name in enumerate(request_names)
                    if name == 'SetSourceFilterSettings'
                ][1:]
                if desired_enabled:
                    self.assertLess(visibility_index, animated_opacity_indices[0])
                else:
                    self.assertGreater(visibility_index, animated_opacity_indices[-1])
                sleep.assert_not_called()

    def test_set_scene_item_state_rejects_invalid_enabled_bounds_before_connect(self):
        with patch.object(obs_control, 'OBSWebSocket') as websocket_client:
            with self.assertRaises(obs_control.OBSRequestError):
                obs_control.set_scene_item_state(
                    {
                        'scene_name': 'Main',
                        'scene_item_id': 3,
                        'source_name': 'Camera',
                    },
                    {
                        'boundsType': 'OBS_BOUNDS_STRETCH',
                        'boundsWidth': 0.0,
                        'boundsHeight': 480.0,
                    },
                    True,
                )
        websocket_client.assert_not_called()


if __name__ == '__main__':
    unittest.main()
