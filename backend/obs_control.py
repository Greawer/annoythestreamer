import base64
import copy
import hashlib
import json
import math
import ntpath
import os
from pathlib import Path
import re
import time
import uuid

import websocket


OBS_CONFIG_KEYS = ('ATS_OBS_HOST', 'ATS_OBS_PORT', 'ATS_OBS_PASSWORD')
CAMERA_INPUT_KINDS = {'dshow_input', 'av_capture_input', 'v4l2_input'}
VIDEO_INPUT_KINDS = {'ffmpeg_source', 'vlc_source'}
SET_SCENE_ITEM_TRANSFORM_FIELDS = {
    'alignment',
    'boundsAlignment',
    'boundsHeight',
    'boundsType',
    'boundsWidth',
    'cropBottom',
    'cropLeft',
    'cropRight',
    'cropTop',
    'cropToBounds',
    'positionX',
    'positionY',
    'rotation',
    'scaleX',
    'scaleY',
}
CAMERA_POWER_FADE_FILTER_NAME = 'AnnoyTheStreamerCameraPowerFade'
CAMERA_POWER_FADE_FILTER_KIND = 'color_filter_v2'
CAMERA_POWER_FADE_DURATION_SECONDS = 1.0
CAMERA_POWER_FADE_STEPS = 20
CAMERA_FRAME_FILTERS = (
    ('AnnoyTheStreamerFrameCrop', 'crop_filter'),
    ('AnnoyTheStreamerFrameScale', 'scale_filter'),
    ('AnnoyTheStreamerFramePad', 'crop_filter'),
)
OBS_CONFIG_PATH = Path(__file__).resolve().parents[1] / '.env.obs.example'


class OBSConfigurationError(Exception):
    pass


class OBSConnectionError(Exception):
    pass


class OBSRequestError(Exception):
    pass


def read_obs_config():
    configured = {}
    try:
        lines = OBS_CONFIG_PATH.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        lines = []
    except OSError as error:
        raise OBSConfigurationError('OBS configuration could not be read') from error

    for line in lines:
        entry = line.strip()
        if not entry or entry.startswith('#') or '=' not in entry:
            continue
        key, value = entry.split('=', 1)
        key = key.strip()
        if key not in OBS_CONFIG_KEYS:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        configured[key] = value

    for key in OBS_CONFIG_KEYS:
        configured[key] = (
            os.environ.get(key, '').strip()
            or configured.get(key, '').strip()
        )

    host = configured['ATS_OBS_HOST']
    password = configured['ATS_OBS_PASSWORD']
    raw_port = configured['ATS_OBS_PORT']
    if not host or any(character in host for character in ('/', '\\', '@', '?', '#')):
        raise OBSConfigurationError('ATS_OBS_HOST must be a host name or IP address')
    if not password:
        raise OBSConfigurationError('ATS_OBS_PASSWORD is not configured')
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as error:
        raise OBSConfigurationError('ATS_OBS_PORT must be a valid TCP port') from error
    if not 1 <= port <= 65535:
        raise OBSConfigurationError('ATS_OBS_PORT must be a valid TCP port')
    return {'host': host, 'port': port, 'password': password}


class OBSWebSocket:
    def __init__(self, config=None, timeout=5):
        self.config = config or read_obs_config()
        self.timeout = timeout
        self.connection = None

    def connect(self):
        try:
            connection = websocket.create_connection(
                f"ws://{self.config['host']}:{self.config['port']}",
                timeout=self.timeout,
                enable_multithread=True,
            )
            hello = json.loads(connection.recv())
            if hello.get('op') != 0:
                raise OBSConnectionError('OBS returned an invalid WebSocket greeting')

            hello_data = hello.get('d', {})
            authentication = None
            auth_data = hello_data.get('authentication')
            if isinstance(auth_data, dict):
                salt = auth_data.get('salt')
                challenge = auth_data.get('challenge')
                if not isinstance(salt, str) or not isinstance(challenge, str):
                    raise OBSConnectionError('OBS returned invalid authentication data')
                secret = base64.b64encode(
                    hashlib.sha256(
                        (self.config['password'] + salt).encode('utf-8'),
                    ).digest(),
                ).decode('ascii')
                authentication = base64.b64encode(
                    hashlib.sha256(
                        (secret + challenge).encode('utf-8'),
                    ).digest(),
                ).decode('ascii')

            identify = {'rpcVersion': hello_data.get('rpcVersion', 1)}
            if authentication is not None:
                identify['authentication'] = authentication
            connection.send(json.dumps({'op': 1, 'd': identify}))

            identified = json.loads(connection.recv())
            if identified.get('op') != 2:
                raise OBSConnectionError('OBS WebSocket authentication failed')
            self.connection = connection
            return self
        except OBSConnectionError:
            if 'connection' in locals():
                connection.close()
            raise
        except Exception as error:
            if 'connection' in locals():
                connection.close()
            raise OBSConnectionError('Could not connect to OBS WebSocket') from error

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def request(self, request_type, request_data=None):
        if self.connection is None:
            raise OBSConnectionError('OBS WebSocket is not connected')
        request_id = str(uuid.uuid4())
        try:
            self.connection.send(json.dumps({
                'op': 6,
                'd': {
                    'requestType': request_type,
                    'requestId': request_id,
                    'requestData': request_data or {},
                },
            }))
            while True:
                message = json.loads(self.connection.recv())
                if message.get('op') != 7:
                    continue
                data = message.get('d', {})
                if data.get('requestId') != request_id:
                    continue
                status = data.get('requestStatus', {})
                if status.get('result') is not True:
                    comment = status.get('comment')
                    detail = f": {comment}" if isinstance(comment, str) and comment else ''
                    raise OBSRequestError(
                        f"OBS request failed ({status.get('code', 'unknown')}){detail}",
                    )
                return data.get('responseData', {})
        except OBSRequestError:
            raise
        except Exception as error:
            raise OBSConnectionError('OBS request could not be confirmed') from error

    def request_frame_batch(self, requests):
        if self.connection is None:
            raise OBSConnectionError('OBS WebSocket is not connected')
        request_id = str(uuid.uuid4())
        try:
            self.connection.send(json.dumps({
                'op': 8,
                'd': {
                    'requestId': request_id,
                    'executionType': 1,
                    'haltOnFailure': True,
                    'requests': [
                        {'requestType': name, 'requestData': data}
                        for name, data in requests
                    ],
                },
            }))
            while True:
                message = json.loads(self.connection.recv())
                if message.get('op') != 9:
                    continue
                data = message.get('d', {})
                if data.get('requestId') != request_id:
                    continue
                results = data.get('results')
                if not isinstance(results, list) or len(results) != len(requests):
                    raise OBSRequestError('OBS camera frame update was incomplete')
                for result in results:
                    status = result.get('requestStatus', {}) if isinstance(result, dict) else {}
                    if status.get('result') is not True:
                        raise OBSRequestError(
                            f"OBS camera frame update failed ({status.get('code', 'unknown')}): "
                            f"{status.get('comment', 'no details')}",
                        )
                return
        except OBSRequestError:
            raise
        except Exception as error:
            raise OBSConnectionError('OBS camera frame update could not be confirmed') from error

    def __enter__(self):
        return self.connect()

    def __exit__(self, *_args):
        self.close()


def list_camera_items():
    cameras = []
    with OBSWebSocket() as obs:
        scenes = obs.request('GetSceneList').get('scenes', [])
        for scene in scenes:
            scene_name = scene.get('sceneName')
            if not isinstance(scene_name, str):
                continue
            items = obs.request(
                'GetSceneItemList',
                {'sceneName': scene_name},
            ).get('sceneItems', [])
            for item in items:
                if item.get('inputKind') not in CAMERA_INPUT_KINDS:
                    continue
                source_name = item.get('sourceName')
                scene_item_id = item.get('sceneItemId')
                if (
                    not isinstance(source_name, str)
                    or isinstance(scene_item_id, bool)
                    or not isinstance(scene_item_id, int)
                ):
                    continue
                cameras.append({
                    'scene_name': scene_name,
                    'scene_item_id': scene_item_id,
                    'source_name': source_name,
                    'input_kind': item['inputKind'],
                })
    return cameras


MIC_INPUT_KINDS = {
    'wasapi_input_capture',
    'coreaudio_input_capture',
    'pulse_input_capture',
    'alsa_input_capture',
}


def list_mic_inputs():
    with OBSWebSocket() as obs:
        inputs = obs.request('GetInputList').get('inputs', [])
    return [
        {'source_name': item['inputName'], 'input_kind': item['inputKind']}
        for item in inputs
        if item.get('inputKind') in MIC_INPUT_KINDS and isinstance(item.get('inputName'), str)
    ]


def get_mic_state(source_name):
    """Return {'muted': bool, 'filters': [names]}; raises OBSRequestError if the source is missing."""
    with OBSWebSocket() as obs:
        muted = obs.request('GetInputMute', {'inputName': source_name}).get('inputMuted')
        if not isinstance(muted, bool):
            raise OBSRequestError('OBS did not report the microphone mute state')
        filters = obs.request('GetSourceFilterList', {'sourceName': source_name}).get('filters', [])
    return {
        'muted': muted,
        'filters': [item['filterName'] for item in filters if isinstance(item.get('filterName'), str)],
    }


MIC_MANUAL_FILTER_NAME = 'Manual'
MIC_MANUAL_FILTER_KIND = 'cb_pitch_shift'


def set_mic_effect(source_name, filters=None, muted=None, manual_semitones=None):
    """Enable/disable the streamer's microphone filters and optionally set mute.

    `filters` maps an existing OBS filter name to whether it should be enabled;
    filters missing from the source are skipped. `manual_semitones` first
    creates or updates the site's own `Manual` pitch filter.
    """
    with OBSWebSocket() as obs:
        if filters or manual_semitones is not None:
            present = {
                item.get('filterName')
                for item in obs.request('GetSourceFilterList', {'sourceName': source_name}).get('filters', [])
            }
        if manual_semitones is not None:
            settings = {'semitones': float(manual_semitones)}
            if MIC_MANUAL_FILTER_NAME in present:
                obs.request('SetSourceFilterSettings', {
                    'sourceName': source_name,
                    'filterName': MIC_MANUAL_FILTER_NAME,
                    'filterSettings': settings,
                    'overlay': True,
                })
            else:
                obs.request('CreateSourceFilter', {
                    'sourceName': source_name,
                    'filterName': MIC_MANUAL_FILTER_NAME,
                    'filterKind': MIC_MANUAL_FILTER_KIND,
                    'filterSettings': settings,
                })
                present.add(MIC_MANUAL_FILTER_NAME)
        if filters:
            for name, enabled in filters.items():
                if name in present:
                    obs.request('SetSourceFilterEnabled', {
                        'sourceName': source_name,
                        'filterName': name,
                        'filterEnabled': bool(enabled),
                    })
        if muted is not None:
            obs.request('SetInputMute', {'inputName': source_name, 'inputMuted': muted})


def list_video_items():
    video_items = []
    with OBSWebSocket() as obs:
        scenes = obs.request('GetSceneList').get('scenes', [])
        for scene in scenes:
            scene_name = scene.get('sceneName')
            if not isinstance(scene_name, str):
                continue
            items = obs.request(
                'GetSceneItemList',
                {'sceneName': scene_name},
            ).get('sceneItems', [])
            for item in items:
                if item.get('inputKind') not in VIDEO_INPUT_KINDS:
                    continue
                source_name = item.get('sourceName')
                scene_item_id = item.get('sceneItemId')
                if (
                    not isinstance(source_name, str)
                    or isinstance(scene_item_id, bool)
                    or not isinstance(scene_item_id, int)
                ):
                    continue
                video_items.append({
                    'scene_name': scene_name,
                    'scene_item_id': scene_item_id,
                    'source_name': source_name,
                    'input_kind': item['inputKind'],
                })
    return video_items


def video_name_slug(value):
    if not isinstance(value, str):
        return ''
    return re.sub(r'[^a-z0-9]+', '-', value.casefold()).strip('-')


def find_video_items_by_slug(slug):
    if not isinstance(slug, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug):
        raise OBSRequestError('The OBS video name is invalid')
    matches = []
    with OBSWebSocket() as obs:
        scenes = obs.request('GetSceneList').get('scenes', [])
        checked_sources = {}
        for scene in scenes:
            scene_name = scene.get('sceneName')
            if not isinstance(scene_name, str):
                continue
            items = obs.request(
                'GetSceneItemList',
                {'sceneName': scene_name},
            ).get('sceneItems', [])
            for item in items:
                if item.get('inputKind') not in VIDEO_INPUT_KINDS:
                    continue
                source_name = item.get('sourceName')
                scene_item_id = item.get('sceneItemId')
                if (
                    not isinstance(source_name, str)
                    or isinstance(scene_item_id, bool)
                    or not isinstance(scene_item_id, int)
                ):
                    continue
                if source_name not in checked_sources:
                    settings = obs.request(
                        'GetInputSettings',
                        {'inputName': source_name},
                    ).get('inputSettings', {})
                    local_file = settings.get('local_file') if isinstance(settings, dict) else None
                    filename = ntpath.basename(local_file) if isinstance(local_file, str) else ''
                    extension = ntpath.splitext(filename)[1].casefold()
                    file_slug = video_name_slug(ntpath.splitext(filename)[0])
                    checked_sources[source_name] = (
                        file_slug == slug and extension in {'.mkv', '.mp4'}
                    )
                if checked_sources[source_name]:
                    matches.append({
                        'scene_name': scene_name,
                        'scene_item_id': scene_item_id,
                        'source_name': source_name,
                        'input_kind': item['inputKind'],
                    })
    return matches


def get_scene_item_enabled(target, input_kinds=VIDEO_INPUT_KINDS):
    with OBSWebSocket() as obs:
        scene_items = obs.request('GetSceneItemList', {
            'sceneName': target['scene_name'],
        }).get('sceneItems', [])
        if not any(
            item.get('sceneItemId') == target['scene_item_id']
            and item.get('sourceName') == target['source_name']
            and item.get('inputKind') in input_kinds
            for item in scene_items
        ):
            raise OBSRequestError('The selected OBS source is no longer available')
        enabled = obs.request('GetSceneItemEnabled', {
            'sceneName': target['scene_name'],
            'sceneItemId': target['scene_item_id'],
        }).get('sceneItemEnabled')
    if not isinstance(enabled, bool):
        raise OBSRequestError('OBS returned an invalid video visibility state')
    return enabled


def set_scene_item_enabled(target, enabled):
    if not isinstance(enabled, bool):
        raise OBSRequestError('OBS video visibility state is invalid')
    with OBSWebSocket() as obs:
        scene_items = obs.request('GetSceneItemList', {
            'sceneName': target['scene_name'],
        }).get('sceneItems', [])
        if not any(
            item.get('sceneItemId') == target['scene_item_id']
            and item.get('sourceName') == target['source_name']
            and item.get('inputKind') in VIDEO_INPUT_KINDS
            for item in scene_items
        ):
            raise OBSRequestError('The selected OBS video is no longer available')
        obs.request('SetSceneItemEnabled', {
            'sceneName': target['scene_name'],
            'sceneItemId': target['scene_item_id'],
            'sceneItemEnabled': enabled,
        })


def get_scene_item_state(target):
    with OBSWebSocket() as obs:
        scene_items = obs.request('GetSceneItemList', {
            'sceneName': target['scene_name'],
        }).get('sceneItems', [])
        if not any(
            item.get('sceneItemId') == target['scene_item_id']
            and item.get('sourceName') == target['source_name']
            and item.get('inputKind') in CAMERA_INPUT_KINDS
            for item in scene_items
        ):
            raise OBSRequestError('The selected OBS camera is no longer available')
        transform = obs.request('GetSceneItemTransform', {
            'sceneName': target['scene_name'],
            'sceneItemId': target['scene_item_id'],
        }).get('sceneItemTransform')
        enabled = obs.request('GetSceneItemEnabled', {
            'sceneName': target['scene_name'],
            'sceneItemId': target['scene_item_id'],
        }).get('sceneItemEnabled')
    if not isinstance(transform, dict) or not isinstance(enabled, bool):
        raise OBSRequestError('OBS returned an invalid camera state')
    return transform, enabled


def _ensure_camera_power_fade_filter(obs, source_name):
    filter_list = obs.request('GetSourceFilterList', {
        'sourceName': source_name,
    }).get('filters')
    if not isinstance(filter_list, list):
        raise OBSRequestError('OBS did not return the camera filters')

    fade_filter = next((
        item for item in filter_list
        if isinstance(item, dict)
        and item.get('filterName') == CAMERA_POWER_FADE_FILTER_NAME
    ), None)
    if fade_filter is None:
        obs.request('CreateSourceFilter', {
            'sourceName': source_name,
            'filterName': CAMERA_POWER_FADE_FILTER_NAME,
            'filterKind': CAMERA_POWER_FADE_FILTER_KIND,
            'filterSettings': {'opacity': 1.0},
        })
        filter_list = obs.request('GetSourceFilterList', {
            'sourceName': source_name,
        }).get('filters')
        if not isinstance(filter_list, list):
            raise OBSRequestError('OBS did not return the camera filters')
        fade_filter = next((
            item for item in filter_list
            if isinstance(item, dict)
            and item.get('filterName') == CAMERA_POWER_FADE_FILTER_NAME
        ), None)

    if (
        not isinstance(fade_filter, dict)
        or fade_filter.get('filterKind') != CAMERA_POWER_FADE_FILTER_KIND
    ):
        raise OBSRequestError('The camera power fade filter is unavailable')


def _set_camera_power_fade_opacity(obs, source_name, opacity):
    obs.request('SetSourceFilterSettings', {
        'sourceName': source_name,
        'filterName': CAMERA_POWER_FADE_FILTER_NAME,
        'filterSettings': {'opacity': opacity},
        'overlay': True,
    })


def _animate_camera_power_fade(obs, source_name, start_opacity, end_opacity):
    started_at = time.monotonic()
    for step in range(1, CAMERA_POWER_FADE_STEPS + 1):
        progress = step / CAMERA_POWER_FADE_STEPS
        opacity = start_opacity + (end_opacity - start_opacity) * progress
        next_update_at = started_at + CAMERA_POWER_FADE_DURATION_SECONDS * progress
        delay = next_update_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _set_camera_power_fade_opacity(obs, source_name, opacity)


def _camera_frame_filter_settings(transform):
    resize = transform.get('_ats_frame_resize')
    if resize is None:
        return None
    if not isinstance(resize, dict):
        raise OBSRequestError('Stored camera framing ratios are invalid')
    settings = {'relative': True}
    padding = {'relative': True}
    dimensions = []
    for source_key, start_key, end_key, ratio_key in (
        ('sourceWidth', 'cropLeft', 'cropRight', 'x_ratio'),
        ('sourceHeight', 'cropTop', 'cropBottom', 'y_ratio'),
    ):
        source = transform.get(source_key)
        start = transform.get(start_key, 0)
        end = transform.get(end_key, 0)
        ratio = resize.get(ratio_key)
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in (source, start, end, ratio)
        ) or source <= 0 or start < 0 or end < 0 or ratio <= 0:
            raise OBSRequestError('OBS camera framing dimensions are invalid')
        source, start, end = round(source), round(start), round(end)
        visible = source - start - end
        if visible <= 0:
            raise OBSRequestError('Camera crop leaves no visible image')
        cropped = max(1, round(visible / max(1.0, ratio)))
        extra = visible - cropped
        start_crop = start + extra // 2
        end_crop = end + extra - extra // 2
        scaled = max(1, min(visible, round(visible * min(1.0, ratio))))
        blank = visible - scaled
        left_pad = start + blank // 2
        right_pad = end + blank - blank // 2
        names = ('left', 'right') if source_key == 'sourceWidth' else ('top', 'bottom')
        settings[names[0]] = start_crop
        settings[names[1]] = end_crop
        padding[names[0]] = -left_pad
        padding[names[1]] = -right_pad
        dimensions.append(scaled)
    return (
        settings,
        {'resolution': f'{dimensions[0]}x{dimensions[1]}', 'sampling': 'bicubic'},
        padding,
    )


def _camera_frame_filter_requests(obs, source_name, transform):
    wanted_settings = _camera_frame_filter_settings(transform)
    filters = obs.request('GetSourceFilterList', {'sourceName': source_name}).get('filters')
    if not isinstance(filters, list):
        raise OBSRequestError('OBS did not return the camera filters')
    named = {
        item.get('filterName'): item
        for item in filters
        if isinstance(item, dict) and isinstance(item.get('filterName'), str)
    }
    for name, kind in CAMERA_FRAME_FILTERS:
        if name in named and named[name].get('filterKind') != kind:
            raise OBSRequestError(f'The camera framing filter {name} has the wrong type')
    requests = []
    if wanted_settings is None:
        for name, _kind in CAMERA_FRAME_FILTERS:
            if name in named and named[name].get('filterEnabled') is True:
                requests.append(('SetSourceFilterEnabled', {
                    'sourceName': source_name, 'filterName': name, 'filterEnabled': False,
                }))
        return requests
    for name, kind in CAMERA_FRAME_FILTERS:
        if name not in named:
            requests.append(('CreateSourceFilter', {
                'sourceName': source_name, 'filterName': name, 'filterKind': kind,
            }))
        requests.append(('SetSourceFilterEnabled', {
            'sourceName': source_name, 'filterName': name, 'filterEnabled': False,
        }))
    filter_count = len(filters) + sum(name not in named for name, _ in CAMERA_FRAME_FILTERS)
    for index, ((name, _kind), settings) in enumerate(zip(CAMERA_FRAME_FILTERS, wanted_settings)):
        requests.append(('SetSourceFilterIndex', {
            'sourceName': source_name, 'filterName': name,
            'filterIndex': filter_count - len(CAMERA_FRAME_FILTERS) + index,
        }))
        requests.append(('SetSourceFilterSettings', {
            'sourceName': source_name, 'filterName': name,
            'filterSettings': settings, 'overlay': False,
        }))
    for name, _kind in CAMERA_FRAME_FILTERS:
        requests.append(('SetSourceFilterEnabled', {
            'sourceName': source_name, 'filterName': name, 'filterEnabled': True,
        }))
    return requests


def set_scene_item_state(target, transform, enabled):
    writable_transform = {
        key: value
        for key, value in transform.items()
        if key in SET_SCENE_ITEM_TRANSFORM_FIELDS
    }
    bounds_type = writable_transform.get('boundsType')
    if bounds_type == 'OBS_BOUNDS_NONE':
        writable_transform.pop('boundsWidth', None)
        writable_transform.pop('boundsHeight', None)
    else:
        for key in ('boundsWidth', 'boundsHeight'):
            value = writable_transform.get(key)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 1
            ):
                raise OBSRequestError('OBS bounded transform dimensions must be at least one')
    with OBSWebSocket() as obs:
        scene_items = obs.request('GetSceneItemList', {
            'sceneName': target['scene_name'],
        }).get('sceneItems', [])
        if not any(
            item.get('sceneItemId') == target['scene_item_id']
            and item.get('sourceName') == target['source_name']
            and item.get('inputKind') in CAMERA_INPUT_KINDS
            for item in scene_items
        ):
            raise OBSRequestError('The selected OBS camera is no longer available')
        current_enabled = obs.request('GetSceneItemEnabled', {
            'sceneName': target['scene_name'],
            'sceneItemId': target['scene_item_id'],
        }).get('sceneItemEnabled')
        if not isinstance(current_enabled, bool):
            raise OBSRequestError('OBS returned an invalid camera visibility state')
        requests = _camera_frame_filter_requests(obs, target['source_name'], transform)
        requests.append(('SetSceneItemTransform', {
            'sceneName': target['scene_name'],
            'sceneItemId': target['scene_item_id'],
            'sceneItemTransform': writable_transform,
        }))
        obs.request_frame_batch(requests)
        if current_enabled != enabled:
            _ensure_camera_power_fade_filter(obs, target['source_name'])
            initial_opacity = 0.0 if enabled else 1.0
            _set_camera_power_fade_opacity(obs, target['source_name'], initial_opacity)
            obs.request('SetSourceFilterEnabled', {
                'sourceName': target['source_name'],
                'filterName': CAMERA_POWER_FADE_FILTER_NAME,
                'filterEnabled': True,
            })
            if enabled:
                obs.request('SetSceneItemEnabled', {
                    'sceneName': target['scene_name'],
                    'sceneItemId': target['scene_item_id'],
                    'sceneItemEnabled': True,
                })
                _animate_camera_power_fade(obs, target['source_name'], 0.0, 1.0)
            else:
                _animate_camera_power_fade(obs, target['source_name'], 1.0, 0.0)
                obs.request('SetSceneItemEnabled', {
                    'sceneName': target['scene_name'],
                    'sceneItemId': target['scene_item_id'],
                    'sceneItemEnabled': False,
                })


def _camera_source_filters(obs, target):
    scene_items = obs.request('GetSceneItemList', {
        'sceneName': target['scene_name'],
    }).get('sceneItems', [])
    if not any(
        item.get('sceneItemId') == target['scene_item_id']
        and item.get('sourceName') == target['source_name']
        and item.get('inputKind') in CAMERA_INPUT_KINDS
        for item in scene_items
    ):
        raise OBSRequestError('The selected OBS camera is no longer available')
    filters = obs.request('GetSourceFilterList', {
        'sourceName': target['source_name'],
    }).get('filters')
    if not isinstance(filters, list):
        raise OBSRequestError('OBS did not return the camera filters')
    named_filters = {
        item.get('filterName'): item
        for item in filters
        if isinstance(item, dict) and isinstance(item.get('filterName'), str)
    }
    camera_filter = named_filters.get('Default')
    if not isinstance(camera_filter, dict) or camera_filter.get('filterKind') != 'color_filter_v2':
        raise OBSRequestError('The selected OBS camera must have a Color Correction filter named Default')
    return named_filters


def get_camera_filter_state(target):
    with OBSWebSocket() as obs:
        filters = _camera_source_filters(obs, target)
    camera_filter = filters['Default']
    enabled = camera_filter.get('filterEnabled')
    settings = camera_filter.get('filterSettings')
    if not isinstance(enabled, bool) or not isinstance(settings, dict):
        raise OBSRequestError('OBS returned an invalid camera filter state')
    return {'enabled': enabled, 'settings': copy.deepcopy(settings)}


def _obs_color_value(value):
    if (
        not isinstance(value, str)
        or re.fullmatch(r'#[0-9A-Fa-f]{6}', value) is None
    ):
        raise OBSRequestError('OBS camera filter color is invalid')
    red, green, blue = (int(value[index:index + 2], 16) for index in (1, 3, 5))
    return (255 << 24) | (blue << 16) | (green << 8) | red


def set_camera_filter(target, settings):
    obs_settings = dict(settings)
    obs_settings['color_multiply'] = _obs_color_value(obs_settings.pop('color'))
    obs_settings['color_add'] = _obs_color_value(settings['color_add'])
    with OBSWebSocket() as obs:
        _camera_source_filters(obs, target)
        obs.request('SetSourceFilterSettings', {
            'sourceName': target['source_name'],
            'filterName': 'Default',
            'filterSettings': obs_settings,
            'overlay': True,
        })
        obs.request('SetSourceFilterEnabled', {
            'sourceName': target['source_name'],
            'filterName': 'Default',
            'filterEnabled': True,
        })
        filters = _camera_source_filters(obs, target)
        if filters['Default'].get('filterEnabled') is not True:
            raise OBSRequestError('OBS did not confirm the requested camera filter state')


def reset_camera_filter(target, baseline=None):
    with OBSWebSocket() as obs:
        filters = _camera_source_filters(obs, target)
        if baseline is None:
            if 'AnnoyTheStreamer' not in filters:
                raise OBSRequestError('The previous camera filter baseline is unavailable')
            obs.request('SetSourceFilterEnabled', {
                'sourceName': target['source_name'],
                'filterName': 'AnnoyTheStreamer',
                'filterEnabled': False,
            })
            baseline = {'enabled': True, 'settings': None}
        if (
            not isinstance(baseline, dict)
            or not isinstance(baseline.get('enabled'), bool)
            or (baseline.get('settings') is not None and not isinstance(baseline['settings'], dict))
        ):
            raise OBSRequestError('The stored camera filter baseline is invalid')
        if baseline.get('settings') is not None:
            obs.request('SetSourceFilterSettings', {
                'sourceName': target['source_name'],
                'filterName': 'Default',
                'filterSettings': baseline['settings'],
                'overlay': False,
            })
        obs.request('SetSourceFilterEnabled', {
            'sourceName': target['source_name'],
            'filterName': 'Default',
            'filterEnabled': baseline['enabled'],
        })
        filters = _camera_source_filters(obs, target)
        if filters['Default'].get('filterEnabled') is not baseline['enabled']:
            raise OBSRequestError('OBS did not confirm the default camera filter state')
        restored_settings = filters['Default'].get('filterSettings')
        if baseline.get('settings') is not None and (
            not isinstance(restored_settings, dict)
            or any(restored_settings.get(key) != value for key, value in baseline['settings'].items())
        ):
            raise OBSRequestError('OBS did not confirm the restored camera filter settings')


def _alignment_fraction(alignment, start_alignment, end_alignment):
    if alignment & end_alignment:
        return 1.0
    if alignment & start_alignment:
        return 0.0
    return 0.5


def _scene_item_frame_center(transform):
    position_x = transform.get('positionX')
    position_y = transform.get('positionY')
    width = transform.get('boundsWidth')
    height = transform.get('boundsHeight')
    if transform.get('boundsType') == 'OBS_BOUNDS_NONE':
        width = None
        height = None
        for source_key, start_key, end_key, scale_key, axis in (
            ('sourceWidth', 'cropLeft', 'cropRight', 'scaleX', 'x'),
            ('sourceHeight', 'cropTop', 'cropBottom', 'scaleY', 'y'),
        ):
            source = transform.get(source_key)
            crop_start = transform.get(start_key, 0)
            crop_end = transform.get(end_key, 0)
            scale = transform.get(scale_key)
            values = (source, crop_start, crop_end, scale)
            if all(
                not isinstance(value, bool)
                and isinstance(value, (int, float))
                and math.isfinite(value)
                for value in values
            ) and source - crop_start - crop_end > 0:
                extent = (source - crop_start - crop_end) * abs(scale)
                if axis == 'x':
                    width = extent
                else:
                    height = extent
    if (
        isinstance(width, bool)
        or not isinstance(width, (int, float))
        or not math.isfinite(width)
        or width <= 0
    ):
        width = transform.get('width')
    if (
        isinstance(height, bool)
        or not isinstance(height, (int, float))
        or not math.isfinite(height)
        or height <= 0
    ):
        height = transform.get('height')
    alignment = transform.get('alignment')
    scale_x = transform.get('scaleX')
    scale_y = transform.get('scaleY')
    rotation = transform.get('rotation', 0.0)
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in (
            position_x, position_y, width, height, scale_x, scale_y, rotation,
        )
    ) or width == 0 or height == 0:
        raise OBSRequestError('OBS did not report camera position and dimensions')
    if isinstance(alignment, bool) or not isinstance(alignment, int):
        raise OBSRequestError('OBS did not report camera alignment')

    align_x = _alignment_fraction(alignment, 1, 2)
    align_y = _alignment_fraction(alignment, 4, 8)
    offset_x = (
        (0.5 - align_x)
        * abs(width)
        * (1 if scale_x >= 0 else -1)
    )
    offset_y = (
        (0.5 - align_y)
        * abs(height)
        * (1 if scale_y >= 0 else -1)
    )
    angle = math.radians(rotation)
    center_x = position_x + math.cos(angle) * offset_x - math.sin(angle) * offset_y
    center_y = position_y + math.sin(angle) * offset_x + math.cos(angle) * offset_y
    return center_x, center_y, abs(width), abs(height)


def _keep_scene_item_frame(base_transform, transform, rotation):
    center_x, center_y, frame_width, frame_height = (
        _scene_item_frame_center(base_transform)
    )
    transform['alignment'] = 0
    transform['positionX'] = center_x
    transform['positionY'] = center_y
    if rotation:
        transform['boundsType'] = 'OBS_BOUNDS_SCALE_OUTER'
        if rotation % 180 == 90:
            frame_width, frame_height = frame_height, frame_width
        transform['boundsWidth'] = frame_width
        transform['boundsHeight'] = frame_height
        transform['boundsAlignment'] = 0
        transform['cropToBounds'] = True


def compute_scene_item_state(
    base_transform,
    base_enabled,
    effects,
    maximum_x_ratio,
    maximum_y_ratio=5.0,
    minimum_x_ratio=0.5,
    minimum_y_ratio=0.5,
):
    transform = copy.deepcopy(base_transform)
    resize_x_ratio = 1.0
    resize_y_ratio = 1.0
    rotation = 0.0
    horizontal_flip = False
    vertical_flip = False
    camera_enabled = base_enabled

    for effect in effects:
        reward = effect.get('reward', {})
        reward_type = reward.get('type')
        if reward_type == 'resize':
            for axis, key in (('x', 'x_ratio'), ('y', 'y_ratio')):
                ratio = reward.get(key, 1.0)
                if (
                    isinstance(ratio, bool)
                    or not isinstance(ratio, (int, float))
                    or not math.isfinite(ratio)
                    or ratio <= 0
                ):
                    raise OBSRequestError('Stored camera framing ratio is invalid')
                if axis == 'x':
                    resize_x_ratio = ratio
                else:
                    resize_y_ratio = ratio
        elif reward_type == 'flip_horizontal':
            horizontal_flip = not horizontal_flip
        elif reward_type == 'flip_vertical':
            vertical_flip = not vertical_flip
        elif reward_type == 'rotate':
            angle = reward.get('degrees', 0)
            if isinstance(angle, (int, float)) and not isinstance(angle, bool):
                rotation += angle
        elif reward_type == 'camera_off':
            camera_enabled = False
        elif reward_type == 'camera_on':
            camera_enabled = True

    resize_x_ratio = min(max(resize_x_ratio, minimum_x_ratio), maximum_x_ratio, 5.0)
    resize_y_ratio = min(max(resize_y_ratio, minimum_y_ratio), maximum_y_ratio, 5.0)
    if not (math.isclose(resize_x_ratio, 1.0) and math.isclose(resize_y_ratio, 1.0)):
        transform['_ats_frame_resize'] = {'x_ratio': resize_x_ratio, 'y_ratio': resize_y_ratio}

    if horizontal_flip:
        transform['scaleX'] = -transform.get('scaleX', 1.0)
    if vertical_flip:
        transform['scaleY'] = -transform.get('scaleY', 1.0)
    if rotation:
        transform['rotation'] = (transform.get('rotation', 0.0) + rotation) % 360
    if (
        horizontal_flip
        or vertical_flip
        or rotation
    ):
        _keep_scene_item_frame(base_transform, transform, rotation)
    return transform, camera_enabled
