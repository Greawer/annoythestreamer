from flask import request, jsonify, send_file, send_from_directory, session, Response, redirect
from functools import wraps
from archive_gallery import archive_files, archive_thumbnail_name, clear_archive_files, open_archive_file, open_archive_thumbnail, remove_archive_files, stream_archive_zip
from threading import Lock
from flask_socketio import SocketIO, join_room
from bson.json_util import dumps
from bson import BSON, ObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.security import check_password_hash, generate_password_hash
from client import (
    colfacememe,
    colimagememe,
    colpointtransactions,
    colsoundactions,
    colttsmeme,
    colchat,
    colusers,
    colranks,
    colpermissions,
    colsettings,
    colpricing,
    colsounds,
    colemojis,
    colthemes,
    colassetownership,
    colshoppurchases,
    colbuttonactions,
    colsoundfavorites,
    colbadges,
    colrunningmemeassets,
    colrunningmemes,
    colchatevents,
    colmemearchives,
    colobsrewardjobs,
    colobsvideos,
    colobsfilterpresets,
    colobsjumpscarepresets,
    colactivityevents,
    colstreamoverlays,
    colstreamoverlayframes,
    colstreamsessions,
    coluserachievements,
    colachievementtiers,
    lastfacememe,
    lastimagememe,
)
from obs_control import (
    OBSConfigurationError,
    OBSConnectionError,
    OBSRequestError,
    CAMERA_INPUT_KINDS,
    VIDEO_INPUT_KINDS,
    compute_scene_item_state,
    get_scene_item_enabled,
    get_scene_item_state,
    get_camera_filter_state,
    find_video_items_by_slug,
    list_camera_items,
    list_mic_inputs,
    get_mic_state,
    set_mic_effect,
    set_scene_item_enabled,
    set_scene_item_state,
    set_camera_filter,
    reset_camera_filter,
    video_name_slug,
)
from imagememe_files import (
    compose_facememe_archive,
    create_active_imagememe_image,
    encode_facememe_archive,
    encode_imagememe_archive,
    facememe_archive_id,
    facememe_composite_archive_id,
    imagememe_archive_id,
    imagememe_image_digest,
    render_imagememe_archive,
    render_facememe_transparent,
    ImageMemeDownloadError,
    prepare_imagememe_image,
    read_historical_imagememe_source,
    remove_active_imagememe_image,
    store_imagememe_archive_image,
    store_archive_thumbnail,
    store_imagememe_base_image,
    store_historical_imagememe_source,
    store_facememe_archive_image,
    normalize_imagememe_public_path,
)
from datetime import datetime, timedelta, timezone
from clicker import record_stream_change, register_clicker_routes
from casino import register_casino_routes
from garden import register_garden_routes
delete_chat_message_for = None
import activity as activity_module
from activity import record_activity, record_stream_session, register_activity_routes
from achievements import AchievementEngine, register_achievement_routes
import math
import os
import errno
import logging
import re
import uuid
import copy
import base64
import hashlib
import hmac
import secrets
import tempfile
import ipaddress
import http.client
import io
import socket
import urllib.parse
import time
from collections import deque
from mutagen import File as MutagenFile
from werkzeug.datastructures import FileStorage
from PIL import Image, UnidentifiedImageError
from stream_overlay import normalize_png, render_overlay
import warnings

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

_meme_archive_lock = Lock()


def _serialize_meme_archive(handler):
    @wraps(handler)
    def wrapped(*args, **kwargs):
        with _meme_archive_lock:
            return handler(*args, **kwargs)
    return wrapped


def _format_points(value, signed=False):
    formatted = f'{value:+,}' if signed else f'{value:,}'
    return formatted.replace(',', ' ')


MAX_MESSAGES = 50
ACTION_COSTS = {
    'normalmeme': 5,
    'facemememe': 5,
    'soundmeme': 5,
    'tts': 5,
}
MAX_POINT_PRICE = 9_007_199_254_740_991
ARCHIVE_KINDS = ('facememe', 'imagememe')
ARCHIVE_PURCHASES = {
    f'{kind}_{feature}'
    for kind in ARCHIVE_KINDS
    for feature in ('access', 'download')
}
DEFAULT_INITIAL_ACCOUNT_POINTS = 1000
MAX_INITIAL_ACCOUNT_POINTS = MAX_POINT_PRICE
DEFAULT_STREAM_POINTS = 100
DEFAULT_STREAM_INTERVAL_SECONDS = 60
MAX_STREAM_POINTS = 1_000_000
MAX_STREAM_INTERVAL_SECONDS = 86_400
MAX_THEME_BACKGROUND_BYTES = 50 * 1024 * 1024
MAX_THEME_BACKGROUND_REQUEST_BYTES = MAX_THEME_BACKGROUND_BYTES + 1024 * 1024
MAX_RUNNING_MEME_FILE_BYTES = 16 * 1024 * 1024
MAX_RUNNING_MEME_REQUEST_BYTES = MAX_RUNNING_MEME_FILE_BYTES + 1024 * 1024
MAX_RUNNING_MEME_DIMENSION = 8192
MAX_RUNNING_MEME_PIXELS = 32 * 1024 * 1024
MAX_RUNNING_MEME_DECODE_PIXELS = 64 * 1024 * 1024
MAX_RUNNING_MEME_FRAMES = 120
MAX_JUMPSCARE_IMAGE_BYTES = 16 * 1024 * 1024
MAX_JUMPSCARE_IMAGE_PIXELS = 40_000_000
PASSWORD_RESET_TOKEN_TTL = timedelta(minutes=30)
STANDARD_THEME_ID = ObjectId('65f0a0000000000000000001')
DEFAULT_THEMES = (
    {
        '_id': STANDARD_THEME_ID,
        'name': 'Streamerling',
        'name_key': 'streamerling',
        'price': 0,
        'price_overridden': False,
        'primary_color': '#000000',
        'panel_color': '#171717',
        'accent_color': '#f9a8d4',
        'background_image_exists': False,
        'background_opacity': 0.0,
        'background_image_name': None,
        'is_standard': True,
    },
)
ASSET_PRICE_UNCHANGED = object()
POINT_PRICING_ID = 'point_pricing'
# Microphone voice presets: names of filters the streamer keeps (disabled) on
# the configured OBS microphone source; a purchase enables one of them.
MIC_EFFECT_PRESETS = ('Deep', 'Demon', 'Chipmunk', 'Helium', 'Broken mic')
MIC_DEFAULT_PRESET = 'Default'  # every preset (and Manual) off
MIC_MANUAL_FILTER = 'Manual'  # pitch filter the site creates for manual purchases
MIC_SEMITONE_RANGE = (-12, 12)
MIC_DURATION_KINDS = ('filter', 'off')


def mic_preset_filters(enabled_name=None):
    return {name: name == enabled_name for name in (*MIC_EFFECT_PRESETS, MIC_MANUAL_FILTER)}


MIC_REWARD_TYPES = {'mic_filter': 'filter', 'mic_filter_custom': 'filter', 'mic_off': 'off', 'mic_on': 'on'}
MIC_PRICE_KEYS = {'mic_filter': 'mic_filter_preset', 'mic_filter_custom': 'mic_filter_custom',
                  'mic_off': 'mic_power', 'mic_on': 'mic_power'}
OBS_DURATION_CATEGORIES = {
    'resize': 'zoom',
    'flip_horizontal': 'flip',
    'flip_vertical': 'flip',
    'rotate': 'rotate',
    'camera_off': 'power',
    'camera_on': 'power',
    'camera_filter': 'filter',
}
DEFAULT_POINT_PRICING = {
    'send_your_chaos': dict(ACTION_COSTS),
    'archive': {
        'facememe_access': 0,
        'imagememe_access': 0,
        'facememe_download': 0,
        'imagememe_download': 0,
    },
    'catalog': {
        'emoji': {'default': 100, 'categories': {}, 'items': {}},
        'theme': {'default': 10_000, 'categories': {}, 'items': {}},
        'button': {'press': 1_000_000},
        'sound': {
            'default': 100,
            'categories': {},
            'items': {},
            'play_default': 10,
            'play_items': {},
        },
        'running_meme': {
            'purchase_default': 100,
            'purchase_items': {},
            'use_default': 10,
            'use_items': {},
            'random': {
                'purchase': -1,
                'use': 10,
                'discount_percent': 20,
                'favorite_discount_percent': 10,
            },
        },
    },
    'proposal_rewards': {
        'sound': {'default': 100_000, 'exclusive': 100_000, 'items': {}},
        'emoji': {'default': 100_000, 'exclusive': 100_000, 'items': {}},
    },
    'asset_limits': {
        'emoji': {'max_px': 1024, 'max_px_admin': 2048},
        'sound': {'max_length': 3, 'max_length_admin': 10},
    },
    'obs_rewards': {
        'prices': {
            'resize': 100,
            'flip_horizontal': 100,
            'flip_vertical': 100,
            'rotate': 100,
            'camera_off': 100,
            'camera_filter': 100,
            'camera_filter_preset': 100,
            'camera_filter_custom': 100,
            'jumpscare': 100,
            'jumpscare_preset': 100,
            'jumpscare_custom': 100,
            'video_show': 100,
            'video_hide': 100,
            'video_show_all': 100,
            'video_hide_all': 100,
            'mic_filter_preset': 1000,
            'mic_filter_custom': 1500,
            'mic_power': 5000,
        },
        'duration_seconds': 60,
        'mic_effect_durations': {
            'filter': 60,
            'off': 60,
        },
        'camera_effect_durations': {
            'zoom': 60,
            'flip': 60,
            'rotate': 60,
            'power': 60,
            'filter': 60,
        },
        'minimum_x_ratio': 0.5,
        'maximum_x_ratio': 5.0,
        'minimum_y_ratio': 0.5,
        'maximum_y_ratio': 5.0,
        'jumpscare_hold_seconds': 3,
        'jumpscare_fade_seconds': 1,
        'jumpscare_use_items': {},
    },
}
lastmessages = deque(maxlen=MAX_MESSAGES)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.abspath(os.path.join(BASE_DIR, '..', 'public'))
JUMPSCARE_DIR = os.path.join(PUBLIC_DIR, 'img', 'jumpscare')
JUMPSCARE_IMAGE_EXTENSIONS = {
    'JPEG': 'jpg',
    'PNG': 'png',
    'GIF': 'gif',
    'WEBP': 'webp',
    'BMP': 'bmp',
}
IMAGEMEME_ARCHIVE_DIR = os.path.join(
    PUBLIC_DIR, 'img', 'meme', 'imagememe', 'archive',
)
IMAGEMEME_BASE_DIR = os.path.join(
    PUBLIC_DIR, 'img', 'meme', 'imagememe', 'base',
)
FACEMEME_ARCHIVE_DIR = os.path.join(
    PUBLIC_DIR, 'img', 'meme', 'facememe', 'archive',
)
FACEMEME_TEMPLATE_PATH = os.path.join(
    PUBLIC_DIR, 'img', 'meme', 'facememe', 'facememe-template-placeholder.png',
)
SOUNDDIR = os.path.join(PUBLIC_DIR, 'sounds', 'soundboard')
EMOJIDIR = os.path.join(PUBLIC_DIR, 'img', 'emoji')
BADGEDIR = os.path.join(PUBLIC_DIR, 'img', 'badges')
RUNNING_MEME_DIR = os.path.join(PUBLIC_DIR, 'img', 'run')
OVERLAY_DIR = os.path.join(PUBLIC_DIR, 'img', 'overlay')  # frames (-no-bg) and rendered overlays
OVERLAY_BASE_DIR = os.path.join(OVERLAY_DIR, 'base')  # uploaded background pictures
MAX_OVERLAY_UPLOAD_BYTES = 25 * 1024 * 1024
onlineusers = set()  # GLOBAL FIXED
socket_users = {}  # sid -> {'user_id': str, 'username': str}, verified at connect
jumpscare_overlay_clients = set()


def normalize_email(value):
    if not isinstance(value, str):
        return None

    email = value.strip()
    if len(email) > 254 or email.count('@') != 1:
        return None

    local, domain = email.split('@')
    local_atom = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
    if (
        len(local) > 64
        or not re.fullmatch(rf"{local_atom}(?:\.{local_atom})*", local)
        or not domain
    ):
        return None

    domain_label = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    if not all(re.fullmatch(domain_label, label) for label in domain.split('.')):
        return None
    if '.' not in domain:
        return None

    return email.lower()


def serialize_user(user):
    registered_at = user.get('registered_at')
    timeout_until = active_chat_timeout_until(user)
    role = get_user_role(user)
    permission_document = colpermissions.find_one({'rank_id': role['_id']}) if role else None
    capabilities = permission_document.get('capabilities', {}) if isinstance(permission_document, dict) else {}
    permissions_valid = role_permissions(user) is not None
    return {
        'username': user.get('username', ''),
        'rank': role.get('rank', 'User') if role else 'User',
        'rank_id': str(role['_id']) if role else None,
        'staff': role.get('staff') if role and isinstance(role.get('staff'), bool) else None,
        'rank_immutable': not permissions_valid or capabilities.get('rank_immutable') is not False,
        'points': user.get('points', 0),
        'banned': user.get('banned', False),
        'chat_timeout_until': timeout_until.isoformat() if timeout_until else None,
        'registered_at': registered_at.isoformat() if hasattr(registered_at, 'isoformat') else registered_at,
        'message_count': colchat.count_documents({'user': user.get('username', '')}),
    }


def serialize_badge(badge):
    if not isinstance(badge, dict) or not isinstance(badge.get('file'), str):
        return None
    return {
        'asset_id': str(badge['_id']),
        'name': badge.get('name', ''),
        'file': badge['file'],
        'url': f"/img/badges/{badge['file']}",
    }


def user_badges(user):
    badge_ids = user.get('badges', [])
    if not isinstance(badge_ids, list):
        return []
    result = []
    for badge_id in badge_ids:
        try:
            badge_oid = badge_id if isinstance(badge_id, ObjectId) else ObjectId(str(badge_id))
        except Exception:
            continue
        badge = colbadges.find_one({'_id': badge_oid})
        serialized = serialize_badge(badge)
        if serialized:
            result.append(serialized)
    return result


def serialize_user_profile(user):
    profile = serialize_user(user)
    profile.update({
        'email': user.get('email') if isinstance(user.get('email'), str) else None,
        'badges': user_badges(user),
        'visible_badge_id': (
            str(user['visible_badge_id'])
            if user.get('visible_badge_id') is not None
            else None
        ),
        'test_account': user.get('test_account') is True,
    })
    return profile


def active_chat_timeout_until(user, now=None):
    timeout_until = user.get('chat_timeout_until')
    if not isinstance(timeout_until, datetime):
        return None
    if timeout_until.tzinfo is None:
        timeout_until = timeout_until.replace(tzinfo=timezone.utc)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    return timeout_until if timeout_until > current_time else None


# Pre-load chat history on startup
def require_login(handler):
    @wraps(handler)
    def wrapped(*args, **kwargs):
        user_id = session.get('user_id')
        if not user_id:
            return jsonify({'message': 'Login required'}), 401
        try:
            user = colusers.find_one({'_id': ObjectId(user_id)})
        except Exception:
            user = None
        if not user:
            session.clear()
            return jsonify({'message': 'Login required'}), 401
        return handler(*args, **kwargs)
    return wrapped


def get_admin_user(capability='admin_console'):
    admin_id = session.get('admin_user_id')
    if not admin_id:
        return None
    try:
        user = colusers.find_one({'_id': ObjectId(admin_id)})
        return user if has_permission(user, capability) else None
    except Exception:
        return None


def get_session_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    try:
        return colusers.find_one({'_id': ObjectId(user_id)})
    except Exception:
        return None


def get_moderation_user():
    user = get_session_user()
    return user if has_permission(user, 'panel_access') else None


_achievement_check_hook = None  # set by registerroutes: callable(user_id)


def queue_achievement_check(user_id):
    if _achievement_check_hook and user_id is not None:
        try:
            _achievement_check_hook(user_id)
        except Exception:
            logger.exception('Could not queue achievement check')


def emit_points_changed(socketio, user):
    if not socketio or not user:
        return

    user_id = str(user['_id'])
    for sid, identity in tuple(socket_users.items()):
        if identity.get('user_id') == user_id:
            socketio.emit('points_changed', {'updated': True}, to=sid)
    queue_achievement_check(user['_id'])


def normalize_request_id(value):
    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError):
        return None


def _encode_backfill_id(value):
    encoded = base64.urlsafe_b64encode(
        BSON.encode({'value': value}),
    ).decode('ascii').rstrip('=')
    return f'bson1.{encoded}'


def _decode_backfill_id(value):
    if not isinstance(value, str) or not value:
        raise ValueError('The archive action ID is invalid')
    if not value.startswith('bson1.'):
        if ObjectId.is_valid(value):
            return ObjectId(value)
        return value

    encoded = value[6:]
    if not encoded or len(encoded) > 2048:
        raise ValueError('The archive action ID is invalid')
    try:
        payload = base64.b64decode(
            encoded + '=' * (-len(encoded) % 4),
            altchars=b'-_',
            validate=True,
        )
        document = BSON(payload).decode()
    except Exception as error:
        raise ValueError('The archive action ID is invalid') from error
    if set(document) != {'value'}:
        raise ValueError('The archive action ID is invalid')
    return document['value']


def _historical_meme_text(action, position, kind):
    keys = [f'{position}text', f'{position}_text']
    if kind == 'normalmeme':
        keys.append(f'{position}_text_normalmeme')
    return next(
        (
            action[key]
            for key in keys
            if isinstance(action.get(key), str) and action[key]
        ),
        '',
    )


IMAGEMEME_TEMPLATE_IMAGE = '/img/meme/imagememe/imagememe-template-placeholder.png'


def _render_imagememe_archive_from(sources, toptext, bottomtext):
    """Render an Image Meme on the server from the first usable source.

    Returns ``(bytes, 'png' | 'gif', used_fallback)``; animated sources give a GIF.
    """
    tried = []
    for source in list(sources) + [IMAGEMEME_TEMPLATE_IMAGE]:
        if not isinstance(source, str) or not source or source in tried:
            continue
        tried.append(source)
        try:
            content, _, _ = read_historical_imagememe_source(source, PUBLIC_DIR)
            rendered, extension = render_imagememe_archive(content, toptext, bottomtext)
        except (ImageMemeDownloadError, ValueError):
            continue
        return rendered, extension, len(tried) > 1
    raise ValueError('The Image Meme could not be rendered')


def _archive_extension_for_record(record):
    filename = record.get('filename') if record else None
    return 'gif' if isinstance(filename, str) and filename.endswith('.gif') else 'png'


def _facememe_requires_visible_text(action):
    return any(
        _historical_meme_text(action, position, 'facemememe').strip()
        for position in ('top', 'bottom')
    )


def _facememe_archive_encoder(action):
    require_visible_text = _facememe_requires_visible_text(action)
    return lambda content: encode_facememe_archive(
        content,
        require_visible_text=require_visible_text,
    )


def _historical_archive_id(kind, action):
    request_id = normalize_request_id(action.get('request_id'))
    user_id = action.get('user_id')
    if request_id and user_id:
        if kind == 'normalmeme':
            return imagememe_archive_id(user_id, request_id)
        return facememe_archive_id(user_id, request_id)
    return hashlib.sha256(
        f'historical:{kind}:{action["_id"]}'.encode('utf-8')
    ).hexdigest()


def _historical_imagememe_source_id(action):
    source_id = action.get('_id')
    if isinstance(source_id, ObjectId):
        return str(source_id)
    if isinstance(source_id, int) and not isinstance(source_id, bool):
        return str(source_id)
    if isinstance(source_id, str) and re.fullmatch(r'[A-Za-z0-9_-]+', source_id):
        return source_id
    return hashlib.sha256(BSON.encode({'value': source_id})).hexdigest()


def imagememe_base_names(action):
    source_id = _historical_imagememe_source_id(action)
    request_id = normalize_request_id(action.get('request_id'))
    request_hex = (
        uuid.UUID(request_id).hex if request_id else
        uuid.uuid5(uuid.NAMESPACE_URL, f'ats-historical-normalmeme:{action["_id"]}').hex
    )
    names = {
        f'{stem}.{extension}'
        for stem in (source_id, request_hex)
        for extension in ('jpg', 'png', 'gif', 'webp', 'bmp', 'avif', 'svg')
    }
    for field in ('image', 'normalmeme_archive_image'):
        value = action.get(field)
        if not isinstance(value, str) or value.startswith('data:'):
            continue
        path = urllib.parse.unquote(urllib.parse.urlsplit(value).path).lstrip('/')
        if path.startswith('static/'):
            path = path[len('static/'):]
        path = normalize_imagememe_public_path(path)
        prefix = 'img/meme/imagememe/base/'
        if path.startswith(prefix):
            name = path[len(prefix):]
            if re.fullmatch(r'[A-Za-z0-9_-]+\.(?:jpg|png|gif|webp|bmp|avif|svg)', name, re.IGNORECASE):
                names.add(name)
    return names


def _imagememe_archive_filename(action):
    timestamp = action.get('timestamp')
    if not isinstance(timestamp, datetime):
        raise ValueError('A valid meme timestamp is required')
    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
    return f'{timestamp.isoformat(timespec="milliseconds").replace(":", "_")}.png'


def _timestamped_meme_archive_filename(action, kind, archive_dir, record=None, suffix='', expected_content=None, extension='png'):
    timestamp = _imagememe_archive_filename(action)[:-4]
    action_id = action['_id']
    if isinstance(action_id, ObjectId):
        source_id = f'o{action_id}'
    else:
        source_id = f'h{hashlib.sha256(BSON.encode({"value": action_id})).hexdigest()}'
    base_filename = f'{timestamp}_{source_id}{suffix}.{extension}'
    owner = colmemearchives.find_one({
        'filename': base_filename,
        'kind': kind,
    })
    record_matches = (
        record
        and record.get('filename') == base_filename
        and record.get('source_action_id') in (None, action_id)
    )
    path_occupied = os.path.lexists(os.path.join(archive_dir, base_filename))
    owner_matches = owner and owner.get('source_action_id') in (None, action_id)
    invalid_existing = False
    content_matches = False
    if path_occupied:
        encoder = (
            encode_facememe_archive
            if kind == 'facememe_transparent'
            else encode_imagememe_archive
        )
        try:
            existing_content = _read_backfill_archive(os.path.join(archive_dir, base_filename), encoder)
            content_matches = expected_content is not None and existing_content == expected_content
        except InvalidArchiveImageError:
            invalid_existing = True
    if invalid_existing or (owner and not owner_matches) or (
        path_occupied and not record_matches and not owner_matches and not content_matches
    ):
        raise ValueError('A timestamp archive filename is already in use')
    return base_filename


def _migrate_archive_filename(record, filename):
    if record and record.get('filename') != filename:
        result = colmemearchives.update_one(
            {'_id': record['_id']},
            {'$set': {'filename': filename}},
        )
        if not result.matched_count:
            raise ValueError('The existing meme archive record could not be updated')
        record['filename'] = filename


def _read_or_migrate_archive(path, candidate_paths, encoder, store):
    image = _read_valid_archive(path, encoder)
    if image is not None:
        return image, False
    for candidate_path in dict.fromkeys(candidate_paths):
        if candidate_path == path:
            continue
        image = _read_valid_archive(candidate_path, encoder)
        if image is None:
            continue
        return image, store(image)
    return None, False


def _archive_failure_detail(error):
    if isinstance(error, ValueError):
        detail = str(error)
        if detail and not re.search(r'[A-Za-z]:[\\/]|/(?:[A-Za-z0-9_.-]+/){2,}', detail):
            return detail[:200]
        return 'The archive image or record is invalid'
    if isinstance(error, FileExistsError):
        return 'An archive filename is already in use'
    if isinstance(error, OSError):
        return 'An archive file could not be read or written'
    return f'An archive operation failed ({type(error).__name__})'


def _archive_record_path(archive_dir, filename):
    if not isinstance(filename, str) or not re.fullmatch(
        r'(?:[0-9a-f]{64}(?:_face)?|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}_[0-9]{2}_[0-9]{2}(?:\.[0-9]{1,6})?(?:[+-][0-9]{2}_[0-9]{2})?(?:_[A-Za-z0-9_-]+)?(?:_face)?)\.(?:png|gif)',
        filename,
    ):
        raise ValueError('An existing meme archive has an invalid filename')
    return os.path.join(archive_dir, filename)


class InvalidArchiveImageError(ValueError):
    pass


def _read_valid_archive(path, encoder):
    try:
        return _read_backfill_archive(path, encoder)
    except InvalidArchiveImageError:
        return None


def _read_backfill_archive(path, encoder):
    if not os.path.lexists(path):
        return None
    if os.path.islink(path) or not os.path.isfile(path):
        raise ValueError('An existing archive file is not a regular file')
    try:
        with open(path, 'rb') as archive_file:
            content = archive_file.read(8 * 1024 * 1024 + 1)
    except OSError as error:
        raise ValueError('An existing archive file could not be read') from error
    try:
        return encoder(content)
    except ValueError as error:
        raise InvalidArchiveImageError(str(error)) from error


def _set_imagememe_archive_filename(record, filename):
    if record and record.get('filename') != filename:
        result = colmemearchives.update_one(
            {'_id': record['_id']},
            {'$set': {'filename': filename}},
        )
        if not result.matched_count:
            raise ValueError('The existing Image Meme archive record could not be updated')
        record['filename'] = filename


def _imagememe_archive_image_for_action(action, archive_id, record, filename):
    archive_path = os.path.join(IMAGEMEME_ARCHIVE_DIR, filename)
    existing_image = _read_valid_archive(archive_path, encode_imagememe_archive)
    if record and record.get('filename') == filename:
        return existing_image

    previous_filename = record.get('filename') if record else None
    legacy_filename = f'{archive_id}.png'
    candidates = []
    if previous_filename:
        _archive_record_path(IMAGEMEME_ARCHIVE_DIR, previous_filename)
        candidates.append(previous_filename)
    if legacy_filename not in candidates and legacy_filename != filename:
        candidates.append(legacy_filename)

    for candidate in candidates:
        if os.path.splitext(candidate)[1] != os.path.splitext(filename)[1]:
            continue
        previous_image = _read_valid_archive(
            os.path.join(IMAGEMEME_ARCHIVE_DIR, candidate),
            encode_imagememe_archive,
        )
        if previous_image is None:
            continue
        if existing_image is not None and existing_image != previous_image:
            raise ValueError('An existing Image Meme archive filename is already in use')
        if existing_image is None:
            store_imagememe_archive_image(
                previous_image,
                archive_id,
                IMAGEMEME_ARCHIVE_DIR,
                filename=filename,
            )
            existing_image = previous_image
        _set_imagememe_archive_filename(record, filename)
        return existing_image

    if existing_image is not None:
        _set_imagememe_archive_filename(record, filename)
    return existing_image


def _find_backfill_archive_record(action, kind, archive_id):
    record = colmemearchives.find_one({
        'source_action_id': action['_id'],
        'kind': kind,
    })
    if record is None:
        record = colmemearchives.find_one({'_id': archive_id})
    if record is None:
        return None, archive_id
    existing_id = record.get('archive_id') or record.get('_id')
    if (
        not isinstance(existing_id, str)
        or not re.fullmatch(r'[0-9a-f]{64}', existing_id)
        or record.get('source_action_id') not in (None, action['_id'])
    ):
        raise ValueError('An existing archive record has a conflicting identity')
    return record, existing_id


def _ensure_backfill_archive_records(records):
    identity_fields = (
        '_id',
        'archive_id',
        'name',
        'kind',
        'user_id',
        'source_request_id',
        'source_action_id',
        'filename',
        'related_archive_id',
    )
    for record in records:
        existing = colmemearchives.find_one({'_id': record['_id']})
        if existing is None:
            existing = colmemearchives.find_one({
                'source_action_id': record['source_action_id'],
                'kind': record['kind'],
            })
        if existing is not None:
            if any(
                existing.get(field) != record[field]
                for field in identity_fields
                if field in record
            ):
                raise ValueError('An existing archive record has a conflicting identity')
            continue
        try:
            colmemearchives.insert_one(record)
        except DuplicateKeyError:
            existing = colmemearchives.find_one({'_id': record['_id']})
            if existing is None:
                existing = colmemearchives.find_one({
                    'source_action_id': record['source_action_id'],
                    'kind': record['kind'],
                })
            if existing is None or any(
                existing.get(field) != record[field]
                for field in identity_fields
                if field in record
            ):
                raise ValueError('An existing archive record has a conflicting identity')


def _clear_pending_point_operation(user_id, request_id):
    colusers.update_one(
        {'_id': user_id, 'pending_point_operation': request_id},
        {'$unset': {'pending_point_operation': ''}},
    )


def find_role(rank_name):
    if not isinstance(rank_name, str):
        return None
    return next(
        (
            role for role in colranks.find({}, {'rank': 1, 'color': 1, 'staff': 1})
            if isinstance(role.get('rank'), str) and role['rank'].casefold() == rank_name.casefold()
        ),
        None,
    )


def get_rank_role_maps():
    roles = list(colranks.find({}, {'rank': 1, 'color': 1, 'staff': 1}))
    return (
        {role['_id']: role for role in roles if isinstance(role.get('_id'), ObjectId)},
        {
            role['rank'].casefold(): role
            for role in roles
            if isinstance(role.get('rank'), str)
        },
    )


def get_user_role(account, roles_by_id=None, roles_by_name=None):
    if not isinstance(account, dict):
        return None
    rank_id = account.get('rank_id')
    if isinstance(rank_id, str) and ObjectId.is_valid(rank_id):
        rank_id = ObjectId(rank_id)
    if isinstance(rank_id, ObjectId):
        role = (
            roles_by_id.get(rank_id)
            if roles_by_id is not None
            else colranks.find_one({'_id': rank_id})
        )
        if role:
            return role
    legacy_rank = account.get('rank')
    if isinstance(legacy_rank, str) and roles_by_name is not None:
        return roles_by_name.get(legacy_rank.casefold())
    return find_role(legacy_rank) if isinstance(legacy_rank, str) else None


def get_user_rank(account, default='User', roles_by_id=None, roles_by_name=None):
    role = get_user_role(account, roles_by_id, roles_by_name)
    return role.get('rank', default) if role else default


def migrate_user_rank_references():
    roles = list(colranks.find({}, {'rank': 1}))
    roles_by_name = {}
    for role in roles:
        name = role.get('rank')
        if isinstance(name, str):
            roles_by_name.setdefault(name.casefold(), []).append(role)
    default_roles = roles_by_name.get('user', [])
    users = colusers.find({
        '$or': [
            {'rank': {'$exists': True}},
            {'rank_id': {'$exists': False}},
        ],
    })
    migrated = 0
    unresolved = 0
    for user in users:
        rank_id = user.get('rank_id')
        if isinstance(rank_id, str) and ObjectId.is_valid(rank_id):
            rank_id = ObjectId(rank_id)
        role = (
            colranks.find_one({'_id': rank_id})
            if isinstance(rank_id, ObjectId)
            else None
        )
        if not role:
            legacy_rank = user.get('rank')
            candidates = (
                roles_by_name.get(legacy_rank.casefold(), [])
                if isinstance(legacy_rank, str)
                else default_roles if 'rank_id' not in user else []
            )
            if len(candidates) == 1:
                role = candidates[0]
        if not role or not isinstance(role.get('_id'), ObjectId):
            unresolved += 1
            logger.error(
                "Could not migrate user rank reference for account %s",
                user.get('_id'),
            )
            continue
        update = {'$set': {'rank_id': role['_id']}}
        if 'rank' in user:
            update['$unset'] = {'rank': ''}
        result = colusers.update_one({'_id': user['_id']}, update)
        if result.matched_count != 1:
            raise RuntimeError(
                f"Could not migrate rank reference for account {user.get('_id')}"
            )
        migrated += 1
    if unresolved:
        raise RuntimeError(
            f"Could not resolve rank references for {unresolved} user account(s)"
        )
    logger.info("Migrated rank references for %s user account(s)", migrated)


def validated_role_capabilities(role, document):
    capabilities = document.get('capabilities') if isinstance(document, dict) else None
    if not isinstance(capabilities, dict) or not isinstance(role.get('staff'), bool):
        return None
    boolean_capabilities = (
        'view_ranks', 'panel_access', 'admin_console', 'inspect_users',
        'manage_timeouts', 'timeout_non_staff', 'manage_ranks',
        'assign_non_staff_rank', 'assign_special_rank', 'edit_non_staff_rank', 'edit_self',
        'rank_immutable', 'adjust_points', 'reset_password', 'stream_control',
    )
    if any(not isinstance(capabilities.get(name), bool) for name in boolean_capabilities):
        return None
    for name in ('timeout_staff_role_ids', 'edit_staff_role_ids'):
        values = capabilities.get(name)
        if not isinstance(values, list) or any(not isinstance(value, ObjectId) for value in values):
            return None
    free_actions = capabilities.get('free_actions')
    discount = capabilities.get('discount_percent')
    if (
        not isinstance(free_actions, list)
        or any(not isinstance(action, str) or action not in ACTION_COSTS for action in free_actions)
        or isinstance(discount, bool)
        or not isinstance(discount, int)
        or discount < 0
        or discount > 100
    ):
        return None
    return capabilities


def role_permissions(account):
    role = get_user_role(account)
    if not role or not isinstance(role.get('_id'), ObjectId):
        return None
    document = colpermissions.find_one({'rank_id': role['_id']})
    capabilities = validated_role_capabilities(role, document)
    if capabilities is None:
        return None
    return {
        'rank_id': str(role['_id']),
        'staff': role.get('staff') is True,
        'capabilities': capabilities,
    }


def has_permission(account, capability):
    profile = role_permissions(account)
    capabilities = profile.get('capabilities') if profile else None
    return isinstance(capabilities, dict) and capabilities.get(capability) is True


def permitted_role_ids(account, capability):
    profile = role_permissions(account)
    values = profile.get('capabilities', {}).get(capability) if profile else None
    if not isinstance(values, list) or any(not isinstance(value, ObjectId) for value in values):
        return set()
    return {str(value) for value in values}


def validate_price(value, label):
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < -1
        or value > MAX_POINT_PRICE
    ):
        raise ValueError(f'{label} must be -1 or a whole number from 0 to {MAX_POINT_PRICE}')
    return value


def validate_price_map(value, label, allow_filename=False):
    if not isinstance(value, dict):
        raise ValueError(f'{label} must be an object')
    normalized = {}
    for raw_key, price in value.items():
        if (
            not isinstance(raw_key, str)
            or not raw_key.strip()
            or len(raw_key.strip()) > (120 if allow_filename else 80)
            or '$' in raw_key
            or ('.' in raw_key and not allow_filename)
            or (allow_filename and os.path.basename(raw_key) != raw_key)
            or any(ord(character) < 32 for character in raw_key)
        ):
            raise ValueError(f'{label} names must be 1 to 80 characters and cannot contain "." or "$"')
        key = raw_key.strip()
        if key in normalized:
            raise ValueError(f'{label} contains a duplicate name: {key}')
        normalized[key] = validate_price(price, f'{label} price for "{key}"')
    return normalized


def validate_play_price(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_POINT_PRICE:
        raise ValueError(f'{label} must be a whole number from 0 to {MAX_POINT_PRICE}')
    return value


def validate_percentage(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        raise ValueError(f'{label} must be a whole number from 0 to 100')
    return value


def validate_play_price_map(value, label, allow_filename=False):
    if not isinstance(value, dict):
        raise ValueError(f'{label} must be an object')
    normalized = {}
    for raw_key, price in value.items():
        if (
            not isinstance(raw_key, str)
            or not raw_key.strip()
            or len(raw_key.strip()) > (120 if allow_filename else 80)
            or '$' in raw_key
            or ('.' in raw_key and not allow_filename)
            or (allow_filename and os.path.basename(raw_key) != raw_key)
            or any(ord(character) < 32 for character in raw_key)
        ):
            raise ValueError(f'{label} names must be 1 to 80 characters and cannot contain "." or "$"')
        key = raw_key.strip()
        if key in normalized:
            raise ValueError(f'{label} contains a duplicate name: {key}')
        normalized[key] = validate_play_price(price, f'{label} price for "{key}"')
    return normalized


def normalize_jumpscare_seconds(value, maximum):
    """Seconds from 0 to maximum with at most one decimal place; whole values stay integers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    tenths = round(value * 10)
    if abs(value * 10 - tenths) > 1e-9 or not 0 <= tenths <= maximum * 10:
        return None
    return tenths // 10 if tenths % 10 == 0 else tenths / 10


def normalize_jumpscare_hold(value):
    return normalize_jumpscare_seconds(value, 60)


def normalize_jumpscare_fade(value):
    return normalize_jumpscare_seconds(value, 30)


def validate_point_pricing(value):
    if not isinstance(value, dict):
        raise ValueError('Pricing must be an object')
    required_sections = {'send_your_chaos', 'catalog', 'proposal_rewards'}
    if not required_sections.issubset(value) or set(value) - required_sections - {'asset_limits', 'obs_rewards', 'archive'}:
        raise ValueError('Pricing must include Annoy the Streamer, catalog, and proposal reward settings')

    chaos = value['send_your_chaos']
    if not isinstance(chaos, dict) or set(chaos) != set(ACTION_COSTS):
        raise ValueError('Pricing must include all four Annoy the Streamer actions')
    normalized_chaos = {
        action: validate_price(chaos[action], f'{action} price')
        for action in ACTION_COSTS
    }
    archive = value.get('archive', DEFAULT_POINT_PRICING['archive'])
    if not isinstance(archive, dict) or set(archive) != set(DEFAULT_POINT_PRICING['archive']):
        raise ValueError('Archive pricing must include all four access and download prices')
    normalized_archive = {
        key: validate_price(price, f'Archive {key} price')
        for key, price in archive.items()
    }

    catalog = copy.deepcopy(value['catalog'])
    if not isinstance(catalog, dict):
        raise ValueError('Catalog pricing must include emoji, sound, and theme')
    catalog.setdefault(
        'running_meme',
        copy.deepcopy(DEFAULT_POINT_PRICING['catalog']['running_meme']),
    )
    catalog.setdefault(
        'button',
        copy.deepcopy(DEFAULT_POINT_PRICING['catalog']['button']),
    )
    if set(catalog) != {'emoji', 'sound', 'theme', 'running_meme', 'button'}:
        raise ValueError('Catalog pricing must include emoji, sound, theme, running meme, and Button')
    normalized_catalog = {}
    for asset_type, asset_prices in catalog.items():
        if asset_type == 'button':
            if not isinstance(asset_prices, dict) or set(asset_prices) != {'press'}:
                raise ValueError('Button pricing must include a press price')
            normalized_catalog[asset_type] = {
                'press': validate_price(asset_prices['press'], 'Button press price'),
            }
            continue
        if asset_type == 'running_meme':
            required_fields = {
                'purchase_default',
                'purchase_items',
                'use_default',
                'use_items',
                'random',
            }
            if (
                not isinstance(asset_prices, dict)
                or set(asset_prices) != required_fields
                or not isinstance(asset_prices['random'], dict)
                or not {'purchase', 'use'}.issubset(asset_prices['random'])
                or set(asset_prices['random']) - {
                    'purchase', 'use', 'discount_percent', 'favorite_discount_percent',
                }
            ):
                raise ValueError('Running-meme pricing settings are invalid')
            purchase_items = validate_price_map(
                asset_prices['purchase_items'],
                'Running-meme purchase exception',
            )
            use_items = validate_play_price_map(
                asset_prices['use_items'],
                'Running-meme use exception',
            )
            if any(not re.fullmatch(r'[0-9a-fA-F]{24}', key) for key in (*purchase_items, *use_items)):
                raise ValueError('Running-meme price exceptions must use stable item IDs')
            random_purchase = validate_price(
                asset_prices['random']['purchase'],
                'Random running-meme purchase price',
            )
            if random_purchase != -1:
                raise ValueError('Random must not be purchasable')
            normalized_catalog[asset_type] = {
                'purchase_default': validate_price(
                    asset_prices['purchase_default'],
                    'Running-meme default purchase price',
                ),
                'purchase_items': purchase_items,
                'use_default': validate_play_price(
                    asset_prices['use_default'],
                    'Running-meme default use price',
                ),
                'use_items': use_items,
                'random': {
                    'purchase': -1,
                    'use': validate_play_price(
                        asset_prices['random']['use'],
                        'Random running-meme use price',
                    ),
                    'discount_percent': validate_percentage(
                        asset_prices['random'].get('discount_percent', 20),
                        'Random running-meme discount',
                    ),
                    'favorite_discount_percent': validate_percentage(
                        asset_prices['random'].get('favorite_discount_percent', 10),
                        'Random Favorite running-meme discount',
                    ),
                },
            }
            continue
        required_fields = {'default', 'categories', 'items'}
        optional_fields = {'play_default', 'play_items'} if asset_type == 'sound' else set()
        if (
            not isinstance(asset_prices, dict)
            or not required_fields.issubset(asset_prices)
            or set(asset_prices) - required_fields - optional_fields
        ):
            raise ValueError(f'{asset_type} pricing must include default, categories, and items')
        normalized_catalog[asset_type] = {
            'default': validate_price(asset_prices['default'], f'{asset_type} default price'),
            'categories': validate_price_map(
                asset_prices['categories'],
                f'{asset_type} category',
            ),
            'items': validate_price_map(
                asset_prices['items'],
                f'{asset_type} item',
                allow_filename=asset_type == 'sound',
            ),
        }
        if asset_type == 'sound':
            normalized_catalog[asset_type].update({
                'play_default': validate_play_price(
                    asset_prices.get('play_default', 10),
                    'Soundboard default play price',
                ),
                'play_items': validate_play_price_map(
                    asset_prices.get('play_items', {}),
                    'Soundboard play exception',
                    allow_filename=True,
                ),
            })

    proposals = value['proposal_rewards']
    if not isinstance(proposals, dict) or set(proposals) != {'sound', 'emoji'}:
        raise ValueError('Proposal rewards must include sound and emoji')
    normalized_proposals = {}
    for proposal_type, rewards in proposals.items():
        if (
            not isinstance(rewards, dict)
            or not {'default', 'items'}.issubset(rewards)
            or set(rewards) - {'default', 'exclusive', 'items'}
        ):
            raise ValueError(f'{proposal_type} proposal prices must include default, exclusive, and items')
        normalized_proposals[proposal_type] = {
            'default': validate_price(rewards['default'], f'{proposal_type} proposal reward'),
            'exclusive': validate_price(
                rewards.get('exclusive', DEFAULT_POINT_PRICING['proposal_rewards'][proposal_type]['exclusive']),
                f'{proposal_type} exclusive submission price',
            ),
            'items': validate_price_map(
                rewards['items'],
                f'{proposal_type} proposal item',
            ),
        }

    limits = value.get('asset_limits', DEFAULT_POINT_PRICING['asset_limits'])
    if not isinstance(limits, dict) or set(limits) != {'emoji', 'sound'}:
        raise ValueError('Asset limits must include emoji and sound')
    normalized_limits = {}
    for asset_type, fields in {
        'emoji': ('max_px', 'max_px_admin'),
        'sound': ('max_length', 'max_length_admin'),
    }.items():
        values = limits[asset_type]
        if not isinstance(values, dict) or set(values) != set(fields):
            raise ValueError(f'{asset_type} upload limits are invalid')
        maximum = 8192 if asset_type == 'emoji' else 180
        normalized_limits[asset_type] = {}
        for field in fields:
            limit = values[field]
            if isinstance(limit, bool) or not isinstance(limit, int) or not 0 < limit <= maximum:
                raise ValueError(f'{asset_type} {field} must be a positive whole number no greater than {maximum}')
            normalized_limits[asset_type][field] = limit

    obs_rewards = copy.deepcopy(
        value.get('obs_rewards', DEFAULT_POINT_PRICING['obs_rewards']),
    )
    if isinstance(obs_rewards, dict) and isinstance(obs_rewards.get('prices'), dict):
        obs_rewards.setdefault(
            'camera_effect_durations',
            dict.fromkeys(OBS_DURATION_CATEGORIES.values(), obs_rewards.get('duration_seconds')),
        )
        price_defaults = {
            'camera_filter_preset': 'camera_filter',
            'camera_filter_custom': 'camera_filter',
            'jumpscare_preset': 'jumpscare',
            'jumpscare_custom': 'jumpscare',
            'video_show_all': 'video_show',
            'video_hide_all': 'video_hide',
        }
        for field, legacy_field in price_defaults.items():
            obs_rewards['prices'].setdefault(
                field,
                obs_rewards['prices'].get(
                    legacy_field,
                    DEFAULT_POINT_PRICING['obs_rewards']['prices'][field],
                ),
            )
        obs_rewards.setdefault('jumpscare_use_items', {})
        obs_rewards.setdefault(
            'mic_effect_durations',
            dict(DEFAULT_POINT_PRICING['obs_rewards']['mic_effect_durations']),
        )
        for legacy_field in ('mic_filter', 'mic_off'):
            obs_rewards['prices'].pop(legacy_field, None)
        for field in ('mic_filter_preset', 'mic_filter_custom', 'mic_power'):
            obs_rewards['prices'].setdefault(
                field, DEFAULT_POINT_PRICING['obs_rewards']['prices'][field],
            )
        for axis in ('x', 'y'):
            obs_rewards.setdefault(
                f'minimum_{axis}_ratio',
                DEFAULT_POINT_PRICING['obs_rewards'][f'minimum_{axis}_ratio'],
            )
            obs_rewards.setdefault(
                f'maximum_{axis}_ratio',
                DEFAULT_POINT_PRICING['obs_rewards'][f'maximum_{axis}_ratio'],
            )
    reward_types = (
        'resize',
        'flip_horizontal',
        'flip_vertical',
        'rotate',
        'camera_off',
        'camera_filter',
        'camera_filter_preset',
        'camera_filter_custom',
        'jumpscare',
        'jumpscare_preset',
        'jumpscare_custom',
        'video_show',
        'video_hide',
        'video_show_all',
        'video_hide_all',
        'mic_filter_preset',
        'mic_filter_custom',
        'mic_power',
    )
    if (
        not isinstance(obs_rewards, dict)
        or set(obs_rewards) != {
            'prices',
            'duration_seconds',
            'camera_effect_durations',
            'mic_effect_durations',
            'minimum_x_ratio',
            'maximum_x_ratio',
            'minimum_y_ratio',
            'maximum_y_ratio',
            'jumpscare_hold_seconds',
            'jumpscare_fade_seconds',
            'jumpscare_use_items',
        }
        or not isinstance(obs_rewards.get('prices'), dict)
        or set(obs_rewards['prices']) != set(reward_types)
    ):
        raise ValueError('OBS reward settings are invalid')
    normalized_obs_prices = {
        reward_type: validate_price(
            obs_rewards['prices'][reward_type],
            f'OBS {reward_type} price',
        )
        for reward_type in reward_types
    }
    duration = obs_rewards['duration_seconds']
    if isinstance(duration, bool) or not isinstance(duration, int) or not 1 <= duration <= 86_400:
        raise ValueError('OBS reward duration must be from 1 to 86,400 seconds')
    durations = obs_rewards['camera_effect_durations']
    if not isinstance(durations, dict) or set(durations) != set(OBS_DURATION_CATEGORIES.values()):
        raise ValueError('Camera effect durations are invalid')
    for category, seconds in durations.items():
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, int)
            or not (seconds == -1 or 1 <= seconds <= 86_400)
        ):
            raise ValueError(f'Camera {category} duration must be -1 or 1 to 86,400 seconds')
    mic_durations = obs_rewards['mic_effect_durations']
    if not isinstance(mic_durations, dict) or set(mic_durations) != set(MIC_DURATION_KINDS):
        raise ValueError('Microphone effect durations are invalid')
    for category, seconds in mic_durations.items():
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, int)
            or not (seconds == -1 or 1 <= seconds <= 86_400)
        ):
            raise ValueError(f'Microphone {category} duration must be -1 or 1 to 86,400 seconds')
    ratios = {}
    for axis in ('x', 'y'):
        minimum_ratio = obs_rewards[f'minimum_{axis}_ratio']
        maximum_ratio = obs_rewards[f'maximum_{axis}_ratio']
        if (
            isinstance(minimum_ratio, bool)
            or not isinstance(minimum_ratio, (int, float))
            or not math.isfinite(minimum_ratio)
            or isinstance(maximum_ratio, bool)
            or not isinstance(maximum_ratio, (int, float))
            or not math.isfinite(maximum_ratio)
            or not 0.5 <= minimum_ratio <= maximum_ratio <= 5
        ):
            raise ValueError(
                f'OBS {axis.upper()} ratios must be between 0.5 and 5, '
                'with minimum no greater than maximum',
            )
        ratios[f'minimum_{axis}_ratio'] = float(minimum_ratio)
        ratios[f'maximum_{axis}_ratio'] = float(maximum_ratio)
    jumpscare_hold_seconds = obs_rewards['jumpscare_hold_seconds']
    jumpscare_fade_seconds = obs_rewards['jumpscare_fade_seconds']
    if (
        normalize_jumpscare_hold(jumpscare_hold_seconds) is None
        or normalize_jumpscare_fade(jumpscare_fade_seconds) is None
    ):
        raise ValueError(
            'Jumpscare hold must be 0-60 seconds and fade must be 0-30 seconds, with at most one decimal',
        )
    jumpscare_hold_seconds = normalize_jumpscare_hold(jumpscare_hold_seconds)
    jumpscare_fade_seconds = normalize_jumpscare_fade(jumpscare_fade_seconds)
    jumpscare_use_items = validate_play_price_map(
        obs_rewards['jumpscare_use_items'],
        'Jumpscare use price',
        allow_filename=True,
    )

    return {
        'send_your_chaos': normalized_chaos,
        'archive': normalized_archive,
        'catalog': normalized_catalog,
        'proposal_rewards': normalized_proposals,
        'asset_limits': normalized_limits,
        'obs_rewards': {
            'prices': normalized_obs_prices,
            'duration_seconds': duration,
            'camera_effect_durations': durations,
            'mic_effect_durations': mic_durations,
            **ratios,
            'jumpscare_hold_seconds': jumpscare_hold_seconds,
            'jumpscare_fade_seconds': jumpscare_fade_seconds,
            'jumpscare_use_items': jumpscare_use_items,
        },
    }


def validate_obs_ratio_limits(settings, pricing):
    limits = {}
    for axis in ('x', 'y'):
        minimum_field = f'minimum_{axis}_ratio'
        maximum_field = f'maximum_{axis}_ratio'
        minimum = settings.get(minimum_field, pricing[minimum_field])
        maximum = settings.get(maximum_field, pricing[maximum_field])
        maximum_limit = 8 if axis == 'x' else 5
        if (
            isinstance(minimum, bool)
            or not isinstance(minimum, (int, float))
            or not math.isfinite(minimum)
            or isinstance(maximum, bool)
            or not isinstance(maximum, (int, float))
            or not math.isfinite(maximum)
            or not 0.5 <= minimum <= maximum <= maximum_limit
        ):
            raise OBSRequestError(f'Stored OBS {axis.upper()} framing limits are invalid')
        limits[minimum_field] = float(minimum)
        limits[maximum_field] = float(maximum)
    return limits


def load_point_pricing():
    document = colpricing.find_one({'_id': POINT_PRICING_ID})
    if document is None:
        return copy.deepcopy(DEFAULT_POINT_PRICING)
    pricing = document.get('pricing')
    legacy_missing_archive = isinstance(pricing, dict) and 'archive' not in pricing
    legacy_missing_theme = (
        isinstance(pricing, dict)
        and isinstance(pricing.get('catalog'), dict)
        and 'theme' not in pricing['catalog']
    )
    if legacy_missing_theme:
        pricing = copy.deepcopy(pricing)
        pricing.setdefault('catalog', {})['theme'] = copy.deepcopy(DEFAULT_POINT_PRICING['catalog']['theme'])
    legacy_missing_running_meme = (
        isinstance(pricing, dict)
        and isinstance(pricing.get('catalog'), dict)
        and 'running_meme' not in pricing['catalog']
    )
    legacy_missing_button = (
        isinstance(pricing, dict)
        and isinstance(pricing.get('catalog'), dict)
        and 'button' not in pricing['catalog']
    )
    if legacy_missing_button:
        pricing = copy.deepcopy(pricing)
        pricing.setdefault('catalog', {})['button'] = copy.deepcopy(
            DEFAULT_POINT_PRICING['catalog']['button'],
        )
    legacy_missing_obs_rewards = (
        isinstance(pricing, dict)
        and 'obs_rewards' not in pricing
    )
    legacy_obs_price_defaults = {}
    legacy_obs_setting_defaults = {}
    if (
        isinstance(pricing, dict)
        and isinstance(pricing.get('obs_rewards'), dict)
        and isinstance(pricing['obs_rewards'].get('prices'), dict)
    ):
        current_obs_rewards = pricing['obs_rewards']
        default_obs_rewards = DEFAULT_POINT_PRICING['obs_rewards']
        price_migrations = {
            'jumpscare': 'jumpscare',
            'video_show': 'video_show',
            'video_hide': 'video_hide',
            'video_show_all': 'video_show',
            'video_hide_all': 'video_hide',
            'camera_filter': 'camera_filter',
            'camera_filter_preset': 'camera_filter',
            'camera_filter_custom': 'camera_filter',
            'jumpscare_preset': 'jumpscare',
            'jumpscare_custom': 'jumpscare',
        }
        legacy_obs_price_defaults = {
            reward_type: current_obs_rewards['prices'].get(
                legacy_key,
                default_obs_rewards['prices'][reward_type],
            )
            for reward_type, legacy_key in price_migrations.items()
            if reward_type not in current_obs_rewards['prices']
        }
        legacy_obs_setting_defaults = {
            field: copy.deepcopy(default_obs_rewards[field])
            for field in (
                'minimum_x_ratio',
                'maximum_x_ratio',
                'minimum_y_ratio',
                'maximum_y_ratio',
                'jumpscare_hold_seconds',
                'jumpscare_fade_seconds',
                'jumpscare_use_items',
            )
            if field not in current_obs_rewards
        }
        if legacy_obs_price_defaults or legacy_obs_setting_defaults:
            pricing = copy.deepcopy(pricing)
            pricing['obs_rewards']['prices'].update(legacy_obs_price_defaults)
            pricing['obs_rewards'].update(legacy_obs_setting_defaults)
    try:
        normalized = validate_point_pricing(pricing)
    except ValueError as error:
        logger.error('Stored point pricing is invalid: %s', error)
        raise ValueError('Stored point pricing is invalid; an administrator must correct it') from error
    if isinstance(pricing, dict):
        if legacy_missing_archive:
            colpricing.update_one(
                {'_id': POINT_PRICING_ID, 'pricing.archive': {'$exists': False}},
                {'$set': {'pricing.archive': normalized['archive']}},
            )
        if legacy_missing_theme:
            colpricing.update_one(
                {'_id': POINT_PRICING_ID, 'pricing.catalog.theme': {'$exists': False}},
                {'$set': {'pricing.catalog.theme': normalized['catalog']['theme']}},
            )
        if legacy_missing_running_meme:
            colpricing.update_one(
                {
                    '_id': POINT_PRICING_ID,
                    'pricing.catalog.running_meme': {'$exists': False},
                },
                {'$set': {
                    'pricing.catalog.running_meme':
                        normalized['catalog']['running_meme'],
                }},
            )
        if legacy_missing_button:
            colpricing.update_one(
                {
                    '_id': POINT_PRICING_ID,
                    'pricing.catalog.button': {'$exists': False},
                },
                {'$set': {
                    'pricing.catalog.button': normalized['catalog']['button'],
                }},
            )
        if legacy_missing_obs_rewards:
            colpricing.update_one(
                {'_id': POINT_PRICING_ID, 'pricing.obs_rewards': {'$exists': False}},
                {'$set': {'pricing.obs_rewards': normalized['obs_rewards']}},
            )
        else:
            for reward_type, default_price in legacy_obs_price_defaults.items():
                colpricing.update_one(
                    {
                        '_id': POINT_PRICING_ID,
                        f'pricing.obs_rewards.prices.{reward_type}': {'$exists': False},
                    },
                    {'$set': {
                        f'pricing.obs_rewards.prices.{reward_type}': default_price,
                    }},
                )
            for field, default_value in legacy_obs_setting_defaults.items():
                colpricing.update_one(
                    {
                        '_id': POINT_PRICING_ID,
                        f'pricing.obs_rewards.{field}': {'$exists': False},
                    },
                    {'$set': {f'pricing.obs_rewards.{field}': default_value}},
                )
        if 'asset_limits' not in pricing:
            colpricing.update_one(
                {'_id': POINT_PRICING_ID, 'pricing.asset_limits': {'$exists': False}},
                {'$set': {'pricing.asset_limits': normalized['asset_limits']}},
            )
        sound_pricing = pricing.get('catalog', {}).get('sound', {})
        for field in ('play_default', 'play_items'):
            if field not in sound_pricing:
                colpricing.update_one(
                    {
                        '_id': POINT_PRICING_ID,
                        f'pricing.catalog.sound.{field}': {'$exists': False},
                    },
                    {'$set': {
                        f'pricing.catalog.sound.{field}': normalized['catalog']['sound'][field],
                    }},
                )
        for asset_type in ('emoji', 'sound'):
            if 'exclusive' not in pricing.get('proposal_rewards', {}).get(asset_type, {}):
                colpricing.update_one(
                    {
                        '_id': POINT_PRICING_ID,
                        f'pricing.proposal_rewards.{asset_type}.exclusive': {'$exists': False},
                    },
                    {'$set': {
                        f'pricing.proposal_rewards.{asset_type}.exclusive':
                            normalized['proposal_rewards'][asset_type]['exclusive'],
                    }},
                )
    return normalized


def sync_theme_price_fields(pricing):
    theme_prices = pricing['catalog']['theme']
    for theme in colthemes.find({}):
        if theme.get('is_standard') is True:
            price = 0
            overridden = False
        else:
            theme_id = str(theme['_id'])
            overridden = theme_id in theme_prices['items']
            price = theme_prices['items'].get(theme_id, theme_prices['default'])
        colthemes.update_one(
            {'_id': theme['_id']},
            {'$set': {'price': price, 'price_overridden': overridden}},
        )


def resolve_catalog_asset_price(asset_type, asset, pricing=None):
    if asset_type == 'theme' and asset.get('is_standard') is True:
        return 0
    if asset.get('exclusive') is True:
        return -1
    settings = pricing if pricing is not None else load_point_pricing()
    item_key = catalog_asset_exception_key(asset_type, asset, settings)
    if item_key is not None:
        return settings['catalog'][asset_type]['items'][item_key]
    return settings['catalog'][asset_type]['default']


def resolve_catalog_price(asset_type, item_id=None, category=None, pricing=None):
    settings = pricing if pricing is not None else load_point_pricing()
    catalog = settings['catalog'].get(asset_type)
    if catalog is None:
        raise ValueError(f'Unsupported catalog asset type: {asset_type}')
    if item_id is not None and item_id in catalog['items']:
        return catalog['items'][item_id]
    if category is not None and category in catalog['categories']:
        return catalog['categories'][category]
    return catalog['default']


def resolve_sound_play_price(asset, pricing):
    sound_pricing = pricing['catalog']['sound']
    item_key = catalog_asset_exception_key('sound', asset, pricing, 'play_items')
    return sound_pricing['play_items'][item_key] if item_key is not None else sound_pricing['play_default']


def apply_capability_discount(price, capabilities):
    if price < 0:
        return price
    discount = capabilities.get('discount_percent', 0)
    if isinstance(discount, int) and not isinstance(discount, bool) and 0 < discount <= 100:
        return (price * (100 - discount) + 99) // 100
    return price


def apply_send_your_chaos_price(price, capabilities):
    if price < 0:
        return price
    if capabilities.get('admin_console') is True:
        return 0
    return apply_capability_discount(price, capabilities)


def resolve_running_meme_prices(item, pricing=None, account=None):
    settings = pricing if pricing is not None else load_point_pricing()
    item_pricing = settings['catalog']['running_meme']
    item_id = str(item['_id']) if item.get('_id') is not None else None
    purchase_price = item_pricing['purchase_items'].get(
        item_id,
        item_pricing['purchase_default'],
    )
    use_price = item_pricing['use_items'].get(
        item_id,
        item_pricing['use_default'],
    )
    profile = role_permissions(account) if isinstance(account, dict) else None
    capabilities = profile.get('capabilities', {}) if profile else {}
    return {
        'purchase_price': purchase_price,
        'use_price': use_price,
        'effective_purchase_price': purchase_price,
        'effective_use_price': apply_send_your_chaos_price(use_price, capabilities),
    }


def resolve_random_running_meme_prices(pricing=None, account=None, favorite=False):
    settings = pricing if pricing is not None else load_point_pricing()
    running_pricing = settings['catalog']['running_meme']
    random_pricing = running_pricing['random']
    discount_field = 'favorite_discount_percent' if favorite else 'discount_percent'
    discount = random_pricing[discount_field]
    use_price = (running_pricing['use_default'] * (100 - discount) + 99) // 100
    profile = role_permissions(account) if isinstance(account, dict) else None
    capabilities = profile.get('capabilities', {}) if profile else {}
    return {
        'purchase_price': -1,
        'use_price': use_price,
        'effective_purchase_price': -1,
        'effective_use_price': apply_send_your_chaos_price(
            use_price,
            capabilities,
        ),
    }


def sync_running_meme_price_fields(pricing):
    for item in colrunningmemes.find({}):
        prices = resolve_running_meme_prices(item, pricing)
        colrunningmemes.update_one(
            {'_id': item['_id']},
            {'$set': {
                'purchase_price': prices['purchase_price'],
                'use_price': prices['use_price'],
            }},
        )


def catalog_asset_exception_key(asset_type, asset, pricing, map_name='items'):
    asset_pricing = pricing['catalog'][asset_type]
    candidates = []
    if asset_type == 'theme':
        candidates.append(str(asset['_id']))
    filename = asset.get('file')
    if asset_type == 'sound' and isinstance(filename, str):
        candidates.extend((filename, os.path.splitext(filename)[0]))
    candidates.extend((asset.get('pricing_name'), asset.get('name')))
    return next(
        (
            candidate
            for candidate in dict.fromkeys(candidates)
            if isinstance(candidate, str) and candidate in asset_pricing[map_name]
        ),
        None,
    )


def catalog_asset_exception_value(asset_type, asset, pricing, map_name='items'):
    key = catalog_asset_exception_key(asset_type, asset, pricing, map_name)
    return pricing['catalog'][asset_type][map_name].get(key) if key is not None else None


def catalog_asset_exception_target(asset_type, asset):
    if asset_type == 'sound':
        filename = asset.get('file')
        if isinstance(filename, str) and filename:
            return filename
    return asset.get('pricing_name', asset['name'])


def asset_collection(asset_type):
    if asset_type == 'sound':
        return colsounds
    if asset_type == 'emoji':
        return colemojis
    if asset_type == 'theme':
        return colthemes
    if asset_type == 'running_meme':
        return colrunningmemes
    raise ValueError(f'Unsupported asset type: {asset_type}')


def normalize_asset_name(value):
    if not isinstance(value, str):
        raise ValueError('Asset name is required')
    name = re.sub(r'[^a-z0-9_]', '', value.lower())
    if not any(character.isalnum() for character in name) or len(name) > 80:
        raise ValueError('Asset name must contain 1 to 80 letters or numbers; underscores are also allowed')
    return name


theme_background_lock = Lock()


def theme_background_name_in_use(background_name, exclude_theme_id=None, exclude_filename=None):
    stem = os.path.splitext(os.path.basename(background_name))[0].casefold()
    for theme in colthemes.find({}):
        if theme.get('_id') == exclude_theme_id:
            continue
        existing_name = theme.get('background_image_name')
        if (
            isinstance(existing_name, str)
            and os.path.splitext(os.path.basename(existing_name))[0].casefold() == stem
        ):
            return True

    background_directory = os.path.join(PUBLIC_DIR, 'img', 'theme')
    if os.path.isdir(background_directory):
        excluded_name = os.path.basename(exclude_filename).casefold() if exclude_filename else None
        for filename in os.listdir(background_directory):
            if excluded_name and filename.casefold() == excluded_name:
                continue
            if os.path.splitext(filename)[0].casefold() == stem:
                return True
    return False


def normalize_theme_color(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value.strip()):
        raise ValueError(f'{label} must be a 6-digit hex color')
    return value.strip().lower()


def parse_asset_price(value):
    if value is None or value == '':
        return None
    if isinstance(value, str):
        if not re.fullmatch(r'-?\d+', value):
            raise ValueError('Price must be -1 or a non-negative whole number')
        value = int(value)
    return validate_price(value, 'Asset price')


def parse_play_price(value):
    if value is None or value == '':
        return None
    if isinstance(value, str):
        if not re.fullmatch(r'\d+', value):
            raise ValueError('Play price must be a non-negative whole number')
        value = int(value)
    return validate_play_price(value, 'Play price')


def inspect_emoji_file(
    path,
    max_file_size=16 * 1024 * 1024,
    max_file_size_message='Emoji files must be no larger than 16 MB',
):
    size = os.path.getsize(path)
    if max_file_size is not None and size > max_file_size:
        raise ValueError(max_file_size_message)
    with open(path, 'rb') as image:
        header = image.read(32)
        if header.startswith(b'\x89PNG\r\n\x1a\n') and len(header) >= 24:
            return 'png', int.from_bytes(header[16:20], 'big'), int.from_bytes(header[20:24], 'big')
        if header.startswith((b'GIF87a', b'GIF89a')) and len(header) >= 10:
            try:
                with Image.open(path) as gif_image:
                    width, height = gif_image.size
                    gif_image.verify()
                return 'gif', width, height
            except (EOFError, OSError, ValueError, Image.DecompressionBombError):
                pass
        if header.startswith(b'\xff\xd8'):
            image.seek(2)
            while True:
                marker_start = image.read(1)
                if not marker_start:
                    break
                if marker_start != b'\xff':
                    continue
                marker = image.read(1)
                while marker == b'\xff':
                    marker = image.read(1)
                if marker in {b'\xd8', b'\xd9', b'\x00'}:
                    continue
                length_bytes = image.read(2)
                if len(length_bytes) != 2:
                    break
                segment_length = int.from_bytes(length_bytes, 'big')
                if marker in {
                    b'\xc0', b'\xc1', b'\xc2', b'\xc3', b'\xc5', b'\xc6',
                    b'\xc7', b'\xc9', b'\xca', b'\xcb', b'\xcd', b'\xce', b'\xcf',
                }:
                    image.read(1)
                    dimensions = image.read(4)
                    if len(dimensions) == 4:
                        return 'jpg', int.from_bytes(dimensions[2:4], 'big'), int.from_bytes(dimensions[:2], 'big')
                    break
                if segment_length < 2:
                    break
                image.seek(segment_length - 2, os.SEEK_CUR)
    raise ValueError('Emoji must be a valid JPG, PNG, or GIF image')


def validate_uploaded_asset(
    upload,
    asset_type,
    directory,
    maximum=None,
    max_file_size=16 * 1024 * 1024,
    max_file_size_message='Emoji files must be no larger than 16 MB',
    dimension_label='Emoji',
):
    if not upload or not upload.filename:
        raise ValueError('Choose a file to upload')
    if maximum is None:
        maximum = 10 if asset_type == 'sound' else 2048
    os.makedirs(directory, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, dir=directory, prefix='.ats-upload-') as temporary:
        temporary_path = temporary.name
    try:
        upload.save(temporary_path)
        if asset_type == 'sound':
            if not upload.filename.lower().endswith('.mp3') or os.path.getsize(temporary_path) > 10 * 1024 * 1024:
                raise ValueError('Sound uploads must be MP3 files no larger than 10 MB')
            audio = MutagenFile(temporary_path)
            duration = getattr(getattr(audio, 'info', None), 'length', None)
            mime_types = getattr(audio, 'mime', []) if audio is not None else []
            if (
                audio is None
                or not isinstance(duration, (int, float))
                or duration <= 0
                or duration > maximum
                or not any(mime == 'audio/mpeg' for mime in mime_types)
            ):
                raise ValueError(f'Sound uploads must be valid MP3 audio no longer than {maximum} seconds')
            return temporary_path, 'mp3'

        extension, width, height = inspect_emoji_file(
            temporary_path,
            max_file_size,
            max_file_size_message,
        )
        if width <= 0 or height <= 0:
            raise ValueError('Image dimensions must be positive')
        if width > maximum or height > maximum:
            raise ValueError(f'{dimension_label} dimensions must not exceed {maximum} by {maximum} pixels')
        return temporary_path, extension
    except Exception:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)
        raise


def validate_running_meme_upload(upload):
    if not upload or not isinstance(upload.filename, str) or not upload.filename:
        raise ValueError('Choose an image to upload')
    if (
        '/' in upload.filename
        or '\\' in upload.filename
        or '\x00' in upload.filename
        or upload.filename.strip() in {'.', '..'}
        or any(ord(character) < 32 for character in upload.filename)
    ):
        raise ValueError('The uploaded filename is unsafe')

    os.makedirs(RUNNING_MEME_DIR, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        delete=False,
        dir=RUNNING_MEME_DIR,
        prefix='.ats-run-upload-',
    ) as temporary:
        temporary_path = temporary.name
    validated = False
    try:
        upload.save(temporary_path)
        size = os.path.getsize(temporary_path)
        if size <= 0:
            raise ValueError('The uploaded image is empty')
        if size > MAX_RUNNING_MEME_FILE_BYTES:
            raise ValueError('Running-meme images must be no larger than 16 MB')

        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(temporary_path) as image:
                image_format = image.format
                width, height = image.size
                frames = getattr(image, 'n_frames', 1)
                extensions = {'JPEG': 'jpg', 'PNG': 'png', 'GIF': 'gif'}
                if image_format not in extensions:
                    raise ValueError('Running-meme images must be valid JPG, PNG, or GIF files')
                if (
                    width <= 0
                    or height <= 0
                    or width > MAX_RUNNING_MEME_DIMENSION
                    or height > MAX_RUNNING_MEME_DIMENSION
                    or width * height > MAX_RUNNING_MEME_PIXELS
                ):
                    raise ValueError('Running-meme image dimensions are too large')
                if not 1 <= frames <= MAX_RUNNING_MEME_FRAMES:
                    raise ValueError('Animated GIFs must contain no more than 120 frames')
                decoded_pixels = 0
                for frame_index in range(frames):
                    image.seek(frame_index)
                    frame_width, frame_height = image.size
                    decoded_pixels += frame_width * frame_height
                    if decoded_pixels > MAX_RUNNING_MEME_DECODE_PIXELS:
                        raise ValueError('Running-meme image animation is too large to validate safely')
                    image.load()
        validated = True
        return temporary_path, extensions[image_format], image_format.lower(), width, height, frames
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, UnidentifiedImageError) as error:
        raise ValueError('Running-meme image contents are invalid or unsafe') from error
    finally:
        if not validated and os.path.exists(temporary_path):
            os.remove(temporary_path)


def read_jumpscare_photo(upload, source_url):
    if upload is not None:
        content = upload.stream.read(MAX_JUMPSCARE_IMAGE_BYTES + 1)
        if len(content) > MAX_JUMPSCARE_IMAGE_BYTES:
            raise ValueError('Jumpscare photos must be no larger than 16 MB')
    else:
        if not isinstance(source_url, str) or not source_url.strip():
            raise ValueError('Choose a photo file or enter an image URL')
        parsed = urllib.parse.urlsplit(source_url.strip())
        if parsed.scheme.lower() not in {'http', 'https'} or not parsed.hostname:
            raise ValueError('Enter a valid HTTP or HTTPS image URL')
        content, _content_type, _extension = read_historical_imagememe_source(
            source_url.strip(),
            PUBLIC_DIR,
            timeout=30,
        )

    return validate_jumpscare_photo_content(content)


def validate_jumpscare_photo_content(content):
    if not content or len(content) > MAX_JUMPSCARE_IMAGE_BYTES:
        raise ValueError('Jumpscare photos must be no larger than 16 MB')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                extension = JUMPSCARE_IMAGE_EXTENSIONS.get(image.format)
                width, height = image.size
                frames = getattr(image, 'n_frames', 1)
                if extension is None:
                    raise ValueError('Jumpscare photos must be JPG, PNG, GIF, WebP, or BMP images')
                if (
                    width <= 0
                    or height <= 0
                    or width * height > MAX_JUMPSCARE_IMAGE_PIXELS
                ):
                    raise ValueError('Jumpscare photo dimensions are too large')
                if not 1 <= frames <= MAX_RUNNING_MEME_FRAMES:
                    raise ValueError('Animated jumpscare photos must contain no more than 120 frames')
                decoded_pixels = 0
                for frame_index in range(frames):
                    image.seek(frame_index)
                    frame_width, frame_height = image.size
                    decoded_pixels += frame_width * frame_height
                    if decoded_pixels > MAX_RUNNING_MEME_DECODE_PIXELS:
                        raise ValueError('Jumpscare photo animation is too large to validate safely')
                    image.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, UnidentifiedImageError) as error:
        raise ValueError('The selected photo contents are invalid or unsafe') from error
    return content, extension, hashlib.sha256(content).hexdigest()


def jumpscare_preset_image_path(filename):
    if not isinstance(filename, str) or not re.fullmatch(
        r'[a-z0-9]{1,80}\.(?:jpg|png|gif|webp|bmp)',
        filename,
    ):
        raise ValueError('Stored jumpscare preset metadata is invalid')
    public_root = os.path.realpath(PUBLIC_DIR)
    preset_root = os.path.realpath(JUMPSCARE_DIR)
    image_path = os.path.realpath(os.path.join(preset_root, filename))
    try:
        if os.path.commonpath((public_root, preset_root)) != public_root:
            raise ValueError('Jumpscare preset storage must remain under the public directory')
        if os.path.commonpath((preset_root, image_path)) != preset_root:
            raise ValueError('Stored jumpscare preset metadata is invalid')
    except ValueError as error:
        raise ValueError('Stored jumpscare preset metadata is invalid') from error
    return image_path


def jumpscare_preset_exception_candidates(preset):
    filename = preset.get('filename')
    candidates = []
    if isinstance(filename, str):
        candidates.extend((filename, os.path.splitext(filename)[0]))
    candidates.extend((preset.get('name_key'), preset.get('name')))
    return [candidate for candidate in dict.fromkeys(candidates) if isinstance(candidate, str)]


def jumpscare_preset_exception_key(preset, obs_pricing):
    items = obs_pricing['jumpscare_use_items']
    return next(
        (candidate for candidate in jumpscare_preset_exception_candidates(preset) if candidate in items),
        None,
    )


def resolve_jumpscare_preset_settings(preset, obs_pricing):
    """Effective hold, fade and use price for one saved jumpscare."""
    def stored_seconds(normalize, field, default):
        value = normalize(preset.get(field))
        return default if value is None else value

    exception_key = jumpscare_preset_exception_key(preset, obs_pricing)
    return {
        'hold_seconds': stored_seconds(
            normalize_jumpscare_hold, 'hold_seconds', obs_pricing['jumpscare_hold_seconds'],
        ),
        'fade_seconds': stored_seconds(
            normalize_jumpscare_fade, 'fade_seconds', obs_pricing['jumpscare_fade_seconds'],
        ),
        'use_price': (
            obs_pricing['jumpscare_use_items'][exception_key]
            if exception_key is not None
            else obs_pricing['prices']['jumpscare_preset']
        ),
        'use_price_exception': exception_key is not None,
    }


def parse_optional_jumpscare_seconds(value, label, maximum):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    message = f'{label} must be from 0 to {maximum} seconds with at most one decimal place'
    if isinstance(value, str):
        text = value.strip()
        if not re.fullmatch(r'\d+(\.\d)?', text):
            raise ValueError(message)
        value = float(text)
    seconds = normalize_jumpscare_seconds(value, maximum)
    if seconds is None:
        raise ValueError(message)
    return seconds


def parse_optional_jumpscare_hold(value):
    return parse_optional_jumpscare_seconds(value, 'Hold', 60)


def parse_optional_jumpscare_fade(value):
    return parse_optional_jumpscare_seconds(value, 'Fade', 30)


def serialize_jumpscare_preset(preset, obs_pricing=None):
    if not isinstance(preset, dict):
        return None
    name = preset.get('name')
    name_key = preset.get('name_key')
    filename = preset.get('filename')
    try:
        expected_name_key = normalize_asset_name(name)
        image_path = jumpscare_preset_image_path(filename)
    except ValueError:
        return None
    if (
        not isinstance(name_key, str)
        or name_key != expected_name_key
        or not filename.startswith(f'{name_key}.')
        or not os.path.isfile(image_path)
    ):
        return None
    if obs_pricing is None:
        obs_pricing = load_point_pricing()['obs_rewards']
    settings = resolve_jumpscare_preset_settings(preset, obs_pricing)
    return {
        'name': name,
        'url': f'/img/jumpscare/{filename}',
        **settings,
    }


def load_jumpscare_presets(obs_pricing=None):
    if obs_pricing is None:
        obs_pricing = load_point_pricing()['obs_rewards']
    presets = []
    for preset in colobsjumpscarepresets.find({}).sort('created_at', 1):
        serialized = serialize_jumpscare_preset(preset, obs_pricing)
        if serialized is None:
            logger.error('Skipping invalid OBS jumpscare preset')
            continue
        presets.append(serialized)
    return sorted(presets, key=lambda preset: (
        natural_sort_key(preset['name']), preset['name'],
    ))


def save_jumpscare_use_items(pricing):
    normalized = validate_point_pricing(pricing)
    colpricing.update_one(
        {'_id': POINT_PRICING_ID},
        {'$set': {
            'schema_version': 1,
            'pricing': normalized,
            'updated_at': datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    return normalized


def prepare_jumpscare_use_price_change(pricing, old_preset, new_preset, use_price=ASSET_PRICE_UNCHANGED):
    """Return pricing with a jumpscare use-price exception set, cleared or moved.

    old_preset is None for a new jumpscare and new_preset is None for a removal.
    use_price is None to clear the exception, an int to set it, or
    ASSET_PRICE_UNCHANGED to keep it (moving it if the jumpscare was renamed).
    """
    items = pricing['obs_rewards']['jumpscare_use_items']
    old_key = jumpscare_preset_exception_key(old_preset, pricing['obs_rewards']) if old_preset else None
    if new_preset is None:
        if old_key is not None:
            items.pop(old_key, None)
        return pricing
    new_filename = new_preset['filename']
    new_candidates = {
        'filename': new_filename,
        'stem': os.path.splitext(new_filename)[0],
        'name_key': new_preset['name_key'],
        'name': new_preset['name'],
    }
    if old_key is None:
        new_key = new_candidates['filename']
    else:
        old_kinds = {
            old_preset.get('filename'): 'filename',
            os.path.splitext(old_preset.get('filename') or '')[0]: 'stem',
            old_preset.get('name_key'): 'name_key',
            old_preset.get('name'): 'name',
        }
        new_key = new_candidates[old_kinds.get(old_key, 'filename')]
    if old_key is not None and new_key != old_key:
        if new_key in items:
            raise ValueError('An unrelated jumpscare use-price exception already uses the new name')
        items[new_key] = items.pop(old_key)
    if use_price is None:
        for candidate in new_candidates.values():
            items.pop(candidate, None)
    elif use_price is not ASSET_PRICE_UNCHANGED:
        for candidate in new_candidates.values():
            if candidate != new_key:
                items.pop(candidate, None)
        items[new_key] = validate_play_price(use_price, 'Jumpscare use price')
    return pricing


def store_jumpscare_preset_image(filename, content, replace=False):
    os.makedirs(JUMPSCARE_DIR, exist_ok=True)
    image_path = jumpscare_preset_image_path(filename)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='wb',
            delete=False,
            dir=JUMPSCARE_DIR,
            prefix='.ats-jumpscare-preset-',
        ) as temporary:
            temporary_path = temporary.name
            temporary.write(content)
        if replace:
            os.replace(temporary_path, image_path)
        else:
            os.link(temporary_path, image_path)
    except OSError:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)
        raise
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)
    return filename


def remove_jumpscare_preset_image(filename):
    image_path = jumpscare_preset_image_path(filename)
    try:
        os.remove(image_path)
    except FileNotFoundError:
        pass


def find_jumpscare_preset_by_name_key(name_key, exclude_id=None):
    for preset in colobsjumpscarepresets.find({}):
        preset_key = preset.get('name_key')
        if not isinstance(preset_key, str):
            try:
                preset_key = normalize_asset_name(preset.get('name'))
            except ValueError:
                continue
        if preset_key == name_key and preset.get('_id') != exclude_id:
            return preset
    return None


def jumpscare_photo_path(filename):
    if not isinstance(filename, str) or not re.fullmatch(
        r'[0-9a-f]{64}\.(?:jpg|png|gif|webp|bmp)',
        filename,
    ):
        raise ValueError('Stored jumpscare photo metadata is invalid')
    photo_root = os.path.realpath(JUMPSCARE_DIR)
    photo_path = os.path.realpath(os.path.join(photo_root, filename))
    try:
        if os.path.commonpath((os.path.realpath(PUBLIC_DIR), photo_root)) != os.path.realpath(PUBLIC_DIR):
            raise ValueError('Jumpscare photo storage must remain under the public directory')
        if os.path.commonpath((photo_root, photo_path)) != photo_root:
            raise ValueError('Stored jumpscare photo metadata is invalid')
    except ValueError as error:
        raise ValueError('Stored jumpscare photo metadata is invalid') from error
    return photo_path


def remove_jumpscare_photo(filename):
    photo_path = jumpscare_photo_path(filename)
    try:
        os.remove(photo_path)
    except FileNotFoundError:
        pass


def running_meme_asset_path(filename):
    if not isinstance(filename, str) or not re.fullmatch(
        r'[A-Za-z0-9_][A-Za-z0-9._-]{0,127}\.(?:jpe?g|png|gif)',
        filename,
        re.IGNORECASE,
    ):
        raise ValueError('Stored running-meme asset metadata is invalid')
    public_root = os.path.realpath(PUBLIC_DIR)
    asset_root = os.path.realpath(RUNNING_MEME_DIR)
    asset_path = os.path.realpath(os.path.join(asset_root, filename))
    try:
        if os.path.commonpath((public_root, asset_root)) != public_root:
            raise ValueError('Running-meme storage must remain under the public directory')
        if os.path.commonpath((asset_root, asset_path)) != asset_root:
            raise ValueError('Stored running-meme asset metadata is invalid')
    except ValueError as error:
        raise ValueError('Stored running-meme asset metadata is invalid') from error
    return asset_path


def inspect_existing_running_meme_image(path):
    size = os.path.getsize(path)
    if size <= 0 or size > MAX_RUNNING_MEME_FILE_BYTES:
        raise ValueError('Running-meme image size is invalid')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(path) as image:
            image_format = image.format
            width, height = image.size
            frames = getattr(image, 'n_frames', 1)
            extension_formats = {
                '.jpg': 'JPEG',
                '.jpeg': 'JPEG',
                '.png': 'PNG',
                '.gif': 'GIF',
            }
            extension = os.path.splitext(path)[1].lower()
            if image_format != extension_formats.get(extension):
                raise ValueError('Filename extension does not match image contents')
            if (
                width <= 0
                or height <= 0
                or width > MAX_RUNNING_MEME_DIMENSION
                or height > MAX_RUNNING_MEME_DIMENSION
                or width * height > MAX_RUNNING_MEME_PIXELS
            ):
                raise ValueError('Running-meme image dimensions are too large')
            if not 1 <= frames <= MAX_RUNNING_MEME_FRAMES:
                raise ValueError('Animated GIFs must contain no more than 120 frames')
            decoded_pixels = 0
            for frame_index in range(frames):
                image.seek(frame_index)
                frame_width, frame_height = image.size
                decoded_pixels += frame_width * frame_height
                if decoded_pixels > MAX_RUNNING_MEME_DECODE_PIXELS:
                    raise ValueError('Running-meme image animation is too large to validate safely')
                image.load()
    return image_format.lower(), width, height, frames, size


def register_existing_running_meme_assets():
    os.makedirs(RUNNING_MEME_DIR, exist_ok=True)
    imported_assets = 0
    registered_positions = 0
    for entry in os.scandir(RUNNING_MEME_DIR):
        if (
            not entry.is_file(follow_symlinks=False)
            or entry.is_symlink()
            or entry.name.casefold() == 'random.png'
            or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._-]{0,127}\.(?:jpe?g|png|gif)', entry.name, re.IGNORECASE)
        ):
            continue
        path = running_meme_asset_path(entry.name)
        try:
            image_format, width, height, frames, size = inspect_existing_running_meme_image(path)
        except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning, UnidentifiedImageError):
            logger.warning('Skipping invalid existing running-meme image %s', entry.name, exc_info=True)
            continue

        asset_document = {
            '_id': ObjectId(),
            'filename': entry.name,
            'format': image_format,
            'width': width,
            'height': height,
            'animated': frames > 1,
            'frame_count': frames,
            'size_bytes': size,
            'asset_ref': f'img/run/{entry.name}',
            'created_at': datetime.now(timezone.utc),
        }
        try:
            colrunningmemeassets.update_one(
                {'filename': entry.name},
                {'$setOnInsert': asset_document},
                upsert=True,
            )
        except DuplicateKeyError:
            pass
        asset = colrunningmemeassets.find_one({'filename': entry.name})
        if not asset:
            logger.error('Existing running-meme image %s could not be registered', entry.name)
            continue
        imported_assets += 1

        display_name = os.path.splitext(entry.name)[0].replace('_', ' ').replace('-', ' ').title()
        name_key = display_name.casefold()
        if name_key == 'random':
            continue
        position = {
            '_id': ObjectId(),
            'display_name': display_name,
            'name_key': name_key,
            'asset_id': asset['_id'],
            'filename': entry.name,
            'created_at': datetime.now(timezone.utc),
            'updated_at': datetime.now(timezone.utc),
        }
        try:
            colrunningmemes.update_one(
                {'asset_id': asset['_id']},
                {'$setOnInsert': position},
                upsert=True,
            )
            if colrunningmemes.find_one({'asset_id': asset['_id']}):
                registered_positions += 1
        except DuplicateKeyError:
            logger.warning(
                'Existing running-meme image %s conflicts with a catalogue position',
                entry.name,
            )
    return {'assets': imported_assets, 'positions': registered_positions}


def serialize_running_meme_asset(asset):
    filename = asset.get('filename')
    path = running_meme_asset_path(filename)
    exists = os.path.isfile(path)
    return {
        'asset_id': str(asset['_id']),
        'filename': filename,
        'format': asset.get('format'),
        'width': asset.get('width'),
        'height': asset.get('height'),
        'animated': asset.get('animated') is True,
        'asset_ref': f'img/run/{filename}',
        'url': f'/img/run/{filename}' if exists else None,
        'asset_exists': exists,
    }


def serialize_running_meme_item(item, pricing, account=None):
    asset_id = item.get('asset_id')
    asset = (
        colrunningmemeassets.find_one({'_id': asset_id})
        if isinstance(asset_id, ObjectId)
        else None
    )
    filename = item.get('filename')
    asset_exists = False
    asset_ref = None
    if asset and asset.get('filename') == filename:
        path = running_meme_asset_path(filename)
        asset_exists = os.path.isfile(path)
        asset_ref = f'img/run/{filename}'
    prices = resolve_running_meme_prices(item, pricing, account)
    return {
        'id': str(item['_id']),
        'display_name': item.get('display_name'),
        'asset_id': str(asset_id) if isinstance(asset_id, ObjectId) else None,
        'filename': filename,
        'asset_ref': asset_ref,
        'url': f'/{asset_ref}' if asset_exists and asset_ref else None,
        'asset_exists': asset_exists,
        'available_for_purchase': prices['purchase_price'] != -1,
        'purchase_price': prices['purchase_price'],
        'use_price': prices['use_price'],
        'effective_purchase_price': prices['effective_purchase_price'],
        'effective_use_price': prices['effective_use_price'],
        'created_at': item.get('created_at'),
        'updated_at': item.get('updated_at'),
    }


def load_running_meme_speed_modifier():
    settings = colsettings.find_one({'_id': 'running_meme_settings'}) or {}
    speed_modifier = settings.get('speed_modifier', 1.0)
    if (
        isinstance(speed_modifier, bool)
        or not isinstance(speed_modifier, (int, float))
        or not math.isfinite(speed_modifier)
        or not 0 <= speed_modifier <= 10
    ):
        raise ValueError('Stored running-meme speed modifier is invalid')
    return float(speed_modifier)


def connect_admin_asset_address(address_info, timeout, source_address, context, hostname):
    family, socket_type, protocol, _canonical_name, sockaddr = address_info
    asset_socket = socket.socket(family, socket_type, protocol)
    try:
        asset_socket.settimeout(timeout)
        if source_address:
            asset_socket.bind(source_address)
        asset_socket.connect(sockaddr)
        return context.wrap_socket(asset_socket, server_hostname=hostname)
    except OSError:
        asset_socket.close()
        raise


def fetch_admin_asset_url(source_url, asset_type, maximum_bytes=16 * 1024 * 1024):
    if not isinstance(source_url, str) or not source_url.strip():
        raise ValueError('Enter a valid HTTPS asset URL')
    try:
        parsed = urllib.parse.urlsplit(source_url.strip())
        port = parsed.port
    except ValueError as error:
        raise ValueError('Enter a valid HTTPS asset URL') from error
    if (
        parsed.scheme != 'https'
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or port not in (None, 443)
    ):
        raise ValueError('Asset URLs must use HTTPS without credentials or a custom port')
    try:
        resolved_addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    except (OSError, ValueError) as error:
        raise ValueError('The asset URL host could not be resolved') from error
    if not resolved_addresses or any(
        not ipaddress.ip_address(address[4][0]).is_global
        for address in resolved_addresses
    ):
        raise ValueError('Asset URLs must resolve only to public addresses')

    class PinnedHTTPSConnection(http.client.HTTPSConnection):
        def __init__(self, host, addresses):
            super().__init__(host, port=443, timeout=10)
            self.addresses = addresses

        def connect(self):
            last_error = None
            for address_info in self.addresses:
                try:
                    self.sock = connect_admin_asset_address(
                        address_info,
                        self.timeout,
                        self.source_address,
                        self._context,
                        self.host,
                    )
                    return
                except OSError as error:
                    last_error = error
            if last_error:
                raise last_error
            raise OSError('The asset URL host has no usable address')

    connection = PinnedHTTPSConnection(parsed.hostname, resolved_addresses)
    request_path = parsed.path or '/'
    if parsed.query:
        request_path = f'{request_path}?{parsed.query}'
    try:
        connection.request(
            'GET',
            request_path,
            headers={'User-Agent': 'AnnoyTheStreamer-AssetUpload/1.0'},
        )
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError('The asset URL did not return a successful response')
            content = response.read(maximum_bytes + 1)
    except (http.client.HTTPException, TimeoutError, OSError) as error:
        raise ValueError('The asset URL could not be downloaded') from error
    finally:
        connection.close()
    if len(content) > maximum_bytes:
        raise ValueError(f'The asset URL file must be no larger than {maximum_bytes // (1024 * 1024)} MB')

    path_name = os.path.basename(parsed.path)
    if not path_name or '.' not in path_name:
        path_name = 'asset.mp3' if asset_type == 'sound' else 'asset'
    return FileStorage(stream=io.BytesIO(content), filename=path_name)


def save_catalog_price_exception(
    asset_type,
    old_name,
    new_name,
    price=ASSET_PRICE_UNCHANGED,
    play_price=ASSET_PRICE_UNCHANGED,
    old_play_name=ASSET_PRICE_UNCHANGED,
    new_play_name=ASSET_PRICE_UNCHANGED,
):
    pricing = load_point_pricing()
    items = pricing['catalog'][asset_type]['items']
    old_has_exception = old_name in items
    if old_name != new_name and new_name in items and (
        old_has_exception or price not in (None, ASSET_PRICE_UNCHANGED)
    ):
        raise ValueError('An unrelated price exception already uses the new asset name')
    old_price = items.get(old_name)
    if old_name != new_name:
        items.pop(old_name, None)
        if price is ASSET_PRICE_UNCHANGED and old_has_exception:
            items[new_name] = old_price
    if price is None:
        items.pop(new_name, None)
    elif price is not ASSET_PRICE_UNCHANGED:
        items[new_name] = price
    if asset_type == 'sound':
        play_items = pricing['catalog']['sound']['play_items']
        play_old_key = old_name if old_play_name is ASSET_PRICE_UNCHANGED else old_play_name
        play_new_key = new_name if new_play_name is ASSET_PRICE_UNCHANGED else new_play_name
        old_has_play_exception = play_old_key in play_items
        if play_old_key != play_new_key and play_new_key in play_items and (
            old_has_play_exception or play_price not in (None, ASSET_PRICE_UNCHANGED)
        ):
            raise ValueError('An unrelated play-price exception already uses the new sound filename')
        old_play_price = play_items.get(play_old_key)
        if play_old_key != play_new_key:
            play_items.pop(play_old_key, None)
            if play_price is ASSET_PRICE_UNCHANGED and old_has_play_exception:
                play_items[play_new_key] = old_play_price
        if play_price is None:
            play_items.pop(play_new_key, None)
        elif play_price is not ASSET_PRICE_UNCHANGED:
            play_items[play_new_key] = validate_play_price(play_price, 'Sound play price')
    elif play_price is not ASSET_PRICE_UNCHANGED:
        raise ValueError('Play-price exceptions are only supported for sounds')
    normalized = validate_point_pricing(pricing)
    colpricing.update_one(
        {'_id': POINT_PRICING_ID},
        {'$set': {
            'schema_version': 1,
            'pricing': normalized,
            'updated_at': datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    return normalized


def can_use_asset(account, asset_type, asset):
    if not isinstance(account, dict) or not isinstance(asset, dict):
        return False
    if has_permission(account, 'admin_console'):
        return True
    return colassetownership.find_one({
        'user_id': account.get('_id'),
        'asset_type': asset_type,
        'asset_id': asset.get('_id'),
    }) is not None


def upload_limit(pricing, asset_type, is_admin):
    limits = pricing['asset_limits'][asset_type]
    if asset_type == 'emoji':
        return limits['max_px_admin' if is_admin else 'max_px']
    return limits['max_length_admin' if is_admin else 'max_length']


def emoji_public_url(filename):
    url = f"/img/emoji/{filename}"
    if os.path.basename(filename) != filename:
        return url
    try:
        version = os.stat(os.path.join(EMOJIDIR, filename)).st_mtime_ns
    except FileNotFoundError:
        return url
    return f'{url}?v={version}'


def legacy_emoji_exists(name):
    return any(
        os.path.isfile(os.path.join(EMOJIDIR, f'{name}{extension}'))
        for extension in ('.jpg', '.png', '.gif')
    )


def natural_sort_key(value):
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part)
        for part in re.split(r'(\d+)', str(value or '').casefold())
    )


def list_usable_assets(account, asset_type):
    collection = asset_collection(asset_type)
    if has_permission(account, 'admin_console'):
        assets = list(collection.find({}))
    else:
        owned_assets = colassetownership.find(
            {'user_id': account['_id'], 'asset_type': asset_type},
            {'asset_id': 1},
        )
        asset_ids = [
            record['asset_id']
            for record in owned_assets
            if isinstance(record.get('asset_id'), ObjectId)
        ]
        if not asset_ids:
            return []
        assets = list(collection.find({'_id': {'$in': asset_ids}}))
    return sorted(
        assets,
        key=lambda asset: (
            natural_sort_key(asset.get('name', '')),
            str(asset.get('name') or ''),
        ),
    )


def serialize_asset(asset, asset_type, pricing):
    name = asset['name']
    price = resolve_catalog_asset_price(asset_type, asset, pricing)
    if asset_type == 'theme':
        image_name = asset.get('background_image_name')
        return {
            'asset_id': str(asset['_id']),
            'name': name,
            'price': price,
            'owned': False,
            'primary_color': asset['primary_color'],
            'panel_color': asset.get('panel_color', '#171717'),
            'accent_color': asset['accent_color'],
            'background_image_exists': asset.get('background_image_exists') is True,
            'background_opacity': asset.get('background_opacity', 0),
            'background_image_name': image_name,
            'url': f"/img/theme/{image_name}" if image_name else '',
            'is_standard': asset.get('is_standard') is True,
        }
    if asset_type == 'sound':
        filename = asset['file']
        return {
            'asset_id': str(asset['_id']),
            'name': name,
            'file': filename,
            'title': asset.get('display_name', name),
            'display_name': asset.get('display_name', name),
            'loudness': asset.get('loudness', 1.0),
            'price': price,
            'url': f"/sounds/soundboard/{filename}",
        }
    filename = asset['file']
    return {
        'asset_id': str(asset['_id']),
        'name': name,
        'file': filename,
        'price': price,
        'url': emoji_public_url(filename),
    }


def register_legacy_assets():
    colpricing.update_one(
        {'_id': POINT_PRICING_ID},
        {'$setOnInsert': {
            'schema_version': 1,
            'pricing': copy.deepcopy(DEFAULT_POINT_PRICING),
        }},
        upsert=True,
    )
    load_point_pricing()
    registered = {'sound': 0, 'emoji': 0}

    def register(collection, asset_type, name, asset):
        try:
            validate_price_map({name: 0}, f'{asset_type} item')
        except ValueError:
            logger.error("Skipping legacy %s asset with unsupported name %r", asset_type, name)
            return
        if collection.find_one({'file': asset['file']}):
            return
        if collection.find_one({'name': name}):
            logger.error("Skipping duplicate %s asset name %r from %r", asset_type, name, asset['file'])
            return

        document = {
            '_id': ObjectId(),
            'name': name,
            'pricing_name': name,
            **asset,
        }
        try:
            result = collection.update_one(
                {'file': asset['file']},
                {'$setOnInsert': document},
                upsert=True,
            )
        except DuplicateKeyError:
            if not collection.find_one({'file': asset['file']}):
                raise
            return
        if result.upserted_id is None:
            return
        registered[asset_type] += 1

    if os.path.isdir(SOUNDDIR):
        for filename in sorted(os.listdir(SOUNDDIR)):
            if not filename.lower().endswith('.mp3'):
                continue
            if os.path.basename(filename) != filename:
                logger.error("Skipping unsafe sound filename %r", filename)
                continue
            name = os.path.splitext(filename)[0]
            display_name = name
            try:
                audio = MutagenFile(os.path.join(SOUNDDIR, filename), easy=True)
                if audio and audio.get('title'):
                    display_name = str(audio['title'][0]).strip() or name
            except Exception:
                logger.warning("Could not read title metadata for sound %s", filename, exc_info=True)
            register(colsounds, 'sound', name, {
                'display_name': display_name,
                'loudness': 1.0,
                'file': filename,
            })

    if os.path.isdir(EMOJIDIR):
        for filename in sorted(os.listdir(EMOJIDIR)):
            if not filename.lower().endswith(('.jpg', '.png', '.gif')):
                continue
            if os.path.basename(filename) != filename:
                logger.error("Skipping unsafe emoji filename %r", filename)
                continue
            name = os.path.splitext(filename)[0]
            register(colemojis, 'emoji', name, {'file': filename})

    return registered


def register_default_themes():
    for theme in DEFAULT_THEMES:
        colthemes.update_one(
            {'_id': theme['_id']},
            {'$setOnInsert': copy.deepcopy(theme)},
            upsert=True,
        )
    sync_theme_price_fields(load_point_pricing())


def list_shop_assets(account):
    pricing = load_point_pricing()
    assets = {}
    status_order = {'available': 0, 'owned': 1, 'unavailable': 2}
    for asset_type in ('emoji', 'sound', 'theme'):
        collection = asset_collection(asset_type)
        owned_ids = {
            ownership['asset_id']
            for ownership in colassetownership.find(
                {'user_id': account['_id'], 'asset_type': asset_type},
                {'asset_id': 1},
            )
            if isinstance(ownership.get('asset_id'), ObjectId)
        }
        assets[asset_type] = []
        for asset in collection.find({}):
            if asset.get('proposal_state') == 'processing':
                continue
            item = serialize_asset(asset, asset_type, pricing)
            owned = (
                asset.get('is_standard') is True
                or asset['_id'] in owned_ids
                or has_permission(account, 'admin_console')
            )
            unavailable = item['price'] == -1 or asset.get('exclusive') is True
            if asset.get('exclusive') is True:
                item['price'] = -1
            item.update({
                'owned': owned,
                'status': 'owned' if owned else ('unavailable' if unavailable else 'available'),
            })
            assets[asset_type].append(item)
        assets[asset_type].sort(key=lambda item: (
            status_order[item['status']],
            natural_sort_key(item['name']),
            item['name'],
        ))

    owned_ids = {
        ownership['asset_id']
        for ownership in colassetownership.find({
            'user_id': account['_id'],
            'asset_type': 'running_meme',
        }, {'asset_id': 1})
        if isinstance(ownership.get('asset_id'), ObjectId)
    }
    favorite_order = running_meme_favorite_order(account['_id'])
    running_memes = []
    for item in colrunningmemes.find({}):
        entry = serialize_running_meme_item(item, pricing, account)
        owned = item['_id'] in owned_ids or has_permission(account, 'admin_console')
        unavailable = (
            not entry['asset_exists']
            or entry['effective_purchase_price'] == -1
        )
        entry.update({
            'asset_id': str(item['_id']),
            'name': item.get('display_name', ''),
            'title': item.get('display_name', ''),
            'price': entry['effective_purchase_price'],
            'owned': owned,
            'favorite': item['_id'] in favorite_order,
            'status': 'owned' if owned else ('unavailable' if unavailable else 'available'),
        })
        running_memes.append(entry)
    running_memes.sort(key=lambda item: (
        (0, favorite_order[ObjectId(item['asset_id'])])
        if item['favorite']
        else (
            1,
            natural_sort_key(item['name']),
            item['name'],
        )
    ))
    assets['running_meme'] = running_memes
    obs_pricing = pricing['obs_rewards']
    obs_profile = role_permissions(account)
    obs_capabilities = obs_profile.get('capabilities', {}) if obs_profile else {}
    obs_prices = {
        reward_type: apply_send_your_chaos_price(price, obs_capabilities)
        for reward_type, price in obs_pricing['prices'].items()
    }
    obs_prices['flip_vertical'] = obs_prices['flip_horizontal']
    obs_prices['camera_on'] = obs_prices['camera_off']
    obs_prices['camera_filter'] = obs_prices['camera_filter_preset']
    obs_prices['jumpscare'] = obs_prices['jumpscare_preset']
    obs_target_ready = obs_target_document() is not None
    obs_filter_presets = load_obs_filter_presets()
    obs_videos = [
        serialized
        for video in colobsvideos.find({'available': {'$ne': False}}).sort('created_at', 1)
        if (serialized := serialize_obs_video(video, include_visibility=True)) is not None
    ]
    obs_video_ready = bool(obs_videos)
    assets['obs_rewards'] = [
        {
            'id': reward_type,
            'title': title,
            'price': obs_prices[reward_type],
            'preset_price': (
                obs_prices['camera_filter_preset']
                if reward_type == 'camera_filter'
                else obs_prices['jumpscare_preset']
                if reward_type == 'jumpscare'
                else None
            ),
            'custom_price': (
                obs_prices['camera_filter_custom']
                if reward_type == 'camera_filter'
                else obs_prices['jumpscare_custom']
                if reward_type == 'jumpscare'
                else None
            ),
            'duration_seconds': (
                obs_pricing['camera_effect_durations'][OBS_DURATION_CATEGORIES[reward_type]]
                if reward_type in OBS_REWARD_TYPES
                else (
                    obs_pricing['jumpscare_hold_seconds']
                    + obs_pricing['jumpscare_fade_seconds']
                    if reward_type == 'jumpscare'
                    else None
                )
            ),
            'hold_seconds': (
                obs_pricing['jumpscare_hold_seconds']
                if reward_type == 'jumpscare'
                else None
            ),
            'fade_seconds': (
                obs_pricing['jumpscare_fade_seconds']
                if reward_type == 'jumpscare'
                else None
            ),
            'status': (
                'available'
                if (
                    (
                        obs_target_ready
                        if reward_type in OBS_REWARD_TYPES
                        else obs_video_ready
                        if reward_type in {
                            'video_show',
                            'video_hide',
                            'video_show_all',
                            'video_hide_all',
                        }
                        else True
                    )
                    and any(
                        obs_prices[price_key] >= 0
                        for price_key in (
                            ('camera_filter_preset', 'camera_filter_custom')
                            if reward_type == 'camera_filter'
                            else ('jumpscare_preset', 'jumpscare_custom')
                            if reward_type == 'jumpscare'
                            else (reward_type,)
                        )
                    )
                )
                else 'unavailable'
            ),
            'minimum_x_ratio': obs_pricing['minimum_x_ratio'],
            'maximum_x_ratio': obs_pricing['maximum_x_ratio'],
            'minimum_y_ratio': obs_pricing['minimum_y_ratio'],
            'maximum_y_ratio': obs_pricing['maximum_y_ratio'],
        }
        for reward_type, title in OBS_SHOP_REWARD_TYPES.items()
    ]
    assets['obs_videos'] = obs_videos
    assets['obs_filter_presets'] = obs_filter_presets
    mic_ready = obs_mic_source() is not None
    assets['obs_mic'] = {
        'presets': [MIC_DEFAULT_PRESET, *MIC_EFFECT_PRESETS],
        'semitone_range': list(MIC_SEMITONE_RANGE),
        'rewards': [
            {
                'id': reward_type,
                'price': obs_prices[MIC_PRICE_KEYS[reward_type]],
                'duration_seconds': (
                    obs_pricing['mic_effect_durations'][kind] if kind in MIC_DURATION_KINDS else None
                ),
                'status': (
                    'available'
                    if mic_ready and obs_prices[MIC_PRICE_KEYS[reward_type]] >= 0
                    else 'unavailable'
                ),
            }
            for reward_type, kind in MIC_REWARD_TYPES.items()
        ],
    }
    assets['jumpscare_presets'] = [
        {
            **preset,
            'price': apply_send_your_chaos_price(preset['use_price'], obs_capabilities),
        }
        for preset in load_jumpscare_presets(obs_pricing)
    ]
    return assets


def running_meme_favorite_order(user_id):
    favorite_records = list(colsoundfavorites.find({
        'user_id': user_id,
        'asset_type': 'running_meme',
    }))

    def added_order(favorite):
        created_at = favorite.get('created_at')
        if not isinstance(created_at, datetime):
            created_at = datetime.min.replace(tzinfo=timezone.utc)
        elif created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            created_at = created_at.astimezone(timezone.utc)
        return created_at, str(favorite.get('_id', ''))

    favorite_records.sort(key=added_order)
    return {
        favorite['asset_id']: index
        for index, favorite in enumerate(favorite_records)
        if isinstance(favorite.get('asset_id'), ObjectId)
    }


def list_usable_running_meme_items(account, pricing=None):
    settings = pricing if pricing is not None else load_point_pricing()
    favorite_order = running_meme_favorite_order(account['_id'])
    items = []
    for item in colrunningmemes.find({}):
        if not can_use_asset(account, 'running_meme', item):
            continue
        try:
            entry = serialize_running_meme_item(item, settings, account)
        except (OSError, ValueError):
            logger.warning(
                'Skipping running-meme position %s with invalid asset metadata',
                item.get('_id'),
            )
            continue
        if not entry['asset_exists']:
            continue
        entry.update({
            'asset_id': str(item['_id']),
            'name': item.get('display_name', ''),
            'favorite': item['_id'] in favorite_order,
        })
        items.append(entry)

    items.sort(key=lambda item: (
        (0, favorite_order[ObjectId(item['id'])])
        if item['favorite']
        else (
            1,
            natural_sort_key(item['name']),
            item['name'],
        )
    ))
    random_prices = resolve_random_running_meme_prices(settings, account)
    return items, {
        'id': 'random',
        'available': len(items) >= 2,
        'icon': '/img/run/random.png',
        **random_prices,
    }


def random_favorite_running_meme(items, pricing, account):
    return {
        'id': 'random_favorite',
        'available': sum(item['favorite'] for item in items) >= 2,
        **resolve_random_running_meme_prices(pricing, account, favorite=True),
    }


def ensure_asset_ownership(ownership):
    try:
        colassetownership.insert_one(dict(ownership))
    except DuplicateKeyError:
        if not colassetownership.find_one(ownership):
            raise


def broadcast_proposed_asset(asset_type, asset, socketio):
    if not socketio:
        return
    socketio.emit('asset_catalog_changed', {'asset_type': asset_type})
    if asset_type == 'emoji':
        emoji_name = asset['name']
        colchat.update_many(
            {'literal_emojis': emoji_name},
            {'$pull': {'literal_emojis': emoji_name}},
        )
        for message in lastmessages:
            if emoji_name in message.get('literal_emojis', []):
                message['literal_emojis'] = [
                    name for name in message['literal_emojis']
                    if name != emoji_name
                ]
        socketio.emit('chat_history', add_current_ranks(list(lastmessages)))


def has_archive_entitlement(account, kind, feature='access'):
    if kind not in ARCHIVE_KINDS or feature not in ('access', 'download'):
        return False
    if not isinstance(account, dict) or not isinstance(account.get('_id'), ObjectId):
        return False
    identity = {'user_id': account['_id'], 'asset_type': 'archive'}
    if not colassetownership.find_one({**identity, 'asset_id': f'{kind}_access'}):
        return False
    return feature == 'access' or bool(
        colassetownership.find_one({**identity, 'asset_id': f'{kind}_download'})
    )


def purchase_catalog_asset(account, asset_type, asset_id, request_id, expected_price=None, socketio=None):
    if not isinstance(account, dict) or not isinstance(account.get('_id'), ObjectId):
        return {'status': 'error', 'message': 'Login required'}, 401
    if asset_type != 'archive' and has_permission(account, 'admin_console'):
        return {'status': 'error', 'message': 'Admins already have access to all assets'}, 403
    if asset_type not in {'sound', 'emoji', 'theme', 'running_meme', 'archive'}:
        return {'status': 'error', 'message': 'Unsupported asset type'}, 400
    request_id = normalize_request_id(request_id)
    if not request_id:
        return {'status': 'error', 'message': 'A valid purchase request ID is required'}, 400
    if (asset_type == 'archive' and expected_price is None) or (expected_price is not None and (
        isinstance(expected_price, bool)
        or not isinstance(expected_price, int)
        or expected_price < 0
    )):
        return {'status': 'error', 'message': 'Expected price must be a non-negative whole number'}, 400
    if asset_type == 'archive':
        if not isinstance(asset_id, str) or asset_id not in ARCHIVE_PURCHASES:
            return {'status': 'error', 'message': 'Archive purchase not found'}, 404
        kind, feature = asset_id.rsplit('_', 1)
        if feature == 'download' and not has_archive_entitlement(account, kind):
            return {
                'status': 'error',
                'code': 'archive_access_required',
                'message': 'Unlock this gallery before buying its download.',
            }, 403
        asset = None
    else:
        try:
            asset_id = ObjectId(asset_id)
        except Exception:
            return {'status': 'error', 'message': 'Asset not found'}, 404
        asset = asset_collection(asset_type).find_one({'_id': asset_id})
        if not asset:
            return {'status': 'error', 'message': 'Asset not found'}, 404

    user_id = account['_id']
    identity = {'user_id': user_id, 'asset_type': asset_type, 'asset_id': asset_id}

    request_purchase = colshoppurchases.find_one({
        'user_id': user_id,
        'request_id': request_id,
    })
    if request_purchase and (
        request_purchase.get('asset_type') != asset_type
        or request_purchase.get('asset_id') != asset_id
    ):
        return {
            'status': 'error',
            'code': 'request_id_conflict',
            'message': 'This request ID belongs to a different purchase.',
        }, 409

    purchase = request_purchase or colshoppurchases.find_one(identity)
    if colassetownership.find_one(identity):
        current_user = colusers.find_one({'_id': user_id}) or account
        if purchase and (
            purchase.get('state') in {'reserved', 'charging', 'debited'}
            or (
                purchase.get('state') == 'completed'
                and current_user.get('pending_point_operation') == f"shop-purchase:{purchase['_id']}"
            )
        ):
            return _finish_catalog_purchase(purchase, account, socketio)
        return {
            'status': 'ok',
            'owned': True,
            'duplicate': True,
            'points': current_user.get('points', 0),
        }, 200

    if purchase and purchase.get('state') == 'completed':
        return _finish_catalog_purchase(purchase, account, socketio)
    if purchase and purchase.get('state') in {'reserved', 'charging', 'debited'}:
        return _finish_catalog_purchase(purchase, account, socketio)
    try:
        pricing = load_point_pricing()
        if asset_type == 'archive':
            price = 0 if has_permission(account, 'admin_console') else pricing['archive'][asset_id]
        elif asset_type == 'running_meme':
            asset_path = running_meme_asset_path(asset.get('filename'))
            uploaded_asset = colrunningmemeassets.find_one({
                '_id': asset.get('asset_id'),
                'filename': asset.get('filename'),
            })
            if (
                not uploaded_asset
                or not os.path.isfile(asset_path)
            ):
                return {
                    'status': 'error',
                    'code': 'asset_unavailable',
                    'message': 'This running meme is currently unavailable for purchase.',
                }, 403
            price = resolve_running_meme_prices(asset, pricing, account)['effective_purchase_price']
        else:
            price = resolve_catalog_asset_price(asset_type, asset, pricing)
    except ValueError as error:
        return {'status': 'error', 'message': str(error)}, 503
    if price == -1:
        return {
            'status': 'error',
            'code': 'asset_unavailable',
            'message': 'This asset is currently unavailable for purchase.',
        }, 403
    if expected_price is not None and expected_price != price:
        return {
            'status': 'error',
            'code': 'price_changed',
            'price': price,
            'message': 'The price changed. Review the updated price before buying.',
        }, 409

    if purchase and purchase.get('state') == 'rejected':
        try:
            colshoppurchases.update_one(
                {'_id': purchase['_id'], 'state': 'rejected'},
                {'$set': {
                    'request_id': request_id,
                    'price': price,
                    'state': 'reserved',
                    'failure': None,
                    'updated_at': datetime.now(timezone.utc),
                }},
            )
        except DuplicateKeyError:
            return {
                'status': 'error',
                'code': 'request_id_conflict',
                'message': 'This request ID belongs to a different purchase.',
            }, 409
        purchase = colshoppurchases.find_one({'_id': purchase['_id']})
        if not purchase or purchase.get('request_id') != request_id:
            return {'status': 'error', 'message': 'Purchase could not be reserved'}, 503
    elif not purchase:
        purchase = {
            **identity,
            'request_id': request_id,
            'price': price,
            'state': 'reserved',
            'created_at': datetime.now(timezone.utc),
        }
        try:
            colshoppurchases.insert_one(purchase)
            purchase = colshoppurchases.find_one({
                'user_id': user_id,
                'request_id': request_id,
            })
        except DuplicateKeyError:
            request_purchase = colshoppurchases.find_one({
                'user_id': user_id,
                'request_id': request_id,
            })
            if request_purchase and (
                request_purchase.get('asset_type') != asset_type
                or request_purchase.get('asset_id') != asset_id
            ):
                return {
                    'status': 'error',
                    'code': 'request_id_conflict',
                    'message': 'This request ID belongs to a different purchase.',
                }, 409
            purchase = request_purchase or colshoppurchases.find_one(identity)
            if not purchase:
                raise

    if not purchase:
        return {'status': 'error', 'message': 'Purchase could not be reserved'}, 503
    return _finish_catalog_purchase(purchase, account, socketio)


def _finish_catalog_purchase(purchase, account, socketio=None):
    user_id = account['_id']
    purchase_id = str(purchase['_id'])
    operation_id = f'shop-purchase:{purchase_id}'
    price = purchase['price']
    if isinstance(price, bool) or not isinstance(price, int) or price < 0:
        logger.error("Invalid stored shop purchase price for purchase %s", purchase_id)
        return {'status': 'error', 'message': 'Purchase could not be confirmed'}, 503

    current_user = colusers.find_one({'_id': user_id})
    if not current_user:
        return {'status': 'error', 'message': 'Account could not be loaded'}, 401
    if purchase.get('state') == 'completed' and current_user.get('pending_point_operation') != operation_id:
        ensure_asset_ownership({
            'user_id': user_id,
            'asset_type': purchase['asset_type'],
            'asset_id': purchase['asset_id'],
        })
        return {
            'status': 'ok',
            'owned': True,
            'duplicate': True,
            'points': current_user.get('points', 0),
        }, 200

    debited_user = None
    if price:
        if purchase.get('state') == 'reserved':
            colshoppurchases.update_one(
                {'_id': purchase['_id'], 'state': 'reserved'},
                {'$set': {
                    'state': 'charging',
                    'updated_at': datetime.now(timezone.utc),
                }},
            )
            purchase = colshoppurchases.find_one({'_id': purchase['_id']}) or purchase
            current_user = colusers.find_one({'_id': user_id}) or current_user
            if purchase.get('state') == 'completed' and current_user.get('pending_point_operation') != operation_id:
                return {
                    'status': 'ok',
                    'owned': True,
                    'duplicate': True,
                    'points': current_user.get('points', 0),
                }, 200
        if purchase_id in current_user.get('shop_purchase_ids', []):
            debited_user = current_user
        else:
            if current_user.get('pending_point_operation'):
                return {
                    'status': 'error',
                    'message': 'A previous point action is still being processed. Retry this purchase in a moment.',
                    'points': current_user.get('points', 0),
                }, 409
            if purchase.get('state') == 'debited':
                logger.error("Shop purchase %s lost its pending point operation", purchase_id)
                return {'status': 'error', 'message': 'Purchase could not be confirmed'}, 503
            debited_user = colusers.find_one_and_update(
                {
                    '_id': user_id,
                    '$expr': {'$gte': [{'$ifNull': ['$points', 0]}, price]},
                    'shop_purchase_ids': {'$ne': purchase_id},
                    '$or': [
                        {'pending_point_operation': {'$exists': False}},
                        {'pending_point_operation': None},
                    ],
                },
                {
                    '$inc': {'points': -price},
                    '$set': {'pending_point_operation': operation_id},
                    '$addToSet': {'shop_purchase_ids': purchase_id},
                },
                return_document=ReturnDocument.AFTER,
            )
            if not debited_user:
                current_user = colusers.find_one({'_id': user_id})
                if not current_user:
                    return {'status': 'error', 'message': 'Account could not be loaded'}, 401
                if purchase_id in current_user.get('shop_purchase_ids', []):
                    debited_user = current_user
                elif current_user.get('pending_point_operation'):
                    return {
                        'status': 'error',
                        'message': 'A previous point action is still being processed. Retry this purchase in a moment.',
                        'points': current_user.get('points', 0),
                    }, 409
                else:
                    colshoppurchases.update_one(
                        {'_id': purchase['_id'], 'state': {'$in': ['reserved', 'charging']}},
                        {'$set': {
                            'state': 'rejected',
                            'failure': 'insufficient_points',
                            'updated_at': datetime.now(timezone.utc),
                        }},
                    )
                    balance = current_user.get('points', 0)
                    return {
                        'status': 'error',
                        'code': 'insufficient_points',
                        'message': f"This asset costs {_format_points(price)} points. You have {_format_points(balance)} points.",
                        'points': balance,
                    }, 402

        if purchase.get('state') in {'reserved', 'charging'}:
            balance_after = (
                debited_user.get('points', 0)
                if debited_user
                else current_user.get('points', 0)
            )
            colshoppurchases.update_one(
                {'_id': purchase['_id'], 'state': {'$in': ['reserved', 'charging']}},
                {'$set': {
                    'state': 'debited',
                    'balance_after': balance_after,
                    'updated_at': datetime.now(timezone.utc),
                }},
            )
            purchase = colshoppurchases.find_one({'_id': purchase['_id']}) or purchase

    ownership = {
        'user_id': user_id,
        'asset_type': purchase['asset_type'],
        'asset_id': purchase['asset_id'],
    }
    try:
        ensure_asset_ownership(ownership)
    except Exception:
        logger.exception("Could not grant asset ownership for shop purchase %s", purchase_id)
        return {'status': 'error', 'message': 'Purchase is being finalized; retry shortly.'}, 503

    colshoppurchases.update_one(
        {'_id': purchase['_id'], 'state': {'$in': ['reserved', 'debited', 'completed']}},
        {'$set': {
            'state': 'completed',
            'completed_at': datetime.now(timezone.utc),
            'updated_at': datetime.now(timezone.utc),
        }},
    )
    completed_purchase = colshoppurchases.find_one({'_id': purchase['_id']})
    if not completed_purchase or completed_purchase.get('state') != 'completed':
        logger.error("Could not finalize shop purchase %s", purchase_id)
        return {'status': 'error', 'message': 'Purchase is being finalized; retry shortly.'}, 503
    purchase = completed_purchase

    if price:
        try:
            record_point_transaction(
                user_id,
                str(uuid.uuid5(uuid.NAMESPACE_URL, f"shop-purchase:{purchase_id}")),
                'shop_purchase',
                -price,
                purchase.get('balance_after', current_user.get('points', 0) - price),
                asset_type=purchase['asset_type'],
                asset_id=str(purchase['asset_id']),
                purchase_id=purchase_id,
            )
        except Exception:
            logger.exception("Could not record point ledger entry for shop purchase %s", purchase_id)
            return {'status': 'error', 'message': 'Purchase is being finalized; retry shortly.'}, 503
        _clear_pending_point_operation(user_id, operation_id)

    current_user = colusers.find_one({'_id': user_id}) or current_user
    if debited_user and socketio:
        try:
            emit_points_changed(socketio, current_user)
        except Exception:
            logger.exception("Shop purchase point notification failed for %s", user_id)
    return {
        'status': 'ok',
        'owned': True,
        'duplicate': False,
        'points': current_user.get('points', 0),
    }, 200


def _button_press_result(user, duplicate):
    role = get_user_role(user)
    return {
        'status': 'ok',
        'duplicate': duplicate,
        'points': user.get('points', 0),
        'rank': role.get('rank', 'User') if role else 'User',
        'rank_color': role.get('color') if role else None,
        **public_usage_cost_fields(user),
    }


def _button_press_failure(status, code, message, points=None):
    result = {'status': 'error', 'code': code, 'message': message}
    if points is not None:
        result['points'] = points
    return result, status


def _reject_button_press(action, status, code, message, points=None):
    colbuttonactions.update_one(
        {'_id': action['_id'], 'state': 'reserved'},
        {'$set': {
            'state': 'rejected',
            'failure_status': status,
            'failure_code': code,
            'failure_message': message,
            'updated_at': datetime.now(timezone.utc),
        }},
    )
    return _button_press_failure(status, code, message, points)


def _finish_button_press(action, socketio=None):
    action = colbuttonactions.find_one({'_id': action['_id']}) or action
    user_id = action['user_id']
    if action.get('state') == 'completed':
        user = colusers.find_one({'_id': user_id})
        if not user:
            return _button_press_failure(401, 'account_missing', 'Account could not be loaded')
        return _button_press_result(user, True), 200
    if action.get('state') == 'rejected':
        return _button_press_failure(
            action.get('failure_status', 409),
            action.get('failure_code', 'button_press_failed'),
            action.get('failure_message', 'Button press could not be completed.'),
        )

    price = action.get('price')
    if isinstance(price, bool) or not isinstance(price, int) or price < 0:
        logger.error('Invalid stored Button press price for action %s', action.get('_id'))
        return _button_press_failure(503, 'button_press_pending', 'Button press could not be confirmed; retry shortly.')

    operation_id = f"button-press:{action['_id']}"
    user = colusers.find_one({'_id': user_id})
    if not user:
        return _button_press_failure(401, 'account_missing', 'Account could not be loaded')

    if action.get('state') == 'reserved':
        if user.get('pending_point_operation') == operation_id:
            debited_user = user
        else:
            current_role = get_user_role(user)
            if not current_role or current_role.get('_id') != action.get('source_rank_id'):
                return _reject_button_press(
                    action,
                    409,
                    'rank_changed',
                    'Your rank changed before the Button press completed. No points were charged.',
                    user.get('points', 0),
                )
            if user.get('pending_point_operation'):
                return _button_press_failure(
                    409,
                    'point_action_pending',
                    'A previous point action is still being processed. Retry the Button press shortly.',
                    user.get('points', 0),
                )

            user_query = {'_id': user_id}
            for field in ('rank_id', 'rank'):
                user_query[field] = (
                    user[field]
                    if field in user
                    else {'$exists': False}
                )
            user_query.update({
                '$expr': {'$gte': [{'$ifNull': ['$points', 0]}, price]},
                '$or': [
                    {'pending_point_operation': {'$exists': False}},
                    {'pending_point_operation': None},
                ],
            })
            debited_user = colusers.find_one_and_update(
                user_query,
                {
                    '$inc': {'points': -price},
                    '$set': {
                        'rank_id': action['target_rank_id'],
                        'pending_point_operation': operation_id,
                    },
                    '$unset': {'rank': ''},
                },
                return_document=ReturnDocument.AFTER,
            )
            if not debited_user:
                latest_action = colbuttonactions.find_one({'_id': action['_id']}) or action
                if latest_action.get('state') == 'completed':
                    latest_user = colusers.find_one({'_id': user_id})
                    if latest_user:
                        return _button_press_result(latest_user, True), 200
                user = colusers.find_one({'_id': user_id})
                if not user:
                    return _button_press_failure(401, 'account_missing', 'Account could not be loaded')
                if user.get('pending_point_operation') == operation_id:
                    debited_user = user
                elif user.get('pending_point_operation'):
                    return _button_press_failure(
                        409,
                        'point_action_pending',
                        'A previous point action is still being processed. Retry the Button press shortly.',
                        user.get('points', 0),
                    )
                else:
                    current_role = get_user_role(user)
                    if not current_role or current_role.get('_id') != action.get('source_rank_id'):
                        return _reject_button_press(
                            action,
                            409,
                            'rank_changed',
                            'Your rank changed before the Button press completed. No points were charged.',
                            user.get('points', 0),
                        )
                    if user.get('points', 0) < price:
                        return _reject_button_press(
                            action,
                            402,
                            'insufficient_points',
                            f"The Button costs {_format_points(price)} points. You have {_format_points(user.get('points', 0))} points.",
                            user.get('points', 0),
                        )
                    return _button_press_failure(
                        409,
                        'button_press_pending',
                        'Button press could not be confirmed; retry shortly.',
                        user.get('points', 0),
                    )

        colbuttonactions.update_one(
            {'_id': action['_id'], 'state': 'reserved'},
            {'$set': {
                'state': 'debited',
                'balance_after': debited_user.get('points', 0),
                'updated_at': datetime.now(timezone.utc),
            }},
        )
        action = colbuttonactions.find_one({'_id': action['_id']}) or action
        if action.get('state') not in {'debited', 'completed'}:
            logger.error('Could not mark Button press %s as debited', action.get('_id'))
            return _button_press_failure(
                503,
                'button_press_pending',
                'Button press could not be confirmed; retry shortly.',
                debited_user.get('points', 0),
            )

    if price:
        try:
            record_point_transaction(
                user_id,
                str(uuid.uuid5(uuid.NAMESPACE_URL, f"button-press:{action['_id']}")),
                'button_press',
                -price,
                action.get('balance_after', user.get('points', 0) - price),
                button_action_id=str(action['_id']),
                rank_before=action['source_rank'],
                rank_after=action['target_rank'],
            )
        except Exception:
            logger.exception('Could not record Button press point transaction %s', action.get('_id'))
            return _button_press_failure(
                503,
                'button_press_pending',
                'Button press is being finalized; retry shortly.',
                user.get('points', 0),
            )
    _clear_pending_point_operation(user_id, operation_id)

    user = colusers.find_one({'_id': user_id})
    if not user:
        return _button_press_failure(401, 'account_missing', 'Account could not be loaded')
    username = action['username']
    action_id = str(action['_id'])
    rank_changed = action['source_rank_id'] != action['target_rank_id']
    if rank_changed and not emit_chat_activity(
        socketio,
        f"{username}'s rank changed to {action['target_rank']}.",
        activity_id=f'button-press:{action_id}:rank',
    ):
        return _button_press_failure(
            503,
            'button_press_pending',
            'Button press is being finalized; retry shortly.',
            user.get('points', 0),
        )
    if not emit_chat_activity(
        socketio,
        f'{username} JUST PRESSED THE BUTTON!!!',
        rainbow=True,
        activity_id=f'button-press:{action_id}:button',
    ):
        return _button_press_failure(
            503,
            'button_press_pending',
            'Button press is being finalized; retry shortly.',
            user.get('points', 0),
        )

    role = get_user_role(user)
    if socketio and rank_changed:
        socketio.emit('rank_changed', {
            'username': username,
            'rank': role.get('rank', 'User') if role else 'User',
            'rank_color': role.get('color') if role else None,
            'permissions': public_role_permissions(user),
            **public_usage_cost_fields(user),
        })
    emit_points_changed(socketio, user)
    completion = colbuttonactions.update_one(
        {'_id': action['_id'], 'state': 'debited'},
        {'$set': {
            'state': 'completed',
            'completed_at': datetime.now(timezone.utc),
            'updated_at': datetime.now(timezone.utc),
        }},
    )
    completed_action = colbuttonactions.find_one({'_id': action['_id']})
    if not completed_action or completed_action.get('state') != 'completed':
        logger.error('Could not finalize Button press %s', action.get('_id'))
        return _button_press_failure(
            503,
            'button_press_pending',
            'Button press is being finalized; retry shortly.',
            user.get('points', 0),
        )
    if socketio and completion.matched_count:
        socketio.emit('button_reward_audio', {'action_id': action_id})
    return _button_press_result(user, False), 200


def press_point_shop_button(account, request_id, socketio=None):
    if not isinstance(account, dict) or not isinstance(account.get('_id'), ObjectId):
        return _button_press_failure(401, 'login_required', 'Login required')
    request_id = normalize_request_id(request_id)
    if not request_id:
        return _button_press_failure(400, 'invalid_request_id', 'A valid Button press request ID is required')

    existing = colbuttonactions.find_one({
        'user_id': account['_id'],
        'request_id': request_id,
    })
    if existing:
        return _finish_button_press(existing, socketio)

    user = colusers.find_one({'_id': account['_id']})
    if not user:
        return _button_press_failure(401, 'account_missing', 'Account could not be loaded')
    role = get_user_role(user)
    if not role or not isinstance(role.get('_id'), ObjectId):
        return _button_press_failure(503, 'rank_unavailable', 'Your rank could not be verified.')
    if role_permissions(user) is None:
        return _button_press_failure(503, 'rank_unavailable', 'Your rank permissions could not be verified.')

    roles_by_name = {
        item['rank'].casefold(): item
        for item in colranks.find({}, {'rank': 1, 'staff': 1})
        if isinstance(item.get('rank'), str)
    }
    keeps_rank = has_permission(user, 'admin_console')  # admins press it without changing rank
    special_role_ids = {
        roles_by_name[name]['_id']
        for name in ('streamerling', 'streamerling moderator')
        if name in roles_by_name
    }
    if role['_id'] in special_role_ids:
        return _button_press_failure(
            409,
            'special_rank_already_assigned',
            'You already have a special rank and cannot press the Button again.',
            user.get('points', 0),
        )

    user_role = roles_by_name.get('user')
    vip_role = roles_by_name.get('vip')
    moderator_role_ids = {
        roles_by_name[name]['_id']
        for name in ('moderator', 'mod', 'vip moderator')
        if name in roles_by_name
    }
    if keeps_rank:
        destination_name = None
    elif role['_id'] in moderator_role_ids:
        destination_name = 'streamerling moderator'
    elif (
        user_role and role['_id'] == user_role['_id']
        or vip_role and role['_id'] == vip_role['_id']
    ):
        destination_name = 'streamerling'
    else:
        return _button_press_failure(
            403,
            'rank_not_eligible',
            'Your rank is not eligible to press the Button.',
            user.get('points', 0),
        )

    destination_role = role if keeps_rank else roles_by_name.get(destination_name)
    destination_permissions = (
        colpermissions.find_one({'rank_id': destination_role['_id']})
        if destination_role
        else None
    )
    destination_capabilities = validated_role_capabilities(
        destination_role,
        destination_permissions,
    ) if destination_role else None
    if not keeps_rank and (
        not destination_role
        or destination_capabilities is None
        or destination_capabilities['rank_immutable']
        or destination_role.get('staff') is not (destination_name == 'streamerling moderator')
    ):
        return _button_press_failure(503, 'rank_unavailable', 'The Button reward rank is not configured.')

    try:
        pricing = load_point_pricing()
    except ValueError as error:
        return _button_press_failure(503, 'pricing_unavailable', str(error))
    price = pricing['catalog']['button']['press']
    if price == -1:
        return _button_press_failure(
            403,
            'button_unavailable',
            'The Button is currently unavailable.',
            user.get('points', 0),
        )

    action = {
        'user_id': user['_id'],
        'username': user.get('username', ''),
        'request_id': request_id,
        'price': price,
        'source_rank_id': role['_id'],
        'source_rank': role['rank'],
        'target_rank_id': destination_role['_id'],
        'target_rank': destination_role['rank'],
        'state': 'reserved',
        'created_at': datetime.now(timezone.utc),
    }
    created_action = False
    try:
        colbuttonactions.insert_one(action)
        created_action = True
    except DuplicateKeyError:
        action = colbuttonactions.find_one({
            'user_id': user['_id'],
            'request_id': request_id,
        })
        if not action:
            raise
    if created_action and socketio:
        socketio.emit('button_press_audio', {'action_id': str(action['_id'])})
    return _finish_button_press(action, socketio)


def resolve_proposal_reward(proposal_type, item_id=None, pricing=None):
    settings = pricing if pricing is not None else load_point_pricing()
    rewards = settings['proposal_rewards'].get(proposal_type)
    if rewards is None:
        raise ValueError(f'Unsupported proposal type: {proposal_type}')
    return rewards['items'].get(item_id, rewards['default'])


def is_price_available(price):
    return isinstance(price, int) and not isinstance(price, bool) and price >= 0


def can_manage_target_role(actor, target, capability, non_staff_capability):
    target_role = get_user_role(target)
    if not target_role or not isinstance(target_role.get('_id'), ObjectId):
        return False, None
    target_permissions = colpermissions.find_one({'rank_id': target_role['_id']})
    target_caps = validated_role_capabilities(target_role, target_permissions)
    if target_caps is None or target_caps['rank_immutable']:
        return False, target_role
    if target_role.get('staff') is True:
        allowed = str(target_role['_id']) in permitted_role_ids(actor, capability)
    elif target_role.get('staff') is False:
        allowed = has_permission(actor, non_staff_capability)
    else:
        allowed = False
    return allowed, target_role


def seed_role_permissions():
    user_role = find_role('User')
    user_color = (
        user_role.get('color')
        if user_role and isinstance(user_role.get('color'), str)
        else '#2c46d5'
    )
    configured_ranks = (
        ('Streamerling', user_color, False),
        ('Streamerling Moderator', '#86cecb', True),
        ('VIP Moderator', '#ababab', True),
    )
    for rank_name, color, staff in configured_ranks:
        role = find_role(rank_name)
        if role:
            updates = {'rank': rank_name, 'staff': staff}
            if rank_name in {'Streamerling Moderator', 'VIP Moderator'}:
                updates['color'] = color
            elif not isinstance(role.get('color'), str):
                updates['color'] = color
            colranks.update_one(
                {'_id': role['_id']},
                {'$set': updates},
            )
        else:
            try:
                colranks.update_one(
                    {'rank': rank_name},
                    {'$setOnInsert': {
                        'rank': rank_name,
                        'color': color,
                        'staff': staff,
                    }},
                    upsert=True,
                )
            except DuplicateKeyError:
                if not find_role(rank_name):
                    raise

    user_role = find_role('User')
    if user_role:
        colranks.update_one(
            {'_id': user_role['_id']},
            {'$set': {'color': '#2c46d5'}},
        )

    roles = list(colranks.find({}, {'rank': 1, 'staff': 1}))
    for role in roles:
        if (
            not isinstance(role.get('_id'), ObjectId)
            or not isinstance(role.get('rank'), str)
            or 'staff' in role
        ):
            continue
        role_name = role['rank'].casefold()
        is_admin_role = role_name == 'admin'
        is_moderator_role = role_name in {'mod', 'moderator', 'vip moderator', 'streamerling moderator'}
        staff = is_admin_role or is_moderator_role
        colranks.update_one(
            {'_id': role['_id'], 'staff': {'$exists': False}},
            {'$set': {'staff': staff}},
        )
        role['staff'] = staff

    role_ids_by_kind = {
        kind: [
            role['_id']
            for role in roles
            if isinstance(role.get('rank'), str) and role['rank'].casefold() in names
        ]
        for kind, names in {
            'admin': {'admin'},
            'moderator': {'mod', 'moderator', 'vip moderator', 'streamerling moderator'},
            'vip': {'vip'},
            'user': {'user'},
        }.items()
    }
    admin_editable_staff_role_ids = [
        role['_id']
        for role in roles
        if isinstance(role.get('rank'), str)
        and role.get('staff') is True
        and role['rank'].casefold() != 'admin'
    ]
    for role in roles:
        if not isinstance(role.get('_id'), ObjectId) or not isinstance(role.get('rank'), str):
            continue
        role_name = role['rank'].casefold()
        is_admin_role = role_name == 'admin'
        is_moderator_role = role_name in {'mod', 'moderator', 'vip moderator', 'streamerling moderator'}
        is_special_discount_role = role_name in {
            'vip',
            'vip moderator',
            'streamerling',
            'streamerling moderator',
        }

        capabilities = {
            'view_ranks': True,
            'panel_access': is_admin_role or is_moderator_role,
            'admin_console': is_admin_role,
            'inspect_users': is_admin_role or is_moderator_role,
            'manage_timeouts': is_admin_role or is_moderator_role,
            'timeout_non_staff': is_admin_role or is_moderator_role,
            'timeout_staff_role_ids': role_ids_by_kind['moderator'] if is_admin_role else [],
            'manage_ranks': is_admin_role or is_moderator_role,
            'assign_non_staff_rank': is_admin_role or is_moderator_role,
            'assign_special_rank': is_admin_role,
            'edit_non_staff_rank': is_admin_role or is_moderator_role,
            'edit_staff_role_ids': admin_editable_staff_role_ids if is_admin_role else [],
            'edit_self': False,
            'rank_immutable': is_admin_role,
            'adjust_points': is_admin_role,
            'reset_password': is_admin_role,
            'stream_control': is_admin_role,
            'free_actions': list(ACTION_COSTS) if is_admin_role else [],
            'discount_percent': 50 if is_special_discount_role else 0,
        }
        colpermissions.update_one(
            {'rank_id': role['_id']},
            {'$setOnInsert': {
                'rank_id': role['_id'],
                'capabilities': capabilities,
                'schema_version': 1,
            }},
            upsert=True,
        )
        if is_admin_role:
            colpermissions.update_one(
                {'rank_id': role['_id']},
                {'$set': {
                    'capabilities.edit_staff_role_ids': admin_editable_staff_role_ids,
                }},
            )
            vip_moderator_ids = [
                candidate['_id'] for candidate in roles
                if isinstance(candidate.get('rank'), str)
                and candidate['rank'].casefold() == 'vip moderator'
            ]
            if vip_moderator_ids:
                colpermissions.update_one(
                    {'rank_id': role['_id']},
                    {'$addToSet': {
                        'capabilities.timeout_staff_role_ids': {'$each': vip_moderator_ids},
                    }},
                )
        colpermissions.update_one(
            {
                'rank_id': role['_id'],
                'capabilities.assign_special_rank': {'$exists': False},
            },
            {'$set': {'capabilities.assign_special_rank': is_admin_role}},
        )
        if is_special_discount_role:
            colpermissions.update_one(
                {'rank_id': role['_id']},
                {'$set': {'capabilities.discount_percent': 50}},
            )


def public_role_permissions(account):
    profile = role_permissions(account)
    if not profile:
        return None
    capabilities = dict(profile['capabilities'])
    for name in ('timeout_staff_role_ids', 'edit_staff_role_ids'):
        values = capabilities.get(name)
        capabilities[name] = (
            [str(value) for value in values]
            if isinstance(values, list) and all(isinstance(value, ObjectId) for value in values)
            else []
        )
    return {**profile, 'capabilities': capabilities}


def role_rank_is_immutable(role):
    permission = colpermissions.find_one({'rank_id': role['_id']})
    capabilities = validated_role_capabilities(role, permission)
    return capabilities is None or capabilities['rank_immutable']


def flush_pending_point_transactions(user):
    pending = user.get('pending_point_transactions', [])
    if not isinstance(pending, list):
        raise ValueError("Invalid pending point transaction journal")
    for transaction in pending:
        if not isinstance(transaction, dict):
            raise ValueError("Invalid pending point transaction")
        details = {
            key: value
            for key, value in transaction.items()
            if key not in {'request_id', 'action_type', 'amount', 'balance_after'}
        }
        record_point_transaction(
            user['_id'],
            transaction['request_id'],
            transaction['action_type'],
            transaction['amount'],
            transaction['balance_after'],
            **details,
        )
        colusers.update_one(
            {'_id': user['_id'], 'pending_point_transactions.request_id': transaction['request_id']},
            {'$pull': {'pending_point_transactions': {'request_id': transaction['request_id']}}},
        )
    return True


def flush_all_pending_point_transactions():
    for user in colusers.find(
        {'pending_point_transactions.0': {'$exists': True}},
        {'_id': 1, 'pending_point_transactions': 1},
    ):
        try:
            flush_pending_point_transactions(user)
        except Exception:
            logger.exception("Pending point transaction flush failed for user %s", user.get('_id'))


def get_action_cost(action, account, sound_asset=None, pricing=None):
    profile = role_permissions(account)
    capabilities = profile.get('capabilities', {}) if profile else {}
    if capabilities.get('admin_console') is True:
        return 0
    free_actions = capabilities.get('free_actions')
    if isinstance(free_actions, list) and action in free_actions:
        return 0
    settings = pricing if pricing is not None else load_point_pricing()
    cost = (
        resolve_sound_play_price(sound_asset, settings)
        if action == 'soundmeme' and sound_asset is not None
        else settings['send_your_chaos'][action]
    )
    if cost == -1:
        return -1
    return apply_capability_discount(cost, capabilities)


def public_usage_cost_fields(account):
    if has_permission(account, 'admin_console'):
        return {}
    return {'usage_costs': {action: get_action_cost(action, account) for action in ACTION_COSTS}}


def record_point_transaction(user_id, request_id, action_type, amount, balance_after, **details):
    colpointtransactions.update_one(
        {'user_id': user_id, 'request_id': request_id},
        {
            '$setOnInsert': {
                'user_id': user_id,
                'request_id': request_id,
                'action_type': action_type,
                'amount': amount,
                'balance_after': balance_after,
                'state': 'applied',
                'timestamp': datetime.now(timezone.utc),
                **details,
            },
        },
        upsert=True,
    )


def get_paid_action_cost(action_type, account, point_cost_override=None):
    if point_cost_override is not None:
        if point_cost_override >= 0 and has_permission(account, 'admin_console'):
            return 0
        return point_cost_override
    return get_action_cost(action_type, account)


def accept_paid_action(
    action_collection,
    account,
    request_id,
    document,
    socketio=None,
    point_cost_override=None,
):
    user_id = account['_id']
    existing = action_collection.find_one({'user_id': user_id, 'request_id': request_id})
    if existing and any(
        existing.get(key) != value
        for key, value in document.items()
        if key not in {'timestamp', 'created', 'done'}
    ):
        return {
            'status': 'error',
            'code': 'request_id_conflict',
            'message': 'This request ID belongs to a different action. Retry the action.',
        }, 409
    if existing and existing.get('state') in {'failed', 'refunded'}:
        return {
            'status': 'error',
            'code': 'action_failed',
            'message': 'The previous action failed. Retry it to submit a new request.',
        }, 409
    if existing and existing.get('state') == 'rejected':
        current_user = colusers.find_one({'_id': user_id}) or account
        balance = current_user.get('points', 0)
        cost = existing.get('point_cost', 0)
        if existing.get('rejection_reason') == 'unavailable' or cost == -1:
            return {
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'This action is currently unavailable.',
                'points': balance,
            }, 403
        return {
            'status': 'error',
            'code': 'insufficient_points',
            'message': f"This action costs {_format_points(cost)} points. You have {_format_points(balance)} points.",
            'points': balance,
        }, 402
    if existing and existing.get('state') == 'accepted':
        current_user = colusers.find_one({'_id': user_id}) or account
        if existing.get('charged') and existing.get('point_cost', 0):
            record_point_transaction(
                user_id,
                str(uuid.uuid5(uuid.NAMESPACE_URL, f"paid-action:{user_id}:{request_id}")),
                existing['action_type'],
                -existing['point_cost'],
                existing.get('balance_after', current_user.get('points', 0)),
                source_request_id=request_id,
            )
        _clear_pending_point_operation(user_id, request_id)
        return {
            'status': 'ok',
            'points': current_user.get('points', 0),
            'charged': bool(existing.get('charged')),
            'duplicate': True,
        }, 200

    if existing is None:
        if document.get('action_type') in {'normalmeme', 'facemememe'}:
            transaction_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"paid-action:{user_id}:{request_id}"))
            transaction = colpointtransactions.find_one({'user_id': user_id, 'request_id': transaction_id})
            if transaction and transaction.get('action_type') == document['action_type']:
                return {
                    'status': 'error',
                    'code': 'action_already_processed',
                    'message': 'This meme request was already processed. Submit a new request.',
                }, 409
        cost = get_paid_action_cost(
            document['action_type'],
            account,
            point_cost_override,
        )
        if cost == -1:
            current_user = colusers.find_one({'_id': user_id}) or account
            return {
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'This action is currently unavailable.',
                'points': current_user.get('points', 0),
            }, 403
        action_document = {
            **document,
            'user_id': user_id,
            'request_id': request_id,
            'state': 'reserved',
            'point_cost': cost,
            'charged': False,
            'done': True,
        }
        try:
            action_collection.insert_one(action_document)
            existing = action_document
        except DuplicateKeyError:
            existing = action_collection.find_one({'user_id': user_id, 'request_id': request_id})
            if existing is None:
                raise

    cost = existing.get('point_cost')
    if cost is None:
        cost = get_paid_action_cost(
            existing['action_type'],
            account,
            point_cost_override,
        )
    if cost == -1:
        current_user = colusers.find_one({'_id': user_id}) or account
        action_collection.update_one(
            {'user_id': user_id, 'request_id': request_id, 'state': 'reserved'},
            {'$set': {
                'state': 'rejected',
                'rejection_reason': 'unavailable',
                'done': True,
            }},
        )
        return {
            'status': 'error',
            'code': 'action_unavailable',
            'message': 'This action is currently unavailable.',
            'points': current_user.get('points', 0),
        }, 403
    charged = bool(existing.get('charged'))
    debited_user = None
    if cost and not charged:
        current_user = colusers.find_one({'_id': user_id})
        if not current_user:
            return {'status': 'error', 'message': 'Account could not be loaded'}, 401
        if current_user.get('pending_point_operation') == request_id:
            charged = True
        elif current_user.get('pending_point_operation'):
            return {
                'status': 'error',
                'message': 'A previous point action is still being processed. Retry this action in a moment.',
                'points': current_user.get('points', 0),
            }, 409
        else:
            debited_user = colusers.find_one_and_update(
                {
                    '_id': user_id,
                    '$expr': {'$gte': [{'$ifNull': ['$points', 0]}, cost]},
                    '$or': [
                        {'pending_point_operation': {'$exists': False}},
                        {'pending_point_operation': None},
                    ],
                },
                {
                    '$inc': {'points': -cost},
                    '$set': {'pending_point_operation': request_id},
                },
                return_document=ReturnDocument.AFTER,
            )
            if debited_user:
                charged = True
            else:
                current_user = colusers.find_one({'_id': user_id})
                if not current_user:
                    return {'status': 'error', 'message': 'Account could not be loaded'}, 401
                if current_user.get('pending_point_operation'):
                    return {
                        'status': 'error',
                        'message': 'A previous point action is still being processed. Retry this action in a moment.',
                        'points': current_user.get('points', 0),
                    }, 409
                balance = current_user.get('points', 0)
                action_collection.update_one(
                    {'user_id': user_id, 'request_id': request_id, 'state': 'reserved'},
                    {'$set': {'state': 'rejected', 'done': True}},
                )
                return {
                    'status': 'error',
                    'code': 'insufficient_points',
                    'message': f"This action costs {_format_points(cost)} points. You have {_format_points(balance)} points.",
                    'points': balance,
                }, 402

    accepted_fields = {'state': 'accepted', 'charged': charged, 'done': False}
    current_user = colusers.find_one({'_id': user_id}) or account
    if charged and cost:
        accepted_fields['balance_after'] = (
            debited_user.get('points', 0)
            if debited_user
            else current_user.get('points', 0)
        )
    if existing.get('action_type') == 'tts':
        accepted_fields['created'] = 'no'
    result = action_collection.update_one(
        {'user_id': user_id, 'request_id': request_id, 'state': 'reserved'},
        {'$set': accepted_fields},
    )
    accepted = action_collection.find_one({'user_id': user_id, 'request_id': request_id})
    if not accepted or accepted.get('state') != 'accepted':
        logger.error("Could not finalize accepted action %s for user %s", request_id, user_id)
        return {'status': 'error', 'message': 'Action could not be confirmed. Retry the request.'}, 503
    current_user = colusers.find_one({'_id': user_id}) or account
    if charged and cost:
        record_point_transaction(
            user_id,
            str(uuid.uuid5(uuid.NAMESPACE_URL, f"paid-action:{user_id}:{request_id}")),
            accepted['action_type'],
            -cost,
            accepted.get('balance_after', current_user.get('points', 0)),
            source_request_id=request_id,
        )
    if cost:
        _clear_pending_point_operation(user_id, request_id)
    if result.matched_count and cost and socketio:
        try:
            emit_points_changed(socketio, current_user)
        except Exception:
            logger.exception("Point balance notification failed for %s", user_id)
    return {
        'status': 'ok',
        'points': current_user.get('points', 0),
        'charged': charged,
        'duplicate': False,
    }, 200


def refund_failed_action(action, action_collection, socketio=None):
    cost = action.get('point_cost', 0)
    user_id = action.get('user_id')
    request_id = action.get('request_id')
    if not action.get('charged') or not cost or not user_id or not request_id:
        return True

    result = colusers.update_one(
        {'_id': user_id, 'refunded_action_ids': {'$ne': request_id}},
        [{
            '$set': {
                'points': {'$add': [{'$ifNull': ['$points', 0]}, cost]},
                'refunded_action_ids': {
                    '$concatArrays': [{'$ifNull': ['$refunded_action_ids', []]}, [request_id]],
                },
            },
        }],
    )
    user = colusers.find_one({'_id': user_id})
    if not user or request_id not in user.get('refunded_action_ids', []):
        logger.error("Could not refund failed action %s for user %s", request_id, user_id)
        return False

    cost = action.get('point_cost', 0)
    if action.get('charged') and cost:
        record_point_transaction(
            user_id,
            str(uuid.uuid5(uuid.NAMESPACE_URL, f"paid-action-refund:{user_id}:{request_id}")),
            'action_refund',
            cost,
            user.get('points', 0),
            source_request_id=request_id,
        )
    action_collection.update_one(
        {'user_id': user_id, 'request_id': request_id},
        {'$set': {'refund_status': 'refunded'}},
    )
    if result.modified_count and socketio:
        try:
            emit_points_changed(socketio, user)
        except Exception:
            logger.exception("Refund balance notification failed for %s", user_id)
    return True


def refund_uncertain_obs_reward(job, socketio=None):
    if not isinstance(job, dict) or '_id' not in job:
        logger.error("Cannot return points because the uncertain OBS job could not be loaded")
        return 'pending'
    charged = bool(job.get('charged')) and job.get('point_cost', 0) > 0
    if not charged:
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'uncertain'},
            {'$set': {'refund_status': 'not_required'}},
        )
        return 'not_required'
    try:
        if not refund_failed_action(job, colobsrewardjobs, socketio):
            return 'pending'
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'uncertain'},
            {'$set': {'refund_status': 'refunded'}},
        )
        return 'refunded'
    except Exception:
        logger.exception(
            "Could not return points for uncertain OBS reward %s",
            job.get('request_id'),
        )
        return 'pending'


def finish_obs_media_action(job, result, account, socketio, processor, success_message):
    if job.get('execution_state') == 'pending':
        processor(job['_id'], socketio)
        job = colobsrewardjobs.find_one({'_id': job['_id']}) or job
    if (
        job.get('execution_state') == 'uncertain'
        and job.get('refund_status') not in {'refunded', 'not_required'}
    ):
        refund_uncertain_obs_reward(job, socketio)
        job = colobsrewardjobs.find_one({'_id': job['_id']}) or job

    response = {
        'status': 'ok',
        'points': result.get('points', account.get('points', 0)),
        'charged': result.get('charged', False),
        'execution_state': job.get('execution_state', 'unknown'),
    }
    if response['execution_state'] == 'uncertain':
        if job.get('refund_status') == 'refunded':
            current_user = colusers.find_one({'_id': account['_id']}) or account
            response.update({
                'points': current_user.get('points', response['points']),
                'charged': False,
                'message': (
                    'Purchase recorded, but OBS did not confirm the result. '
                    'Your points have been returned.'
                ),
            })
        elif job.get('refund_status') == 'not_required':
            response.update({
                'charged': False,
                'message': 'OBS did not confirm the result. No points were charged.',
            })
        else:
            response['message'] = (
                'OBS did not confirm the result. Your points are being returned; '
                'the refund will be retried.'
            )
    elif response['execution_state'] == 'pending':
        response['message'] = 'Purchase recorded and queued for OBS.'
    elif response['execution_state'] == 'processing':
        response['message'] = 'Purchase recorded and OBS is processing it.'
    elif response['execution_state'] == 'applied':
        response['message'] = success_message
    return response


def get_rank_color(rank):
    rank_key = rank.casefold()
    return next(
        (
            item.get('color')
            for item in colranks.find({}, {'rank': 1, 'color': 1})
            if item.get('rank', '').casefold() == rank_key
        ),
        None,
    )


def get_online_user_ranks():
    users = colusers.find(
        {'username': {'$in': list(onlineusers)}},
        {'username': 1, 'rank_id': 1, 'rank': 1},
    )
    roles_by_id, roles_by_name = get_rank_role_maps()
    result = {}
    for user in users:
        role = get_user_role(user, roles_by_id, roles_by_name)
        rank = role.get('rank', 'User') if role else 'User'
        result[user['username']] = {
            'rank': rank,
            'rank_color': role.get('color') if role else None,
        }
    return result


def add_current_ranks(messages):
    usernames = {
        message.get('user')
        for message in messages
        if message.get('system') is not True and message.get('user')
    }
    mentioned_usernames = {
        mentioned_username
        for message in messages
        if message.get('system') is not True and isinstance(message.get('message'), str)
        for mentioned_username in re.findall(r'@([\w]+)', message['message'])
    }
    usernames.update(mentioned_usernames)
    user_query = {'username': {'$in': list(usernames)}}
    if mentioned_usernames:
        user_query = {
            '$or': [
                {'username': {'$in': list(usernames)}},
                *[
                    {
                        'username': {
                            '$regex': f'^{re.escape(mentioned_username)}$',
                            '$options': 'i',
                        },
                    }
                    for mentioned_username in mentioned_usernames
                ],
            ],
        }
    users = {
        user['username'].casefold(): user
        for user in colusers.find(
            user_query,
            {'username': 1, 'rank_id': 1, 'rank': 1, 'visible_badge_id': 1},
        )
    }
    roles_by_id, roles_by_name = get_rank_role_maps()
    enriched = []
    for message in messages:
        if message.get('system') is True:
            enriched.append({
                key: value
                for key, value in message.items()
                if key not in {'rank', 'rank_color'}
            })
            continue

        message_username = message.get('user')
        user = users.get(message_username.casefold()) if isinstance(message_username, str) else None
        role = get_user_role(user, roles_by_id, roles_by_name) if user else None
        rank = role.get('rank', 'User') if role else None
        badge = None
        if user and user.get('visible_badge_id') is not None:
            try:
                badge_id = user['visible_badge_id']
                badge_id = badge_id if isinstance(badge_id, ObjectId) else ObjectId(str(badge_id))
                badge = serialize_badge(colbadges.find_one({'_id': badge_id}))
            except Exception:
                badge = None
        enriched_message = {
            **message,
            'rank': rank,
            'rank_color': role.get('color') if role else None,
        }
        mention_ranks = {}
        if isinstance(message.get('message'), str):
            for mentioned_username in re.findall(r'@([\w]+)', message['message']):
                mentioned_user = users.get(mentioned_username.casefold())
                mentioned_role = (
                    get_user_role(mentioned_user, roles_by_id, roles_by_name)
                    if mentioned_user
                    else None
                )
                if mentioned_role:
                    mention_ranks[mentioned_username.casefold()] = {
                        'rank': mentioned_role.get('rank', 'User'),
                        'rank_color': mentioned_role.get('color'),
                    }
        if mention_ranks:
            enriched_message['mention_ranks'] = mention_ranks
        else:
            enriched_message.pop('mention_ranks', None)
        if badge:
            enriched_message['badge'] = badge
        else:
            enriched_message.pop('badge', None)
        enriched.append(enriched_message)
    return enriched


def emit_chat_activity(socketio, message, actor=None, rainbow=False, activity_id=None):
    if not isinstance(message, str) or not message.strip():
        raise ValueError('Chat activity message must not be empty')
    if actor is not None and (not isinstance(actor, str) or not actor.strip()):
        raise ValueError('Chat activity actor must be a non-empty username')
    if not isinstance(rainbow, bool):
        raise ValueError('Chat activity rainbow flag must be a boolean')
    if activity_id is not None and (
        not isinstance(activity_id, str) or not activity_id.strip()
    ):
        raise ValueError('Chat activity ID must be a non-empty string')

    activity = {
        'system': True,
        'message': message.strip(),
        'timestamp': datetime.now(timezone.utc),
    }
    if actor is not None:
        activity['actor'] = actor
    if rainbow:
        activity['rainbow'] = True
    if activity_id is not None:
        activity['activity_id'] = activity_id

    try:
        insert_result = colchat.insert_one(activity)
    except DuplicateKeyError:
        existing = colchat.find_one({'activity_id': activity_id}) if activity_id else None
        if (
            not existing
            or existing.get('message') != activity['message']
            or (existing.get('rainbow') is True) != rainbow
        ):
            logger.error('Existing chat activity has a conflicting identity: %s', activity_id)
            return False
        return True
    except Exception:
        logger.exception('Could not persist chat activity')
        return False

    public_activity = {
        key: activity[key]
        for key in ('system', 'actor', 'message', 'rainbow')
        if key in activity
    }
    inserted_id = getattr(insert_result, 'inserted_id', None)
    if isinstance(inserted_id, ObjectId):
        public_activity['id'] = str(inserted_id)
    lastmessages.append(public_activity)
    if socketio:
        try:
            socketio.emit('chat_message', public_activity)
        except Exception:
            logger.exception('Could not broadcast chat activity')
    return True


def moderation_activity_prefix(actor):
    if not isinstance(actor, dict) or has_permission(actor, 'admin_console'):
        return ''
    role = get_user_role(actor)
    if not role or role.get('staff') is not True:
        return ''
    username = actor.get('username')
    return f'{username} ' if isinstance(username, str) and username else ''


# Kept in the database but not shown: deleted system lines, and "message deleted"
# placeholders that an admin removed as well.
NOT_IN_VISIBLE_CHAT = [{'deleted': True, 'system': True}, {'hidden': True}]


def serialize_chat_history_message(stored_message):
    if stored_message.get('hidden') is True:
        return None
    if stored_message.get('deleted') is True and stored_message.get('system') is True:
        return None
    if stored_message.get('deleted') is True:
        message = {
            'system': True,
            'message': 'message deleted',
            'deleted': True,
        }
    elif stored_message.get('system') is True:
        message = {'system': True, 'message': stored_message['message']}
        if isinstance(stored_message.get('actor'), str):
            message['actor'] = stored_message['actor']
        if stored_message.get('rainbow') is True:
            message['rainbow'] = True
    else:
        message = {
            'user': stored_message['user'],
            'message': stored_message['message'],
        }
        for key in ('literal_emojis', 'rank', 'rank_color'):
            if key in stored_message:
                message[key] = stored_message[key]
    if isinstance(stored_message.get('_id'), ObjectId):
        message['id'] = str(stored_message['_id'])
    return message


def refill_lastmessages():
    missing_count = MAX_MESSAGES - len(lastmessages)
    if missing_count <= 0:
        return 0
    cached_ids = [
        ObjectId(message['id'])
        for message in lastmessages
        if isinstance(message.get('id'), str) and ObjectId.is_valid(message['id'])
    ]
    history_query = {
        '_id': {'$nin': cached_ids},
        '$nor': NOT_IN_VISIBLE_CHAT,
    }
    refilled_count = 0
    older_messages = (
        colchat.find(history_query)
        .sort('timestamp', -1)
        .limit(missing_count)
    )
    for stored_message in older_messages:
        message = serialize_chat_history_message(stored_message)
        if message is not None:
            lastmessages.appendleft(message)
            refilled_count += 1
    return refilled_count


try:
    msgs = list(
        colchat.find({'$nor': NOT_IN_VISIBLE_CHAT})
        .sort('timestamp', -1)
        .limit(MAX_MESSAGES)
    )
    msgs.reverse()
    for m in msgs:
        message = serialize_chat_history_message(m)
        if message is not None:
            lastmessages.append(message)
except Exception as e:
    logger.error(f"Failed to load chat history: {e}")

def _save_chat_message(account, data, socketio):
    if not isinstance(data, dict):
        return {'status': 'error', 'message': 'Invalid chat message.'}, None
    user = account['username']
    message = data.get('message', '')
    message = message.strip() if isinstance(message, str) else ''
    if not message:
        return {'status': 'error', 'message': 'Enter a message before sending.'}, None
    if active_chat_timeout_until(account):
        logger.info("Blocked chat message from timed-out user %s", user)
        return {'status': 'error', 'message': 'You are currently timed out from chat.'}, None

    try:
        literal_emojis = []
        for emoji_name in set(re.findall(r':(\w+):', message)):
            emoji = colemojis.find_one({'name': emoji_name})
            is_unregistered_asset = emoji is None and legacy_emoji_exists(emoji_name)
            if (
                (emoji and not can_use_asset(account, 'emoji', emoji))
                or (is_unregistered_asset and not has_permission(account, 'admin_console'))
            ):
                literal_emojis.append(emoji_name)
        rank = get_user_rank(account)
        badge = None
        if account.get('visible_badge_id') is not None:
            try:
                badge_id = account['visible_badge_id']
                badge_id = badge_id if isinstance(badge_id, ObjectId) else ObjectId(str(badge_id))
                badge = serialize_badge(colbadges.find_one({'_id': badge_id}))
            except Exception:
                badge = None
        msgobj = {
            'user': user,
            'message': message,
            'literal_emojis': literal_emojis,
            'rank': rank,
            'rank_color': get_rank_color(rank),
            'timestamp': datetime.now(timezone.utc),
        }
        if badge:
            msgobj['badge'] = badge
        insert_result = colchat.insert_one(msgobj)
        queue_achievement_check(account.get('_id'))
    except Exception:
        logger.exception('Chat save failed for account %s', user)
        return {'status': 'error', 'message': 'Your message could not be saved. Please try again.'}, None

    public_message = {
        'user': user,
        'message': message,
        'literal_emojis': literal_emojis,
        'rank': rank,
        'rank_color': msgobj['rank_color'],
    }
    inserted_id = getattr(insert_result, 'inserted_id', None)
    if isinstance(inserted_id, ObjectId):
        public_message['id'] = str(inserted_id)
    if badge:
        public_message['badge'] = badge
    emitted_message = {
        **({'id': public_message['id']} if public_message.get('id') else {}),
        'user': user,
        'message': message,
        'literal_emojis': literal_emojis,
        'rank': rank,
        'rank_color': msgobj['rank_color'],
        **({'badge': badge} if badge else {}),
    }
    try:
        lastmessages.append(public_message)
        if re.search(r'@([\w]+)', message):
            ranked_message = add_current_ranks([public_message])[0]
            if ranked_message.get('mention_ranks'):
                emitted_message['mention_ranks'] = ranked_message['mention_ranks']
        if socketio:
            socketio.emit('chat_message', emitted_message)
    except Exception:
        logger.exception('Chat message was saved but could not be broadcast for account %s', user)
    return {'status': 'ok'}, emitted_message


def registersocketiohandlers(socketio: SocketIO):
    @socketio.on('join_jumpscare_overlay')
    def handle_join_jumpscare_overlay(data=None):
        jumpscare_overlay_clients.add(request.sid)
        join_room('jumpscare_overlay')
        return {'status': 'ok'}

    @socketio.on('playsound')
    def handleplaysound(data):
        identity = socket_users.get(request.sid)
        if not identity or not isinstance(data, dict):
            return {'status': 'error', 'message': 'Login required'}
        try:
            account = colusers.find_one({'_id': ObjectId(identity['user_id'])})
        except Exception:
            account = None
        if not account:
            return {'status': 'error', 'message': 'Login required'}

        request_id = normalize_request_id(data.get('request_id'))
        asset_id = data.get('asset_id')
        sound_name = data.get('file')
        if not request_id:
            return {'status': 'error', 'message': 'A valid request ID is required'}
        if isinstance(asset_id, str) and ObjectId.is_valid(asset_id):
            asset = colsounds.find_one({'_id': ObjectId(asset_id)})
        else:
            if (
                not isinstance(sound_name, str)
                or not sound_name
                or os.path.basename(sound_name) != sound_name
            ):
                return {'status': 'error', 'message': 'Select a valid sound'}
            asset_name = os.path.splitext(sound_name)[0]
            asset = colsounds.find_one({'name': asset_name})
        if not asset:
            return {'status': 'error', 'message': 'Sound is no longer available'}
        if not can_use_asset(account, 'sound', asset):
            return {
                'status': 'error',
                'code': 'asset_not_owned',
                'message': 'You do not own this sound',
                'points': account.get('points', 0),
            }
        filename = asset.get('file')
        if (
            not isinstance(filename, str)
            or os.path.basename(filename) != filename
            or not filename.lower().endswith('.mp3')
        ):
            return {'status': 'error', 'message': 'This sound format is not supported'}
        if not os.path.isfile(os.path.join(SOUNDDIR, filename)):
            return {'status': 'error', 'message': 'Sound is no longer available'}

        action_collection = colsoundactions
        legacy_action = colpointtransactions.find_one({
            'user_id': account['_id'],
            'request_id': request_id,
            'action_type': 'soundmeme',
            'file': {'$exists': True},
        })
        if legacy_action:
            action_collection = colpointtransactions

        result, status = accept_paid_action(
            action_collection,
            account,
            request_id,
            {
                'action_type': 'soundmeme',
                'file': filename,
                'timestamp': datetime.now(timezone.utc),
            },
            socketio,
            point_cost_override=get_action_cost(
                'soundmeme',
                account,
                sound_asset=asset,
            ),
        )
        if status != 200 or result.get('duplicate'):
            return result
        try:
            socketio.emit(
                'playsound',
                {
                    'file': os.path.splitext(filename)[0],
                    'loudness': asset.get('loudness', 1.0),
                },
                include_self=True,
            )
        except Exception:
            logger.exception("Sound action broadcast failed for request %s", request_id)
            action_collection.update_one(
                {'user_id': account['_id'], 'request_id': request_id},
                {'$set': {'state': 'failed', 'refund_status': 'pending'}},
            )
            action = action_collection.find_one({
                'user_id': account['_id'],
                'request_id': request_id,
            })
            refunded = False
            if action:
                refunded = refund_failed_action(action, action_collection, socketio)
            current_user = colusers.find_one({'_id': account['_id']}) or account
            return {
                'status': 'error',
                'code': 'action_failed',
                'message': (
                    'Sound could not be sent; points were refunded.'
                    if refunded
                    else 'Sound could not be sent; the refund is being retried.'
                ),
                'points': current_user.get('points', 0),
            }
        return result

    @socketio.on('run_running_meme')
    def handlerunningmeme(data):
        identity = socket_users.get(request.sid)
        if not identity or not isinstance(data, dict):
            return {'status': 'error', 'message': 'Login required'}
        try:
            account = colusers.find_one({'_id': ObjectId(identity['user_id'])})
        except Exception:
            account = None
        if not account:
            return {'status': 'error', 'message': 'Login required'}

        request_id = normalize_request_id(data.get('request_id'))
        requested_position_id = data.get('asset_id')
        if not request_id:
            return {'status': 'error', 'message': 'A valid request ID is required'}
        if requested_position_id not in ('random', 'random_favorite') and (
            not isinstance(requested_position_id, str)
            or not ObjectId.is_valid(requested_position_id)
        ):
            return {'status': 'error', 'message': 'Select a valid running meme'}

        existing_action = colsoundactions.find_one({
            'user_id': account['_id'],
            'request_id': request_id,
        })
        if existing_action and (
            existing_action.get('action_type') != 'running_meme'
            or existing_action.get('requested_position_id') != requested_position_id
        ):
            return {
                'status': 'error',
                'code': 'request_id_conflict',
                'message': 'This request ID belongs to a different action.',
                'points': account.get('points', 0),
            }
        if existing_action and existing_action.get('state') == 'accepted':
            return {
                'status': 'ok',
                'points': account.get('points', 0),
                'charged': bool(existing_action.get('charged')),
                'duplicate': True,
            }

        try:
            pricing = load_point_pricing()
            speed_modifier = load_running_meme_speed_modifier()
            items, random_item = list_usable_running_meme_items(account, pricing)
            if requested_position_id in ('random', 'random_favorite'):
                favorite = requested_position_id == 'random_favorite'
                choice = random_favorite_running_meme(items, pricing, account) if favorite else random_item
                candidates = [item for item in items if item['favorite']] if favorite else items
                if not choice['available']:
                    return {
                        'status': 'error',
                        'code': 'random_unavailable',
                        'message': (
                            'Favorite at least two usable running memes to use Random Favorite.'
                            if favorite else 'Own at least two running memes to use Random.'
                        ),
                        'points': account.get('points', 0),
                    }
                selected_position_id = (
                    existing_action.get('position_id')
                    if existing_action
                    else None
                )
                if selected_position_id is not None:
                    selected = next(
                        (
                            item for item in items
                            if item['id'] == str(selected_position_id)
                        ),
                        None,
                    )
                else:
                    selection_key = hashlib.sha256(
                        f"{account['_id']}:{request_id}".encode('utf-8'),
                    ).digest()
                    selected = candidates[
                        int.from_bytes(selection_key[:8], 'big') % len(candidates)
                    ]
            else:
                selected = next(
                    (
                        item for item in items
                        if item['id'] == requested_position_id
                    ),
                    None,
                )
            if selected is None:
                return {
                    'status': 'error',
                    'code': 'asset_not_owned',
                    'message': 'You cannot use this running meme.',
                    'points': account.get('points', 0),
                }

            position = colrunningmemes.find_one({
                '_id': ObjectId(selected['id']),
            })
            if not position:
                return {
                    'status': 'error',
                    'message': 'This running meme is no longer available.',
                    'points': account.get('points', 0),
                }
            if requested_position_id in ('random', 'random_favorite'):
                point_cost = choice['effective_use_price']
            else:
                point_cost = selected['effective_use_price']

            result, status = accept_paid_action(
                colsoundactions,
                account,
                request_id,
                {
                    'action_type': 'running_meme',
                    'requested_position_id': requested_position_id,
                    'position_id': position['_id'],
                    'timestamp': datetime.now(timezone.utc),
                },
                socketio,
                point_cost_override=point_cost,
            )
            if status != 200 or result.get('duplicate'):
                return result
            try:
                socketio.emit(
                    'runningmeme',
                    {
                        'asset_ref': selected['asset_ref'],
                        'display_name': selected['display_name'],
                        'speed_modifier': speed_modifier,
                        'request_id': request_id,
                    },
                )
            except Exception:
                logger.exception(
                    'Running-meme broadcast failed for request %s',
                    request_id,
                )
                colsoundactions.update_one(
                    {'user_id': account['_id'], 'request_id': request_id},
                    {'$set': {'state': 'failed', 'refund_status': 'pending'}},
                )
                action = colsoundactions.find_one({
                    'user_id': account['_id'],
                    'request_id': request_id,
                })
                refunded = bool(
                    action and refund_failed_action(action, colsoundactions, socketio)
                )
                current_user = colusers.find_one({'_id': account['_id']}) or account
                return {
                    'status': 'error',
                    'code': 'action_failed',
                    'message': (
                        'Running meme could not be sent; points were refunded.'
                        if refunded
                        else 'Running meme could not be sent; the refund is being retried.'
                    ),
                    'points': current_user.get('points', 0),
                }
            return result
        except Exception:
            logger.exception(
                'Running-meme action failed for account %s',
                account.get('_id'),
            )
            return {
                'status': 'error',
                'message': 'Running meme could not be sent. Retry it shortly.',
                'points': account.get('points', 0),
            }

    @socketio.on('chat_message')
    def handlechatmessage(data):
        identity = socket_users.get(request.sid)
        if not identity:
            return {'status': 'error', 'message': 'Your login session is not available. Refresh and log in again.'}
        try:
            account = colusers.find_one({'_id': ObjectId(identity['user_id'])})
        except Exception:
            logger.exception('Could not load chat sender account')
            return {'status': 'error', 'message': 'Your login could not be verified. Please try again.'}
        if not account:
            return {'status': 'error', 'message': 'Your login session is no longer valid. Refresh and log in again.'}
        result, _ = _save_chat_message(account, data, socketio)
        return result

    @socketio.on('delete_message')
    def handledeletemessage(data):
        identity = socket_users.get(request.sid)
        if not identity or not isinstance(data, dict):
            return {'status': 'error', 'message': 'Login required'}
        message_id = data.get('messageId')
        if not isinstance(message_id, str) or not ObjectId.is_valid(message_id):
            return {'status': 'error', 'message': 'Select a valid message'}
        try:
            account = colusers.find_one({'_id': ObjectId(identity['user_id'])})
        except Exception:
            account = None
        if not account:
            return {'status': 'error', 'message': 'Login required'}
        return _delete_chat_message(account, message_id, data.get('hideDeleted') is True)

    global delete_chat_message_for
    def _delete_chat_message(account, message_id, hide_deleted=False):
        """Soft-delete a message, or with hide_deleted remove its "message deleted" line."""
        message_object_id = ObjectId(message_id)
        message_id = str(message_object_id)
        target = {'_id': message_object_id, 'deleted': {'$ne': True}}
        change = {'deleted': True}
        if hide_deleted:
            target = {'_id': message_object_id, 'deleted': True, 'hidden': {'$ne': True}}
            change = {'hidden': True}
        chat_message = colchat.find_one(target)
        if not chat_message:
            return {'status': 'error', 'message': 'Message is no longer available'}

        actor_username = account.get('username', '')
        actor_rank = get_user_rank(account).casefold()
        is_admin = actor_rank in {'admin', 'administrator'} or has_permission(
            account,
            'admin_console',
        )
        can_delete = is_admin
        if not can_delete and not hide_deleted and chat_message.get('system') is not True:
            message_username = chat_message.get('user')
            supported_actor_rank = actor_rank in {
                'user',
                'vip',
                'mod',
                'moderator',
                'vip moderator',
                'admin',
                'administrator',
            }
            can_delete = supported_actor_rank and (
                isinstance(message_username, str)
                and message_username.casefold() == actor_username.casefold()
            )
            if not can_delete and actor_rank in {'mod', 'moderator', 'vip moderator'}:
                message_owner = colusers.find_one({'username': message_username})
                owner_rank = get_user_rank(message_owner, default='').casefold() if message_owner else ''
                can_delete = owner_rank in {'user', 'vip'}
        if not can_delete:
            return {'status': 'error', 'message': 'You cannot delete this message'}

        result = colchat.update_one(target, {'$set': change})
        if result.matched_count != 1:
            return {'status': 'error', 'message': 'Message is no longer available'}

        # Both disappear from the visible chat instead of leaving a placeholder.
        is_system_message = hide_deleted or chat_message.get('system') is True
        removed_cached_message = False
        refilled_count = 0
        for cached_message in list(lastmessages):
            if cached_message.get('id') == message_id:
                if is_system_message:
                    lastmessages.remove(cached_message)
                    removed_cached_message = True
                else:
                    cached_message.clear()
                    cached_message.update({
                        'id': message_id,
                        'system': True,
                        'message': 'message deleted',
                        'deleted': True,
                    })
                break
        if is_system_message and removed_cached_message:
            refilled_count = refill_lastmessages()
        try:
            socketio.emit('chat_message_deleted', {
                'messageId': message_id,
                'system': is_system_message,
            })
            if refilled_count:
                socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
        except Exception:
            logger.exception('Could not broadcast deletion of chat message %s', message_id)
            return {
                'status': 'error',
                'message': 'Message was deleted, but chat clients may need to reload.',
            }
        return {'status': 'ok'}
    delete_chat_message_for = _delete_chat_message

    @socketio.on('connect')
    def handleconnect():
        account = get_session_user()
        if account:
            if account['username'] not in onlineusers:
                mark_stream_join_baseline(
                    account,
                    colsettings.find_one({'_id': 'stream_points'}),
                )
            socket_users[request.sid] = {'user_id': str(account['_id']), 'username': account['username']}
            onlineusers.add(account['username'])
            emit_points_changed(socketio, account)
        socketio.emit('update_users', list(onlineusers), include_self=False)
        socketio.emit('online_user_ranks', get_online_user_ranks())
        try:
            socketio.emit('chat_history', add_current_ranks(list(lastmessages)), to=request.sid)
            state = colsettings.find_one({'_id': 'stream_points'})
            socketio.emit('streaming_status', {'streaming': bool(state and state.get('streaming'))}, to=request.sid)
        except Exception as e:
            logger.error(f"History send failed: {e}")

    @socketio.on('disconnect')
    def handledisconnect():
        jumpscare_overlay_clients.discard(request.sid)
        identity = socket_users.pop(request.sid, None)
        if identity and not any(i['username'] == identity['username'] for i in socket_users.values()):
            onlineusers.discard(identity['username'])
        socketio.emit('update_users', list(onlineusers))
        socketio.emit('online_user_ranks', get_online_user_ranks())

    @socketio.on('getusers')
    def handlegetusers():
        socketio.emit('update_users', list(onlineusers), to=request.sid)
        socketio.emit('online_user_ranks', get_online_user_ranks(), to=request.sid)


def stream_point_settings(state, active=False):
    points_key = 'active_points_per_interval' if active else 'points_per_interval'
    interval_key = 'active_interval_seconds' if active else 'interval_seconds'
    points = state.get(points_key, state.get('points_per_interval', DEFAULT_STREAM_POINTS))
    interval = state.get(
        interval_key,
        state.get('interval_seconds', DEFAULT_STREAM_INTERVAL_SECONDS),
    )
    if (
        isinstance(points, bool)
        or not isinstance(points, int)
        or points < 1
        or points > MAX_STREAM_POINTS
        or isinstance(interval, bool)
        or not isinstance(interval, int)
        or interval < 1
        or interval > MAX_STREAM_INTERVAL_SECONDS
    ):
        raise ValueError('Streaming point settings are invalid')
    return points, interval


def get_initial_account_points():
    settings = colsettings.find_one({'_id': 'account_creation'})
    if settings is None:
        return DEFAULT_INITIAL_ACCOUNT_POINTS
    points = settings.get('initial_points', DEFAULT_INITIAL_ACCOUNT_POINTS)
    if (
        isinstance(points, bool)
        or not isinstance(points, int)
        or points < 0
        or points > MAX_INITIAL_ACCOUNT_POINTS
    ):
        raise ValueError('Initial account points setting is invalid')
    return points


def as_utc_datetime(value):
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def stream_live_seconds(state, now=None):
    """Seconds since the current stream started, or None while it is off."""
    started_at = as_utc_datetime(state.get('stream_started_at'))
    if state.get('streaming') is not True or not isinstance(started_at, datetime):
        return None
    return max(0.0, ((now or datetime.now(timezone.utc)) - started_at).total_seconds())


def reset_stream_points_state():
    colsettings.update_one(
        {'_id': 'stream_points'},
        {
            '$set': {'streaming': False},
            '$setOnInsert': {
                'points_per_interval': DEFAULT_STREAM_POINTS,
                'interval_seconds': DEFAULT_STREAM_INTERVAL_SECONDS,
            },
            '$unset': {
                'stream_started_at': '',
                'active_points_per_interval': '',
                'active_interval_seconds': '',
            },
        },
        upsert=True,
    )


def mark_stream_award_baseline(user, started_at, interval):
    if not user or not isinstance(user.get('_id'), ObjectId):
        return
    colusers.update_one(
        {
            '_id': user['_id'],
            '$or': [
                {'last_stream_award_started_at': {'$ne': started_at}},
                {'last_stream_award_interval': {'$exists': False}},
                {'last_stream_award_interval': {'$lt': interval}},
            ],
        },
        {'$set': {
            'last_stream_award_started_at': started_at,
            'last_stream_award_interval': interval,
        }},
    )


def mark_online_stream_award_baselines(started_at):
    for username in tuple(onlineusers):
        user = colusers.find_one({'username': username}, {'_id': 1})
        mark_stream_award_baseline(user, started_at, 0)


def mark_stream_join_baseline(user, state, now=None):
    if not state or state.get('streaming') is not True:
        return
    started_at = state.get('stream_started_at')
    if not isinstance(started_at, datetime):
        return
    started_at = as_utc_datetime(started_at)
    current_time = now or datetime.now(timezone.utc)
    current_time = as_utc_datetime(current_time)
    try:
        _points, interval_seconds = stream_point_settings(state, active=True)
    except ValueError:
        logger.exception('Could not establish stream-award baseline for joining user')
        return
    interval = max(0, int((current_time - started_at).total_seconds() // interval_seconds))
    mark_stream_award_baseline(user, started_at, interval)


def award_stream_points(socketio=None, now=None):
    state = colsettings.find_one({'_id': 'stream_points'})
    if not state or state.get('streaming') is not True:
        return 0
    started_at = state.get('stream_started_at')
    if not isinstance(started_at, datetime):
        return 0
    started_at = as_utc_datetime(started_at)
    current_time = now or datetime.now(timezone.utc)
    current_time = as_utc_datetime(current_time)
    try:
        points_per_interval, interval_seconds = stream_point_settings(state, active=True)
    except ValueError:
        logger.exception('Stream point worker found invalid point settings')
        return 0
    completed_intervals = int((current_time - started_at).total_seconds() // interval_seconds)
    if completed_intervals <= 0:
        return 0

    awarded = 0
    for username in tuple(onlineusers):
        user = colusers.find_one(
            {'username': username},
            {
                '_id': 1,
                'banned': 1,
                'chat_timeout_until': 1,
                'last_stream_award_started_at': 1,
                'last_stream_award_interval': 1,
            },
        )
        if (
            not user
            or as_utc_datetime(user.get('last_stream_award_started_at')) != started_at
            or isinstance(user.get('last_stream_award_interval'), bool)
            or not isinstance(user.get('last_stream_award_interval'), int)
        ):
            continue
        last_interval = user['last_stream_award_interval']
        for interval in range(last_interval + 1, completed_intervals + 1):
            if username not in onlineusers:
                break
            current_state = colsettings.find_one({'_id': 'stream_points'})
            if (
                not current_state
                or current_state.get('streaming') is not True
                or as_utc_datetime(current_state.get('stream_started_at')) != started_at
            ):
                break
            current_time = now or datetime.now(timezone.utc)
            current_time = as_utc_datetime(current_time)
            ineligible = (
                user.get('banned') is True
                or active_chat_timeout_until(user, current_time) is not None
            )
            if ineligible:
                colusers.update_one(
                    {
                        '_id': user['_id'],
                        'last_stream_award_started_at': started_at,
                        'last_stream_award_interval': interval - 1,
                        '$or': [
                            {'banned': True},
                            {'chat_timeout_until': {'$gt': current_time}},
                        ],
                    },
                    {'$set': {'last_stream_award_interval': interval}},
                )
                user['last_stream_award_interval'] = interval
                continue

            updated_user = colusers.find_one_and_update(
                {
                    '_id': user['_id'],
                    'banned': {'$ne': True},
                    '$or': [
                        {'chat_timeout_until': {'$exists': False}},
                        {'chat_timeout_until': {'$lte': current_time}},
                    ],
                    'last_stream_award_started_at': started_at,
                    'last_stream_award_interval': interval - 1,
                },
                [{
                    '$set': {
                        'points': {'$add': [{'$ifNull': ['$points', 0]}, points_per_interval]},
                        'last_stream_award_interval': interval,
                        'pending_point_transactions': {
                            '$concatArrays': [
                                {'$ifNull': ['$pending_point_transactions', []]},
                                [{
                                    'request_id': f"stream:{started_at.isoformat()}:{interval}:{username}",
                                    'action_type': 'stream_award',
                                    'amount': points_per_interval,
                                    'balance_after': {
                                        '$add': [
                                            {'$ifNull': ['$points', 0]},
                                            points_per_interval,
                                        ],
                                    },
                                    'stream_started_at': started_at,
                                    'stream_interval': interval,
                                    'timestamp': current_time,
                                }],
                            ],
                        },
                    },
                }],
                return_document=ReturnDocument.AFTER,
            )
            if updated_user:
                awarded += 1
                user = updated_user
                try:
                    flush_pending_point_transactions(user)
                except Exception:
                    logger.exception(
                        "Stream award transaction remains pending for user %s and interval %s",
                        user['_id'],
                        interval,
                    )
                emit_points_changed(socketio, user)
            else:
                user = colusers.find_one(
                    {'_id': user['_id']},
                    {
                        '_id': 1,
                        'banned': 1,
                        'chat_timeout_until': 1,
                        'last_stream_award_started_at': 1,
                        'last_stream_award_interval': 1,
                    },
                )
                if (
                    not user
                    or as_utc_datetime(user.get('last_stream_award_started_at')) != started_at
                    or isinstance(user.get('last_stream_award_interval'), bool)
                    or not isinstance(user.get('last_stream_award_interval'), int)
                ):
                    break
                last_interval = user['last_stream_award_interval']
                if last_interval >= interval:
                    continue
                if last_interval != interval - 1:
                    break
    return awarded


def start_stream_points_worker(socketio: SocketIO):
    def worker():
        while True:
            socketio.sleep(1)
            try:
                flush_all_pending_point_transactions()
                state = colsettings.find_one({'_id': 'stream_points'})
                if not state or state.get('streaming') is not True:
                    continue
                awarded = award_stream_points(socketio)
                if awarded:
                    logger.info("Applied %s stream interval point awards", awarded)
            except Exception as e:
                logger.error("Stream point worker failed: %s", e)

    socketio.start_background_task(worker)


OBS_REWARD_TYPES = {
    'resize': 'Zoom',
    'flip_horizontal': 'Horizontal camera flip',
    'flip_vertical': 'Vertical camera flip',
    'rotate': 'Camera rotation',
    'camera_off': 'Camera off',
    'camera_on': 'Camera on',
    'camera_filter': 'Camera filter',
}
OBS_MEDIA_REWARD_TYPES = {
    'jumpscare': 'Jumpscare',
    'video_show': 'Play OBS video',
    'video_hide': 'Hide OBS video',
    'video_show_all': 'Show all OBS videos',
    'video_hide_all': 'Hide all OBS videos',
}
OBS_SHOP_REWARD_TYPES = {**OBS_REWARD_TYPES, **OBS_MEDIA_REWARD_TYPES}


def obs_reward_price_key(reward_type, preset=None):
    if reward_type in {'flip_horizontal', 'flip_vertical'}:
        return 'flip_horizontal'
    if reward_type == 'camera_on':
        return 'camera_off'
    if reward_type == 'camera_filter':
        return 'camera_filter_preset' if preset else 'camera_filter_custom'
    if reward_type == 'jumpscare':
        return 'jumpscare_preset' if preset else 'jumpscare_custom'
    return reward_type


OBS_FILTER_PARAMETER_RANGES = {
    'gamma': (-3, 3),
    'contrast': (-4, 4),
    'brightness': (-1, 1),
    'saturation': (-1, 5),
    'hue_shift': (-180, 180),
    'opacity': (0, 1),
}
DEFAULT_OBS_FILTER_SETTINGS = {
    'gamma': 0,
    'contrast': 0,
    'brightness': 0,
    'saturation': 0,
    'hue_shift': 0,
    'opacity': 1,
    'color': '#DDE8FF',
    'color_add': '#000000',
}
DEFAULT_OBS_FILTER_PRESET = {
    'name': 'Default',
    'settings': {
        **DEFAULT_OBS_FILTER_SETTINGS,
        'color': '#FFFFFF',
    },
}
LEGACY_DEFAULT_OBS_FILTER_PRESET = {
    'name': 'PS3 Filter',
    'settings': {
        **DEFAULT_OBS_FILTER_SETTINGS,
        'gamma': 0.46,
        'contrast': -2.79,
        'brightness': -0.0158,
        'saturation': 0.3,
        'hue_shift': -31.23,
        'color': '#FFFFFF',
    },
}


def validate_obs_filter_parameters(value):
    expected_fields = set(OBS_FILTER_PARAMETER_RANGES) | {'color', 'color_add'}
    if not isinstance(value, dict) or set(value) != expected_fields:
        raise ValueError('Camera filter parameters are invalid')
    normalized = {}
    for field, (minimum, maximum) in OBS_FILTER_PARAMETER_RANGES.items():
        parameter = value[field]
        if (
            isinstance(parameter, bool)
            or not isinstance(parameter, (int, float))
            or not math.isfinite(parameter)
            or not minimum <= parameter <= maximum
        ):
            raise ValueError(
                f'{field.replace("_", " ").title()} must be from {minimum} to {maximum}',
            )
        normalized[field] = float(parameter)
    for field in ('color', 'color_add'):
        color = value[field]
        if not isinstance(color, str) or re.fullmatch(r'#[0-9A-Fa-f]{6}', color) is None:
            raise ValueError(f'{field.replace("_", " ").title()} must be a hash color')
        normalized[field] = color.upper()
    return normalized


def serialize_obs_filter_preset(preset):
    if not isinstance(preset, dict):
        return None
    name = preset.get('name')
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 80
    ):
        return None
    try:
        settings = validate_obs_filter_parameters(preset.get('settings'))
    except ValueError:
        return None
    return {'name': name, 'settings': settings}


def load_obs_filter_presets():
    presets = {}
    for preset in colobsfilterpresets.find({}).sort('created_at', 1):
        serialized = serialize_obs_filter_preset(preset)
        if serialized is None:
            logger.error('Skipping invalid OBS camera filter preset')
            continue
        presets[serialized['name']] = serialized
    presets.setdefault(
        DEFAULT_OBS_FILTER_PRESET['name'],
        copy.deepcopy(DEFAULT_OBS_FILTER_PRESET),
    )
    presets.setdefault(
        LEGACY_DEFAULT_OBS_FILTER_PRESET['name'],
        copy.deepcopy(LEGACY_DEFAULT_OBS_FILTER_PRESET),
    )
    return sorted(presets.values(), key=lambda preset: (preset['name'].casefold(), preset['name']))


def ensure_default_obs_filter_preset():
    return colobsfilterpresets.update_one(
        {'name': DEFAULT_OBS_FILTER_PRESET['name']},
        {'$setOnInsert': {
            'name': DEFAULT_OBS_FILTER_PRESET['name'],
            'settings': copy.deepcopy(DEFAULT_OBS_FILTER_PRESET['settings']),
            'created_at': datetime.now(timezone.utc),
        }},
        upsert=True,
    )


def acquire_obs_effect_lock():
    lock_id = 'obs_reward_effect_lock'
    owner = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    colsettings.update_one(
        {'_id': lock_id},
        {'$setOnInsert': {'lease_until': now - timedelta(seconds=1)}},
        upsert=True,
    )
    for _attempt in range(40):
        lock = colsettings.find_one_and_update(
            {
                '_id': lock_id,
                '$or': [
                    {'lease_until': {'$lte': now}},
                    {'lease_until': {'$exists': False}},
                ],
            },
            {'$set': {
                'owner': owner,
                'lease_until': now + timedelta(seconds=120),
            }},
            return_document=ReturnDocument.AFTER,
        )
        if lock:
            return owner
        time.sleep(0.05)
    return None


def release_obs_effect_lock(owner):
    colsettings.update_one(
        {'_id': 'obs_reward_effect_lock', 'owner': owner},
        {'$unset': {'owner': '', 'lease_until': ''}},
    )


def obs_target_document():
    settings = colsettings.find_one({'_id': 'obs_rewards'})
    target = settings.get('target') if isinstance(settings, dict) else None
    if not isinstance(target, dict):
        return None
    scene_name = target.get('scene_name')
    source_name = target.get('source_name')
    scene_item_id = target.get('scene_item_id')
    if (
        not isinstance(scene_name, str)
        or not scene_name
        or not isinstance(source_name, str)
        or not source_name
        or isinstance(scene_item_id, bool)
        or not isinstance(scene_item_id, int)
    ):
        return None
    return {
        'scene_name': scene_name,
        'scene_item_id': scene_item_id,
        'source_name': source_name,
    }


def serialize_obs_video(video, include_visibility=False):
    if not isinstance(video, dict):
        return None
    target = video.get('target')
    if (
        not isinstance(video.get('slug'), str)
        or not isinstance(video.get('display_name'), str)
        or not isinstance(target, dict)
        or not isinstance(target.get('scene_name'), str)
        or not isinstance(target.get('source_name'), str)
        or isinstance(target.get('scene_item_id'), bool)
        or not isinstance(target.get('scene_item_id'), int)
        or target.get('input_kind') not in VIDEO_INPUT_KINDS
    ):
        return None
    result = {
        'slug': video['slug'],
        'display_name': video['display_name'],
        'target': target,
        'created_at': video.get('created_at'),
    }
    if include_visibility:
        result['visible'] = video.get('visible') is True
        result['available'] = video.get('available') is True
    return result


def obs_video_target_document(slug):
    if not isinstance(slug, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug):
        return None
    video = colobsvideos.find_one({'slug': slug})
    serialized = serialize_obs_video(video)
    if serialized is None:
        return None
    return serialized['target']


def has_active_obs_video_reward(video_slug=None):
    states = {'$in': ['pending', 'processing', 'uncertain']}
    video_query = {
        'action_type': 'obs_video_reward',
        'execution_state': states,
    }
    if video_slug is not None:
        video_query['video_slug'] = video_slug
    return bool(
        colobsrewardjobs.find_one(video_query)
        or colobsrewardjobs.find_one({
            'action_type': 'obs_video_bulk_reward',
            'execution_state': states,
        })
    )


def process_obs_reward_job(job_id, socketio=None):
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'pending'
    job = None
    try:
        job = colobsrewardjobs.find_one_and_update(
            {'_id': job_id, 'execution_state': 'pending'},
            {'$set': {
                'execution_state': 'processing',
                'claimed_at': datetime.now(timezone.utc),
            }},
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            current = colobsrewardjobs.find_one({'_id': job_id})
            return current.get('execution_state', 'unknown') if current else 'missing'

        target = job.get('target')
        selected_target = obs_target_document()
        if not isinstance(target, dict) or target != selected_target:
            raise OBSRequestError('The selected OBS camera changed before the reward ran')

        settings = colsettings.find_one({'_id': 'obs_rewards'}) or {}
        active_effects = settings.get('active_effects', [])
        if not isinstance(active_effects, list):
            raise OBSRequestError('Stored OBS effect state is invalid')
        pricing = load_point_pricing()['obs_rewards']
        ratio_limits = validate_obs_ratio_limits(
            settings if active_effects else {},
            pricing,
        )
        baseline_transform = settings.get('baseline_transform')
        baseline_enabled = settings.get('baseline_enabled')
        if not active_effects:
            baseline_transform, baseline_enabled = get_scene_item_state(target)
        elif (
            not isinstance(settings.get('target'), dict)
            or any(settings['target'].get(key) != value for key, value in target.items())
            or not isinstance(baseline_transform, dict)
            or not isinstance(baseline_enabled, bool)
        ):
            raise OBSRequestError('Stored OBS camera baseline is invalid')

        duration_seconds = job.get('duration_seconds')
        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, int)
            or not (duration_seconds == -1 or 1 <= duration_seconds <= 86_400)
        ):
            raise OBSRequestError('Stored OBS reward duration is invalid')
        expires_at = job.get('expires_at')
        if duration_seconds == -1:
            expires_at = None
        elif not isinstance(expires_at, datetime):
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=duration_seconds)
            colobsrewardjobs.update_one(
                {'_id': job['_id'], 'execution_state': 'processing'},
                {'$set': {'expires_at': expires_at}},
            )
        effect = {
            'job_id': job['_id'],
            'reward': job['reward'],
            'expires_at': expires_at,
            'no_time_limit': duration_seconds == -1,
        }
        power_reward = job.get('reward', {}).get('type') in {'camera_on', 'camera_off'}
        replaced_effects = [
            existing for existing in active_effects
            if power_reward and existing.get('reward', {}).get('type') in {'camera_on', 'camera_off'}
        ]
        effects = [
            existing for existing in active_effects
            if existing.get('job_id') != job['_id'] and existing not in replaced_effects
        ]
        effects.append(effect)
        colsettings.update_one(
            {'_id': 'obs_rewards'},
            {'$set': {
                'target': target,
                'baseline_transform': baseline_transform,
                'baseline_enabled': baseline_enabled,
                'active_effects': effects,
                **ratio_limits,
            }},
            upsert=True,
        )
        transform, enabled = compute_scene_item_state(
            baseline_transform,
            baseline_enabled,
            effects,
            ratio_limits['maximum_x_ratio'],
            ratio_limits['maximum_y_ratio'],
            ratio_limits['minimum_x_ratio'],
            ratio_limits['minimum_y_ratio'],
        )
        set_scene_item_state(target, transform, enabled)
        for replaced in replaced_effects:
            colobsrewardjobs.update_one(
                {'_id': replaced.get('job_id'), 'execution_state': {'$in': ['applied', 'uncertain']}},
                {'$set': {'execution_state': 'expired', 'restored_at': datetime.now(timezone.utc)}},
            )
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'applied',
                'applied_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        return 'applied'
    except Exception:
        colobsrewardjobs.update_one(
            {'_id': job_id, 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'uncertain',
                'refund_status': 'pending',
                'outcome': 'OBS may have received this reward; it will not be replayed automatically.',
                'updated_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        uncertain_job = colobsrewardjobs.find_one({'_id': job_id}) or job
        refund_uncertain_obs_reward(uncertain_job, socketio)
        logger.exception("OBS reward outcome is uncertain for job %s", str(job_id))
        return 'uncertain'
    finally:
        release_obs_effect_lock(owner)


def process_obs_video_reward_job(job_id, socketio=None):
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'pending'
    job = None
    try:
        job = colobsrewardjobs.find_one_and_update(
            {
                '_id': job_id,
                'action_type': 'obs_video_reward',
                'execution_state': 'pending',
            },
            {'$set': {
                'execution_state': 'processing',
                'claimed_at': datetime.now(timezone.utc),
            }},
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            current = colobsrewardjobs.find_one({'_id': job_id})
            return current.get('execution_state', 'unknown') if current else 'missing'

        target = job.get('target')
        desired_enabled = job.get('desired_enabled')
        video_slug = job.get('video_slug')
        if (
            not isinstance(target, dict)
            or not isinstance(video_slug, str)
            or target != obs_video_target_document(video_slug)
            or not isinstance(desired_enabled, bool)
        ):
            raise OBSRequestError('The selected OBS video changed before the reward ran')

        if get_scene_item_enabled(target) != desired_enabled:
            set_scene_item_enabled(target, desired_enabled)
        if get_scene_item_enabled(target) != desired_enabled:
            raise OBSRequestError('OBS did not confirm the requested video visibility')
        colobsvideos.update_one(
            {'slug': video_slug, 'target': target},
            {'$set': {
                'visible': desired_enabled,
                'available': True,
                'updated_at': datetime.now(timezone.utc),
            }},
        )

        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'applied',
                'applied_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        return 'applied'
    except Exception:
        if (
            job
            and isinstance(job.get('target'), dict)
            and isinstance(job.get('desired_enabled'), bool)
            and isinstance(job.get('video_slug'), str)
        ):
            try:
                if get_scene_item_enabled(job['target']) == job['desired_enabled']:
                    colobsvideos.update_one(
                        {'slug': job['video_slug'], 'target': job['target']},
                        {'$set': {
                            'visible': job['desired_enabled'],
                            'available': True,
                            'updated_at': datetime.now(timezone.utc),
                        }},
                    )
                    colobsrewardjobs.update_one(
                        {'_id': job['_id'], 'execution_state': 'processing'},
                        {'$set': {
                            'execution_state': 'applied',
                            'applied_at': datetime.now(timezone.utc),
                            'done': True,
                        }},
                    )
                    return 'applied'
            except Exception:
                logger.exception(
                    'Could not reconcile OBS video visibility for job %s',
                    str(job_id),
                )
        colobsrewardjobs.update_one(
            {'_id': job_id, 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'uncertain',
                'refund_status': 'pending',
                'outcome': 'OBS may have received this reward; it will not be replayed automatically.',
                'updated_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        uncertain_job = colobsrewardjobs.find_one({'_id': job_id}) or job
        refund_uncertain_obs_reward(uncertain_job, socketio)
        logger.exception('OBS video reward outcome is uncertain for job %s', str(job_id))
        return 'uncertain'
    finally:
        release_obs_effect_lock(owner)


def process_obs_video_bulk_reward_job(job_id, socketio=None):
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'pending'
    job = None
    changed_targets = []
    try:
        job = colobsrewardjobs.find_one_and_update(
            {
                '_id': job_id,
                'action_type': 'obs_video_bulk_reward',
                'execution_state': 'pending',
            },
            {'$set': {
                'execution_state': 'processing',
                'claimed_at': datetime.now(timezone.utc),
            }},
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            current = colobsrewardjobs.find_one({'_id': job_id})
            return current.get('execution_state', 'unknown') if current else 'missing'

        video_targets = job.get('video_targets')
        desired_enabled = job.get('desired_enabled')
        if not isinstance(video_targets, list) or not video_targets or not isinstance(desired_enabled, bool):
            raise OBSRequestError('The selected OBS videos are invalid')

        for item in video_targets:
            if not isinstance(item, dict):
                raise OBSRequestError('The selected OBS videos are invalid')
            slug = item.get('video_slug')
            target = item.get('target')
            previous_enabled = item.get('previous_enabled')
            if (
                not isinstance(slug, str)
                or not isinstance(target, dict)
                or not isinstance(previous_enabled, bool)
                or target != obs_video_target_document(slug)
            ):
                raise OBSRequestError('An OBS video changed before the reward ran')
            if get_scene_item_enabled(target) != previous_enabled:
                raise OBSRequestError('An OBS video visibility changed before the reward ran')

        for item in video_targets:
            slug = item['video_slug']
            target = item['target']
            current_enabled = get_scene_item_enabled(target)
            if current_enabled != item['previous_enabled']:
                raise OBSRequestError('An OBS video visibility changed before the reward ran')
            if current_enabled != desired_enabled:
                changed_targets.append(item)
                set_scene_item_enabled(target, desired_enabled)
            if get_scene_item_enabled(target) != desired_enabled:
                raise OBSRequestError('OBS did not confirm the requested video visibility')
            colobsvideos.update_one(
                {'slug': slug, 'target': target},
                {'$set': {
                    'visible': desired_enabled,
                    'available': True,
                    'updated_at': datetime.now(timezone.utc),
                }},
            )

        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'applied',
                'applied_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        return 'applied'
    except Exception:
        rollback_succeeded = True
        for item in reversed(changed_targets):
            slug = item['video_slug']
            target = item['target']
            previous_enabled = item['previous_enabled']
            try:
                if target != obs_video_target_document(slug):
                    raise OBSRequestError('An OBS video changed during rollback')
                if get_scene_item_enabled(target) != previous_enabled:
                    set_scene_item_enabled(target, previous_enabled)
                if get_scene_item_enabled(target) != previous_enabled:
                    raise OBSRequestError('OBS did not confirm restored video visibility')
                colobsvideos.update_one(
                    {'slug': slug, 'target': target},
                    {'$set': {
                        'visible': previous_enabled,
                        'available': True,
                        'updated_at': datetime.now(timezone.utc),
                    }},
                )
            except Exception:
                rollback_succeeded = False
                logger.exception('Could not restore OBS video visibility for %s', slug)
        if not changed_targets:
            outcome = (
                'Bulk OBS video reward failed before changing visibility. '
                'It will not be replayed automatically.'
            )
        elif rollback_succeeded:
            outcome = (
                'Bulk OBS video reward failed; previous visibility was restored. '
                'It will not be replayed automatically.'
            )
        else:
            outcome = (
                'Bulk OBS video reward failed and previous visibility could not be '
                'fully restored. It will not be replayed automatically.'
            )
        colobsrewardjobs.update_one(
            {'_id': job_id, 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'uncertain',
                'refund_status': 'pending',
                'outcome': outcome,
                'updated_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        uncertain_job = colobsrewardjobs.find_one({'_id': job_id}) or job
        refund_uncertain_obs_reward(uncertain_job, socketio)
        logger.exception('OBS bulk video reward outcome is uncertain for job %s', str(job_id))
        return 'uncertain'
    finally:
        release_obs_effect_lock(owner)


def obs_effect_is_active(effect, now):
    expiry = effect.get('expires_at')
    if expiry is None and effect.get('no_time_limit') is True:
        return True
    if not isinstance(expiry, datetime):
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return expiry > now


def process_obs_camera_filter_job(job_id, socketio=None):
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'pending'
    job = None
    try:
        job = colobsrewardjobs.find_one_and_update(
            {
                '_id': job_id,
                'action_type': 'obs_camera_filter',
                'execution_state': 'pending',
            },
            {'$set': {
                'execution_state': 'processing',
                'claimed_at': datetime.now(timezone.utc),
            }},
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            current = colobsrewardjobs.find_one({'_id': job_id})
            return current.get('execution_state', 'unknown') if current else 'missing'

        target = job.get('target')
        if not isinstance(target, dict) or target != obs_target_document():
            raise OBSRequestError('The selected OBS camera changed before the filter ran')
        filter_settings = validate_obs_filter_parameters(job.get('filter_settings'))
        duration_seconds = job.get('duration_seconds')
        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, int)
            or not (duration_seconds == -1 or 1 <= duration_seconds <= 86_400)
        ):
            raise OBSRequestError('Stored camera filter duration is invalid')

        state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
        active_filter = state.get('active_camera_filter')
        if active_filter is not None and not isinstance(active_filter, dict):
            raise OBSRequestError('Stored camera filter state is invalid')
        now = datetime.now(timezone.utc)
        filter_baseline = active_filter.get('baseline_filter') if active_filter else None
        if isinstance(active_filter, dict) and active_filter.get('job_id') != job['_id']:
            still_active = obs_effect_is_active(active_filter, now)
            if not still_active or filter_baseline is None:
                active_target = active_filter.get('target')
                if not isinstance(active_target, dict):
                    raise OBSRequestError('Stored camera filter target is invalid')
                reset_camera_filter(active_target, filter_baseline)
                filter_baseline = None
            # A new purchase overrides an active filter; its settings replace the old ones directly.
            colobsrewardjobs.update_one(
                {
                    '_id': active_filter.get('job_id'),
                    'action_type': 'obs_camera_filter',
                    'execution_state': {'$in': ['applied', 'uncertain']},
                },
                {'$set': {
                    'execution_state': 'expired',
                    'restored_at': now,
                }},
            )

        if filter_baseline is None:
            filter_baseline = get_camera_filter_state(target)
        expires_at = job.get('expires_at')
        if duration_seconds == -1:
            expires_at = None
        elif not isinstance(expires_at, datetime):
            expires_at = now + timedelta(seconds=duration_seconds)
            colobsrewardjobs.update_one(
                {'_id': job['_id'], 'execution_state': 'processing'},
                {'$set': {'expires_at': expires_at}},
            )
        colsettings.update_one(
            {'_id': 'obs_rewards'},
            {'$set': {
                'active_camera_filter': {
                    'job_id': job['_id'],
                    'target': target,
                    'expires_at': expires_at,
                    'no_time_limit': duration_seconds == -1,
                    'filter_settings': filter_settings,
                    'baseline_filter': filter_baseline,
                },
            }},
            upsert=True,
        )
        set_camera_filter(target, filter_settings)
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'applied',
                'applied_at': now,
                'done': True,
            }},
        )
        return 'applied'
    except Exception:
        if job:
            try:
                state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
                active_filter = state.get('active_camera_filter')
                if (
                    isinstance(active_filter, dict)
                    and active_filter.get('job_id') == job.get('_id')
                    and isinstance(active_filter.get('target'), dict)
                ):
                    reset_camera_filter(active_filter['target'], active_filter.get('baseline_filter'))
                    colsettings.update_one(
                        {'_id': 'obs_rewards'},
                        {'$unset': {'active_camera_filter': ''}},
                    )
            except Exception:
                logger.exception(
                    'Could not immediately restore the default camera filter for job %s',
                    str(job_id),
                )
        colobsrewardjobs.update_one(
            {'_id': job_id, 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'uncertain',
                'refund_status': 'pending',
                'outcome': 'OBS may have received this filter; it will not be replayed automatically.',
                'updated_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        uncertain_job = colobsrewardjobs.find_one({'_id': job_id}) or job
        refund_uncertain_obs_reward(uncertain_job, socketio)
        logger.exception('OBS camera filter outcome is uncertain for job %s', str(job_id))
        return 'uncertain'
    finally:
        release_obs_effect_lock(owner)


def restore_expired_obs_camera_filter(force=False):
    state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
    active_filter = state.get('active_camera_filter')
    if active_filter is not None and not isinstance(active_filter, dict):
        logger.error('Cannot restore an invalid stored OBS camera filter state')
        return False
    if not isinstance(active_filter, dict):
        if not force:
            return True
    else:
        if not force and obs_effect_is_active(active_filter, datetime.now(timezone.utc)):
            return True

    owner = acquire_obs_effect_lock()
    if not owner:
        return False
    try:
        pending_job = colobsrewardjobs.find_one({
            'action_type': 'obs_camera_filter',
            'execution_state': {'$in': ['pending', 'processing']},
        })
        if pending_job:
            return False
        state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
        active_filter = state.get('active_camera_filter')
        if active_filter is not None and not isinstance(active_filter, dict):
            raise OBSRequestError('Stored camera filter state is invalid')
        if isinstance(active_filter, dict):
            if not force and obs_effect_is_active(active_filter, datetime.now(timezone.utc)):
                return True
            target = active_filter.get('target')
            if not isinstance(target, dict):
                raise OBSRequestError('Stored camera filter target is invalid')
        elif force:
            target = obs_target_document()
            if target is None:
                raise OBSRequestError('No OBS camera is configured')
        else:
            return True

        reset_camera_filter(target, active_filter.get('baseline_filter') if active_filter else None)
        colsettings.update_one(
            {'_id': 'obs_rewards'},
            {'$unset': {'active_camera_filter': ''}},
        )
        if isinstance(active_filter, dict):
            colobsrewardjobs.update_one(
                {
                    '_id': active_filter.get('job_id'),
                    'action_type': 'obs_camera_filter',
                    'execution_state': {'$in': ['applied', 'uncertain']},
                },
                {'$set': {
                    'execution_state': 'expired',
                    'restored_at': datetime.now(timezone.utc),
                }},
            )
        return True
    except Exception:
        logger.exception('Could not restore the default OBS camera filter')
        return False
    finally:
        release_obs_effect_lock(owner)


def overlay_slug(name):
    slug = re.sub(r'[^a-z0-9]+', '-', name.casefold()).strip('-')[:60]
    return slug or 'overlay'


def serialize_overlay(overlay, frame_names=None):
    version = int(overlay.get('rendered_at', overlay.get('created_at')).timestamp())
    frame_id = overlay.get('frame_id')
    return {
        'id': str(overlay['_id']),
        'name': overlay['name'],
        'frame_id': str(frame_id) if frame_id else None,
        'frame_name': (frame_names or {}).get(frame_id),
        'base_url': f"/img/overlay/base/{overlay['base_file']}",
        'rendered_url': f"/img/overlay/{overlay['rendered_file']}?v={version}",
    }


def serialize_overlay_frame(frame, used_by=0):
    return {
        'id': str(frame['_id']),
        'name': frame['name'],
        'url': f"/img/overlay/{frame['file']}",
        'used_by': used_by,
    }


def _free_overlay_key(name, filename):
    base = overlay_slug(name)
    key, suffix = base, 2
    while os.path.exists(os.path.join(OVERLAY_DIR, filename(key))):
        key, suffix = f'{base}-{suffix}', suffix + 1
    return key


def _write_new_files(targets):
    written = []
    try:
        for path, data in targets:
            with open(path, 'xb') as handle:
                handle.write(data)
            written.append(path)
    except Exception:
        _remove_files(written)
        raise
    return written


def _remove_files(paths):
    for path in paths:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception('Could not remove overlay file %s', path)


def claim_legacy_memes(user):
    """Link old-site Face/Image Memes (username only, no account id) to a new account."""
    username = user.get('username')
    if not isinstance(username, str) or not username or not isinstance(user.get('_id'), ObjectId):
        return 0
    claimed = 0
    for collection in (colimagememe, colfacememe):
        try:
            claimed += collection.update_many(
                {'user': username, 'user_id': {'$exists': False}},
                {'$set': {'user_id': user['_id']}},
            ).modified_count
        except PyMongoError:
            logger.exception('Could not link old memes to new account %s', user['_id'])
    return claimed


def obs_mic_source():
    settings = colsettings.find_one({'_id': 'obs_rewards'})
    source = settings.get('mic_source') if isinstance(settings, dict) else None
    return source if isinstance(source, str) and source else None


def _restore_mic_slot_locked(kind, slot):
    source_name = slot.get('source_name')
    if not isinstance(source_name, str) or not source_name:
        raise OBSRequestError('Stored microphone effect source is invalid')
    if kind == 'filter':
        set_mic_effect(source_name, filters=mic_preset_filters())
    else:
        baseline = slot.get('baseline_muted')
        set_mic_effect(source_name, muted=baseline if isinstance(baseline, bool) else False)
    colsettings.update_one({'_id': 'obs_rewards'}, {'$unset': {f'active_mic_{kind}': ''}})
    colobsrewardjobs.update_one(
        {
            '_id': slot.get('job_id'),
            'action_type': 'obs_mic_effect',
            'execution_state': {'$in': ['applied', 'uncertain']},
        },
        {'$set': {'execution_state': 'expired', 'restored_at': datetime.now(timezone.utc)}},
    )


def process_obs_mic_effect_job(job_id, socketio=None):
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'pending'
    job = None
    kind = None
    try:
        job = colobsrewardjobs.find_one_and_update(
            {'_id': job_id, 'action_type': 'obs_mic_effect', 'execution_state': 'pending'},
            {'$set': {'execution_state': 'processing', 'claimed_at': datetime.now(timezone.utc)}},
            return_document=ReturnDocument.AFTER,
        )
        if not job:
            current = colobsrewardjobs.find_one({'_id': job_id})
            return current.get('execution_state', 'unknown') if current else 'missing'
        reward = job.get('reward') or {}
        kind = MIC_REWARD_TYPES.get(reward.get('type'))
        source_name = job.get('source_name')
        if kind is None or source_name != obs_mic_source():
            raise OBSRequestError('The OBS microphone changed before the effect ran')
        custom = reward.get('type') == 'mic_filter_custom'
        preset = MIC_MANUAL_FILTER if custom else reward.get('preset_name') if kind == 'filter' else None
        if kind == 'filter' and not custom and preset not in (*MIC_EFFECT_PRESETS, MIC_DEFAULT_PRESET):
            raise OBSRequestError('Stored microphone preset is invalid')
        semitones = reward.get('semitones') if custom else None
        if custom and (
            isinstance(semitones, bool)
            or not isinstance(semitones, int)
            or not MIC_SEMITONE_RANGE[0] <= semitones <= MIC_SEMITONE_RANGE[1]
        ):
            raise OBSRequestError('Stored microphone pitch is invalid')
        duration_seconds = job.get('duration_seconds')
        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, int)
            or not (duration_seconds == -1 or 1 <= duration_seconds <= 86_400)
        ):
            raise OBSRequestError('Stored microphone effect duration is invalid')

        now = datetime.now(timezone.utc)
        state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
        if kind == 'on':
            off_slot = state.get('active_mic_off')
            if isinstance(off_slot, dict):
                colobsrewardjobs.update_one(
                    {
                        '_id': off_slot.get('job_id'),
                        'action_type': 'obs_mic_effect',
                        'execution_state': {'$in': ['applied', 'uncertain']},
                    },
                    {'$set': {'execution_state': 'expired', 'restored_at': now}},
                )
            colsettings.update_one({'_id': 'obs_rewards'}, {'$unset': {'active_mic_off': ''}})
            set_mic_effect(source_name, muted=False)
            colobsrewardjobs.update_one(
                {'_id': job['_id'], 'execution_state': 'processing'},
                {'$set': {'execution_state': 'applied', 'applied_at': now, 'done': True}},
            )
            return 'applied'
        previous = state.get(f'active_mic_{kind}')
        baseline_muted = None
        if isinstance(previous, dict) and previous.get('job_id') != job['_id']:
            # A new purchase replaces the active effect of the same kind.
            if kind == 'off' and previous.get('source_name') == source_name:
                baseline_muted = previous.get('baseline_muted')
            colobsrewardjobs.update_one(
                {
                    '_id': previous.get('job_id'),
                    'action_type': 'obs_mic_effect',
                    'execution_state': {'$in': ['applied', 'uncertain']},
                },
                {'$set': {'execution_state': 'expired', 'restored_at': now}},
            )
        if kind == 'off' and not isinstance(baseline_muted, bool):
            baseline_muted = get_mic_state(source_name)['muted']
        if kind == 'off':
            filter_slot = state.get('active_mic_filter')
            if isinstance(filter_slot, dict) and obs_effect_is_active(filter_slot, now):
                colobsrewardjobs.update_one({'_id': job['_id']}, {'$set': {'with_effect': True}})
        if kind == 'filter' and preset == MIC_DEFAULT_PRESET:
            colsettings.update_one({'_id': 'obs_rewards'}, {'$unset': {'active_mic_filter': ''}})
            set_mic_effect(source_name, filters=mic_preset_filters())
            colobsrewardjobs.update_one(
                {'_id': job['_id'], 'execution_state': 'processing'},
                {'$set': {'execution_state': 'applied', 'applied_at': now, 'done': True}},
            )
            return 'applied'
        expires_at = None if duration_seconds == -1 else now + timedelta(seconds=duration_seconds)
        colsettings.update_one(
            {'_id': 'obs_rewards'},
            {'$set': {f'active_mic_{kind}': {
                'job_id': job['_id'],
                'source_name': source_name,
                'preset_name': preset,
                'expires_at': expires_at,
                'no_time_limit': duration_seconds == -1,
                'baseline_muted': baseline_muted,
            }}},
            upsert=True,
        )
        if kind == 'filter':
            set_mic_effect(source_name, filters=mic_preset_filters(preset), manual_semitones=semitones)
        else:
            set_mic_effect(source_name, muted=True)
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'applied',
                'applied_at': now,
                'expires_at': expires_at,
                'done': True,
            }},
        )
        return 'applied'
    except Exception:
        if job and kind:
            try:
                state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
                slot = state.get(f'active_mic_{kind}')
                if isinstance(slot, dict) and slot.get('job_id') == job.get('_id'):
                    _restore_mic_slot_locked(kind, slot)
            except Exception:
                logger.exception('Could not immediately restore the microphone for job %s', str(job_id))
        colobsrewardjobs.update_one(
            {'_id': job_id, 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'uncertain',
                'refund_status': 'pending',
                'outcome': 'OBS may have received this microphone effect; it will not be replayed automatically.',
                'updated_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        uncertain_job = colobsrewardjobs.find_one({'_id': job_id}) or job
        if uncertain_job:
            refund_uncertain_obs_reward(uncertain_job, socketio)
        logger.exception('OBS microphone effect outcome is uncertain for job %s', str(job_id))
        return 'uncertain'
    finally:
        release_obs_effect_lock(owner)


def restore_expired_obs_mic_effects():
    state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
    now = datetime.now(timezone.utc)
    due = [
        kind for kind in MIC_DURATION_KINDS
        if isinstance(state.get(f'active_mic_{kind}'), dict)
        and not obs_effect_is_active(state[f'active_mic_{kind}'], now)
    ]
    if not due:
        return True
    owner = acquire_obs_effect_lock()
    if not owner:
        return False
    try:
        state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
        for kind in due:
            slot = state.get(f'active_mic_{kind}')
            if isinstance(slot, dict) and not obs_effect_is_active(slot, datetime.now(timezone.utc)):
                _restore_mic_slot_locked(kind, slot)
        return True
    except Exception:
        logger.exception('Could not restore the OBS microphone')
        return False
    finally:
        release_obs_effect_lock(owner)


def _reset_obs_mic_effects_locked(source_name):
    state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
    off_slot = state.get('active_mic_off')
    filter_slot = state.get('active_mic_filter')
    if isinstance(off_slot, dict):
        _restore_mic_slot_locked('off', off_slot)
    if isinstance(filter_slot, dict):
        _restore_mic_slot_locked('filter', filter_slot)
    # Also turns off preset filters left enabled by any earlier failure.
    set_mic_effect(source_name, filters=mic_preset_filters())


def reset_obs_mic_effects():
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'busy'
    try:
        if colobsrewardjobs.find_one({
            'action_type': 'obs_mic_effect',
            'execution_state': {'$in': ['pending', 'processing']},
        }):
            return 'busy'
        source_name = obs_mic_source()
        if source_name is None:
            raise OBSRequestError('No OBS microphone is configured')
        _reset_obs_mic_effects_locked(source_name)
        return 'ok'
    except Exception:
        logger.exception('Could not reset OBS microphone effects')
        return 'error'
    finally:
        release_obs_effect_lock(owner)


def process_obs_jumpscare_job(job_id, socketio=None):
    job = colobsrewardjobs.find_one_and_update(
        {
            '_id': job_id,
            'action_type': 'obs_jumpscare',
            'execution_state': 'pending',
        },
        {'$set': {
            'execution_state': 'processing',
            'claimed_at': datetime.now(timezone.utc),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not job:
        current = colobsrewardjobs.find_one({'_id': job_id})
        return current.get('execution_state', 'unknown') if current else 'missing'

    event_dispatched = False
    try:
        filename = job.get('image_filename')
        photo_path = jumpscare_photo_path(filename)
        if not os.path.isfile(photo_path):
            raise ValueError('The temporary jumpscare photo is no longer available')
        if socketio is None:
            raise RuntimeError('The OBS overlay event service is unavailable')
        overlay_sids = tuple(jumpscare_overlay_clients)
        if not overlay_sids:
            raise RuntimeError('The Jumpscare overlay page is not connected')

        acknowledgements = {}

        def confirm_playback_for(overlay_sid):
            def confirm_playback(result=None):
                acknowledgements[overlay_sid] = result
            return confirm_playback

        cleanup_at = datetime.now(timezone.utc) + timedelta(
            seconds=job['hold_seconds'] + job['fade_seconds'] + 15,
        )
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {'cleanup_at': cleanup_at}},
        )
        event = {
            'job_id': str(job['_id']),
            'image_url': f'/img/jumpscare/{filename}',
            'audio_url': '/sounds/jumpscare/jumpscare-placeholder.mp3',
            'hold_seconds': job['hold_seconds'],
            'fade_seconds': job['fade_seconds'],
        }
        deadline = time.monotonic() + 10
        for overlay_sid in overlay_sids:
            event_dispatched = True
            socketio.emit(
                'jumpscare',
                event,
                to=overlay_sid,
                callback=confirm_playback_for(overlay_sid),
            )
        has_played = lambda: any(
            isinstance(result, dict) and result.get('played') is True
            for result in acknowledgements.values()
        )
        while (
            not has_played()
            and len(acknowledgements) < len(overlay_sids)
            and time.monotonic() < deadline
        ):
            socketio.sleep(0.05)
        if not has_played() and len(acknowledgements) < len(overlay_sids):
            raise OBSConnectionError('The OBS overlay did not acknowledge the jumpscare')
        if not has_played():
            raise OBSRequestError('The OBS overlay could not play the jumpscare')
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'applied',
                'applied_at': datetime.now(timezone.utc),
                'overlay_event_emitted_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        socketio.emit('jumpscare_local_audio', {'job_id': str(job['_id'])})
        return 'applied'
    except Exception:
        cleanup_at = datetime.now(timezone.utc)
        if event_dispatched:
            hold_seconds = job.get('hold_seconds')
            fade_seconds = job.get('fade_seconds')
            if (
                isinstance(hold_seconds, (int, float))
                and not isinstance(hold_seconds, bool)
                and isinstance(fade_seconds, (int, float))
                and not isinstance(fade_seconds, bool)
            ):
                cleanup_at += timedelta(seconds=hold_seconds + fade_seconds + 5)
        colobsrewardjobs.update_one(
            {'_id': job_id, 'execution_state': 'processing'},
            {'$set': {
                'execution_state': 'uncertain',
                'refund_status': 'pending',
                'cleanup_at': cleanup_at,
                'outcome': 'The OBS overlay did not confirm this jumpscare; it will not be replayed automatically.',
                'updated_at': datetime.now(timezone.utc),
                'done': True,
            }},
        )
        uncertain_job = colobsrewardjobs.find_one({'_id': job_id}) or job
        refund_uncertain_obs_reward(uncertain_job, socketio)
        logger.exception('OBS jumpscare outcome is uncertain for job %s', str(job_id))
        return 'uncertain'


def cleanup_expired_jumpscare_photos(now=None):
    current_time = now or datetime.now(timezone.utc)
    expired_jobs = colobsrewardjobs.find({
        'action_type': 'obs_jumpscare',
        'execution_state': {'$in': ['applied', 'uncertain', 'expired']},
        'image_filename': {'$type': 'string'},
        'cleanup_at': {'$lte': current_time},
    }).limit(50)
    for job in expired_jobs:
        filename = job.get('image_filename')
        try:
            remove_jumpscare_photo(filename)
        except (OSError, ValueError):
            logger.exception('Could not clean up temporary jumpscare photo for job %s', str(job.get('_id')))
            continue
        colobsrewardjobs.update_one(
            {'_id': job['_id'], 'image_filename': filename},
            {'$unset': {'image_filename': ''}, '$set': {'photo_cleaned_at': current_time}},
        )


def _reset_obs_camera_effects_locked(target):
    state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
    effects = state.get('active_effects', [])
    active_filter = state.get('active_camera_filter')
    if not isinstance(effects, list) or (active_filter is not None and not isinstance(active_filter, dict)):
        raise OBSRequestError('Stored camera effect state is invalid')
    if active_filter and active_filter.get('target') != target:
        raise OBSRequestError('Stored camera filter target is invalid')
    if active_filter:
        get_camera_filter_state(target)
    if effects:
        baseline_transform = state.get('baseline_transform')
        baseline_enabled = state.get('baseline_enabled')
        if (
            not isinstance(state.get('target'), dict)
            or any(state['target'].get(key) != value for key, value in target.items())
            or not isinstance(baseline_transform, dict)
            or not isinstance(baseline_enabled, bool)
        ):
            raise OBSRequestError('Stored OBS camera baseline is invalid')
        set_scene_item_state(target, baseline_transform, baseline_enabled)
    if active_filter:
        reset_camera_filter(target, active_filter.get('baseline_filter'))
    colsettings.update_one(
        {'_id': 'obs_rewards'},
        {'$unset': {
            'active_effects': '', 'baseline_transform': '', 'baseline_enabled': '',
            'minimum_x_ratio': '', 'maximum_x_ratio': '',
            'minimum_y_ratio': '', 'maximum_y_ratio': '', 'active_camera_filter': '',
        }},
    )
    for effect in effects + ([active_filter] if active_filter else []):
        colobsrewardjobs.update_one(
            {
                '_id': effect.get('job_id'),
                '$or': [
                    {'execution_state': 'applied'},
                    {'execution_state': 'uncertain', 'refund_status': {'$in': ['refunded', 'not_required']}},
                ],
            },
            {'$set': {'execution_state': 'expired', 'restored_at': datetime.now(timezone.utc)}},
        )


def reset_obs_camera_effects():
    owner = acquire_obs_effect_lock()
    if not owner:
        return 'busy'
    try:
        if colobsrewardjobs.find_one({
            'action_type': {'$in': ['obs_reward', 'obs_camera_filter']},
            'execution_state': {'$in': ['pending', 'processing']},
        }):
            return 'busy'
        target = obs_target_document()
        if not isinstance(target, dict):
            raise OBSRequestError('No OBS camera is configured')
        _reset_obs_camera_effects_locked(target)
        return 'ok'
    except Exception:
        logger.exception('Could not reset OBS camera effects')
        return 'error'
    finally:
        release_obs_effect_lock(owner)


def restore_expired_obs_effects():
    state = colsettings.find_one({'_id': 'obs_rewards'})
    effects = state.get('active_effects', []) if isinstance(state, dict) else []
    if not effects:
        return
    now = datetime.now(timezone.utc)

    def is_active(effect):
        return obs_effect_is_active(effect, now)

    remaining = [effect for effect in effects if is_active(effect)]
    if len(remaining) == len(effects):
        return
    owner = acquire_obs_effect_lock()
    if not owner:
        return
    try:
        state = colsettings.find_one({'_id': 'obs_rewards'}) or {}
        effects = state.get('active_effects', [])
        remaining = [effect for effect in effects if is_active(effect)]
        if len(remaining) == len(effects):
            return
        target = state.get('target')
        baseline_transform = state.get('baseline_transform')
        baseline_enabled = state.get('baseline_enabled')
        if (
            not isinstance(target, dict)
            or not isinstance(baseline_transform, dict)
            or not isinstance(baseline_enabled, bool)
        ):
            logger.error("Cannot restore expired OBS effects because their baseline is missing")
            return
        pricing = load_point_pricing()['obs_rewards']
        try:
            ratio_limits = validate_obs_ratio_limits(state, pricing)
        except OBSRequestError:
            logger.error("Cannot restore expired OBS effects with invalid framing limits")
            return
        transform, enabled = compute_scene_item_state(
            baseline_transform,
            baseline_enabled,
            remaining,
            ratio_limits['maximum_x_ratio'],
            ratio_limits['maximum_y_ratio'],
            ratio_limits['minimum_x_ratio'],
            ratio_limits['minimum_y_ratio'],
        )
        set_scene_item_state(target, transform, enabled)
        if remaining:
            colsettings.update_one(
                {'_id': 'obs_rewards'},
                {'$set': {
                    'active_effects': remaining,
                    **ratio_limits,
                }},
            )
        else:
            colsettings.update_one(
                {'_id': 'obs_rewards'},
                {'$unset': {
                    'active_effects': '',
                    'baseline_transform': '',
                    'baseline_enabled': '',
                    'minimum_x_ratio': '',
                    'maximum_x_ratio': '',
                    'minimum_y_ratio': '',
                    'maximum_y_ratio': '',
                }},
            )
        for effect in effects:
            if effect not in remaining:
                colobsrewardjobs.update_one(
                    {
                        '_id': effect.get('job_id'),
                        'execution_state': {'$in': ['applied', 'uncertain']},
                    },
                    {'$set': {
                        'execution_state': 'expired',
                        'restored_at': datetime.now(timezone.utc),
                    }},
                )
    except Exception:
        logger.exception("Could not restore expired OBS camera effects")
    finally:
        release_obs_effect_lock(owner)


def start_obs_reward_worker(socketio: SocketIO):
    def worker():
        while True:
            try:
                stale_before = datetime.now(timezone.utc) - timedelta(seconds=150)
                colobsrewardjobs.update_many(
                    {
                        'execution_state': 'processing',
                        'claimed_at': {'$lt': stale_before},
                    },
                    {'$set': {
                        'execution_state': 'uncertain',
                        'refund_status': 'pending',
                        'outcome': 'OBS may have received this reward; it will not be replayed automatically.',
                        'done': True,
                    }},
                )
                pending_refunds = colobsrewardjobs.find({
                    'execution_state': 'uncertain',
                    'refund_status': 'pending',
                }).limit(10)
                for job in pending_refunds:
                    refund_uncertain_obs_reward(job, socketio)
                pending = colobsrewardjobs.find({
                    'execution_state': 'pending',
                }).sort('timestamp', 1).limit(10)
                for job in pending:
                    if job.get('action_type') == 'obs_jumpscare':
                        process_obs_jumpscare_job(job['_id'], socketio)
                    elif job.get('action_type') == 'obs_video_reward':
                        process_obs_video_reward_job(job['_id'], socketio)
                    elif job.get('action_type') == 'obs_video_bulk_reward':
                        process_obs_video_bulk_reward_job(job['_id'], socketio)
                    elif job.get('action_type') == 'obs_reward':
                        process_obs_reward_job(job['_id'], socketio)
                    elif job.get('action_type') == 'obs_camera_filter':
                        process_obs_camera_filter_job(job['_id'], socketio)
                    elif job.get('action_type') == 'obs_mic_effect':
                        process_obs_mic_effect_job(job['_id'], socketio)
                cleanup_expired_jumpscare_photos()
                restore_expired_obs_effects()
                restore_expired_obs_camera_filter()
                restore_expired_obs_mic_effects()
            except Exception:
                logger.exception("OBS reward worker failed")
            socketio.sleep(1)

    socketio.start_background_task(worker)


def ensure_stream_points_state():
    return colsettings.find_one_and_update(
        {'_id': 'stream_points'},
        {'$setOnInsert': {
            'streaming': False,
            'points_per_interval': DEFAULT_STREAM_POINTS,
            'interval_seconds': DEFAULT_STREAM_INTERVAL_SECONDS,
        }},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )


def stream_control_authorized():
    if get_admin_user('stream_control'):
        return True
    expected_token = os.getenv('ATS_STREAM_CONTROL_TOKEN', '')
    authorization = request.headers.get('Authorization', '')
    try:
        loopback_request = ipaddress.ip_address(request.remote_addr).is_loopback
    except (TypeError, ValueError):
        loopback_request = False
    if (
        len(expected_token) < 32
        or not authorization.startswith('Bearer ')
        or not (request.is_secure or loopback_request)
    ):
        return False
    supplied_token = authorization[7:]
    if len(supplied_token) != len(expected_token):
        return False
    return hmac.compare_digest(
        supplied_token.encode('utf-8'),
        expected_token.encode('utf-8'),
    )


def change_streaming_state(streaming):
    previous_state = ensure_stream_points_state()
    if previous_state.get('streaming') is streaming:
        return previous_state, False
    if streaming:
        points, interval = stream_point_settings(previous_state)
        started_at = datetime.now(timezone.utc)
        state = colsettings.find_one_and_update(
            {'_id': 'stream_points', 'streaming': {'$ne': True}},
            {'$set': {
                'streaming': True,
                'stream_started_at': started_at,
                'active_points_per_interval': points,
                'active_interval_seconds': interval,
            }},
            return_document=ReturnDocument.AFTER,
        )
        if state:
            mark_online_stream_award_baselines(started_at)
            record_stream_change(colsettings, True, started_at)
            return state, True
    else:
        state = colsettings.find_one_and_update(
            {'_id': 'stream_points', 'streaming': True},
            {
                '$set': {'streaming': False},
                '$unset': {
                    'stream_started_at': '',
                    'active_points_per_interval': '',
                    'active_interval_seconds': '',
                },
            },
            return_document=ReturnDocument.AFTER,
        )
        if state:
            record_stream_change(colsettings, False)
            return state, True
    return colsettings.find_one({'_id': 'stream_points'}) or ensure_stream_points_state(), False


def toggle_streaming_state(request_id):
    state = ensure_stream_points_state()
    for _attempt in range(8):
        if request_id in state.get('toggle_request_ids', []):
            return state, False

        if state.get('streaming') is True:
            query = {
                '_id': 'stream_points',
                'streaming': True,
                'toggle_request_ids': {'$ne': request_id},
            }
            if 'stream_started_at' in state:
                query['stream_started_at'] = state['stream_started_at']
            else:
                query['stream_started_at'] = {'$exists': False}
            updated_state = colsettings.find_one_and_update(
                query,
                {
                    '$set': {'streaming': False},
                    '$unset': {
                        'stream_started_at': '',
                        'active_points_per_interval': '',
                        'active_interval_seconds': '',
                    },
                    '$addToSet': {'toggle_request_ids': request_id},
                },
                return_document=ReturnDocument.AFTER,
            )
        else:
            points, interval = stream_point_settings(state)
            started_at = datetime.now(timezone.utc)
            updated_state = colsettings.find_one_and_update(
                {
                    '_id': 'stream_points',
                    'streaming': {'$ne': True},
                    'toggle_request_ids': {'$ne': request_id},
                },
                {
                    '$set': {
                        'streaming': True,
                        'stream_started_at': started_at,
                        'active_points_per_interval': points,
                        'active_interval_seconds': interval,
                    },
                    '$addToSet': {'toggle_request_ids': request_id},
                },
                return_document=ReturnDocument.AFTER,
            )
            if updated_state:
                mark_online_stream_award_baselines(started_at)

        if updated_state:
            return updated_state, True
        state = colsettings.find_one({'_id': 'stream_points'})
        if not state:
            state = ensure_stream_points_state()

    raise RuntimeError('Streaming state changed too frequently; please retry.')


def publish_streaming_state(socketio, state, changed):
    if not changed:
        return
    record_stream_session(
        colstreamsessions,
        state.get('streaming') is True,
        state.get('stream_started_at'),
    )
    if socketio:
        socketio.emit('streaming_status', {'streaming': state['streaming']})
    emit_chat_activity(
        socketio,
        'Stream started.' if state['streaming'] else 'Stream finished.',
    )


def chat_event_transaction_id(event_id, user_id, operation):
    return str(uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"chat-event:{event_id}:{user_id}:{operation}",
    ))


def apply_chat_event_point_delta(user_id, request_id, action_type, amount, event_id):
    existing = colpointtransactions.find_one(
        {'user_id': user_id, 'request_id': request_id},
        {'_id': 1},
    )
    user = colusers.find_one({'_id': user_id})
    if existing:
        if user and user.get('pending_point_operation') == request_id:
            if user.get('pending_point_transactions'):
                flush_pending_point_transactions(user)
            _clear_pending_point_operation(user_id, request_id)
        return True, 'applied'
    if not user:
        return False, 'missing'
    if user.get('pending_point_operation') == request_id:
        if user.get('pending_point_transactions'):
            flush_pending_point_transactions(user)
        else:
            return False, 'pending'
        _clear_pending_point_operation(user_id, request_id)
        return True, 'applied'
    if user.get('pending_point_operation'):
        return False, 'pending'

    point_expression = {'$add': [{'$ifNull': ['$points', 0]}, amount]}
    update = [{
        '$set': {
            'points': point_expression,
            'pending_point_operation': request_id,
            'pending_point_transactions': {
                '$concatArrays': [
                    {'$ifNull': ['$pending_point_transactions', []]},
                    [{
                        'request_id': request_id,
                        'action_type': action_type,
                        'amount': amount,
                        'balance_after': point_expression,
                        'event_id': event_id,
                    }],
                ],
            },
        },
    }]
    query = {
        '_id': user_id,
        '$or': [
            {'pending_point_operation': {'$exists': False}},
            {'pending_point_operation': None},
        ],
    }
    if amount < 0:
        query['$expr'] = {
            '$gte': [{'$ifNull': ['$points', 0]}, -amount],
        }
    updated_user = colusers.find_one_and_update(
        query,
        update,
        return_document=ReturnDocument.AFTER,
    )
    if not updated_user:
        user = colusers.find_one({'_id': user_id})
        if user and user.get('pending_point_operation') == request_id:
            updated_user = user
        elif colpointtransactions.find_one(
            {'user_id': user_id, 'request_id': request_id},
            {'_id': 1},
        ):
            return True, 'applied'
        elif user and user.get('pending_point_operation'):
            return False, 'pending'
        elif amount < 0:
            return False, 'insufficient'
        else:
            return False, 'conflict'

    flush_pending_point_transactions(updated_user)
    _clear_pending_point_operation(user_id, request_id)
    return True, 'applied'


def recover_pending_bet_stakes(event):
    now = datetime.now(timezone.utc)
    for stake in event.get('stakes', []):
        if stake.get('state') != 'pending':
            continue
        transaction_id = chat_event_transaction_id(
            event['_id'],
            stake['user_id'],
            'stake',
        )
        user = colusers.find_one({'_id': stake['user_id']})
        if not user:
            colchatevents.update_one(
                {'_id': event['_id']},
                {'$pull': {'stakes': {
                    'user_id': stake['user_id'],
                    'request_id': stake['request_id'],
                    'state': 'pending',
                }}},
            )
            continue
        stale_at = as_utc_datetime(stake.get('created_at'))
        if (
            not colpointtransactions.find_one(
                {'user_id': stake['user_id'], 'request_id': transaction_id},
                {'_id': 1},
            )
            and user.get('pending_point_operation') != transaction_id
            and (not isinstance(stale_at, datetime) or stale_at > now - timedelta(seconds=30))
        ):
            continue

        applied, reason = apply_chat_event_point_delta(
            stake['user_id'],
            transaction_id,
            'bet_stake',
            -stake['amount'],
            event['_id'],
        )
        if applied:
            colchatevents.update_one(
                {
                    '_id': event['_id'],
                    'stakes.user_id': stake['user_id'],
                    'stakes.request_id': stake['request_id'],
                    'stakes.state': 'pending',
                },
                {'$set': {'stakes.$.state': 'placed'}},
            )
        elif reason in ('missing', 'insufficient', 'conflict'):
            colchatevents.update_one(
                {'_id': event['_id']},
                {'$pull': {'stakes': {
                    'user_id': stake['user_id'],
                    'request_id': stake['request_id'],
                    'state': 'pending',
                }}},
            )


def expire_chat_events(socketio=None, now=None):
    current_time = now or datetime.now(timezone.utc)
    changed = False
    for event in colchatevents.find({
        'status': 'active',
        'expires_at': {'$lte': current_time},
    }):
        if event.get('kind') == 'bet':
            recover_pending_bet_stakes(event)
            event = colchatevents.find_one({'_id': event['_id']}) or event
            if any(stake.get('state') == 'pending' for stake in event.get('stakes', [])):
                continue
        result = colchatevents.update_one(
            {
                '_id': event['_id'],
                'status': 'active',
                'expires_at': {'$lte': current_time},
                'stakes.state': {'$ne': 'pending'},
            },
            {
                '$set': {'status': 'closed', 'closed_at': current_time},
                '$unset': {'active_bet_key': ''},
            },
        )
        changed = changed or bool(result.modified_count)
    if changed:
        emit_chat_events_changed(socketio)
    log_completed_chat_events(socketio)
    return changed


def emit_chat_events_changed(socketio):
    if socketio:
        socketio.emit('chat_events_changed', {})


def emit_chat_event_log(event, log_type, message, socketio):
    activity = {
        'system': True,
        'message': message,
        'timestamp': datetime.now(timezone.utc),
        'chat_event_id': event['_id'],
        'chat_event_log_type': log_type,
    }
    try:
        colchat.insert_one(activity)
    except DuplicateKeyError:
        return True
    except Exception:
        logger.exception('Could not persist chat event activity')
        return False

    public_activity = {'system': True, 'message': message}
    lastmessages.append(public_activity)
    if socketio:
        try:
            socketio.emit('chat_message', public_activity)
        except Exception:
            logger.exception('Could not broadcast chat event activity')
    return True


def poll_end_message(event):
    choices = event.get('choices', [])
    votes = event.get('votes', [])
    counts = {
        choice['id']: sum(
            vote.get('choice_id') == choice['id']
            or choice['id'] in vote.get('choice_ids', [])
            for vote in votes
        )
        for choice in choices
    }
    highest = max(counts.values(), default=0)
    winners = [choice for choice in choices if counts.get(choice['id']) == highest]
    if len(winners) <= 1:
        choice = winners[0]['label'] if winners else 'no answer'
        return (
            f'Poll "{event["question"]}" ended with: "{choice}" '
            f'with {highest} votes.'
        )
    labels = [f'"{choice["label"]}"' for choice in winners]
    if len(labels) == 2:
        joined_labels = f'{labels[0]} and {labels[1]}'
    else:
        joined_labels = f'{", ".join(labels[:-1])} & {labels[-1]}'
    return (
        f'Poll "{event["question"]}" ended with draw between {joined_labels} '
        f'with {highest} votes each.'
    )


def bet_end_message(event):
    settlement = event.get('settlement', {})
    choices = event.get('choices', [])
    winning_choice = next(
        (
            choice for choice in choices
            if choice['id'] == settlement.get('outcome')
        ),
        None,
    )
    total_points = sum(
        stake.get('amount', 0)
        for stake in event.get('stakes', [])
        if stake.get('state') == 'placed'
    )
    winning_stake = sum(
        stake.get('amount', 0)
        for stake in event.get('stakes', [])
        if stake.get('state') == 'placed'
        and stake.get('choice_id') == settlement.get('outcome')
    )
    total_won = 0 if settlement.get('void') else sum(
        credit.get('amount', 0)
        for credit in settlement.get('credits', [])
    ) - winning_stake
    label = winning_choice.get('label', 'unknown') if winning_choice else 'unknown'
    return (
        f'Bet "{event["question"]}" ended with: "{label}". '
        f'Total points in the bet: {_format_points(total_points)}. '
        f'Total points won: {_format_points(total_won)}.'
    )


def log_completed_chat_events(socketio):
    for event in colchatevents.find({
        'kind': 'poll',
        'status': 'closed',
        'chat_event_end_logged': {'$ne': True},
    }):
        if emit_chat_event_log(event, 'ended', poll_end_message(event), socketio):
            colchatevents.update_one(
                {
                    '_id': event['_id'],
                    'status': 'closed',
                    'chat_event_end_logged': {'$ne': True},
                },
                {'$set': {'chat_event_end_logged': True}},
            )
    for event in colchatevents.find({
        'kind': 'bet',
        'status': 'resolved',
        'chat_event_end_logged': {'$ne': True},
    }):
        if emit_chat_event_log(event, 'ended', bet_end_message(event), socketio):
            colchatevents.update_one(
                {
                    '_id': event['_id'],
                    'status': 'resolved',
                    'chat_event_end_logged': {'$ne': True},
                },
                {'$set': {'chat_event_end_logged': True}},
            )


def serialize_chat_event(event, user=None):
    choices = event.get('choices', [])
    votes_by_choice = {choice['id']: 0 for choice in choices}
    for vote in event.get('votes', []):
        selected_choices = vote.get('choice_ids', [vote.get('choice_id')])
        for choice_id in selected_choices:
            if choice_id in votes_by_choice:
                votes_by_choice[choice_id] += 1
    stakes_by_choice = {choice['id']: 0 for choice in choices}
    for stake in event.get('stakes', []):
        if stake.get('state') == 'placed' and stake.get('choice_id') in stakes_by_choice:
            stakes_by_choice[stake['choice_id']] += stake.get('amount', 0)
    user_id = user.get('_id') if user else None
    my_vote_entry = next(
        (
            vote
            for vote in event.get('votes', [])
            if vote.get('user_id') == user_id
        ),
        None,
    )
    my_vote = (
        my_vote_entry.get('choice_ids', [my_vote_entry.get('choice_id')])
        if my_vote_entry
        else None
    )
    if my_vote is not None:
        my_vote = [choice_id for choice_id in my_vote if choice_id]
    my_stake = next(
        (
            {
                'choice_id': stake.get('choice_id'),
                'amount': stake.get('amount'),
                'state': stake.get('state'),
            }
            for stake in event.get('stakes', [])
            if stake.get('user_id') == user_id
        ),
        None,
    )
    return {
        'id': str(event['_id']),
        'kind': event.get('kind'),
        'question': event.get('question'),
        'choices': choices,
        'multiple_choice': event.get('multiple_choice') is True,
        'status': event.get('status'),
        'created_at': event.get('created_at').isoformat(),
        'expires_at': event.get('expires_at').isoformat(),
        'votes': votes_by_choice,
        'stakes': stakes_by_choice,
        'my_vote': my_vote,
        'my_stake': my_stake,
        'settlement': (
            {
                'outcome': event['settlement'].get('outcome'),
                'void': event['settlement'].get('void') is True,
                'state': event['settlement'].get('state'),
            }
            if isinstance(event.get('settlement'), dict)
            else None
        ),
    }


def allocate_bet_payouts(stakes, winning_choice_id):
    placed = [stake for stake in stakes if stake.get('state') == 'placed']
    winners = [
        stake for stake in placed
        if stake.get('choice_id') == winning_choice_id
    ]
    losing_pool = sum(
        stake['amount'] for stake in placed
        if stake.get('choice_id') != winning_choice_id
    )
    credits = {}
    if not winners:
        for stake in placed:
            credits[stake['user_id']] = credits.get(stake['user_id'], 0) + stake['amount']
        return credits, True

    winning_total = sum(stake['amount'] for stake in winners)
    shares = []
    distributed = 0
    for stake in winners:
        numerator = losing_pool * stake['amount']
        share, remainder = divmod(numerator, winning_total)
        shares.append((stake['user_id'], stake['amount'], share, remainder))
        distributed += share
    remaining = losing_pool - distributed
    shares.sort(key=lambda share: (-share[3], str(share[0])))
    bonus_by_user = {}
    for index, (user_id, _amount, _share, _remainder) in enumerate(shares):
        bonus_by_user[user_id] = 1 if index < remaining else 0
    for user_id, stake_amount, share, _remainder in shares:
        credits[user_id] = credits.get(user_id, 0) + stake_amount + share + bonus_by_user[user_id]
    return credits, False


def settle_bet_event(event, outcome, socketio):
    settlement = event.get('settlement')
    if event.get('status') == 'closed':
        if any(stake.get('state') == 'pending' for stake in event.get('stakes', [])):
            return None, 409
        credits, void = allocate_bet_payouts(event.get('stakes', []), outcome)
        settlement = {
            'outcome': outcome,
            'void': void,
            'credits': [
                {'user_id': user_id, 'amount': amount}
                for user_id, amount in sorted(credits.items(), key=lambda item: str(item[0]))
                if amount
            ],
            'state': 'processing',
            'created_at': datetime.now(timezone.utc),
        }
        claimed = colchatevents.find_one_and_update(
            {
                '_id': event['_id'],
                'status': 'closed',
                'stakes.state': {'$ne': 'pending'},
            },
            {'$set': {'status': 'settling', 'settlement': settlement}},
            return_document=ReturnDocument.AFTER,
        )
        if claimed:
            event = claimed
        else:
            event = colchatevents.find_one({'_id': event['_id']}) or event
            settlement = event.get('settlement')
    if (
        event.get('status') != 'settling'
        or not isinstance(settlement, dict)
        or settlement.get('outcome') != outcome
        or settlement.get('state') != 'processing'
    ):
        return None, 409

    for credit in settlement.get('credits', []):
        request_id = chat_event_transaction_id(
            event['_id'],
            credit['user_id'],
            f"settlement:{outcome}",
        )
        applied, reason = apply_chat_event_point_delta(
            credit['user_id'],
            request_id,
            'bet_settlement',
            credit['amount'],
            event['_id'],
        )
        if not applied:
            logger.warning(
                'Bet settlement %s is waiting for user %s (%s)',
                event['_id'],
                credit['user_id'],
                reason,
            )
            return None, 503
        emit_points_changed(socketio, colusers.find_one({'_id': credit['user_id']}))

    completed_at = datetime.now(timezone.utc)
    completed = colchatevents.find_one_and_update(
        {'_id': event['_id'], 'status': 'settling', 'settlement.state': 'processing'},
        {'$set': {
            'status': 'resolved',
            'settled_at': completed_at,
            'settlement.state': 'applied',
        }},
        return_document=ReturnDocument.AFTER,
    )
    if completed:
        emit_chat_events_changed(socketio)
        emit_chat_event_log(completed, 'ended', bet_end_message(completed), socketio)
        return completed, 200
    current = colchatevents.find_one({'_id': event['_id']})
    if current and current.get('status') == 'resolved':
        return current, 200
    return None, 503


def rollback_bet_event(event, socketio):
    if event.get('status') == 'resolved':
        claimed = colchatevents.find_one_and_update(
            {
                '_id': event['_id'],
                'status': 'resolved',
                'settlement.state': 'applied',
            },
            {'$set': {
                'status': 'rolling_back',
                'settlement.state': 'rolling_back',
                'rollback_started_at': datetime.now(timezone.utc),
            }},
            return_document=ReturnDocument.AFTER,
        )
        if claimed:
            event = claimed
        else:
            event = colchatevents.find_one({'_id': event['_id']}) or event
    settlement = event.get('settlement')
    if (
        event.get('status') != 'rolling_back'
        or not isinstance(settlement, dict)
        or settlement.get('state') != 'rolling_back'
    ):
        return None, 409

    for credit in settlement.get('credits', []):
        request_id = chat_event_transaction_id(
            event['_id'],
            credit['user_id'],
            'rollback',
        )
        applied, reason = apply_chat_event_point_delta(
            credit['user_id'],
            request_id,
            'bet_rollback',
            -credit['amount'],
            event['_id'],
        )
        if not applied:
            logger.warning(
                'Bet rollback %s is waiting for user %s (%s)',
                event['_id'],
                credit['user_id'],
                reason,
            )
            return None, 503
        emit_points_changed(socketio, colusers.find_one({'_id': credit['user_id']}))

    rolled_back = colchatevents.find_one_and_update(
        {
            '_id': event['_id'],
            'status': 'rolling_back',
            'settlement.state': 'rolling_back',
        },
        {'$set': {
            'status': 'rolled_back',
            'settlement.state': 'rolled_back',
            'rolled_back_at': datetime.now(timezone.utc),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if rolled_back:
        emit_chat_events_changed(socketio)
        return rolled_back, 200
    return None, 503


def start_chat_events_worker(socketio):
    def worker():
        while True:
            socketio.sleep(1)
            try:
                expire_chat_events(socketio)
            except Exception:
                logger.exception('Chat event expiration worker failed')

    socketio.start_background_task(worker)


def latest_chat_bet_settlement():
    return colchatevents.find_one(
        {'kind': 'bet', 'settlement': {'$exists': True}},
        sort=[('settlement.created_at', -1), ('_id', -1)],
    )


def registerroutes(app, socketio: SocketIO):
    def notify_achievements(user, unlocked_ids):
        if not socketio:
            return
        user_id = str(user['_id'])
        for sid, identity in tuple(socket_users.items()):
            if identity.get('user_id') == user_id:
                socketio.emit('achievements_pending', {'ids': unlocked_ids}, to=sid)
                socketio.emit('points_changed', {'updated': True}, to=sid)

    # Tiers and definitions are imported by client.initialize_database at startup.
    achievement_engine = AchievementEngine({
        'colusers': colusers,
        'coluserachievements': coluserachievements,
        'colachievementtiers': colachievementtiers,
        'colactivityevents': colactivityevents,
        'colsettings': colsettings,
        'record_point_transaction': record_point_transaction,
        'on_unlock': notify_achievements,
        'is_admin': lambda user: has_permission(user, 'admin_console'),
        'rank_name': get_user_rank,
    })
    global _achievement_check_hook
    scheduled_checks = set()
    scheduled_lock = Lock()

    def schedule_achievement_check(user_id):
        # coalesce bursts (stream awards, rapid actions) into one check per user
        key = str(user_id)
        with scheduled_lock:
            if key in scheduled_checks:
                return
            scheduled_checks.add(key)

        if socketio is None:  # no background workers (scripts, tests): check right away
            with scheduled_lock:
                scheduled_checks.discard(key)
            try:
                achievement_engine.check(user_id if isinstance(user_id, ObjectId) else ObjectId(key))
            except Exception:
                logger.exception('Achievement check failed')
            return

        def run():
            try:
                socketio.sleep(2)
                with scheduled_lock:
                    scheduled_checks.discard(key)
                achievement_engine.check(user_id if isinstance(user_id, ObjectId) else ObjectId(key))
            except Exception:
                logger.exception('Background achievement check failed')

        socketio.start_background_task(run)

    _achievement_check_hook = schedule_achievement_check
    activity_module.after_record = schedule_achievement_check
    register_activity_routes(app, {
        'colactivityevents': colactivityevents,
        'colusers': colusers,
        'require_login': require_login,
        'get_session_user': get_session_user,
        'has_permission': has_permission,
        'on_recorded': lambda user, kind, subject: achievement_engine.check(user['_id']),
    })
    register_achievement_routes(app, {
        'engine': achievement_engine,
        'chat_log': lambda message: emit_chat_activity(socketio, message),
        'colusers': colusers,
        'colsettings': colsettings,
        'coluserachievements': coluserachievements,
        'require_login': require_login,
        'get_session_user': get_session_user,
        'has_permission': has_permission,
    })
    def announce_game_config(game):
        """Changed settings are logged in the chat and reach games that are already open."""
        if socketio:
            socketio.emit('game_config_changed', {'game': game})
        emit_chat_activity(socketio, f'{game.capitalize()} settings were updated.')

    register_clicker_routes(app, socketio, {
        'colusers': colusers,
        'colsettings': colsettings,
        'colpointtransactions': colpointtransactions,
        'get_session_user': get_session_user,
        'get_admin_user': get_admin_user,
        'require_login': require_login,
        'announce_config': announce_game_config,
        'emit_points_changed': emit_points_changed,
        'is_streaming': lambda: ensure_stream_points_state().get('streaming') is True,
        'click_targets': lambda: achievement_engine.metric_targets('clicker_manual_clicks'),
        'queue_achievement_check': queue_achievement_check,
    })
    register_garden_routes(app, socketio, {
        'colusers': colusers,
        'colsettings': colsettings,
        'get_session_user': get_session_user,
        'get_admin_user': get_admin_user,
        'require_login': require_login,
        'announce_config': announce_game_config,
        'emit_points_changed': emit_points_changed,
        'record_point_transaction': record_point_transaction,
        'queue_achievement_check': queue_achievement_check,
    })
    register_casino_routes(app, socketio, {
        'colusers': colusers,
        'colsettings': colsettings,
        'get_session_user': get_session_user,
        'get_admin_user': get_admin_user,
        'require_login': require_login,
        'announce_config': announce_game_config,
        'emit_points_changed': emit_points_changed,
        'record_point_transaction': record_point_transaction,
        'queue_achievement_check': queue_achievement_check,
    })
    archive_dirs = {
        'imagememe': IMAGEMEME_ARCHIVE_DIR,
        'facememe': FACEMEME_ARCHIVE_DIR,
    }

    @app.before_request
    def protect_archive_images():
        path = request.path.lstrip('/')
        if path.startswith('static/'):
            path = path[len('static/'):]
        path = normalize_imagememe_public_path(path)
        for kind in ARCHIVE_KINDS:
            if not path.startswith(f'img/meme/{kind}/archive/'):
                continue
            account = get_session_user()
            if not account:
                return jsonify({'message': 'Login required'}), 401, {'Cache-Control': 'private, no-store'}
            if not has_archive_entitlement(account, kind):
                return jsonify({'message': 'Archive access required'}), 403, {'Cache-Control': 'private, no-store'}
            # Archive assets are never cached by shared proxies or browsers.
            request.environ['ats.private_archive'] = True
            break

    @app.after_request
    def record_error_received(response):
        if (
            request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}
            and response.status_code in {400, 402, 403, 404, 409, 503}
            and response.is_json
        ):
            try:
                body = response.get_json(silent=True)
                account = get_session_user() if isinstance(body, dict) and body.get('message') else None
                if account and isinstance(account.get('_id'), ObjectId):
                    record_activity(
                        colactivityevents, account['_id'], 'error_received',
                        request_id=f"error-received:{account['_id']}",
                    )
            except Exception:
                logger.exception('Could not record an error for achievements')
        return response

    @app.after_request
    def prevent_archive_cache(response):
        if request.environ.get('ats.private_archive') or request.path.startswith('/archive/'):
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Vary'] = 'Cookie'
        return response

    @app.route('/archive/status')
    @require_login
    def archive_status():
        account = get_session_user()
        try:
            pending = account.get('pending_point_operation')
            prefix = 'shop-purchase:'
            if isinstance(pending, str) and pending.startswith(prefix):
                purchase_id = pending[len(prefix):]
                if ObjectId.is_valid(purchase_id):
                    purchase = colshoppurchases.find_one({
                        '_id': ObjectId(purchase_id),
                        'user_id': account['_id'],
                        'asset_type': 'archive',
                    })
                    if purchase:
                        result, status = _finish_catalog_purchase(purchase, account, socketio)
                        if status != 200:
                            return jsonify({'message': result.get('message', 'Archive purchase is still being finalized.')}), status
            prices = load_point_pricing()['archive']
            admin = has_permission(account, 'admin_console')
            sections = {
                kind: {
                    'access': has_archive_entitlement(account, kind),
                    'download': has_archive_entitlement(account, kind, 'download'),
                    'access_price': 0 if admin else prices[f'{kind}_access'],
                    'download_price': 0 if admin else prices[f'{kind}_download'],
                }
                for kind in ARCHIVE_KINDS
            }
        except (ValueError, PyMongoError):
            logger.exception('Could not load archive purchase status')
            return jsonify({'message': 'Could not load archive prices and access.'}), 503
        response = jsonify({'sections': sections})
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @app.route('/archive/purchase', methods=['POST'])
    @require_login
    def archive_purchase():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or 'expected_price' not in data:
            return jsonify({'status': 'error', 'message': 'Purchase and expected price are required.'}), 400
        try:
            result, status = purchase_catalog_asset(
                account, 'archive', data.get('asset_id'),
                data.get('request_id'), data.get('expected_price'), socketio,
            )
        except (ValueError, PyMongoError):
            logger.exception('Archive purchase could not be completed')
            return jsonify({
                'status': 'error',
                'message': 'Purchase could not be confirmed; retry it shortly.',
            }), 503
        return jsonify(result), status

    def archive_credits(kind, names):
        """Map archive filenames to the username that sent the meme (None if unknown)."""
        archive_kind = 'normalmeme' if kind == 'imagememe' else 'facememe_face'
        collection = colimagememe if kind == 'imagememe' else colfacememe
        sources = {
            record['filename']: record.get('source_action_id')
            for record in colmemearchives.find(
                {'kind': archive_kind, 'filename': {'$in': list(names)}},
                {'filename': 1, 'source_action_id': 1},
            )
        }
        actions = {
            action['_id']: action
            for action in collection.find(
                {'_id': {'$in': [source for source in sources.values() if source is not None]}},
                {'user': 1, 'user_id': 1},
            )
        }
        user_ids = {action['user_id'] for action in actions.values() if isinstance(action.get('user_id'), ObjectId)}
        usernames = {
            user['_id']: user.get('username')
            for user in colusers.find({'_id': {'$in': list(user_ids)}}, {'username': 1})
        }
        credits = {}
        for name in names:
            action = actions.get(sources.get(name)) or {}
            username = usernames.get(action.get('user_id')) or action.get('user')
            credits[name] = username if isinstance(username, str) and username else None
        return credits

    @app.route('/archive/<kind>/files')
    @require_login
    def list_archive_files(kind):
        directory = archive_dirs.get(kind)
        if directory is None:
            return jsonify({'message': 'Unknown archive'}), 404
        if not has_archive_entitlement(get_session_user(), kind):
            return jsonify({'message': 'Archive access required'}), 403
        try:
            names = archive_files(directory, kind)
        except OSError:
            logger.exception('Could not list %s archive', kind)
            return jsonify({'message': 'Could not load archive'}), 500
        visitor = get_session_user()
        if visitor:
            record_activity(colactivityevents, visitor['_id'], 'archive_visit', kind)
        try:
            credits = archive_credits(kind, names)
        except PyMongoError:
            logger.exception('Could not load %s archive credits', kind)
            credits = {}
        response = jsonify({'files': names, 'credits': credits})
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    @app.route('/archive/<kind>/files/<name>', methods=['DELETE'])
    @require_login
    @_serialize_meme_archive
    def delete_archive_file(kind, name):
        user = get_session_user()
        if not user or not has_permission(user, 'admin_console'):
            return jsonify({'message': 'Admin permission required'}), 403
        directory = archive_dirs.get(kind)
        if (
            directory is None or not name or os.path.basename(name) != name
            or not name.endswith(('.png', '.gif'))
            or (kind == 'facememe' and not name.endswith('_face.png'))
        ):
            return jsonify({'message': 'Archive image not found'}), 404
        archive_kind = 'normalmeme' if kind == 'imagememe' else 'facememe_face'
        collection = colimagememe if kind == 'imagememe' else colfacememe
        try:
            matches = list(colmemearchives.find({'kind': archive_kind, 'filename': name}).limit(2))
            if len(matches) > 1:
                raise ValueError('Multiple archive records refer to this image')
            record = matches[0] if matches else None
            records = [record] if record else []
            names = [name]
            source_id = None
            action = None
            base_names = []
            if record:
                source_id = record.get('source_action_id')
                if source_id is None:
                    raise ValueError('The archive record has no source action')
                same_source = list(colmemearchives.find({
                    'kind': archive_kind, 'source_action_id': source_id,
                }).limit(2))
                if len(same_source) != 1 or same_source[0]['_id'] != record['_id']:
                    raise ValueError('Multiple archive records refer to this action')
                action = collection.find_one({'_id': source_id})
                action_kind = 'normalmeme' if kind == 'imagememe' else 'facemememe'
                if action and action.get('action_type') not in (None, action_kind):
                    raise ValueError('The archive source action has the wrong type')
                if action and action.get('charged') and action.get('point_cost', 0) > 0:
                    user_id = action.get('user_id')
                    request_id = action.get('request_id')
                    if not user_id or not request_id:
                        raise ValueError('The paid meme action has incomplete accounting information')
                    transaction_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"paid-action:{user_id}:{request_id}"))
                    transaction = colpointtransactions.find_one({'user_id': user_id, 'request_id': transaction_id})
                    if not transaction or transaction.get('action_type') != action.get('action_type'):
                        raise ValueError('The paid meme action has no matching transaction')
            if kind == 'imagememe':
                if not record:
                    raise ValueError('The archive image has no source record; its base cannot be identified safely')
                stored_names = record.get('deletion_base_names')
                if stored_names is None:
                    if not action:
                        raise ValueError('The archive source action is missing; its base cannot be identified safely')
                    stored_names = sorted(imagememe_base_names(action))
                    result = colmemearchives.update_one(
                        {'_id': record['_id'], 'deletion_base_names': {'$exists': False}},
                        {'$set': {'deletion_base_names': stored_names}},
                    )
                    if result.matched_count != 1:
                        raise ValueError('The archive deletion changed; retry it')
                if (
                    not isinstance(stored_names, list)
                    or any(
                        not isinstance(base_name, str)
                        or not re.fullmatch(
                            r'[A-Za-z0-9_-]+\.(?:jpg|png|gif|webp|bmp|avif|svg)',
                            base_name, re.IGNORECASE,
                        )
                        for base_name in stored_names
                    )
                ):
                    raise ValueError('The archive deletion has invalid base filenames')
                shared_names = set()
                for other_action in colimagememe.find(
                    {}, {'_id': 1, 'request_id': 1, 'image': 1, 'normalmeme_archive_image': 1},
                ):
                    if other_action.get('_id') != source_id:
                        shared_names.update(imagememe_base_names(other_action))
                base_names = [base_name for base_name in stored_names if base_name not in shared_names]
            if kind == 'facememe':
                transparent_name = name[:-len('_face.png')] + '.png'
                if record:
                    related_matches = list(colmemearchives.find({
                        'kind': 'facememe_transparent',
                        'source_action_id': source_id,
                    }).limit(2))
                    if len(related_matches) > 1:
                        raise ValueError('Multiple Face Meme records refer to this action')
                    related = related_matches[0] if related_matches else None
                    if related:
                        if (
                            record.get('related_archive_id') not in (None, related['_id'])
                            or related.get('related_archive_id') not in (None, record['_id'])
                        ):
                            raise ValueError('The Face Meme archive records do not match')
                        transparent_name = related.get('filename')
                        if (
                            not isinstance(transparent_name, str)
                            or not transparent_name.endswith('.png')
                            or transparent_name == name
                        ):
                            raise ValueError('The Face Meme archive record has an invalid filename')
                        records.insert(0, related)
                names.append(transparent_name)
            removed = remove_archive_files(
                directory, names, name,
                base_dir=IMAGEMEME_BASE_DIR if kind == 'imagememe' else None,
                base_names=base_names,
            )
            if not removed and not record:
                return jsonify({'message': 'Archive image not found'}), 404
            if source_id is not None:
                collection.delete_one({'_id': source_id})
            for archive_record in records:
                colmemearchives.delete_one({'_id': archive_record['_id']})
        except ValueError as error:
            logger.warning('Cannot delete %s archive image: %s', kind, error)
            return jsonify({'message': str(error)}), 409
        except (OSError, PyMongoError):
            logger.exception('Could not delete %s archive image', kind)
            return jsonify({'message': 'Could not completely delete the meme; retry the deletion.'}), 503
        return jsonify({'status': 'ok'})

    @app.route('/archive/<kind>/files/<name>/clear', methods=['POST'])
    @require_login
    @_serialize_meme_archive
    def clear_archive_file(kind, name):
        # Clear removes only the generated archive image(s) and thumbnail(s).
        # The source action, base image, archive records and accounting stay,
        # so the admin archive backfill can recreate the output.
        user = get_session_user()
        if not user or not has_permission(user, 'admin_console'):
            return jsonify({'message': 'Admin permission required'}), 403
        directory = archive_dirs.get(kind)
        if (
            directory is None or not name or os.path.basename(name) != name
            or not name.endswith(('.png', '.gif'))
            or (kind == 'facememe' and not name.endswith('_face.png'))
        ):
            return jsonify({'message': 'Archive image not found'}), 404
        archive_kind = 'normalmeme' if kind == 'imagememe' else 'facememe_face'
        collection = colimagememe if kind == 'imagememe' else colfacememe
        try:
            matches = list(colmemearchives.find({'kind': archive_kind, 'filename': name}).limit(2))
            if len(matches) > 1:
                raise ValueError('Multiple archive records refer to this image')
            if not matches:
                raise ValueError('This image has no archive record, so it could not be recreated; use Delete instead')
            record = matches[0]
            source_id = record.get('source_action_id')
            if source_id is None or not collection.find_one({'_id': source_id}):
                raise ValueError('The archive source action is missing, so the image could not be recreated; use Delete instead')
            names = [name]
            if kind == 'facememe':
                transparent_name = name[:-len('_face.png')] + '.png'
                related_matches = list(colmemearchives.find({
                    'kind': 'facememe_transparent',
                    'source_action_id': source_id,
                }).limit(2))
                if len(related_matches) > 1:
                    raise ValueError('Multiple Face Meme records refer to this action')
                if related_matches:
                    related = related_matches[0]
                    if (
                        record.get('related_archive_id') not in (None, related['_id'])
                        or related.get('related_archive_id') not in (None, record['_id'])
                    ):
                        raise ValueError('The Face Meme archive records do not match')
                    transparent_name = related.get('filename')
                    if (
                        not isinstance(transparent_name, str)
                        or not transparent_name.endswith('.png')
                        or transparent_name == name
                    ):
                        raise ValueError('The Face Meme archive record has an invalid filename')
                names.append(transparent_name)
            removed = clear_archive_files(directory, names, name)
            if not removed:
                return jsonify({'message': 'Archive image not found'}), 404
        except ValueError as error:
            logger.warning('Cannot clear %s archive image: %s', kind, error)
            return jsonify({'message': str(error)}), 409
        except (OSError, PyMongoError):
            logger.exception('Could not clear %s archive image', kind)
            return jsonify({'message': 'Could not completely clear the meme; retry the clear.'}), 503
        return jsonify({'status': 'ok'})

    @app.route('/archive/<kind>/thumbnail/<name>')
    @require_login
    def serve_archive_thumbnail(kind, name):
        directory = archive_dirs.get(kind)
        if directory is None or (kind == 'facememe' and not name.endswith('_face.png')):
            return jsonify({'message': 'Thumbnail not found'}), 404
        if not has_archive_entitlement(get_session_user(), kind):
            return jsonify({'message': 'Archive access required'}), 403
        try:
            image = open_archive_thumbnail(directory, name)
        except ValueError:
            return jsonify({'message': 'Thumbnail not found'}), 404
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
                return jsonify({'message': 'Thumbnail not found'}), 404
            logger.exception('Could not read archive thumbnail')
            return jsonify({'message': 'Could not load thumbnail'}), 500
        response = send_file(image, mimetype='image/webp', download_name=archive_thumbnail_name(name))
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Vary'] = 'Cookie'
        return response

    @app.route('/archive/<kind>/download')
    def download_archive(kind):
        directory = archive_dirs.get(kind)
        if directory is None:
            return jsonify({'message': 'Unknown archive'}), 404
        account = get_session_user()
        if not account:
            return redirect('/?returnTo=%2Farchive')
        if not has_archive_entitlement(account, kind, 'download'):
            return redirect('/archive')
        try:
            names = archive_files(directory, kind)
            for name in names:
                with open_archive_file(directory, name):
                    pass
        except (OSError, ValueError):
            logger.exception('Could not prepare %s archive download', kind)
            return jsonify({'message': 'Could not prepare download'}), 500

        def generate():
            try:
                yield from stream_archive_zip(directory, names)
            except (OSError, ValueError):
                logger.exception('Archive download failed while streaming: %s', kind)
                raise
            record_activity(
                colactivityevents, account['_id'], 'archive_download', kind,
                meta={'files': len(names)},
            )

        return Response(generate(), mimetype='application/zip', headers={
            'Content-Disposition': f'attachment; filename="{kind}-archive.zip"',
            'Cache-Control': 'private, no-store',
            'X-Accel-Buffering': 'no',
        })

    @app.route('/chat-events', methods=['GET', 'POST'])
    def chatevents():
        if request.method == 'GET':
            expire_chat_events(socketio)
            user = get_session_user()
            events = list(colchatevents.find(
                {
                    '$or': [
                        {'status': 'active'},
                        {'kind': 'bet', 'status': {'$in': ['closed', 'settling', 'rolling_back']}},
                    ],
                },
            ).sort('created_at', 1))
            previous_settlement = latest_chat_bet_settlement()
            if (
                previous_settlement
                and (
                    previous_settlement.get('status') not in ('resolved', 'rolling_back')
                    or previous_settlement.get('settlement', {}).get('state')
                    not in ('applied', 'rolling_back')
                )
            ):
                previous_settlement = None
            return jsonify({
                'events': [serialize_chat_event(event, user) for event in events],
                'previous_settlement': (
                    serialize_chat_event(previous_settlement, user)
                    if previous_settlement
                    else None
                ),
            })

        admin = get_moderation_user()
        if not admin:
            return jsonify({'message': 'Moderation login required'}), 403
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        kind = data.get('kind')
        question = data.get('question')
        choices = data.get('choices')
        multiple_choice = data.get('multiple_choice', False)
        duration = data.get('duration_seconds', 60)
        if kind not in ('poll', 'bet'):
            return jsonify({'message': 'Event kind must be poll or bet'}), 400
        if not isinstance(question, str) or not question.strip() or len(question.strip()) > 240:
            return jsonify({'message': 'Question must be 1-240 characters'}), 400
        if (
            not isinstance(multiple_choice, bool)
            or (kind == 'bet' and multiple_choice)
        ):
            return jsonify({'message': 'Multi choice is only available for polls'}), 400
        if (
            not isinstance(choices, list)
            or any(not isinstance(choice, str) or not choice.strip() or len(choice.strip()) > 80 for choice in choices)
            or len({choice.strip().casefold() for choice in choices if isinstance(choice, str)}) != len(choices)
            or len(choices) < 2
            or len(choices) > (10 if kind == 'poll' else 2)
        ):
            return jsonify({'message': 'Provide two choices for bets and 2-10 choices for polls'}), 400
        if multiple_choice and len(choices) <= 2:
            return jsonify({'message': 'Multi choice polls require at least three choices'}), 400
        if (
            isinstance(duration, bool)
            or not isinstance(duration, int)
            or duration < 1
            or duration > 86_400
        ):
            return jsonify({'message': 'Duration must be between 1 and 86400 seconds'}), 400
        if kind == 'bet' and len(choices) != 2:
            return jsonify({'message': 'Bets require exactly two outcomes'}), 400
        created_at = datetime.now(timezone.utc)
        document = {
            'kind': kind,
            'question': question.strip(),
            'choices': [{'id': str(uuid.uuid4()), 'label': choice.strip()} for choice in choices],
            'multiple_choice': multiple_choice if kind == 'poll' else False,
            'status': 'active',
            'created_by': admin['_id'],
            'created_at': created_at,
            'expires_at': created_at + timedelta(seconds=duration),
            'votes': [],
            'stakes': [],
        }
        if kind == 'bet':
            document['active_bet_key'] = 'active'
        try:
            result = colchatevents.insert_one(document)
        except DuplicateKeyError:
            return jsonify({'message': 'A bet is already active'}), 409
        document['_id'] = result.inserted_id
        emit_chat_events_changed(socketio)
        emit_chat_event_log(
            document,
            'created',
            f'{kind.capitalize()} was created: "{document["question"]}"',
            socketio,
        )
        return jsonify({'event': serialize_chat_event(document, admin)}), 201

    @app.route('/chat-events/<event_id>/vote', methods=['POST'])
    @require_login
    def vote_chat_event(event_id):
        try:
            event_oid = ObjectId(event_id)
        except Exception:
            return jsonify({'message': 'Event not found'}), 404
        user = get_session_user()
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        choice_id = data.get('choice_id')
        choice_ids = data.get('choice_ids')
        event = colchatevents.find_one({'_id': event_oid})
        if not event or event.get('kind') != 'poll':
            return jsonify({'message': 'Poll not found'}), 404
        valid_choice_ids = {choice['id'] for choice in event.get('choices', [])}
        if event.get('multiple_choice') is True:
            if (
                not isinstance(choice_ids, list)
                or not choice_ids
                or any(not isinstance(choice_id, str) for choice_id in choice_ids)
                or len(choice_ids) != len(set(choice_ids))
                or not set(choice_ids).issubset(valid_choice_ids)
            ):
                return jsonify({'message': 'Select one or more valid poll choices'}), 400
            vote = {'choice_ids': choice_ids}
        else:
            if choice_id not in valid_choice_ids:
                return jsonify({'message': 'Select a valid poll choice'}), 400
            vote = {'choice_id': choice_id}
        now = datetime.now(timezone.utc)
        expires_at = as_utc_datetime(event.get('expires_at'))
        if event.get('status') != 'active' or not isinstance(expires_at, datetime) or expires_at <= now:
            expire_chat_events(socketio, now)
            return jsonify({'message': 'Voting is closed'}), 409
        voted = colchatevents.find_one_and_update(
            {
                '_id': event_oid,
                'kind': 'poll',
                'status': 'active',
                'expires_at': {'$gt': now},
                'votes.user_id': {'$ne': user['_id']},
            },
            {'$push': {'votes': {
                'user_id': user['_id'],
                **vote,
                'created_at': now,
            }}},
            return_document=ReturnDocument.AFTER,
        )
        if not voted:
            return jsonify({'message': 'You have already voted or voting is closed'}), 409
        emit_chat_events_changed(socketio)
        queue_achievement_check(user.get('_id'))
        return jsonify({'event': serialize_chat_event(voted, user)})

    @app.route('/chat-events/<event_id>/stake', methods=['POST'])
    @require_login
    def stake_on_chat_event(event_id):
        try:
            event_oid = ObjectId(event_id)
        except Exception:
            return jsonify({'message': 'Bet not found'}), 404
        user = get_session_user()
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        choice_id = data.get('choice_id')
        amount = data.get('amount')
        request_id = normalize_request_id(data.get('request_id'))
        if (
            isinstance(amount, bool)
            or not isinstance(amount, int)
            or amount < 1
            or amount > 1_000_000_000
            or not request_id
        ):
            return jsonify({'message': 'Stake must be 1-1 000 000 000 points and include a valid request ID'}), 400

        event = colchatevents.find_one({'_id': event_oid})
        if not event or event.get('kind') != 'bet':
            return jsonify({'message': 'Bet not found'}), 404
        if choice_id not in [choice['id'] for choice in event.get('choices', [])]:
            return jsonify({'message': 'Select a valid bet outcome'}), 400
        existing_stake = next(
            (stake for stake in event.get('stakes', []) if stake.get('user_id') == user['_id']),
            None,
        )
        if existing_stake:
            if (
                existing_stake.get('request_id') != request_id
                or existing_stake.get('choice_id') != choice_id
                or existing_stake.get('amount') != amount
            ):
                return jsonify({'message': 'You have already staked on this bet'}), 409
            if existing_stake.get('state') == 'placed':
                return jsonify({'event': serialize_chat_event(event, user), 'duplicate': True})
            recover_pending_bet_stakes(event)
            event = colchatevents.find_one({'_id': event_oid}) or event
            existing_stake = next(
                (stake for stake in event.get('stakes', []) if stake.get('user_id') == user['_id']),
                existing_stake,
            )
            if existing_stake.get('state') == 'placed':
                return jsonify({'event': serialize_chat_event(event, user), 'duplicate': True})
        else:
            now = datetime.now(timezone.utc)
            reserved = colchatevents.find_one_and_update(
                {
                    '_id': event_oid,
                    'kind': 'bet',
                    'status': 'active',
                    'expires_at': {'$gt': now},
                    'stakes.user_id': {'$ne': user['_id']},
                },
                {'$push': {'stakes': {
                    'user_id': user['_id'],
                    'username': user.get('username', ''),
                    'choice_id': choice_id,
                    'amount': amount,
                    'request_id': request_id,
                    'state': 'pending',
                    'created_at': now,
                }}},
                return_document=ReturnDocument.AFTER,
            )
            if not reserved:
                current = colchatevents.find_one({'_id': event_oid})
                current_expiry = as_utc_datetime(current.get('expires_at')) if current else None
                existing = next(
                    (
                        stake for stake in (current or {}).get('stakes', [])
                        if stake.get('user_id') == user['_id']
                    ),
                    None,
                )
                if (
                    existing
                    and existing.get('request_id') == request_id
                    and existing.get('choice_id') == choice_id
                    and existing.get('amount') == amount
                ):
                    event = current
                else:
                    if isinstance(current_expiry, datetime) and current_expiry <= now:
                        expire_chat_events(socketio, now)
                    return jsonify({'message': 'Bet is closed or you have already staked'}), 409
            else:
                event = reserved

        transaction_id = chat_event_transaction_id(event_oid, user['_id'], 'stake')
        applied, reason = apply_chat_event_point_delta(
            user['_id'],
            transaction_id,
            'bet_stake',
            -amount,
            event_oid,
        )
        if not applied:
            if reason in ('insufficient', 'pending', 'missing', 'conflict'):
                colchatevents.update_one(
                    {'_id': event_oid},
                    {'$pull': {'stakes': {
                        'user_id': user['_id'],
                        'request_id': request_id,
                        'state': 'pending',
                    }}},
                )
            if reason == 'insufficient':
                current = colusers.find_one({'_id': user['_id']}) or user
                return jsonify({
                    'message': f"You need {_format_points(amount)} points to place this stake.",
                    'points': current.get('points', 0),
                }), 402
            if reason == 'pending':
                return jsonify({'message': 'A point operation is still being processed; retry shortly'}), 409
            return jsonify({'message': 'Could not place stake'}), 409 if reason == 'conflict' else 503

        colchatevents.update_one(
            {
                '_id': event_oid,
                'stakes.user_id': user['_id'],
                'stakes.request_id': request_id,
                'stakes.state': 'pending',
            },
            {'$set': {'stakes.$.state': 'placed'}},
        )
        emit_points_changed(socketio, colusers.find_one({'_id': user['_id']}))
        emit_chat_events_changed(socketio)
        latest = colchatevents.find_one({'_id': event_oid}) or event
        return jsonify({'event': serialize_chat_event(latest, user)})

    @app.route('/admin/chat-events/<event_id>/resolve', methods=['POST'])
    def resolve_chat_bet(event_id):
        admin = get_moderation_user()
        if not admin:
            return jsonify({'message': 'Moderation login required'}), 403
        try:
            event_oid = ObjectId(event_id)
        except Exception:
            return jsonify({'message': 'Bet not found'}), 404
        data = request.get_json(silent=True)
        outcome = data.get('outcome') if isinstance(data, dict) else None
        event = colchatevents.find_one({'_id': event_oid})
        if not event or event.get('kind') != 'bet':
            return jsonify({'message': 'Bet not found'}), 404
        if outcome not in [choice['id'] for choice in event.get('choices', [])]:
            return jsonify({'message': 'Select a valid outcome'}), 400
        expire_chat_events(socketio)
        event = colchatevents.find_one({'_id': event_oid}) or event
        if event.get('status') == 'active':
            return jsonify({'message': 'Bet must close before it can be resolved'}), 409
        settled, status = settle_bet_event(event, outcome, socketio)
        if not settled:
            message = 'Bet settlement is pending; retry to continue' if status == 503 else 'Bet cannot be resolved in its current state'
            return jsonify({'message': message}), status
        emit_chat_event_log(settled, 'ended', bet_end_message(settled), socketio)
        return jsonify({'event': serialize_chat_event(settled, admin)})

    @app.route('/admin/chat-events/<event_id>/rollback', methods=['POST'])
    def rollback_chat_bet(event_id):
        admin = get_admin_user('admin_console')
        if not admin:
            return jsonify({'message': 'Admin login required'}), 403
        try:
            event_oid = ObjectId(event_id)
        except Exception:
            return jsonify({'message': 'Settlement not found'}), 404
        latest = latest_chat_bet_settlement()
        if not latest or latest['_id'] != event_oid:
            return jsonify({'message': 'Only the most recent bet settlement can be rolled back'}), 409
        rolled_back, status = rollback_bet_event(latest, socketio)
        if not rolled_back:
            return jsonify({
                'message': 'Bet rollback is pending; retry to continue'
                if status == 503
                else 'Bet settlement cannot be rolled back',
            }), status
        emit_chat_event_log(
            rolled_back,
            'rolled_back',
            'The previous bet was rolled back. Points have been returned',
            socketio,
        )
        return jsonify({'event': serialize_chat_event(rolled_back, admin)})

    @app.route('/admin/streaming', methods=['GET', 'POST'])
    def streamingstatus():
        if request.method == 'GET':
            state = ensure_stream_points_state()
            return jsonify({
                'streaming': state.get('streaming') is True,
                'live_seconds': stream_live_seconds(state),
            })
        if not get_admin_user('stream_control'):
            return jsonify({'message': 'Admin login required'}), 403

        data = request.get_json(silent=True) or {}
        streaming = data.get('streaming')
        if not isinstance(streaming, bool):
            return jsonify({'message': 'Streaming must be true or false'}), 400
        try:
            state, changed = change_streaming_state(streaming)
        except ValueError as error:
            return jsonify({'message': str(error)}), 503
        publish_streaming_state(socketio, state, changed)
        return jsonify({'streaming': state['streaming']})

    @app.route('/stream-control', methods=['GET', 'POST'])
    def streamcontrol():
        if not stream_control_authorized():
            return jsonify({'message': 'Stream control authentication required'}), 401
        if request.method == 'GET':
            state = ensure_stream_points_state()
            try:
                points, interval = stream_point_settings(
                    state,
                    active=state.get('streaming') is True,
                )
            except ValueError as error:
                return jsonify({'message': str(error)}), 503
            return jsonify({
                'streaming': state.get('streaming') is True,
                'points_per_interval': points,
                'interval_seconds': interval,
            })

        data = request.get_json(silent=True)
        action = data.get('action') if isinstance(data, dict) else None
        if action not in ('start', 'stop', 'toggle'):
            return jsonify({'message': 'Action must be start, stop, or toggle'}), 400
        toggle_request_id = None
        if action == 'toggle':
            toggle_request_id = normalize_request_id(data.get('request_id'))
            if not toggle_request_id:
                return jsonify({'message': 'Toggle requires a valid request_id'}), 400
        try:
            if action == 'toggle':
                state, changed = toggle_streaming_state(toggle_request_id)
            else:
                state, changed = change_streaming_state(action == 'start')
        except ValueError as error:
            return jsonify({'message': str(error)}), 503
        except RuntimeError as error:
            return jsonify({'message': str(error)}), 503
        publish_streaming_state(socketio, state, changed)
        return jsonify({'streaming': state['streaming']})

    @app.route('/admin/streaming/settings', methods=['GET', 'PUT'])
    def streaming_settings():
        if not get_admin_user('stream_control'):
            return jsonify({'message': 'Admin login required'}), 403
        state = ensure_stream_points_state()
        if request.method == 'GET':
            try:
                points, interval = stream_point_settings(state)
            except ValueError as error:
                return jsonify({'message': str(error)}), 503
            return jsonify({
                'points_per_interval': points,
                'interval_seconds': interval,
            })

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        points = data.get('points_per_interval')
        interval = data.get('interval_seconds')
        if (
            isinstance(points, bool)
            or not isinstance(points, int)
            or points < 1
            or points > MAX_STREAM_POINTS
            or isinstance(interval, bool)
            or not isinstance(interval, int)
            or interval < 1
            or interval > MAX_STREAM_INTERVAL_SECONDS
        ):
            return jsonify({
                'message': (
                    f'Points must be 1-{MAX_STREAM_POINTS} and interval must be '
                    f'1-{MAX_STREAM_INTERVAL_SECONDS} seconds'
                ),
            }), 400
        colsettings.update_one(
            {'_id': 'stream_points'},
            {'$set': {
                'points_per_interval': points,
                'interval_seconds': interval,
            }},
            upsert=True,
        )
        return jsonify({
            'points_per_interval': points,
            'interval_seconds': interval,
        })

    @app.route('/admin/initial-account-points', methods=['GET', 'PUT'])
    def initial_account_points_settings():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                points = get_initial_account_points()
            except ValueError as error:
                return jsonify({'message': str(error)}), 503
            except Exception:
                logger.exception('Could not load initial account points')
                return jsonify({'message': 'Could not load initial account points'}), 503
            return jsonify({'initial_points': points})

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        points = data.get('initial_points')
        if (
            isinstance(points, bool)
            or not isinstance(points, int)
            or points < 0
            or points > MAX_INITIAL_ACCOUNT_POINTS
        ):
            return jsonify({
                'message': (
                    'Initial account points must be a whole number from '
                    f'0 to {MAX_INITIAL_ACCOUNT_POINTS}'
                ),
            }), 400
        try:
            colsettings.update_one(
                {'_id': 'account_creation'},
                {'$set': {'initial_points': points}},
                upsert=True,
            )
        except Exception:
            logger.exception('Could not save initial account points')
            return jsonify({'message': 'Could not save initial account points'}), 503
        return jsonify({'initial_points': points})

    @app.route('/auth/lookup', methods=['POST'])
    def authlookup():
        data = request.get_json(silent=True) or {}
        username = data.get('username')
        if not isinstance(username, str) or not username.strip() or len(username.strip()) > 64:
            return jsonify({'message': 'Enter a valid username'}), 400
        user = colusers.find_one({'username': username.strip()}, {'password_hash': 1})
        return jsonify({
            'exists': user is not None,
            'requires_password_creation': not user or not user.get('password_hash'),
        })

    def complete_authentication(user):
        session.clear()
        session['user_id'] = str(user['_id'])
        permissions = public_role_permissions(user)
        capabilities = permissions.get('capabilities', {}) if permissions else {}
        if capabilities.get('panel_access') is True:
            session['admin_user_id'] = str(user['_id'])
        return {
            'status': 'ok',
            'username': user['username'],
            'rank': get_user_rank(user),
            'points': user.get('points', 0),
            'permissions': permissions,
            **public_usage_cost_fields(user),
        }

    @app.route('/auth/login', methods=['POST'])
    def authlogin():
        data = request.get_json(silent=True) or {}
        username = data.get('username')
        password = data.get('password')
        confirmation = data.get('confirmation')
        if not isinstance(username, str) or not username.strip() or len(username.strip()) > 64:
            return jsonify({'message': 'Enter a valid username'}), 400
        if not isinstance(password, str) or not password or len(password) > 256:
            return jsonify({'message': 'Enter a valid password'}), 400
        username = username.strip()
        user = colusers.find_one({'username': username})
        is_registration = (
            data.get('intent') == 'register'
            or ('email' in data and 'confirmation' in data)
        )
        if (
            user
            and user.get('password_reset_token_hash')
            and user.get('password_reset_token_type', 'password') == 'password'
            and not (
                user.get('password_reset_self_service') is True
                and user.get('password_hash')
            )
        ):
            return jsonify({'message': 'Incorrect username or password'}), 401
        if not is_registration and (not user or not user.get('password_hash')):
            return jsonify({'message': 'Incorrect username or password'}), 401
        created_account = False
        if not user or not user.get('password_hash'):
            if password != confirmation:
                return jsonify({'message': 'Passwords do not match'}), 400
            if len(password) < 8:
                return jsonify({'message': 'Password must be at least 8 characters'}), 400
            email = normalize_email(data.get('email'))
            if not email:
                return jsonify({'message': 'Enter a valid email address'}), 400
            default_role = find_role('User')
            if not default_role:
                return jsonify({'message': 'Default User rank is not configured'}), 503
            if not user:
                try:
                    first_account = colusers.count_documents({}) == 0
                except Exception:
                    logger.exception('Could not determine whether this is the first account')
                    return jsonify({'message': 'Account creation is temporarily unavailable'}), 503
                account_role = default_role
                if first_account:
                    account_role = find_role('Admin')
                    if not account_role:
                        return jsonify({'message': 'Default Admin rank is not configured'}), 503
                try:
                    initial_points = get_initial_account_points()
                except ValueError as error:
                    return jsonify({'message': str(error)}), 503
                except Exception:
                    logger.exception('Could not load initial account points for registration')
                    return jsonify({'message': 'Initial account points are unavailable'}), 503
                document = {
                    'username': username,
                    'email': email,
                    'password_hash': generate_password_hash(password),
                    'rank_id': account_role['_id'],
                    'points': initial_points,
                    'banned': False,
                    'registered_at': datetime.now(timezone.utc),
                }
                if first_account:
                    document['first_account_admin'] = True
                stream_state = colsettings.find_one({'_id': 'stream_points'})
                started_at = stream_state.get('stream_started_at') if stream_state else None
                if stream_state and stream_state.get('streaming') is True and isinstance(started_at, datetime):
                    if started_at.tzinfo is None:
                        started_at = started_at.replace(tzinfo=timezone.utc)
                    _points, interval_seconds = stream_point_settings(
                        stream_state,
                        active=True,
                    )
                    interval = max(
                        0,
                        int(
                            (datetime.now(timezone.utc) - started_at).total_seconds()
                            // interval_seconds
                        ),
                    )
                    document['last_stream_award_started_at'] = started_at
                    document['last_stream_award_interval'] = interval
                try:
                    try:
                        inserted = colusers.insert_one(document)
                    except DuplicateKeyError:
                        if not first_account:
                            raise
                        document['rank_id'] = default_role['_id']
                        document.pop('first_account_admin', None)
                        inserted = colusers.insert_one(document)
                    user = colusers.find_one({'_id': inserted.inserted_id})
                    created_account = True
                except DuplicateKeyError:
                    return jsonify({'message': 'Account already exists; sign in instead'}), 409
            else:
                changed = colusers.update_one(
                    {'_id': user['_id'], '$or': [{'password_hash': None}, {'password_hash': {'$exists': False}}]},
                    {'$set': {'password_hash': generate_password_hash(password), 'email': email}},
                )
                if changed.matched_count == 0:
                    return jsonify({'message': 'Password was changed; try logging in again'}), 409
                user = colusers.find_one({'_id': user['_id']})
        elif not check_password_hash(user['password_hash'], password):
            return jsonify({'message': 'Incorrect password'}), 401

        if not user:
            return jsonify({'message': 'Account could not be loaded'}), 409
        if created_account:
            transaction_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"registration:{user['_id']}"))
            record_point_transaction(
                user['_id'],
                transaction_id,
                'registration_award',
                user.get('points', 0),
                user.get('points', 0),
            )
            claim_legacy_memes(user)
        return jsonify(complete_authentication(user))

    @app.route('/auth/password-reset', methods=['POST'])
    def authpasswordreset():
        data = request.get_json(silent=True) or {}
        reset_token = data.get('reset_token')
        password = data.get('password')
        confirmation = data.get('confirmation')
        action = data.get('action')
        if action not in (None, 'verify'):
            return jsonify({'message': 'Invalid account recovery request'}), 400
        verification_only = action == 'verify'
        if not isinstance(reset_token, str) or not reset_token or len(reset_token) > 256:
            return jsonify({'message': 'Invalid or expired account recovery code'}), 401

        token_lookup = hashlib.sha256(reset_token.encode('utf-8')).hexdigest()
        user = colusers.find_one({'password_reset_token_lookup': token_lookup})
        if user is None:
            for candidate in colusers.find({
                'password_hash': None,
                'password_reset_token_hash': {'$exists': True},
            }):
                candidate_hash = candidate.get('password_reset_token_hash')
                if isinstance(candidate_hash, str) and check_password_hash(candidate_hash, reset_token):
                    user = candidate
                    break
        recovery_type = user.get('password_reset_token_type', 'password') if user else None
        token_hash = user.get('password_reset_token_hash') if user else None
        expires_at = user.get('password_reset_token_expires_at') if user else None
        self_service_reset = bool(
            user
            and user.get('password_reset_self_service') is True
            and user.get('password_hash')
        )
        if isinstance(expires_at, datetime) and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if (
            not user
            or recovery_type not in ('password', 'email')
            or recovery_type == 'password'
            and bool(user.get('password_hash')) != self_service_reset
            or not isinstance(token_hash, str)
            or not isinstance(expires_at, datetime)
            or expires_at <= datetime.now(timezone.utc)
            or not check_password_hash(token_hash, reset_token)
        ):
            return jsonify({'message': 'Invalid or expired account recovery code'}), 401

        if verification_only:
            return jsonify({
                'status': 'verified',
                'username': user['username'],
                'recovery_type': recovery_type,
            })

        if recovery_type == 'password':
            if (
                not isinstance(password, str)
                or len(password) < 8
                or len(password) > 256
                or password != confirmation
                or 'email' in data
            ):
                return jsonify({'message': 'Enter matching passwords of at least 8 characters'}), 400
            update_fields = {'$set': {'password_hash': generate_password_hash(password)}}
        else:
            email = normalize_email(data.get('email'))
            if email is None or password is not None or confirmation is not None:
                return jsonify({'message': 'Enter a valid email address'}), 400
            existing_email = colusers.find_one({'email': email})
            if existing_email and existing_email.get('_id') != user['_id']:
                return jsonify({'message': 'That email address is already in use'}), 409
            update_fields = {'$set': {'email': email}}

        reset_query = {
            '_id': user['_id'],
            'password_reset_token_hash': token_hash,
            'password_reset_token_expires_at': user['password_reset_token_expires_at'],
        }
        if recovery_type == 'password':
            reset_query['password_hash'] = (
                user.get('password_hash')
                if self_service_reset
                else None
            )
        if 'password_reset_token_type' in user:
            reset_query['password_reset_token_type'] = recovery_type
        if user.get('password_reset_token_lookup'):
            reset_query['password_reset_token_lookup'] = token_lookup
        changed = colusers.update_one(
            reset_query,
            {
                **update_fields,
                '$unset': {
                    'password_reset_token_hash': '',
                    'password_reset_token_lookup': '',
                    'password_reset_token_expires_at': '',
                    'password_reset_token_type': '',
                    'password_reset_self_service': '',
                },
            },
        )
        if changed.matched_count != 1:
            return jsonify({'message': 'Invalid or expired account recovery code'}), 401

        session.clear()
        return jsonify({'status': 'updated'})

    @app.route('/auth/session')
    def authsession():
        user_id = session.get('user_id')
        try:
            user = colusers.find_one({'_id': ObjectId(user_id)}) if user_id else None
        except Exception:
            user = None
        if not user:
            session.clear()
            return jsonify({'authenticated': False})
        response = {
            'authenticated': True,
            'username': user['username'],
            'rank': get_user_rank(user),
            'points': user.get('points', 0),
            'permissions': public_role_permissions(user),
            **public_usage_cost_fields(user),
        }
        return jsonify(response)

    @app.route('/auth/logout', methods=['POST'])
    def authlogout():
        session.clear()
        return jsonify({'status': 'ok'})

    @app.route('/admin/ranks')
    def adminranks():
        ranks = colranks.find({}, {'rank': 1, 'color': 1, 'staff': 1}).sort('_id', 1)
        return jsonify({
            'ranks': [{
                'id': str(rank['_id']),
                'rank': rank['rank'],
                'color': rank.get('color'),
                'staff': rank.get('staff') if isinstance(rank.get('staff'), bool) else None,
                'rank_immutable': role_rank_is_immutable(rank),
            } for rank in ranks],
        })

    @app.route('/admin/check', methods=['POST'])
    def checkadminrank():
        data = request.get_json(silent=True) or {}
        username = str(data.get('username', '')).strip()
        user = colusers.find_one({'username': username}) if username else None
        return jsonify({'requires_password': has_permission(user, 'admin_console')})

    @app.route('/admin/login', methods=['POST'])
    def adminlogin():
        data = request.get_json(silent=True) or {}
        username = str(data.get('username', '')).strip()
        password = data.get('password')
        user = colusers.find_one({'username': username}) if username and isinstance(password, str) else None
        password_hash = user.get('password_hash') if user else None
        if not user or not has_permission(user, 'admin_console') or not password_hash or not check_password_hash(password_hash, password):
            return jsonify({'message': 'Invalid admin credentials'}), 401
        session.clear()
        session['user_id'] = str(user['_id'])
        session['admin_user_id'] = str(user['_id'])
        return jsonify({
            'status': 'ok',
            'username': username,
            'rank': get_user_rank(user),
            'permissions': public_role_permissions(user),
            **public_usage_cost_fields(user),
        })

    @app.route('/admin/session')
    def adminsession():
        admin_id = session.get('admin_user_id')
        if not admin_id:
            return jsonify({'authenticated': False})
        try:
            admin = colusers.find_one({'_id': ObjectId(admin_id)})
        except Exception:
            admin = None
        if not has_permission(admin, 'admin_console'):
            session.clear()
            return jsonify({'authenticated': False})
        return jsonify({
            'authenticated': True,
            'username': admin['username'],
            'rank': get_user_rank(admin),
            'permissions': public_role_permissions(admin),
            **public_usage_cost_fields(admin),
        })

    @app.route('/admin/pricing', methods=['GET', 'PUT'])
    @require_login
    def adminpricing():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                return jsonify({'pricing': load_point_pricing()})
            except ValueError as error:
                return jsonify({'message': str(error)}), 503

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        announce_activity = data.get('announce_activity', False)
        if not isinstance(announce_activity, bool):
            return jsonify({'message': 'announce_activity must be true or false'}), 400
        try:
            submitted_pricing = data.get('pricing')
            pricing = validate_point_pricing(submitted_pricing)
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        try:
            fields = {
                'schema_version': 1,
                'updated_at': datetime.now(timezone.utc),
                **{
                    f'pricing.{section}': section_pricing
                    for section, section_pricing in pricing.items()
                    if section != 'archive' or 'archive' in submitted_pricing
                },
            }
            colpricing.update_one(
                {'_id': POINT_PRICING_ID},
                {'$set': fields},
                upsert=True,
            )
            if 'archive' not in submitted_pricing:
                pricing = load_point_pricing()
            sync_theme_price_fields(pricing)
            sync_running_meme_price_fields(pricing)
        except Exception:
            logger.exception('Could not save point pricing')
            return jsonify({'message': 'Pricing could not be saved'}), 503
        if socketio:
            socketio.emit('usage_costs_changed')
        if announce_activity:
            emit_chat_activity(socketio, 'Point Shop pricing was updated.')
        return jsonify({'pricing': pricing})

    @app.route('/admin/obs/scenes', methods=['GET'])
    @require_login
    def admin_obs_scenes():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        try:
            return jsonify({'cameras': list_camera_items()})
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not read OBS camera sources')
            return jsonify({'message': 'OBS camera sources could not be loaded'}), 503

    @app.route('/shop/obs/camera-state', methods=['GET'])
    @require_login
    def shop_obs_camera_state():
        target = obs_target_document()
        if target is None:
            return jsonify({'message': 'No OBS camera is configured'}), 404
        try:
            enabled = get_scene_item_enabled(target, CAMERA_INPUT_KINDS)
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not read the configured OBS camera state')
            return jsonify({'message': 'OBS camera state could not be loaded'}), 503
        return jsonify({'enabled': enabled})

    @app.route('/admin/obs/target', methods=['GET', 'PUT'])
    @require_login
    def admin_obs_target():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            return jsonify({'target': obs_target_document()})

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        scene_name = data.get('scene_name')
        source_name = data.get('source_name')
        scene_item_id = data.get('scene_item_id')
        if (
            not isinstance(scene_name, str)
            or not scene_name
            or len(scene_name) > 256
            or not isinstance(source_name, str)
            or not source_name
            or len(source_name) > 256
            or isinstance(scene_item_id, bool)
            or not isinstance(scene_item_id, int)
            or scene_item_id < 0
        ):
            return jsonify({'message': 'Select a valid OBS camera source'}), 400

        try:
            cameras = list_camera_items()
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not verify the selected OBS camera')
            return jsonify({'message': 'OBS camera sources could not be verified'}), 503
        target = next((
            camera for camera in cameras
            if camera['scene_name'] == scene_name
            and camera['scene_item_id'] == scene_item_id
            and camera['source_name'] == source_name
        ), None)
        if not target:
            return jsonify({'message': 'The selected OBS camera is no longer available'}), 404
        target = {
            'scene_name': scene_name,
            'scene_item_id': scene_item_id,
            'source_name': source_name,
        }

        owner = acquire_obs_effect_lock()
        if not owner:
            return jsonify({'message': 'A camera reward is being processed. Try again.'}), 409
        try:
            old_target = obs_target_document()
            if old_target == target:
                return jsonify({'target': target})
            if colobsrewardjobs.find_one({
                'action_type': {'$in': ['obs_reward', 'obs_camera_filter']},
                'execution_state': 'processing',
            }):
                return jsonify({'message': 'A camera reward is being processed. Try again.'}), 409
            if old_target is not None:
                _reset_obs_camera_effects_locked(old_target)
            now = datetime.now(timezone.utc)
            colobsrewardjobs.update_many(
                {
                    'action_type': {'$in': ['obs_reward', 'obs_camera_filter']},
                    'execution_state': 'pending',
                },
                {'$set': {
                    'execution_state': 'uncertain',
                    'refund_status': 'pending',
                    'outcome': 'The camera changed before this reward ran; it will not be replayed.',
                    'updated_at': now,
                    'done': True,
                }},
            )
            colsettings.update_one(
                {'_id': 'obs_rewards'},
                {'$set': {'target': target, 'updated_at': now}},
                upsert=True,
            )
        except Exception:
            logger.exception('Could not reset the old OBS camera and select the new camera')
            return jsonify({
                'message': 'The OBS camera change could not be confirmed. Check the selected camera and try again.',
            }), 503
        finally:
            release_obs_effect_lock(owner)
        return jsonify({'target': target})

    @app.route('/admin/obs/filter-presets', methods=['GET', 'POST'])
    @require_login
    def admin_obs_filter_presets():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                return jsonify({'presets': load_obs_filter_presets()})
            except Exception:
                logger.exception('Could not load OBS camera filter presets')
                return jsonify({'message': 'Camera filter presets could not be loaded'}), 503

        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) != {'name', 'settings'}:
            return jsonify({'message': 'Preset name and filter settings are required'}), 400
        name = data.get('name')
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 80
            or name == 'Default'
        ):
            return jsonify({'message': 'Preset name must be 1-80 characters'}), 400
        try:
            settings = validate_obs_filter_parameters(data.get('settings'))
        except ValueError as error:
            return jsonify({'message': str(error)}), 400

        now = datetime.now(timezone.utc)
        try:
            update_result = colobsfilterpresets.update_one(
                {'name': name},
                {
                    '$set': {
                        'name': name,
                        'settings': settings,
                        'updated_at': now,
                    },
                    '$setOnInsert': {'created_at': now},
                },
                upsert=True,
            )
        except Exception:
            logger.exception('Could not save OBS camera filter preset')
            return jsonify({'message': 'Camera filter preset could not be saved'}), 503
        action = 'Added' if update_result.upserted_id is not None else 'Updated'
        emit_chat_activity(socketio, f'{action} camera filter preset: {name}.')
        return jsonify({'preset': {'name': name, 'settings': settings}})

    @app.route('/admin/obs/filter-presets/<path:preset_name>', methods=['PATCH', 'DELETE'])
    @require_login
    def admin_obs_filter_preset(preset_name):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        try:
            existing_names = {preset['name'] for preset in load_obs_filter_presets()}
        except Exception:
            logger.exception('Could not load OBS camera filter presets')
            return jsonify({'message': 'Camera filter presets could not be loaded'}), 503
        if preset_name not in existing_names:
            return jsonify({'message': 'Camera filter preset not found'}), 404

        if request.method == 'DELETE':
            if preset_name == DEFAULT_OBS_FILTER_PRESET['name']:
                return jsonify({'message': 'The Default camera filter preset cannot be removed'}), 400
            try:
                deleted = colobsfilterpresets.delete_one({'name': preset_name})
            except Exception:
                logger.exception('Could not remove OBS camera filter preset')
                return jsonify({'message': 'Camera filter preset could not be removed'}), 503
            if not deleted.deleted_count:
                return jsonify({
                    'message': 'The built-in preset has not been changed and cannot be removed',
                }), 400
            emit_chat_activity(socketio, f'Removed camera filter preset: {preset_name}.')
            return jsonify({'status': 'ok'})

        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) != {'name', 'settings'}:
            return jsonify({'message': 'Preset name and filter settings are required'}), 400
        name = data.get('name')
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 80
            or (preset_name == DEFAULT_OBS_FILTER_PRESET['name'] and name != preset_name)
            or (preset_name != DEFAULT_OBS_FILTER_PRESET['name'] and name == DEFAULT_OBS_FILTER_PRESET['name'])
        ):
            return jsonify({'message': 'Preset name must be 1-80 characters; Default cannot be renamed'}), 400
        if name != preset_name and name in existing_names:
            return jsonify({'message': 'A camera filter preset with that name already exists'}), 409
        try:
            settings = validate_obs_filter_parameters(data.get('settings'))
        except ValueError as error:
            return jsonify({'message': str(error)}), 400

        now = datetime.now(timezone.utc)
        try:
            colobsfilterpresets.update_one(
                {'name': preset_name},
                {
                    '$set': {'name': name, 'settings': settings, 'updated_at': now},
                    '$setOnInsert': {'created_at': now},
                },
                upsert=True,
            )
        except Exception:
            logger.exception('Could not update OBS camera filter preset')
            return jsonify({'message': 'Camera filter preset could not be saved'}), 503
        emit_chat_activity(socketio, f'Updated camera filter preset: {name}.')
        return jsonify({'preset': {'name': name, 'settings': settings}})

    @app.route('/stream-overlay/active', methods=['GET'])
    def stream_overlay_active():
        settings = colsettings.find_one({'_id': 'stream_overlay'}) or {}
        overlay = colstreamoverlays.find_one({'_id': settings.get('active_id')}) if settings.get('active_id') else None
        response = jsonify({'overlay': serialize_overlay(overlay) if overlay else None})
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/admin/overlay-frames', methods=['POST'])
    @require_login
    def admin_overlay_frames():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.content_length and request.content_length > MAX_OVERLAY_UPLOAD_BYTES + 1024 * 1024:
            return jsonify({'message': 'Frames must be no larger than 25 MB'}), 413
        name = (request.form.get('name') or '').strip()
        if not name or len(name) > 80:
            return jsonify({'message': 'Enter a frame name of up to 80 characters'}), 400
        if colstreamoverlayframes.find_one({'name': name}):
            return jsonify({'message': 'A frame with this name already exists'}), 409
        upload = request.files.get('file')
        source_url = (request.form.get('source_url') or '').strip()
        if bool(upload) == bool(source_url):
            return jsonify({'message': 'Choose a file or enter a URL, not both'}), 400
        try:
            if source_url:
                upload = fetch_admin_asset_url(source_url, 'image', MAX_OVERLAY_UPLOAD_BYTES)
            data = normalize_png(upload.read(MAX_OVERLAY_UPLOAD_BYTES + 1))
        except ValueError as error:
            return jsonify({'message': str(error) if source_url else 'The frame could not be read; upload a PNG file'}), 400
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            return jsonify({'message': 'The frame could not be read; upload a PNG file'}), 400
        key = _free_overlay_key(name, lambda key: f'{key}-no-bg.png')
        document = {'name': name, 'file': f'{key}-no-bg.png', 'created_at': datetime.now(timezone.utc)}
        try:
            written = _write_new_files([(os.path.join(OVERLAY_DIR, document['file']), data)])
            try:
                colstreamoverlayframes.insert_one(document)
            except Exception:
                _remove_files(written)
                raise
        except Exception:
            logger.exception('Could not save an overlay frame')
            return jsonify({'message': 'The frame could not be saved'}), 503
        emit_chat_activity(socketio, f'Added overlay frame: {name}.')
        return jsonify({'frame': serialize_overlay_frame(document)})

    def _rename_overlay_item(collection, item_id, label):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        item = collection.find_one({'_id': ObjectId(item_id)}) if ObjectId.is_valid(item_id) else None
        if not item:
            return jsonify({'message': f'{label.capitalize()} not found'}), 404
        data = request.get_json(silent=True)
        name = (data.get('name') if isinstance(data, dict) else '') or ''
        name = name.strip() if isinstance(name, str) else ''
        if not name or len(name) > 80:
            return jsonify({'message': f'Enter a {label} name of up to 80 characters'}), 400
        if collection.find_one({'name': name, '_id': {'$ne': item['_id']}}):
            return jsonify({'message': f'A {label} with this name already exists'}), 409
        changes = {'name': name}
        moves = []
        if label == 'frame':
            current_key = item['file'][:-len('-no-bg.png')]
            if overlay_slug(name) != current_key:
                key = _free_overlay_key(name, lambda key: f'{key}-no-bg.png')
                changes['file'] = f'{key}-no-bg.png'
                moves = [(os.path.join(OVERLAY_DIR, item['file']), os.path.join(OVERLAY_DIR, changes['file']))]
        elif overlay_slug(name) != item['key']:
            key = _free_overlay_key(name, lambda key: f'{key}.png')
            while os.path.exists(os.path.join(OVERLAY_BASE_DIR, f'{key}.png')):
                key = _free_overlay_key(f'{key}-2', lambda key: f'{key}.png')
            changes.update({'key': key, 'base_file': f'{key}.png', 'rendered_file': f'{key}.png',
                            'rendered_at': datetime.now(timezone.utc)})
            moves = [(os.path.join(OVERLAY_BASE_DIR, item['base_file']), os.path.join(OVERLAY_BASE_DIR, changes['base_file'])),
                     (os.path.join(OVERLAY_DIR, item['rendered_file']), os.path.join(OVERLAY_DIR, changes['rendered_file']))]
        done = []
        try:
            for old, new in moves:
                os.rename(old, new)
                done.append((old, new))
            collection.update_one({'_id': item['_id']}, {'$set': changes})
        except Exception:
            for old, new in reversed(done):
                try:
                    os.rename(new, old)
                except OSError:
                    logger.exception('Could not undo overlay file rename %s', new)
            logger.exception('Could not rename %s', label)
            return jsonify({'message': f'The {label} could not be renamed'}), 503
        emit_chat_activity(socketio, f"Renamed {label}: {item['name']} to {name}.")
        return jsonify({'id': item_id, 'name': name})

    @app.route('/admin/overlay-frames/<frame_id>', methods=['PATCH'])
    @require_login
    def admin_overlay_frame_rename(frame_id):
        return _rename_overlay_item(colstreamoverlayframes, frame_id, 'frame')

    @app.route('/admin/overlays/<overlay_id>/name', methods=['PATCH'])
    @require_login
    def admin_overlay_rename(overlay_id):
        return _rename_overlay_item(colstreamoverlays, overlay_id, 'overlay')

    @app.route('/admin/overlay-frames/<frame_id>', methods=['DELETE'])
    @require_login
    def admin_overlay_frame_delete(frame_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        frame = colstreamoverlayframes.find_one({'_id': ObjectId(frame_id)}) if ObjectId.is_valid(frame_id) else None
        if not frame:
            return jsonify({'message': 'Frame not found'}), 404
        users = [o['name'] for o in colstreamoverlays.find({'frame_id': frame['_id']}, {'name': 1})]
        if users:
            return jsonify({'message': f"The frame is used by: {', '.join(sorted(users))}"}), 409
        colstreamoverlayframes.delete_one({'_id': frame['_id']})
        _remove_files([os.path.join(OVERLAY_DIR, frame['file'])])
        emit_chat_activity(socketio, f"Removed overlay frame: {frame['name']}.")
        return jsonify({'status': 'ok'})

    @app.route('/admin/overlays', methods=['GET', 'POST'])
    @require_login
    def admin_overlays():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            overlays = list(colstreamoverlays.find().sort('name', 1))
            frames = list(colstreamoverlayframes.find().sort('name', 1))
            names = {frame['_id']: frame['name'] for frame in frames}
            settings = colsettings.find_one({'_id': 'stream_overlay'}) or {}
            return jsonify({
                'overlays': [serialize_overlay(o, names) for o in overlays],
                'frames': [
                    serialize_overlay_frame(f, sum(1 for o in overlays if o.get('frame_id') == f['_id']))
                    for f in frames
                ],
                'active_id': str(settings['active_id']) if settings.get('active_id') else None,
            })

        if request.content_length and request.content_length > MAX_OVERLAY_UPLOAD_BYTES + 1024 * 1024:
            return jsonify({'message': 'Pictures must be no larger than 25 MB'}), 413
        name = (request.form.get('name') or '').strip()
        if not name or len(name) > 80:
            return jsonify({'message': 'Enter an overlay name of up to 80 characters'}), 400
        if colstreamoverlays.find_one({'name': name}):
            return jsonify({'message': 'An overlay with this name already exists'}), 409
        base_upload = request.files.get('base')
        source_url = (request.form.get('source_url') or '').strip()
        if bool(base_upload) == bool(source_url):
            return jsonify({'message': 'Choose a file or enter a URL, not both'}), 400
        frame = None
        frame_id = (request.form.get('frame_id') or '').strip()
        if frame_id:
            frame = colstreamoverlayframes.find_one({'_id': ObjectId(frame_id)}) if ObjectId.is_valid(frame_id) else None
            if not frame:
                return jsonify({'message': 'The frame no longer exists'}), 404
        try:
            if source_url:
                base_upload = fetch_admin_asset_url(source_url, 'image', MAX_OVERLAY_UPLOAD_BYTES)
            base_bytes = normalize_png(base_upload.read(MAX_OVERLAY_UPLOAD_BYTES + 1))
            frame_bytes = None
            if frame:
                with open(os.path.join(OVERLAY_DIR, frame['file']), 'rb') as handle:
                    frame_bytes = handle.read()
            rendered = render_overlay(base_bytes, frame_bytes)
        except ValueError as error:
            if source_url:
                return jsonify({'message': str(error)}), 400
            logger.exception('Could not render a stream overlay')
            return jsonify({'message': 'The picture could not be read; upload a PNG, JPG or WebP file'}), 400
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            logger.exception('Could not render a stream overlay')
            return jsonify({'message': 'The picture could not be read; upload a PNG, JPG or WebP file'}), 400

        key = _free_overlay_key(name, lambda key: f'{key}.png')
        while os.path.exists(os.path.join(OVERLAY_BASE_DIR, f'{key}.png')):
            key = _free_overlay_key(f'{key}-2', lambda key: f'{key}.png')
        now = datetime.now(timezone.utc)
        document = {
            'name': name, 'key': key, 'base_file': f'{key}.png', 'rendered_file': f'{key}.png',
            'frame_id': frame['_id'] if frame else None, 'created_at': now, 'rendered_at': now,
        }
        try:
            os.makedirs(OVERLAY_BASE_DIR, exist_ok=True)
            written = _write_new_files([
                (os.path.join(OVERLAY_BASE_DIR, document['base_file']), base_bytes),
                (os.path.join(OVERLAY_DIR, document['rendered_file']), rendered),
            ])
            try:
                colstreamoverlays.insert_one(document)
            except Exception:
                _remove_files(written)
                raise
        except Exception:
            logger.exception('Could not save a stream overlay')
            return jsonify({'message': 'The overlay could not be saved'}), 503
        emit_chat_activity(socketio, f'Added overlay: {name}.')
        return jsonify({'overlay': serialize_overlay(document, {frame['_id']: frame['name']} if frame else {})})

    @app.route('/admin/overlays/active', methods=['PUT'])
    @require_login
    def admin_overlay_active():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True)
        overlay_id = data.get('id') if isinstance(data, dict) else None
        if overlay_id is None:
            colsettings.update_one({'_id': 'stream_overlay'}, {'$set': {'active_id': None}}, upsert=True)
            return jsonify({'active_id': None})
        if not isinstance(overlay_id, str) or not ObjectId.is_valid(overlay_id):
            return jsonify({'message': 'Choose an overlay'}), 400
        overlay = colstreamoverlays.find_one({'_id': ObjectId(overlay_id)})
        if not overlay:
            return jsonify({'message': 'The overlay no longer exists'}), 404
        colsettings.update_one(
            {'_id': 'stream_overlay'}, {'$set': {'active_id': ObjectId(overlay_id)}}, upsert=True,
        )
        return jsonify({'active_id': overlay_id})

    @app.route('/admin/overlays/<overlay_id>', methods=['DELETE'])
    @require_login
    def admin_overlay_delete(overlay_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if not ObjectId.is_valid(overlay_id):
            return jsonify({'message': 'Overlay not found'}), 404
        overlay = colstreamoverlays.find_one({'_id': ObjectId(overlay_id)})
        if not overlay:
            return jsonify({'message': 'Overlay not found'}), 404
        colstreamoverlays.delete_one({'_id': overlay['_id']})
        colsettings.update_one(
            {'_id': 'stream_overlay', 'active_id': overlay['_id']}, {'$set': {'active_id': None}},
        )
        _remove_files([os.path.join(OVERLAY_BASE_DIR, overlay['base_file']),
                       os.path.join(OVERLAY_DIR, overlay['rendered_file'])])
        emit_chat_activity(socketio, f"Removed overlay: {overlay['name']}.")
        return jsonify({'status': 'ok'})

    @app.route('/admin/obs/mic-target', methods=['GET', 'PUT'])
    @require_login
    def admin_obs_mic_target():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                sources = list_mic_inputs()
            except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
                logger.exception('Could not read OBS microphone sources')
                return jsonify({
                    'message': 'OBS microphone sources could not be loaded',
                    'source_name': obs_mic_source(),
                }), 503
            return jsonify({'sources': sources, 'source_name': obs_mic_source()})

        data = request.get_json(silent=True)
        source_name = data.get('source_name') if isinstance(data, dict) else None
        if not isinstance(source_name, str) or not source_name or len(source_name) > 256:
            return jsonify({'message': 'Select a valid OBS microphone source'}), 400
        try:
            available = {item['source_name'] for item in list_mic_inputs()}
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not verify the selected OBS microphone')
            return jsonify({'message': 'OBS microphone sources could not be verified'}), 503
        if source_name not in available:
            return jsonify({'message': 'The selected OBS microphone is no longer available'}), 404
        owner = acquire_obs_effect_lock()
        if not owner:
            return jsonify({'message': 'A reward is being processed. Try again.'}), 409
        try:
            old_source = obs_mic_source()
            if old_source == source_name:
                return jsonify({'source_name': source_name})
            if colobsrewardjobs.find_one({'action_type': 'obs_mic_effect', 'execution_state': 'processing'}):
                return jsonify({'message': 'A microphone reward is being processed. Try again.'}), 409
            if old_source is not None:
                _reset_obs_mic_effects_locked(old_source)
            now = datetime.now(timezone.utc)
            colobsrewardjobs.update_many(
                {'action_type': 'obs_mic_effect', 'execution_state': 'pending'},
                {'$set': {
                    'execution_state': 'uncertain',
                    'refund_status': 'pending',
                    'outcome': 'The microphone changed before this reward ran; it will not be replayed.',
                    'updated_at': now,
                    'done': True,
                }},
            )
            colsettings.update_one(
                {'_id': 'obs_rewards'},
                {'$set': {'mic_source': source_name, 'updated_at': now}},
                upsert=True,
            )
        except Exception:
            logger.exception('Could not reset the old OBS microphone and select the new one')
            return jsonify({'message': 'The microphone could not be changed'}), 503
        finally:
            release_obs_effect_lock(owner)
        return jsonify({'source_name': source_name})

    @app.route('/admin/obs/mic/reset', methods=['POST'])
    @require_login
    def admin_reset_obs_mic():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        result = reset_obs_mic_effects()
        if result == 'busy':
            return jsonify({'message': 'Wait for microphone rewards to finish before resetting'}), 409
        if result != 'ok':
            return jsonify({'message': 'OBS microphone effects could not be reset'}), 503
        return jsonify({'status': 'ok'})

    @app.route('/admin/obs/filter/reset', methods=['POST'])
    @require_login
    def admin_reset_obs_camera_filter():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        result = reset_obs_camera_effects()
        if result == 'busy':
            return jsonify({'message': 'Wait for camera rewards to finish before resetting'}), 409
        if result != 'ok':
            return jsonify({'message': 'OBS camera effects could not be reset'}), 503
        return jsonify({'status': 'ok'})

    @app.route('/admin/obs/jumpscare-presets', methods=['GET', 'POST'])
    @require_login
    def admin_obs_jumpscare_presets():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                return jsonify({
                    'presets': load_jumpscare_presets(),
                    'defaults': {
                        key: value
                        for key, value in load_point_pricing()['obs_rewards'].items()
                        if key in {'jumpscare_hold_seconds', 'jumpscare_fade_seconds'}
                    } | {'use_price': load_point_pricing()['obs_rewards']['prices']['jumpscare_preset']},
                })
            except Exception:
                logger.exception('Could not load OBS jumpscare presets')
                return jsonify({'message': 'Jumpscare presets could not be loaded'}), 503

        if request.content_length and request.content_length > MAX_JUMPSCARE_IMAGE_BYTES + 1024 * 1024:
            return jsonify({'message': 'Jumpscare photos must be no larger than 16 MB'}), 413
        name = request.form.get('name', '')
        if not name.strip() or len(name.strip()) > 80:
            return jsonify({'message': 'Jumpscare name must be 1-80 characters'}), 400
        name = name.strip()
        try:
            name_key = normalize_asset_name(name)
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        upload = request.files.get('file')
        source_url = request.form.get('source_url', '').strip()
        if bool(upload) == bool(source_url):
            return jsonify({'message': 'Choose an image file or enter an image URL'}), 400
        try:
            obs_defaults = load_point_pricing()['obs_rewards']
            hold_seconds = parse_optional_jumpscare_hold(request.form.get('hold_seconds'))
            fade_seconds = parse_optional_jumpscare_fade(request.form.get('fade_seconds'))
            use_price = parse_play_price(request.form.get('use_price'))
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        if hold_seconds is None:
            hold_seconds = obs_defaults['jumpscare_hold_seconds']
        if fade_seconds is None:
            fade_seconds = obs_defaults['jumpscare_fade_seconds']
        if find_jumpscare_preset_by_name_key(name_key):
            return jsonify({'message': 'A jumpscare with this name already exists'}), 409
        try:
            content, extension, image_sha256 = read_jumpscare_photo(upload, source_url)
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except Exception:
            logger.exception('Could not prepare OBS jumpscare preset')
            return jsonify({'message': 'Jumpscare image could not be prepared'}), 503

        filename = None
        try:
            filename = f'{name_key}.{extension}'
            store_jumpscare_preset_image(filename, content)
            now = datetime.now(timezone.utc)
            preset = {
                'name': name,
                'name_key': name_key,
                'filename': filename,
                'image_sha256': image_sha256,
                'hold_seconds': hold_seconds,
                'fade_seconds': fade_seconds,
                'created_at': now,
                'updated_at': now,
            }
            if use_price is not None:
                pricing_with_exception = prepare_jumpscare_use_price_change(
                    load_point_pricing(), None, preset, use_price,
                )
            colobsjumpscarepresets.insert_one(preset)
        except FileExistsError:
            return jsonify({'message': 'A jumpscare image with this name already exists'}), 409
        except DuplicateKeyError:
            if filename:
                try:
                    remove_jumpscare_preset_image(filename)
                except Exception:
                    logger.exception('Could not remove a duplicate OBS jumpscare preset image')
            return jsonify({'message': 'A jumpscare with this name already exists'}), 409
        except Exception:
            if filename:
                try:
                    remove_jumpscare_preset_image(filename)
                except Exception:
                    logger.exception('Could not remove an unsaved OBS jumpscare preset image')
            logger.exception('Could not save OBS jumpscare preset')
            return jsonify({'message': 'Jumpscare preset could not be saved'}), 503
        if use_price is not None:
            try:
                save_jumpscare_use_items(pricing_with_exception)
            except Exception:
                logger.exception('Could not save the OBS jumpscare use price')
                return jsonify({'message': 'Jumpscare added, but its use price could not be saved'}), 503
        emit_chat_activity(socketio, f'Added jumpscare preset: {name}.')
        return jsonify({'preset': serialize_jumpscare_preset(preset)}), 201

    @app.route('/admin/obs/jumpscare-presets/<path:preset_name>', methods=['PATCH', 'DELETE'])
    @require_login
    def admin_obs_jumpscare_preset(preset_name):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        preset = colobsjumpscarepresets.find_one({'name': preset_name})
        if not preset:
            return jsonify({'message': 'Jumpscare preset not found'}), 404

        if request.method == 'DELETE':
            try:
                current_pricing = load_point_pricing()
                if jumpscare_preset_exception_key(preset, current_pricing['obs_rewards']) is not None:
                    save_jumpscare_use_items(
                        prepare_jumpscare_use_price_change(current_pricing, preset, None),
                    )
                colobsjumpscarepresets.delete_one({'_id': preset['_id']})
                remove_jumpscare_preset_image(preset.get('filename'))
            except Exception:
                logger.exception('Could not remove OBS jumpscare preset')
                return jsonify({'message': 'Jumpscare preset could not be removed'}), 503
            emit_chat_activity(socketio, f"Removed jumpscare preset: {preset.get('name', preset_name)}.")
            return jsonify({'status': 'ok'})

        if request.content_length and request.content_length > MAX_JUMPSCARE_IMAGE_BYTES + 1024 * 1024:
            return jsonify({'message': 'Jumpscare photos must be no larger than 16 MB'}), 413
        name = request.form.get('name', '')
        if not name.strip() or len(name.strip()) > 80:
            return jsonify({'message': 'Jumpscare name must be 1-80 characters'}), 400
        name = name.strip()
        try:
            name_key = normalize_asset_name(name)
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        if find_jumpscare_preset_by_name_key(name_key, preset.get('_id')):
            return jsonify({'message': 'A jumpscare with this name already exists'}), 409
        try:
            obs_defaults = load_point_pricing()['obs_rewards']
            hold_seconds = parse_optional_jumpscare_hold(request.form.get('hold_seconds'))
            fade_seconds = parse_optional_jumpscare_fade(request.form.get('fade_seconds'))
            use_price_submitted = 'use_price' in request.form
            use_price = parse_play_price(request.form.get('use_price')) if use_price_submitted else ASSET_PRICE_UNCHANGED
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        if hold_seconds is None:
            hold_seconds = obs_defaults['jumpscare_hold_seconds']
        if fade_seconds is None:
            fade_seconds = obs_defaults['jumpscare_fade_seconds']
        upload = request.files.get('file')
        source_url = request.form.get('source_url', '').strip()
        if upload and source_url:
            return jsonify({'message': 'Choose an image file or enter an image URL, not both'}), 400
        old_filename = preset.get('filename')
        try:
            old_path = jumpscare_preset_image_path(old_filename)
            with open(old_path, 'rb') as image_file:
                old_content = image_file.read(MAX_JUMPSCARE_IMAGE_BYTES + 1)
            old_content, old_extension, old_image_sha256 = validate_jumpscare_photo_content(old_content)
        except (OSError, ValueError):
            logger.exception('Could not read the existing OBS jumpscare preset image')
            return jsonify({'message': 'The existing jumpscare image could not be read'}), 503

        if upload or source_url:
            try:
                content, extension, image_sha256 = read_jumpscare_photo(upload, source_url)
            except ValueError as error:
                return jsonify({'message': str(error)}), 400
            except Exception:
                logger.exception('Could not prepare replacement OBS jumpscare preset image')
                return jsonify({'message': 'Jumpscare image could not be prepared'}), 503
        else:
            content = old_content
            extension = old_extension
            image_sha256 = old_image_sha256

        filename = f'{name_key}.{extension}'
        replacing_same_path = filename == old_filename and image_sha256 != old_image_sha256
        creating_new_path = filename != old_filename
        try:
            if replacing_same_path:
                store_jumpscare_preset_image(filename, content, replace=True)
            elif creating_new_path:
                store_jumpscare_preset_image(filename, content)
        except FileExistsError:
            return jsonify({'message': 'A jumpscare image with this name already exists'}), 409
        except OSError:
            logger.exception('Could not store OBS jumpscare preset image')
            return jsonify({'message': 'Jumpscare image could not be stored'}), 503

        updated = {
            'name': name,
            'name_key': name_key,
            'filename': filename,
            'image_sha256': image_sha256,
            'hold_seconds': hold_seconds,
            'fade_seconds': fade_seconds,
            'updated_at': datetime.now(timezone.utc),
        }
        try:
            pricing_with_exception = prepare_jumpscare_use_price_change(
                load_point_pricing(), preset, updated, use_price,
            )
        except ValueError as error:
            if replacing_same_path:
                try:
                    store_jumpscare_preset_image(old_filename, old_content, replace=True)
                except Exception:
                    logger.exception('Could not restore the OBS jumpscare preset image')
            elif creating_new_path:
                try:
                    remove_jumpscare_preset_image(filename)
                except Exception:
                    logger.exception('Could not remove an unsaved OBS jumpscare preset image')
            return jsonify({'message': str(error)}), 409
        try:
            colobsjumpscarepresets.update_one(
                {'_id': preset['_id']},
                {'$set': updated},
            )
        except DuplicateKeyError:
            try:
                if replacing_same_path:
                    store_jumpscare_preset_image(old_filename, old_content, replace=True)
                elif creating_new_path:
                    remove_jumpscare_preset_image(filename)
            except Exception:
                logger.exception('Could not roll back a duplicate OBS jumpscare preset update')
            return jsonify({'message': 'A jumpscare with this name already exists'}), 409
        except Exception:
            if replacing_same_path:
                try:
                    store_jumpscare_preset_image(old_filename, old_content, replace=True)
                except Exception:
                    logger.exception('Could not restore the OBS jumpscare preset image')
            elif creating_new_path:
                try:
                    remove_jumpscare_preset_image(filename)
                except Exception:
                    logger.exception('Could not remove an unsaved OBS jumpscare preset image')
            logger.exception('Could not update OBS jumpscare preset')
            return jsonify({'message': 'Jumpscare preset could not be updated'}), 503

        try:
            save_jumpscare_use_items(pricing_with_exception)
        except Exception:
            logger.exception('Could not save the OBS jumpscare use price')
            return jsonify({'message': 'Jumpscare updated, but its use price could not be saved'}), 503
        if creating_new_path:
            try:
                remove_jumpscare_preset_image(old_filename)
            except Exception:
                logger.exception('Could not remove the replaced OBS jumpscare preset image')
                return jsonify({'message': 'Preset updated, but its previous image could not be removed'}), 503
        emit_chat_activity(socketio, f'Updated jumpscare preset: {name}.')
        return jsonify({'preset': serialize_jumpscare_preset(updated)})

    @app.route('/admin/obs/videos', methods=['GET', 'POST'])
    @require_login
    def admin_obs_videos():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            videos = []
            try:
                for video in colobsvideos.find({}).sort('created_at', 1):
                    serialized = serialize_obs_video(video, include_visibility=True)
                    if serialized is None:
                        logger.error('Skipping invalid OBS video configuration')
                        continue
                    try:
                        visible = get_scene_item_enabled(serialized['target'])
                    except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
                        colobsvideos.update_one(
                            {'_id': video['_id']},
                            {'$set': {'available': False}},
                        )
                        serialized['available'] = False
                    else:
                        colobsvideos.update_one(
                            {'_id': video['_id']},
                            {'$set': {'visible': visible, 'available': True}},
                        )
                        serialized.update({'visible': visible, 'available': True})
                    videos.append(serialized)
            except Exception:
                logger.exception('Could not load configured OBS videos')
                return jsonify({'message': 'Configured OBS videos could not be loaded'}), 503
            return jsonify({'videos': videos})

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        display_name = data.get('name')
        if (
            not isinstance(display_name, str)
            or not display_name.strip()
            or len(display_name.strip()) > 80
        ):
            return jsonify({'message': 'Video name must be 1-80 characters'}), 400
        display_name = display_name.strip()
        slug = video_name_slug(display_name)
        if not slug:
            return jsonify({'message': 'Video name must contain letters or numbers'}), 400
        if colobsvideos.find_one({'slug': slug}):
            return jsonify({'message': 'A video with this name is already configured'}), 409

        try:
            matches = find_video_items_by_slug(slug)
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not match an OBS video by name')
            return jsonify({'message': 'OBS video sources could not be checked'}), 503
        if not matches:
            return jsonify({
                'message': 'No OBS video source uses a matching .mkv or .mp4 filename',
            }), 404
        if len(matches) != 1:
            return jsonify({
                'message': 'More than one OBS video source matches this name',
            }), 409
        target = matches[0]
        if has_active_obs_video_reward():
            return jsonify({
                'message': 'Wait for outstanding OBS video rewards to finish before changing the video',
            }), 409
        try:
            visible = get_scene_item_enabled(target)
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not verify the selected OBS video state')
            return jsonify({'message': 'The selected OBS video could not be verified'}), 503
        video = {
            'slug': slug,
            'display_name': display_name,
            'target': target,
            'visible': visible,
            'available': True,
            'created_at': datetime.now(timezone.utc),
            'updated_at': datetime.now(timezone.utc),
        }
        try:
            colobsvideos.insert_one(video)
        except DuplicateKeyError:
            return jsonify({'message': 'A video with this name is already configured'}), 409
        except Exception:
            logger.exception('Could not save OBS video configuration')
            return jsonify({'message': 'OBS video could not be added'}), 503
        return jsonify({'video': serialize_obs_video(video, include_visibility=True)}), 201

    @app.route('/admin/obs/videos/<slug>/visibility', methods=['PUT'])
    @require_login
    def admin_obs_video_visibility(slug):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True)
        enabled = data.get('visible') if isinstance(data, dict) else None
        if not isinstance(enabled, bool):
            return jsonify({'message': 'Video visibility must be true or false'}), 400
        video = colobsvideos.find_one({'slug': slug})
        serialized = serialize_obs_video(video)
        if serialized is None:
            return jsonify({'message': 'Video is not configured'}), 404
        if has_active_obs_video_reward(slug):
            return jsonify({'message': 'Wait for the pending OBS video reward to finish'}), 409
        try:
            current_visibility = get_scene_item_enabled(serialized['target'])
            if current_visibility != enabled:
                set_scene_item_enabled(serialized['target'], enabled)
            if get_scene_item_enabled(serialized['target']) != enabled:
                raise OBSRequestError('OBS did not confirm the requested video visibility')
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not update OBS video visibility for %s', slug)
            return jsonify({'message': 'OBS video visibility could not be confirmed'}), 503
        colobsvideos.update_one(
            {'_id': video['_id']},
            {'$set': {
                'visible': enabled,
                'available': True,
                'updated_at': datetime.now(timezone.utc),
            }},
        )
        return jsonify({'video': {
            **serialized,
            'visible': enabled,
            'available': True,
        }})

    @app.route('/admin/obs/videos/<slug>', methods=['DELETE'])
    @require_login
    def admin_remove_obs_video(slug):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        video = colobsvideos.find_one({'slug': slug})
        if video is None:
            return jsonify({'message': 'Video is not configured'}), 404
        if has_active_obs_video_reward(slug):
            return jsonify({'message': 'Wait for the pending OBS video reward to finish'}), 409
        try:
            result = colobsvideos.delete_one({'_id': video['_id']})
        except Exception:
            logger.exception('Could not remove OBS video configuration')
            return jsonify({'message': 'OBS video configuration could not be removed'}), 503
        if not result.deleted_count:
            return jsonify({'message': 'Video is no longer configured'}), 404
        return jsonify({'status': 'ok'})

    @app.route('/admin/running-memes/assets', methods=['GET', 'POST'])
    @require_login
    def admin_running_meme_assets():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                assets = [
                    serialize_running_meme_asset(asset)
                    for asset in colrunningmemeassets.find({}).sort('created_at', -1)
                ]
                return jsonify({'assets': assets})
            except Exception:
                logger.exception('Could not list running-meme assets')
                return jsonify({'message': 'Running-meme assets could not be loaded'}), 503

        if request.content_length and request.content_length > MAX_RUNNING_MEME_REQUEST_BYTES:
            return jsonify({'message': 'Running-meme uploads must be no larger than 16 MB'}), 413
        temporary_path = None
        destination = None
        destination_created = False
        stored = False
        try:
            upload = request.files.get('file')
            source_url = request.form.get('source_url', '').strip()
            display_name = request.form.get('display_name')
            if upload and source_url:
                raise ValueError('Choose a file or enter a URL, not both')
            filename_stem = None
            if display_name is not None:
                display_name = display_name.strip() if isinstance(display_name, str) else ''
                if (
                    not display_name
                    or len(display_name) > 80
                    or any(ord(character) < 32 for character in display_name)
                ):
                    raise ValueError('Running-meme name must be 1 to 80 characters')
                filename_stem = normalize_asset_name(display_name)
            if source_url:
                upload = fetch_admin_asset_url(source_url, 'running_meme')
            temporary_path, extension, image_format, width, height, frames = (
                validate_running_meme_upload(upload)
            )
            with open(temporary_path, 'rb') as uploaded_file:
                content_sha256 = hashlib.sha256(uploaded_file.read()).hexdigest()
            uploaded_size = os.path.getsize(temporary_path)

            existing_asset = colrunningmemeassets.find_one({
                'content_sha256': content_sha256,
            })
            if not existing_asset:
                for legacy_asset in colrunningmemeassets.find({}):
                    if (
                        isinstance(legacy_asset.get('content_sha256'), str)
                        or legacy_asset.get('size_bytes') != uploaded_size
                    ):
                        continue
                    try:
                        legacy_path = running_meme_asset_path(legacy_asset.get('filename'))
                        if not os.path.isfile(legacy_path):
                            continue
                        with open(legacy_path, 'rb') as legacy_file:
                            legacy_sha256 = hashlib.sha256(legacy_file.read()).hexdigest()
                    except (OSError, ValueError):
                        continue
                    if legacy_sha256 == content_sha256:
                        colrunningmemeassets.update_one(
                            {'_id': legacy_asset['_id']},
                            {'$set': {'content_sha256': content_sha256}},
                        )
                        legacy_asset['content_sha256'] = content_sha256
                        existing_asset = legacy_asset
                        break
            if existing_asset:
                existing_path = running_meme_asset_path(existing_asset.get('filename'))
                if not os.path.isfile(existing_path):
                    try:
                        os.link(temporary_path, existing_path)
                    except FileExistsError:
                        pass
                return jsonify({
                    'asset': serialize_running_meme_asset(existing_asset),
                    'duplicate': True,
                }), 200

            filename = f'{filename_stem or uuid.uuid4().hex}.{extension}'
            destination = running_meme_asset_path(filename)
            try:
                os.link(temporary_path, destination)
                destination_created = True
            except FileExistsError:
                return jsonify({'message': 'A running-meme asset with this identity already exists'}), 409

            asset = {
                '_id': ObjectId(),
                'filename': filename,
                'format': image_format,
                'width': width,
                'height': height,
                'animated': frames > 1,
                'frame_count': frames,
                'size_bytes': uploaded_size,
                'asset_ref': f'img/run/{filename}',
                'content_sha256': content_sha256,
                'created_at': datetime.now(timezone.utc),
            }
            colrunningmemeassets.insert_one(asset)
            stored = True
            return jsonify({'asset': serialize_running_meme_asset(asset)}), 201
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except DuplicateKeyError:
            try:
                with open(temporary_path, 'rb') as uploaded_file:
                    content_sha256 = hashlib.sha256(uploaded_file.read()).hexdigest()
                existing_asset = colrunningmemeassets.find_one({
                    'content_sha256': content_sha256,
                })
                if existing_asset:
                    return jsonify({
                        'asset': serialize_running_meme_asset(existing_asset),
                        'duplicate': True,
                    }), 200
            except Exception:
                logger.exception('Could not resolve a duplicate running-meme upload')
            return jsonify({'message': 'A running-meme asset with this identity already exists'}), 409
        except Exception:
            logger.exception('Could not upload running-meme asset')
            return jsonify({'message': 'Running-meme asset could not be saved'}), 503
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)
            if destination_created and not stored and destination and os.path.exists(destination):
                os.remove(destination)

    @app.route('/admin/running-memes/settings', methods=['GET', 'PUT'])
    @require_login
    def admin_running_meme_settings():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            try:
                return jsonify({
                    'speed_modifier': load_running_meme_speed_modifier(),
                })
            except ValueError as error:
                logger.error('Invalid running-meme speed configuration: %s', error)
                return jsonify({'message': str(error)}), 503

        data = request.get_json(silent=True)
        speed_modifier = data.get('speed_modifier') if isinstance(data, dict) else None
        if (
            isinstance(speed_modifier, bool)
            or not isinstance(speed_modifier, (int, float))
            or not math.isfinite(speed_modifier)
            or not 0 <= speed_modifier <= 10
        ):
            return jsonify({'message': 'Speed modifier must be a number from 0 to 10'}), 400
        try:
            colsettings.update_one(
                {'_id': 'running_meme_settings'},
                {'$set': {
                    'speed_modifier': float(speed_modifier),
                    'updated_at': datetime.now(timezone.utc),
                }},
                upsert=True,
            )
        except Exception:
            logger.exception('Could not save running-meme speed settings')
            return jsonify({'message': 'Running-meme speed settings could not be saved'}), 503
        return jsonify({'speed_modifier': float(speed_modifier)})

    @app.route('/admin/running-memes', methods=['GET', 'POST', 'PUT'])
    @require_login
    def admin_running_memes():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        try:
            pricing = load_point_pricing()
            if request.method == 'GET':
                items = [
                    serialize_running_meme_item(item, pricing)
                    for item in sorted(
                        colrunningmemes.find({}),
                        key=lambda item: (
                            natural_sort_key(item.get('display_name', '')),
                            str(item.get('display_name') or ''),
                        ),
                    )
                ]
                return jsonify({'items': items})

            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify({'message': 'Request body must be an object'}), 400
            display_name = data.get('display_name')
            if (
                not isinstance(display_name, str)
                or not display_name.strip()
                or len(display_name.strip()) > 80
                or any(ord(character) < 32 for character in display_name)
            ):
                return jsonify({'message': 'Display name must be 1 to 80 characters'}), 400
            display_name = display_name.strip()
            name_key = display_name.casefold()
            if name_key == 'random':
                return jsonify({'message': 'Random is reserved and is not a catalogue position'}), 400
            if request.method == 'PUT':
                position_id = data.get('position_id')
                if not isinstance(position_id, str) or not ObjectId.is_valid(position_id):
                    return jsonify({'message': 'Choose a valid running-meme position'}), 400
                position_oid = ObjectId(position_id)
                item = colrunningmemes.find_one({'_id': position_oid})
                if not item:
                    return jsonify({'message': 'Running-meme position was not found'}), 404
                if any(
                    existing.get('_id') != position_oid
                    for existing in colrunningmemes.find({'name_key': name_key})
                ):
                    return jsonify({'message': 'A running-meme position with this name already exists'}), 409
                try:
                    colrunningmemes.update_one(
                        {'_id': position_oid},
                        {'$set': {
                            'display_name': display_name,
                            'name_key': name_key,
                            'updated_at': datetime.now(timezone.utc),
                        }},
                    )
                except DuplicateKeyError:
                    return jsonify({'message': 'A running-meme position with this name already exists'}), 409
                updated_item = colrunningmemes.find_one({'_id': position_oid})
                if socketio:
                    socketio.emit('asset_catalog_changed', {'asset_type': 'running_meme'})
                emit_chat_activity(socketio, f'Updated running meme: {display_name}.')
                return jsonify({'item': serialize_running_meme_item(updated_item, pricing)})

            asset_id = data.get('asset_id')
            if not isinstance(asset_id, str) or not re.fullmatch(r'[0-9a-fA-F]{24}', asset_id):
                return jsonify({'message': 'Choose an uploaded running-meme asset'}), 400
            asset = colrunningmemeassets.find_one({'_id': ObjectId(asset_id)})
            if not asset:
                return jsonify({'message': 'Uploaded running-meme asset was not found'}), 404
            filename = asset.get('filename')
            asset_path = running_meme_asset_path(filename)
            if not os.path.isfile(asset_path):
                return jsonify({'message': 'Uploaded running-meme asset is missing'}), 409
            duplicate_name = colrunningmemes.find_one({'name_key': name_key})
            if duplicate_name:
                if duplicate_name and duplicate_name.get('asset_id') == asset['_id']:
                    return jsonify({
                        'item': serialize_running_meme_item(duplicate_name, pricing),
                        'duplicate': True,
                    }), 200
                return jsonify({'message': 'A running-meme position with this name already exists'}), 409
            if colrunningmemes.find_one({'asset_id': asset['_id']}):
                return jsonify({'message': 'This uploaded asset already has a running-meme position'}), 409

            item_id = ObjectId()
            prices = resolve_running_meme_prices({'_id': item_id}, pricing)
            item = {
                '_id': item_id,
                'display_name': display_name,
                'name_key': name_key,
                'asset_id': asset['_id'],
                'filename': filename,
                'purchase_price': prices['purchase_price'],
                'use_price': prices['use_price'],
                'created_at': datetime.now(timezone.utc),
                'updated_at': datetime.now(timezone.utc),
            }
            colrunningmemes.insert_one(item)
            if socketio:
                socketio.emit('asset_catalog_changed', {'asset_type': 'running_meme'})
            emit_chat_activity(socketio, f'Added running meme: {display_name}.')
            return jsonify({'item': serialize_running_meme_item(item, pricing)}), 201
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except DuplicateKeyError:
            if request.method == 'POST' and 'asset' in locals():
                duplicate_item = colrunningmemes.find_one({
                    'asset_id': asset['_id'],
                })
                if duplicate_item and duplicate_item.get('name_key') == name_key:
                    return jsonify({
                        'item': serialize_running_meme_item(duplicate_item, pricing),
                        'duplicate': True,
                    }), 200
            return jsonify({'message': 'A running-meme position with this name or asset already exists'}), 409
        except Exception:
            logger.exception('Could not administer running-meme positions')
            return jsonify({'message': 'Running-meme position could not be saved'}), 503

    @app.route('/admin/running-memes/<position_id>', methods=['DELETE'])
    @require_login
    def admin_remove_running_meme(position_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if not ObjectId.is_valid(position_id):
            return jsonify({'message': 'Running-meme position was not found'}), 404

        position_oid = ObjectId(position_id)
        position = colrunningmemes.find_one({'_id': position_oid})
        if not position:
            return jsonify({'message': 'Running-meme position was not found'}), 404

        asset_id = position.get('asset_id')
        asset = (
            colrunningmemeassets.find_one({'_id': asset_id})
            if isinstance(asset_id, ObjectId)
            else None
        )
        filename = asset.get('filename') if asset else position.get('filename')
        other_positions = (
            [
                item for item in colrunningmemes.find({'asset_id': asset_id})
                if item.get('_id') != position_oid
            ]
            if isinstance(asset_id, ObjectId)
            else []
        )
        other_assets = (
            [
                item for item in colrunningmemeassets.find({'filename': filename})
                if not asset or item.get('_id') != asset.get('_id')
            ]
            if isinstance(filename, str)
            else []
        )
        remove_file = not other_positions and not other_assets
        file_path = None
        staged_path = None
        if remove_file and filename:
            try:
                file_path = running_meme_asset_path(filename)
            except ValueError:
                logger.exception('Stored running-meme asset metadata is invalid for position %s', position_id)
                return jsonify({'message': 'Stored running-meme asset metadata is invalid'}), 503
            candidate_path = os.path.join(RUNNING_MEME_DIR, filename)
            if os.path.islink(candidate_path):
                return jsonify({'message': 'Stored running-meme asset metadata is invalid'}), 503

        try:
            pricing = load_point_pricing()
            updated_pricing = copy.deepcopy(pricing)
            position_key = str(position_oid)
            updated_pricing['catalog']['running_meme']['purchase_items'].pop(position_key, None)
            updated_pricing['catalog']['running_meme']['use_items'].pop(position_key, None)
            normalized_pricing = validate_point_pricing(updated_pricing)

            if file_path and os.path.isfile(file_path):
                staged_path = os.path.join(
                    RUNNING_MEME_DIR,
                    f'.ats-remove-{uuid.uuid4().hex}',
                )
                os.replace(file_path, staged_path)

            pricing_updated = False
            position_deleted = False
            asset_deleted = False
            try:
                colpricing.update_one(
                    {'_id': POINT_PRICING_ID},
                    {'$set': {
                        'schema_version': 1,
                        'pricing': normalized_pricing,
                        'updated_at': datetime.now(timezone.utc),
                    }},
                    upsert=True,
                )
                pricing_updated = True
                position_result = colrunningmemes.delete_one({'_id': position_oid})
                if not position_result.deleted_count:
                    raise RuntimeError('Running-meme position could not be removed')
                position_deleted = True
                if asset and remove_file:
                    asset_result = colrunningmemeassets.delete_one({'_id': asset['_id']})
                    asset_deleted = bool(asset_result.deleted_count)
                if staged_path and os.path.exists(staged_path):
                    os.remove(staged_path)
                staged_path = None
            except Exception:
                if asset_deleted:
                    colrunningmemeassets.insert_one(asset)
                if position_deleted:
                    colrunningmemes.insert_one(position)
                if pricing_updated:
                    colpricing.update_one(
                        {'_id': POINT_PRICING_ID},
                        {'$set': {
                            'schema_version': 1,
                            'pricing': pricing,
                            'updated_at': datetime.now(timezone.utc),
                        }},
                        upsert=True,
                    )
                if staged_path and os.path.exists(staged_path) and file_path:
                    os.replace(staged_path, file_path)
                raise
        except Exception:
            logger.exception('Could not remove running-meme position %s', position_id)
            return jsonify({'message': 'Running-meme position could not be removed'}), 503

        if socketio:
            socketio.emit('usage_costs_changed')
            socketio.emit('asset_catalog_changed', {'asset_type': 'running_meme'})
        emit_chat_activity(
            socketio,
            f"Removed running meme: {position.get('display_name', position_id)}.",
        )
        return jsonify({'status': 'ok', 'pricing': normalized_pricing})

    @app.route('/running-memes/catalog')
    @require_login
    def running_meme_catalog():
        account = get_session_user()
        if not account:
            return jsonify({'message': 'Login required'}), 401
        try:
            pricing = load_point_pricing()
            items = []
            for item in sorted(
                colrunningmemes.find({}),
                key=lambda item: (
                    natural_sort_key(item.get('display_name', '')),
                    str(item.get('display_name') or ''),
                ),
            ):
                entry = serialize_running_meme_item(item, pricing, account)
                entry['owned'] = colassetownership.find_one({
                    'user_id': account['_id'],
                    'asset_type': 'running_meme',
                    'asset_id': item['_id'],
                }) is not None
                items.append(entry)
            random_prices = resolve_random_running_meme_prices(pricing, account)
            return jsonify({
                'items': items,
                'random': {
                    'id': 'random',
                    'purchasable': False,
                    **random_prices,
                },
            })
        except Exception:
            logger.exception('Could not load running-meme catalog')
            return jsonify({'message': 'Running-meme catalog could not be loaded'}), 503

    @app.route('/running-memes/list')
    @require_login
    def running_meme_list():
        account = get_session_user()
        if not account:
            return jsonify({'message': 'Login required'}), 401
        try:
            pricing = load_point_pricing()
            items, random_item = list_usable_running_meme_items(account, pricing)
            return jsonify({
                'items': items,
                'random': random_item,
                'random_favorite': random_favorite_running_meme(items, pricing, account),
            })
        except Exception:
            logger.exception(
                'Could not load usable running memes for account %s',
                account.get('_id'),
            )
            return jsonify({'message': 'Usable running memes could not be loaded'}), 503

    @app.route('/admin/themes', methods=['GET', 'POST'])
    @require_login
    def adminthemes():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        try:
            pricing = load_point_pricing()
            if request.method == 'GET':
                themes = []
                for theme in colthemes.find({}).sort('name', 1):
                    item = serialize_asset(theme, 'theme', pricing)
                    item['price_overridden'] = (
                        str(theme['_id']) in pricing['catalog']['theme']['items']
                    )
                    themes.append(item)
                return jsonify({'themes': themes})

            if (
                request.content_length
                and request.content_length > MAX_THEME_BACKGROUND_REQUEST_BYTES
            ):
                return jsonify({'message': 'Theme backgrounds must be no larger than 50 MB'}), 413
            data = request.form
            name = data.get('name', '').strip()
            if not name or len(name) > 80 or any(ord(character) < 32 for character in name):
                raise ValueError('Theme name must be 1 to 80 characters')
            name_key = name.casefold()
            primary_color = normalize_theme_color(data.get('primary_color'), 'Background color')
            panel_color = normalize_theme_color(data.get('panel_color', '#171717'), 'Panel color')
            accent_color = normalize_theme_color(data.get('accent_color'), 'Accent color')
            upload = request.files.get('background')
            source_url = data.get('background_url', '').strip()
            if upload and source_url:
                raise ValueError('Choose a background file or enter a URL, not both')
            if source_url:
                upload = fetch_admin_asset_url(
                    source_url,
                    'emoji',
                    maximum_bytes=MAX_THEME_BACKGROUND_BYTES,
                )

            background_opacity = 0.0
            temporary_path = None
            destination = None
            background_name = None
            if upload:
                try:
                    background_opacity = float(data.get('background_opacity', ''))
                except (TypeError, ValueError) as error:
                    raise ValueError('Background opacity must be between 0 and 1') from error
                if not math.isfinite(background_opacity) or not 0 <= background_opacity <= 1:
                    raise ValueError('Background opacity must be between 0 and 1')

            price_override = parse_asset_price(data.get('price'))
            theme_id = ObjectId()
            if upload:
                background_directory = os.path.join(PUBLIC_DIR, 'img', 'theme')
                temporary_path, extension = validate_uploaded_asset(
                    upload,
                    'emoji',
                    background_directory,
                    maximum=8192,
                    max_file_size=MAX_THEME_BACKGROUND_BYTES,
                    max_file_size_message='Theme backgrounds must be no larger than 50 MB',
                    dimension_label='Theme background',
                )
                if extension not in {'jpg', 'png'}:
                    raise ValueError('Theme backgrounds must be JPG, JPEG, or PNG images')
                background_name = f'{normalize_asset_name(name)}.{extension}'
                destination = os.path.join(background_directory, background_name)
                with theme_background_lock:
                    if theme_background_name_in_use(background_name):
                        return jsonify({'message': 'A background with this normalized theme name already exists'}), 409
                    try:
                        os.link(temporary_path, destination)
                    except FileExistsError:
                        return jsonify({'message': 'A background with this normalized theme name already exists'}), 409

            theme = {
                '_id': theme_id,
                'name': name,
                'name_key': name_key,
                'price': (
                    price_override
                    if price_override is not None
                    else pricing['catalog']['theme']['default']
                ),
                'price_overridden': price_override is not None,
                'primary_color': primary_color,
                'panel_color': panel_color,
                'accent_color': accent_color,
                'background_image_exists': background_name is not None,
                'background_opacity': background_opacity,
                'background_image_name': background_name,
                'is_standard': False,
                'created_at': datetime.now(timezone.utc),
            }
            try:
                colthemes.insert_one(theme)
                if price_override is not None:
                    pricing['catalog']['theme']['items'][str(theme_id)] = price_override
                    normalized_pricing = validate_point_pricing(pricing)
                    colpricing.update_one(
                        {'_id': POINT_PRICING_ID},
                        {'$set': {
                            'schema_version': 1,
                            'pricing': normalized_pricing,
                            'updated_at': datetime.now(timezone.utc),
                        }},
                        upsert=True,
                    )
                    sync_theme_price_fields(normalized_pricing)
            except DuplicateKeyError:
                colthemes.delete_one({'_id': theme_id})
                if destination and os.path.exists(destination):
                    os.remove(destination)
                return jsonify({'message': 'A theme with this name already exists'}), 409
            except Exception:
                colthemes.delete_one({'_id': theme_id})
                if destination and os.path.exists(destination):
                    os.remove(destination)
                raise

            if socketio:
                socketio.emit('usage_costs_changed')
                socketio.emit('asset_catalog_changed', {'asset_type': 'theme'})
            emit_chat_activity(socketio, f'Added theme: {name}.')
            return jsonify({
                'theme': serialize_asset(theme, 'theme', pricing),
                'price_overridden': price_override is not None,
            }), 201
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except Exception:
            logger.exception('Could not administer themes')
            return jsonify({'message': 'Theme could not be saved'}), 503
        finally:
            if request.method == 'POST' and 'temporary_path' in locals() and temporary_path:
                if os.path.exists(temporary_path):
                    os.remove(temporary_path)

    @app.route('/admin/themes/<theme_id>', methods=['PATCH', 'DELETE'])
    @require_login
    def admintheme(theme_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if not ObjectId.is_valid(theme_id):
            return jsonify({'message': 'Theme not found'}), 404

        theme_oid = ObjectId(theme_id)
        existing = colthemes.find_one({'_id': theme_oid})
        if not existing:
            return jsonify({'message': 'Theme not found'}), 404

        if request.method == 'DELETE':
            if existing.get('is_standard') is True:
                return jsonify({'message': 'The Streamerling theme cannot be removed'}), 400
            try:
                pricing = load_point_pricing()
                original_pricing = copy.deepcopy(pricing)
                pricing['catalog']['theme']['items'].pop(str(theme_oid), None)
                normalized_pricing = validate_point_pricing(pricing)
                background_name = existing.get('background_image_name')
                if background_name and os.path.basename(background_name) != background_name:
                    return jsonify({'message': 'Stored theme background metadata is invalid'}), 503
                background_path = (
                    os.path.join(PUBLIC_DIR, 'img', 'theme', background_name)
                    if background_name
                    else None
                )
                staged_path = None
                if background_path and os.path.isfile(background_path):
                    staged_path = os.path.join(
                        os.path.dirname(background_path),
                        f'.ats-remove-{uuid.uuid4().hex}',
                    )
                    os.replace(background_path, staged_path)

                try:
                    colpricing.update_one(
                        {'_id': POINT_PRICING_ID},
                        {'$set': {
                            'schema_version': 1,
                            'pricing': normalized_pricing,
                            'updated_at': datetime.now(timezone.utc),
                        }},
                        upsert=True,
                    )
                    deleted = colthemes.delete_one({'_id': theme_oid})
                    if not getattr(deleted, 'deleted_count', 1):
                        raise RuntimeError('Theme could not be removed')
                except Exception:
                    colthemes.update_one(
                        {'_id': theme_oid},
                        {'$set': {key: value for key, value in existing.items() if key != '_id'}},
                        upsert=True,
                    )
                    colpricing.update_one(
                        {'_id': POINT_PRICING_ID},
                        {'$set': {
                            'schema_version': 1,
                            'pricing': original_pricing,
                            'updated_at': datetime.now(timezone.utc),
                        }},
                        upsert=True,
                    )
                    if staged_path and os.path.exists(staged_path):
                        os.replace(staged_path, background_path)
                    raise

                colassetownership.delete_many({
                    'asset_type': 'theme',
                    'asset_id': theme_oid,
                })
                colusers.update_many(
                    {'theme_id': str(theme_oid)},
                    {'$set': {'theme_id': str(STANDARD_THEME_ID)}},
                )
                if staged_path and os.path.exists(staged_path):
                    try:
                        os.remove(staged_path)
                    except OSError:
                        logger.warning("Could not remove deleted theme background %s", staged_path)
                sync_theme_price_fields(normalized_pricing)
                if socketio:
                    socketio.emit('usage_costs_changed')
                    socketio.emit('asset_catalog_changed', {'asset_type': 'theme'})
                emit_chat_activity(socketio, f"Removed theme: {existing.get('name', theme_id)}.")
                return jsonify({'status': 'ok'})
            except Exception:
                logger.exception("Could not remove theme %s", theme_id)
                return jsonify({'message': 'Theme could not be removed'}), 503

        temporary_path = None
        destination = None
        committed = False
        old_background_path = None
        background_changed = False
        created_destination = False
        backup_path = None
        try:
            if (
                request.content_length
                and request.content_length > MAX_THEME_BACKGROUND_REQUEST_BYTES
            ):
                return jsonify({'message': 'Theme backgrounds must be no larger than 50 MB'}), 413
            data = request.form
            name = data.get('name', '').strip()
            if not name or len(name) > 80 or any(ord(character) < 32 for character in name):
                raise ValueError('Theme name must be 1 to 80 characters')
            name_key = name.casefold()
            if colthemes.find_one({'name_key': name_key, '_id': {'$ne': theme_oid}}):
                return jsonify({'message': 'A theme with this name already exists'}), 409

            primary_color = normalize_theme_color(data.get('primary_color'), 'Background color')
            panel_color = normalize_theme_color(
                data.get('panel_color', existing.get('panel_color', '#171717')),
                'Panel color',
            )
            accent_color = normalize_theme_color(data.get('accent_color'), 'Accent color')
            upload = request.files.get('background')
            source_url = data.get('background_url', '').strip()
            remove_background = data.get('remove_background') == 'true'
            if upload and source_url:
                raise ValueError('Choose a background file or URL')
            if remove_background and (upload or source_url):
                raise ValueError('Choose a new background or remove the current one')
            if source_url:
                upload = fetch_admin_asset_url(
                    source_url,
                    'emoji',
                    maximum_bytes=MAX_THEME_BACKGROUND_BYTES,
                )

            background_name = existing.get('background_image_name')
            background_exists = existing.get('background_image_exists') is True
            opacity = existing.get('background_opacity', 0.0)
            old_name = existing.get('background_image_name')
            if old_name and os.path.basename(old_name) != old_name:
                raise ValueError('Stored theme background metadata is invalid')
            if old_name:
                old_background_path = os.path.join(PUBLIC_DIR, 'img', 'theme', old_name)

            if upload:
                background_changed = True
                try:
                    opacity = float(data.get('background_opacity', ''))
                except (TypeError, ValueError) as error:
                    raise ValueError('Background opacity must be between 0 and 1') from error
                if not math.isfinite(opacity) or not 0 <= opacity <= 1:
                    raise ValueError('Background opacity must be between 0 and 1')
                background_directory = os.path.join(PUBLIC_DIR, 'img', 'theme')
                temporary_path, extension = validate_uploaded_asset(
                    upload,
                    'emoji',
                    background_directory,
                    maximum=8192,
                    max_file_size=MAX_THEME_BACKGROUND_BYTES,
                    max_file_size_message='Theme backgrounds must be no larger than 50 MB',
                    dimension_label='Theme background',
                )
                if extension not in {'jpg', 'png'}:
                    raise ValueError('Theme backgrounds must be JPG, JPEG, or PNG images')
                background_name = f'{normalize_asset_name(name)}.{extension}'
                destination = os.path.join(background_directory, background_name)
                with theme_background_lock:
                    if theme_background_name_in_use(
                        background_name,
                        exclude_theme_id=theme_oid,
                        exclude_filename=old_name,
                    ):
                        return jsonify({'message': 'A background with this normalized theme name already exists'}), 409
                    if destination == old_background_path and os.path.isfile(old_background_path):
                        backup_path = os.path.join(
                            background_directory,
                            f'.ats-theme-backup-{uuid.uuid4().hex}',
                        )
                        os.link(old_background_path, backup_path)
                        os.replace(temporary_path, destination)
                        temporary_path = None
                    else:
                        if os.path.exists(destination):
                            return jsonify({'message': 'A background with this normalized theme name already exists'}), 409
                        os.link(temporary_path, destination)
                        created_destination = True
                background_exists = True
            elif remove_background:
                background_changed = True
                background_name = None
                background_exists = False
                opacity = 0.0
            elif background_exists and 'background_opacity' in data:
                try:
                    opacity = float(data['background_opacity'])
                except (TypeError, ValueError) as error:
                    raise ValueError('Background opacity must be between 0 and 1') from error
                if not math.isfinite(opacity) or not 0 <= opacity <= 1:
                    raise ValueError('Background opacity must be between 0 and 1')

            if (
                background_exists
                and old_name
                and not upload
                and not remove_background
                and os.path.isfile(old_background_path)
            ):
                extension = os.path.splitext(old_name)[1].lower().lstrip('.')
                if extension not in {'jpg', 'jpeg', 'png'}:
                    raise ValueError('Stored theme background extension is invalid')
                normalized_name = f'{normalize_asset_name(name)}.{extension}'
                if normalized_name != old_name:
                    background_directory = os.path.join(PUBLIC_DIR, 'img', 'theme')
                    destination = os.path.join(background_directory, normalized_name)
                    with theme_background_lock:
                        if theme_background_name_in_use(
                            normalized_name,
                            exclude_theme_id=theme_oid,
                            exclude_filename=old_name,
                        ):
                            return jsonify({'message': 'A background with this normalized theme name already exists'}), 409
                        if os.path.exists(destination):
                            return jsonify({'message': 'A background with this normalized theme name already exists'}), 409
                        os.link(old_background_path, destination)
                        created_destination = True
                    background_name = normalized_name
                    background_changed = True

            pricing = load_point_pricing()
            original_pricing = copy.deepcopy(pricing)
            price_override = parse_asset_price(data.get('price'))
            theme_prices = pricing['catalog']['theme']['items']
            if existing.get('is_standard') is True:
                theme_prices.pop(str(theme_oid), None)
                price = 0
                price_overridden = False
            else:
                if price_override is None:
                    theme_prices.pop(str(theme_oid), None)
                    price = pricing['catalog']['theme']['default']
                    price_overridden = False
                else:
                    theme_prices[str(theme_oid)] = price_override
                    price = price_override
                    price_overridden = True
            normalized_pricing = validate_point_pricing(pricing)
            updated_theme = {
                **existing,
                'name': name,
                'name_key': name_key,
                'price': price,
                'price_overridden': price_overridden,
                'primary_color': primary_color,
                'panel_color': panel_color,
                'accent_color': accent_color,
                'background_image_exists': background_exists,
                'background_opacity': opacity,
                'background_image_name': background_name,
                'updated_at': datetime.now(timezone.utc),
            }
            try:
                colthemes.update_one(
                    {'_id': theme_oid},
                    {'$set': {key: value for key, value in updated_theme.items() if key != '_id'}},
                )
                colpricing.update_one(
                    {'_id': POINT_PRICING_ID},
                    {'$set': {
                        'schema_version': 1,
                        'pricing': normalized_pricing,
                        'updated_at': datetime.now(timezone.utc),
                    }},
                    upsert=True,
                )
                sync_theme_price_fields(normalized_pricing)
            except DuplicateKeyError:
                return jsonify({'message': 'A theme with this name already exists'}), 409
            except Exception:
                colthemes.update_one(
                    {'_id': theme_oid},
                    {'$set': {key: value for key, value in existing.items() if key != '_id'}},
                )
                colpricing.update_one(
                    {'_id': POINT_PRICING_ID},
                    {'$set': {
                        'schema_version': 1,
                        'pricing': original_pricing,
                        'updated_at': datetime.now(timezone.utc),
                    }},
                    upsert=True,
                )
                raise

            committed = True
            if background_changed and old_background_path and os.path.isfile(old_background_path):
                if old_background_path != destination:
                    try:
                        os.remove(old_background_path)
                    except OSError:
                        logger.warning("Could not remove replaced theme background %s", old_background_path)
            if backup_path and os.path.exists(backup_path):
                try:
                    os.remove(backup_path)
                except OSError:
                    logger.warning("Could not remove replaced theme background backup %s", backup_path)
            if socketio:
                socketio.emit('usage_costs_changed')
                socketio.emit('asset_catalog_changed', {'asset_type': 'theme'})
            updated_theme['price'] = price
            emit_chat_activity(socketio, f"Updated theme: {name}.")
            return jsonify({
                'theme': serialize_asset(updated_theme, 'theme', normalized_pricing),
                'price_overridden': price_overridden,
            })
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except Exception:
            logger.exception("Could not update theme %s", theme_id)
            return jsonify({'message': 'Theme could not be updated'}), 503
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)
            if not committed and created_destination and destination and os.path.exists(destination):
                os.remove(destination)
            if not committed and backup_path and os.path.exists(backup_path) and old_background_path:
                os.replace(backup_path, old_background_path)

    @app.route('/admin/badges', methods=['GET', 'POST'])
    @require_login
    def adminbadges():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if request.method == 'GET':
            return jsonify({
                'badges': [
                    serialize_badge(badge)
                    for badge in colbadges.find({}).sort('name', 1)
                ],
            })

        if request.content_length and request.content_length > 17 * 1024 * 1024:
            return jsonify({'message': 'Upload is too large'}), 413
        temporary_path = None
        destination = None
        created_destination = False
        try:
            data = request.form
            upload = request.files.get('file')
            source_url = data.get('source_url')
            if upload and source_url:
                raise ValueError('Choose a file or enter a URL, not both')
            if source_url:
                upload = fetch_admin_asset_url(source_url, 'emoji')
            display_name = data.get('name', '').strip()
            if not display_name or len(display_name) > 120:
                raise ValueError('Badge name must be 1 to 120 characters')
            name_key = normalize_asset_name(display_name)
            if colbadges.find_one({'name_key': name_key}):
                return jsonify({'message': 'A badge with this name already exists'}), 409
            temporary_path, extension = validate_uploaded_asset(
                upload,
                'emoji',
                BADGEDIR,
                maximum=2048,
                dimension_label='Badge',
            )
            filename = f'{name_key}.{extension}'
            destination = os.path.join(BADGEDIR, filename)
            try:
                os.link(temporary_path, destination)
                created_destination = True
            except FileExistsError:
                return jsonify({'message': 'A badge file with this normalized name already exists'}), 409
            badge = {
                '_id': ObjectId(),
                'name': display_name,
                'name_key': name_key,
                'file': filename,
                'created_at': datetime.now(timezone.utc),
            }
            colbadges.insert_one(badge)
            if socketio:
                socketio.emit('badge_catalog_changed')
            emit_chat_activity(socketio, f'Added badge: {display_name}.')
            return jsonify({'badge': serialize_badge(badge)}), 201
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except DuplicateKeyError:
            return jsonify({'message': 'A badge with this name or file already exists'}), 409
        except Exception:
            logger.exception('Could not administer badges')
            return jsonify({'message': 'Badge could not be saved'}), 503
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)
            if created_destination and destination and not colbadges.find_one({'file': os.path.basename(destination)}):
                if os.path.exists(destination):
                    os.remove(destination)

    @app.route('/admin/badges/<badge_id>', methods=['PATCH', 'DELETE'])
    @require_login
    def adminbadge(badge_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if not ObjectId.is_valid(badge_id):
            return jsonify({'message': 'Badge not found'}), 404
        badge_oid = ObjectId(badge_id)
        badge = colbadges.find_one({'_id': badge_oid})
        if not badge:
            return jsonify({'message': 'Badge not found'}), 404
        filename = badge.get('file')
        if not isinstance(filename, str) or os.path.basename(filename) != filename:
            return jsonify({'message': 'Stored badge metadata is invalid'}), 503
        old_path = os.path.join(BADGEDIR, filename)

        if request.method == 'DELETE':
            affected_usernames = [
                user.get('username')
                for user in colusers.find({'badges': badge_oid}, {'username': 1})
                if isinstance(user.get('username'), str)
            ]
            colbadges.delete_one({'_id': badge_oid})
            colusers.update_many(
                {'badges': badge_oid},
                {'$pull': {'badges': badge_oid}},
            )
            colusers.update_many(
                {'visible_badge_id': str(badge_oid)},
                {'$unset': {'visible_badge_id': ''}},
            )
            if os.path.exists(old_path):
                os.remove(old_path)
            if socketio:
                socketio.emit('badge_catalog_changed')
                socketio.emit('badge_data_changed', {'usernames': affected_usernames})
                socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
            emit_chat_activity(socketio, f"Removed badge: {badge.get('name', 'badge')}.")
            return jsonify({'status': 'ok'})

        data = request.form if request.mimetype == 'multipart/form-data' else (request.get_json(silent=True) or {})
        display_name = data.get('name', badge.get('name'))
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 120:
            return jsonify({'message': 'Badge name must be 1 to 120 characters'}), 400
        display_name = display_name.strip()
        try:
            name_key = normalize_asset_name(display_name)
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        duplicate = colbadges.find_one({'name_key': name_key})
        if duplicate and duplicate.get('_id') != badge_oid:
            return jsonify({'message': 'A badge with this name already exists'}), 409

        temporary_path = None
        destination = None
        backup_path = None
        created_destination = False
        committed = False
        try:
            upload = request.files.get('file')
            source_url = data.get('source_url')
            if upload and source_url:
                raise ValueError('Choose a file or enter a URL, not both')
            if source_url:
                upload = fetch_admin_asset_url(source_url, 'emoji')
            extension = os.path.splitext(filename)[1].lower().lstrip('.')
            if extension not in {'jpg', 'png', 'gif'}:
                raise ValueError('Stored badge image type is invalid')
            if upload:
                temporary_path, extension = validate_uploaded_asset(
                    upload,
                    'emoji',
                    BADGEDIR,
                    maximum=2048,
                    dimension_label='Badge',
                )
            new_filename = f'{name_key}.{extension}'
            destination = os.path.join(BADGEDIR, new_filename)
            if destination != old_path:
                if os.path.exists(destination):
                    return jsonify({'message': 'A badge file with this normalized name already exists'}), 409
                if temporary_path:
                    os.link(temporary_path, destination)
                else:
                    os.link(old_path, destination)
                created_destination = True
            elif temporary_path:
                backup_path = os.path.join(BADGEDIR, f'.ats-badge-backup-{uuid.uuid4().hex}')
                os.replace(old_path, backup_path)
                os.link(temporary_path, destination)
                created_destination = True

            update = colbadges.update_one(
                {'_id': badge_oid},
                {'$set': {'name': display_name, 'name_key': name_key, 'file': new_filename}},
            )
            if update.matched_count != 1:
                raise RuntimeError('Badge no longer exists')
            committed = True
            if destination != old_path and os.path.exists(old_path):
                os.remove(old_path)
            if backup_path and os.path.exists(backup_path):
                os.remove(backup_path)
            if socketio:
                socketio.emit('badge_catalog_changed')
                affected_usernames = [
                    user.get('username')
                    for user in colusers.find({'badges': badge_oid}, {'username': 1})
                    if isinstance(user.get('username'), str)
                ]
                socketio.emit('badge_data_changed', {'usernames': affected_usernames})
                socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
            emit_chat_activity(socketio, f'Updated badge: {display_name}.')
            return jsonify({'badge': serialize_badge({
                **badge,
                'name': display_name,
                'name_key': name_key,
                'file': new_filename,
            })})
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except DuplicateKeyError:
            return jsonify({'message': 'A badge with this name or file already exists'}), 409
        except Exception:
            logger.exception('Could not update badge %s', badge_id)
            return jsonify({'message': 'Badge could not be updated'}), 503
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)
            if not committed:
                if created_destination and destination and os.path.exists(destination):
                    os.remove(destination)
                if backup_path and os.path.exists(backup_path):
                    os.replace(backup_path, old_path)
            elif backup_path and os.path.exists(backup_path):
                os.remove(backup_path)

    @app.route('/admin/badges/<badge_id>/grant-online', methods=['POST'])
    @require_login
    def admingrantbadgeonline(badge_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if not ObjectId.is_valid(badge_id):
            return jsonify({'message': 'Badge not found'}), 404
        badge = colbadges.find_one({'_id': ObjectId(badge_id)})
        if not badge:
            return jsonify({'message': 'Badge not found'}), 404
        usernames = list(onlineusers)
        if usernames:
            result = colusers.update_many(
                {'username': {'$in': usernames}},
                {'$addToSet': {'badges': badge['_id']}},
            )
            granted_count = result.modified_count
            if granted_count:
                if socketio:
                    socketio.emit('badge_data_changed', {'usernames': usernames})
                emit_chat_activity(socketio, f"Granted badge {badge.get('name', '')} to all online users.")
        else:
            granted_count = 0
        return jsonify({'granted_count': granted_count})

    @app.route('/admin/assets/<asset_type>', methods=['GET', 'POST'])
    @require_login
    def adminassets(asset_type):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if asset_type not in {'sound', 'emoji'}:
            return jsonify({'message': 'Unsupported asset type'}), 404
        collection = asset_collection(asset_type)
        try:
            pricing = load_point_pricing()
            if request.method == 'GET':
                assets = []
                for asset in sorted(
                    collection.find({}),
                    key=lambda asset: (
                        natural_sort_key(asset.get('name', '')),
                        str(asset.get('name') or ''),
                    ),
                ):
                    item = serialize_asset(asset, asset_type, pricing)
                    item['default_price'] = pricing['catalog'][asset_type]['default']
                    item['price_exception'] = catalog_asset_exception_value(
                        asset_type,
                        asset,
                        pricing,
                    )
                    if asset_type == 'sound':
                        item['play_default_price'] = pricing['catalog']['sound']['play_default']
                        item['play_price_exception'] = catalog_asset_exception_value(
                            'sound',
                            asset,
                            pricing,
                            'play_items',
                        )
                    assets.append(item)
                return jsonify({
                    'assets': assets,
                    'default_price': pricing['catalog'][asset_type]['default'],
                })

            if request.content_length and request.content_length > 17 * 1024 * 1024:
                return jsonify({'message': 'Upload is too large'}), 413
            upload = request.files.get('file')
            data = request.get_json(silent=True) if request.is_json else request.form
            data = data if isinstance(data, dict) or hasattr(data, 'get') else {}
            source_url = data.get('source_url')
            if upload and source_url:
                raise ValueError('Choose a file or enter a URL, not both')
            if source_url:
                upload = fetch_admin_asset_url(source_url, asset_type)
            raw_name = data.get('display_name') if asset_type == 'sound' else data.get('name')
            name = normalize_asset_name(raw_name)
            display_name = raw_name.strip() if isinstance(raw_name, str) else ''
            if asset_type == 'sound' and (not display_name or len(display_name) > 120):
                raise ValueError('Sound display name must be 1 to 120 characters')
            loudness = 1.0
            if asset_type == 'sound':
                try:
                    raw_loudness = data.get('loudness', '')
                    if isinstance(raw_loudness, str):
                        raw_loudness = raw_loudness.strip() or '1'
                    loudness = float(raw_loudness or 1)
                except (TypeError, ValueError) as error:
                    raise ValueError('Loudness must be a number from 0 to 2') from error
                if not 0 <= loudness <= 2:
                    raise ValueError('Loudness must be a number from 0 to 2')
            price = parse_asset_price(data.get('price'))
            if collection.find_one({'name': name}):
                return jsonify({'message': 'An asset with this name already exists'}), 409

            directory = SOUNDDIR if asset_type == 'sound' else EMOJIDIR
            temp_path, extension = validate_uploaded_asset(
                upload,
                asset_type,
                directory,
                upload_limit(pricing, asset_type, True),
            )
            filename = f'{name}.{extension}'
            destination = os.path.join(directory, filename)
            try:
                os.link(temp_path, destination)
            except FileExistsError:
                return jsonify({'message': 'A file with this normalized name already exists'}), 409

            document = {
                '_id': ObjectId(),
                'name': name,
                'pricing_name': name,
                'file': filename,
                'created_at': datetime.now(timezone.utc),
            }
            if asset_type == 'sound':
                document.update({'display_name': display_name, 'loudness': loudness})
            try:
                collection.insert_one(document)
                price_key = filename if asset_type == 'sound' else name
                save_catalog_price_exception(asset_type, price_key, price_key, price)
            except Exception:
                collection.delete_one({'_id': document['_id']})
                if os.path.exists(destination):
                    os.remove(destination)
                raise
            if socketio:
                socketio.emit('usage_costs_changed')
                socketio.emit('asset_catalog_changed', {'asset_type': asset_type})
            label = document.get('display_name') or document.get('name')
            emit_chat_activity(socketio, f"Added {asset_type}: {label}.")
            return jsonify({'asset': serialize_asset(document, asset_type, load_point_pricing())}), 201
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        except Exception:
            logger.exception('Could not administer %s assets', asset_type)
            return jsonify({'message': 'Asset could not be saved'}), 503
        finally:
            if request.method == 'POST' and 'temp_path' in locals() and os.path.exists(temp_path):
                os.remove(temp_path)

    @app.route('/admin/assets/<asset_type>/<asset_id>', methods=['PATCH', 'DELETE'])
    @require_login
    def adminasset(asset_type, asset_id):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        if asset_type not in {'sound', 'emoji'} or not ObjectId.is_valid(asset_id):
            return jsonify({'message': 'Asset not found'}), 404
        collection = asset_collection(asset_type)
        asset_oid = ObjectId(asset_id)
        asset = collection.find_one({'_id': asset_oid})
        if not asset:
            return jsonify({'message': 'Asset not found'}), 404
        asset = copy.deepcopy(asset)
        old_name = asset.get('name')
        old_filename = asset.get('file')
        if (
            not isinstance(old_name, str)
            or not isinstance(old_filename, str)
            or os.path.basename(old_filename) != old_filename
        ):
            return jsonify({'message': 'Stored asset metadata is invalid'}), 503
        extension = os.path.splitext(old_filename)[1].lower()
        allowed_extensions = {'.mp3'} if asset_type == 'sound' else {'.jpg', '.png', '.gif'}
        if extension not in allowed_extensions:
            return jsonify({'message': 'Stored asset metadata is invalid'}), 503
        directory = SOUNDDIR if asset_type == 'sound' else EMOJIDIR
        old_path = os.path.join(directory, old_filename)
        staged_path = None
        new_path = None
        committed = False
        try:
            pricing = load_point_pricing()
            if request.method == 'DELETE':
                old_price_key = catalog_asset_exception_key(asset_type, asset, pricing)
                if old_price_key is None:
                    old_price_key = old_filename if asset_type == 'sound' else asset.get('pricing_name', old_name)
                old_play_price_key = (
                    catalog_asset_exception_key('sound', asset, pricing, 'play_items') or old_filename
                    if asset_type == 'sound'
                    else ASSET_PRICE_UNCHANGED
                )
                if os.path.exists(old_path):
                    staged_path = os.path.join(directory, f'.ats-remove-{uuid.uuid4().hex}')
                    os.replace(old_path, staged_path)
                result = collection.delete_one({'_id': asset_oid})
                if not getattr(result, 'deleted_count', 1):
                    if staged_path and os.path.exists(staged_path):
                        os.replace(staged_path, old_path)
                    return jsonify({'message': 'Asset could not be removed'}), 503
                try:
                    save_catalog_price_exception(
                        asset_type,
                        old_price_key,
                        old_price_key,
                        None,
                        None if asset_type == 'sound' else ASSET_PRICE_UNCHANGED,
                        old_play_price_key,
                        old_play_price_key,
                    )
                except Exception:
                    collection.insert_one(asset)
                    if staged_path and os.path.exists(staged_path):
                        os.replace(staged_path, old_path)
                    raise
                committed = True
                if staged_path and os.path.exists(staged_path):
                    try:
                        os.remove(staged_path)
                    except OSError:
                        logger.warning("Could not remove staged asset file %s", staged_path)
                if socketio:
                    socketio.emit('usage_costs_changed')
                    socketio.emit('asset_catalog_changed', {'asset_type': asset_type})
                if asset_type == 'emoji' and socketio:
                    socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
                label = asset.get('display_name') or asset.get('name')
                emit_chat_activity(socketio, f"Removed {asset_type}: {label}.")
                return jsonify({'status': 'ok'})

            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify({'message': 'Request body must be an object'}), 400
            updated = {}
            new_name = old_name
            if asset_type == 'sound':
                if 'display_name' in data:
                    display_name = data['display_name'].strip() if isinstance(data['display_name'], str) else ''
                    if not display_name or len(display_name) > 120:
                        raise ValueError('Sound display name must be 1 to 120 characters')
                    new_name = normalize_asset_name(display_name)
                    updated['display_name'] = display_name
                if 'loudness' in data:
                    loudness = data['loudness']
                    if isinstance(loudness, bool) or not isinstance(loudness, (int, float)) or not 0 <= loudness <= 2:
                        raise ValueError('Loudness must be a number from 0 to 2')
                    updated['loudness'] = float(loudness)
            elif 'name' in data:
                new_name = normalize_asset_name(data['name'])
            price = parse_asset_price(data['price']) if 'price' in data else ASSET_PRICE_UNCHANGED
            play_price = (
                parse_play_price(data.get('play_price'))
                if 'play_price' in data and asset_type == 'sound'
                else ASSET_PRICE_UNCHANGED
            )
            old_price_key = catalog_asset_exception_key(asset_type, asset, pricing)
            if old_price_key is None:
                old_price_key = old_filename if asset_type == 'sound' else asset.get('pricing_name', old_name)
            old_play_price_key = None
            if asset_type == 'sound':
                old_play_price_key = catalog_asset_exception_key(
                    'sound',
                    asset,
                    pricing,
                    'play_items',
                ) or old_filename
            new_filename = f'{new_name}{os.path.splitext(old_filename)[1].lower()}'
            if collection.find_one({'name': new_name, '_id': {'$ne': asset_oid}}):
                return jsonify({'message': 'An asset with this name already exists'}), 409
            if new_filename != old_filename:
                new_path = os.path.join(directory, new_filename)
                if os.path.exists(new_path):
                    return jsonify({'message': 'A file with this normalized name already exists'}), 409
                if not os.path.isfile(old_path):
                    return jsonify({'message': 'Asset file is missing'}), 503
                staged_path = os.path.join(directory, f'.ats-rename-{uuid.uuid4().hex}')
                os.replace(old_path, staged_path)
                os.link(staged_path, new_path)
                updated['file'] = new_filename
            updated.update({
                'name': new_name,
                'pricing_name': new_name,
                'updated_at': datetime.now(timezone.utc),
            })
            collection.update_one({'_id': asset_oid}, {'$set': updated})
            try:
                save_catalog_price_exception(
                    asset_type,
                    old_price_key,
                    new_filename if asset_type == 'sound' else new_name,
                    price,
                    play_price,
                    old_play_price_key,
                    new_filename if asset_type == 'sound' else new_name,
                )
            except Exception:
                collection.update_one(
                    {'_id': asset_oid},
                    {'$set': {key: value for key, value in asset.items() if key != '_id'}},
                )
                raise
            committed = True
            if staged_path and os.path.exists(staged_path):
                try:
                    os.remove(staged_path)
                except OSError:
                    logger.warning("Could not remove staged asset file %s", staged_path)
            if asset_type == 'emoji' and new_name != old_name:
                old_shortcode = f':{old_name}:'
                new_shortcode = f':{new_name}:'
                for message in colchat.find({'message': {'$regex': re.escape(old_shortcode)}}):
                    updated_message = message.get('message', '').replace(old_shortcode, new_shortcode)
                    literals = message.get('literal_emojis', [])
                    updated_literals = [new_name if value == old_name else value for value in literals]
                    colchat.update_one(
                        {'_id': message['_id']},
                        {'$set': {'message': updated_message, 'literal_emojis': updated_literals}},
                    )
                for message in lastmessages:
                    if old_shortcode in message.get('message', ''):
                        message['message'] = message['message'].replace(old_shortcode, new_shortcode)
                    message['literal_emojis'] = [
                        new_name if value == old_name else value
                        for value in message.get('literal_emojis', [])
                    ]
                if socketio:
                    socketio.emit('asset_catalog_changed', {'asset_type': asset_type})
                    socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
            if socketio:
                socketio.emit('usage_costs_changed')
            refreshed = collection.find_one({'_id': asset_oid})
            label = refreshed.get('display_name') or refreshed.get('name')
            emit_chat_activity(socketio, f"Updated {asset_type}: {label}.")
            return jsonify({'asset': serialize_asset(refreshed, asset_type, load_point_pricing())})
        except ValueError as error:
            if not committed and staged_path and os.path.exists(staged_path):
                if new_path and os.path.exists(new_path):
                    os.remove(new_path)
                if not os.path.exists(old_path):
                    os.replace(staged_path, old_path)
            return jsonify({'message': str(error)}), 400
        except Exception:
            logger.exception('Could not update %s asset %s', asset_type, asset_id)
            if not committed and staged_path and os.path.exists(staged_path):
                if new_path and os.path.exists(new_path):
                    os.remove(new_path)
                if not os.path.exists(old_path):
                    os.replace(staged_path, old_path)
            return jsonify({'message': 'Asset could not be updated'}), 503

    @app.route('/admin/logout', methods=['POST'])
    def adminlogout():
        session.clear()
        return jsonify({'status': 'ok'})

    @app.route('/account/profile')
    @require_login
    def accountprofile():
        user = get_session_user()
        if not user:
            return jsonify({'message': 'Login required'}), 401
        return jsonify({'user': serialize_user_profile(user)})

    @app.route('/account/profile/badge', methods=['PUT'])
    @require_login
    def accountprofilebadge():
        user = get_session_user()
        if not user:
            return jsonify({'message': 'Login required'}), 401
        data = request.get_json(silent=True) or {}
        badge_id = data.get('badge_id')
        if badge_id is None or badge_id == '':
            changed = colusers.update_one(
                {'_id': user['_id']},
                {'$unset': {'visible_badge_id': ''}},
            )
        else:
            if not isinstance(badge_id, str) or not ObjectId.is_valid(badge_id):
                return jsonify({'message': 'Select a badge you own'}), 400
            badge_oid = ObjectId(badge_id)
            owned_badges = user.get('badges', [])
            owned_ids = {str(item) for item in owned_badges} if isinstance(owned_badges, list) else set()
            if str(badge_oid) not in owned_ids or not colbadges.find_one({'_id': badge_oid}):
                return jsonify({'message': 'Select a badge you own'}), 403
            changed = colusers.update_one(
                {'_id': user['_id']},
                {'$set': {'visible_badge_id': str(badge_oid)}},
            )
            if changed.matched_count == 1:
                record_activity(colactivityevents, user['_id'], 'badge_equip', str(badge_oid))
        if changed.matched_count != 1:
            return jsonify({'message': 'Account could not be updated'}), 409
        updated_user = colusers.find_one({'_id': user['_id']})
        if socketio:
            socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
        return jsonify({'user': serialize_user_profile(updated_user)})

    @app.route('/account/recovery', methods=['POST'])
    @require_login
    def accountrecovery():
        user = get_session_user()
        if not user:
            return jsonify({'message': 'Login required'}), 401
        data = request.get_json(silent=True) or {}
        recovery_type = data.get('recovery_type')
        if recovery_type not in ('password', 'email'):
            return jsonify({'message': 'Select password or email recovery'}), 400
        if recovery_type == 'email' and not user.get('password_hash'):
            return jsonify({'message': 'Recover your password before requesting an email reset code'}), 409
        pending_expiry = user.get('password_reset_token_expires_at')
        if isinstance(pending_expiry, datetime) and pending_expiry.tzinfo is None:
            pending_expiry = pending_expiry.replace(tzinfo=timezone.utc)
        if (
            user.get('password_reset_token_hash')
            and user.get('password_reset_token_type', 'password') != recovery_type
            and isinstance(pending_expiry, datetime)
            and pending_expiry > datetime.now(timezone.utc)
        ):
            return jsonify({'message': 'Complete or wait for the current recovery code to expire'}), 409

        reset_token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + PASSWORD_RESET_TOKEN_TTL
        fields = {
            'password_reset_token_hash': generate_password_hash(reset_token),
            'password_reset_token_lookup': hashlib.sha256(reset_token.encode('utf-8')).hexdigest(),
            'password_reset_token_expires_at': expires_at,
            'password_reset_token_type': recovery_type,
            'password_reset_self_service': recovery_type == 'password',
        }
        changed = colusers.update_one(
            {'_id': user['_id']},
            {'$set': fields},
        )
        if changed.matched_count != 1:
            return jsonify({'message': 'Account could not be updated'}), 409
        return jsonify({
            'reset_token': reset_token,
            'reset_token_expires_at': expires_at.isoformat(),
        })

    @app.route('/admin/users/<username>')
    @require_login
    def admingetuser(username):
        session_user = get_session_user()
        is_self = bool(
            session_user
            and session_user.get('username', '').casefold() == username.casefold()
        )
        can_inspect_users = has_permission(session_user, 'inspect_users')
        if not can_inspect_users and not is_self:
            rank = get_user_rank(session_user).casefold() if session_user else ''
            if rank not in {'user', 'vip'}:
                return jsonify({'message': 'Moderator or admin login required'}), 403
        user = colusers.find_one({'username': username})
        if not user:
            matches = list(colusers.find({
                'username': re.compile(f'^{re.escape(username)}$', re.IGNORECASE),
            }).limit(2))
            if len(matches) > 1:
                return jsonify({'message': 'Multiple users match; enter the exact capitalization'}), 409
            user = matches[0] if matches else None
        if not user:
            return jsonify({'message': 'User not found'}), 404
        is_self = bool(session_user and session_user.get('_id') == user.get('_id'))
        if not can_inspect_users and not is_self:
            rank = get_user_rank(session_user).casefold() if session_user else ''
            if rank not in {'user', 'vip'}:
                return jsonify({'message': 'Moderator or admin login required'}), 403
        if not can_inspect_users and not is_self:
            public_user = serialize_user(user)
            return jsonify({
                'user': {
                    'username': public_user['username'],
                    'rank': public_user['rank'],
                    'rank_id': None,
                    'staff': None,
                    'rank_immutable': True,
                    'points': public_user['points'],
                    'chat_timeout_until': public_user['chat_timeout_until'],
                    'registered_at': None,
                    'message_count': public_user['message_count'],
                    'email': None,
                    'banned': public_user['banned'],
                    'badges': [],
                    'visible_badge_id': None,
                },
            })
        return jsonify({'user': serialize_user_profile(user)})

    @app.route('/admin/users/<username>/badges', methods=['POST', 'DELETE'])
    @require_login
    def admingrantbadge(username):
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True) or {}
        badge_id = data.get('badge_id')
        if not isinstance(badge_id, str) or not ObjectId.is_valid(badge_id):
            return jsonify({'message': 'Select a badge'}), 400
        badge = colbadges.find_one({'_id': ObjectId(badge_id)})
        user = colusers.find_one({'username': username})
        if not badge or not user:
            return jsonify({'message': 'User or badge not found'}), 404
        if request.method == 'DELETE':
            result = colusers.update_one(
                {'_id': user['_id']},
                {'$pull': {'badges': {'$in': [badge['_id'], str(badge['_id'])]}}},
            )
            if result.modified_count:
                colusers.update_one(
                    {
                        '_id': user['_id'],
                        'visible_badge_id': {'$in': [str(badge['_id']), badge['_id']]},
                    },
                    {'$unset': {'visible_badge_id': ''}},
                )
                if socketio:
                    socketio.emit('badge_data_changed', {'usernames': [username]})
                emit_chat_activity(socketio, f"Removed badge {badge.get('name', '')} from {username}.")
            updated_user = colusers.find_one({'_id': user['_id']})
            return jsonify({
                'status': 'ok',
                'removed': bool(result.modified_count),
                'user': serialize_user_profile(updated_user),
            })

        result = colusers.update_one(
            {'_id': user['_id']},
            {'$addToSet': {'badges': badge['_id']}},
        )
        if result.modified_count:
            if socketio:
                socketio.emit('badge_data_changed', {'usernames': [username]})
            emit_chat_activity(socketio, f"Granted badge {badge.get('name', '')} to {username}.")
        return jsonify({'status': 'ok', 'granted': bool(result.modified_count)})

    @app.route('/admin/users/<username>/points', methods=['POST'])
    @require_login
    def adminadjustpoints(username):
        if not get_admin_user('adjust_points'):
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True) or {}
        amount = data.get('amount')
        if isinstance(amount, bool) or not isinstance(amount, int):
            return jsonify({'message': 'Point adjustment must be an integer'}), 400
        request_id = normalize_request_id(data.get('request_id'))
        if not request_id:
            return jsonify({'message': 'A valid request ID is required'}), 400
        timestamp = datetime.now(timezone.utc)
        next_balance = {'$max': [0, {'$add': [{'$ifNull': ['$points', 0]}, amount]}]}
        actual_delta = {
            '$let': {
                'vars': {
                    'previous': {'$ifNull': ['$points', 0]},
                    'next': next_balance,
                },
                'in': {'$subtract': ['$$next', '$$previous']},
            },
        }
        adjustment_record = {
            'request_id': request_id,
            'requested_amount': amount,
            'amount': actual_delta,
            'balance_after': next_balance,
            'timestamp': timestamp,
        }
        user = colusers.find_one_and_update(
            {'username': username, 'point_adjustment_ids': {'$ne': request_id}},
            [{
                '$set': {
                    'points': next_balance,
                    'point_adjustment_ids': {
                        '$concatArrays': [{'$ifNull': ['$point_adjustment_ids', []]}, [request_id]],
                    },
                    'point_adjustment_records': {
                        '$concatArrays': [
                            {'$ifNull': ['$point_adjustment_records', []]},
                            [adjustment_record],
                        ],
                    },
                    'pending_point_transactions': {
                        '$concatArrays': [
                            {'$ifNull': ['$pending_point_transactions', []]},
                            [{
                                'request_id': request_id,
                                'action_type': 'admin_adjustment',
                                'amount': actual_delta,
                                'balance_after': next_balance,
                                'requested_amount': amount,
                                'actor_user_id': ObjectId(session['user_id']),
                                'timestamp': timestamp,
                            }],
                        ],
                    },
                },
            }],
            return_document=ReturnDocument.AFTER,
        )
        applied = user is not None
        if not user:
            user = colusers.find_one({'username': username})
            if not user:
                return jsonify({'message': 'User not found'}), 404
            if request_id not in user.get('point_adjustment_ids', []):
                return jsonify({'message': 'Point adjustment could not be applied'}), 409
        adjustment = next(
            (
                item for item in user.get('point_adjustment_records', [])
                if item.get('request_id') == request_id
            ),
            None,
        )
        if adjustment:
            try:
                if user.get('pending_point_transactions'):
                    flush_pending_point_transactions(user)
                else:
                    record_point_transaction(
                        user['_id'],
                        request_id,
                        'admin_adjustment',
                        adjustment['amount'],
                        adjustment['balance_after'],
                        requested_amount=adjustment['requested_amount'],
                        actor_user_id=ObjectId(session['user_id']),
                        timestamp=adjustment.get('timestamp', timestamp),
                    )
            except Exception:
                logger.exception("Admin point adjustment transaction remains pending for %s", request_id)
                return jsonify({
                    'message': 'Balance changed, but its transaction record is pending. Retry this request.',
                    'user': serialize_user(user),
                }), 503
        if applied:
            emit_points_changed(socketio, user)
            applied_amount = adjustment.get('amount', amount) if adjustment else amount
            if isinstance(applied_amount, bool) or not isinstance(applied_amount, int):
                logger.error("Invalid applied point adjustment amount for %s", request_id)
                applied_amount = amount
            emit_chat_activity(socketio, f"{username} {_format_points(applied_amount, signed=True)}❖")
        return jsonify({'user': serialize_user(user)})

    @app.route('/admin/users/<username>/timeout', methods=['POST'])
    @require_login
    def adminchat_timeout(username):
        actor = get_session_user()
        if not has_permission(actor, 'manage_timeouts'):
            return jsonify({'message': 'Moderator or admin login required'}), 403

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        if 'clear' in data and data['clear'] is not True:
            return jsonify({'message': 'Clear must be true'}), 400
        if data.get('clear') is True:
            update = {'$unset': {'chat_timeout_until': ''}}
        else:
            duration_seconds = data.get('duration_seconds')
            if (
                isinstance(duration_seconds, bool)
                or not isinstance(duration_seconds, int)
                or duration_seconds <= 0
            ):
                return jsonify({'message': 'Duration must be a positive whole number of seconds'}), 400
            now = datetime.now(timezone.utc)
            try:
                timeout_until = now + timedelta(seconds=duration_seconds)
            except OverflowError:
                return jsonify({'message': 'Duration is too large'}), 400
            update = {'$set': {'chat_timeout_until': timeout_until}}

        target = colusers.find_one({'username': username}, {'_id': 1, 'rank_id': 1})
        if not target:
            return jsonify({'message': 'User not found'}), 404
        allowed, target_role = can_manage_target_role(
            actor,
            target,
            'timeout_staff_role_ids',
            'timeout_non_staff',
        )
        if not allowed:
            return jsonify({'message': 'You cannot timeout this staff rank'}), 403

        user = colusers.find_one_and_update(
            {'_id': target['_id'], 'rank_id': target.get('rank_id')},
            update,
            return_document=ReturnDocument.AFTER,
        )
        if not user:
            return jsonify({'message': 'User rank changed; reload and try again'}), 409
        timeout_message = (
            f"{moderation_activity_prefix(actor)}unbanned {username}."
            if data.get('clear') is True
            else f"{moderation_activity_prefix(actor)}banned {username} for {duration_seconds}s."
        )
        emit_chat_activity(socketio, timeout_message)
        if data.get('clear') is not True:
            record_activity(
                colactivityevents, user['_id'], 'timeout_received', '',
                meta={'duration_seconds': duration_seconds, 'actor_id': str(actor['_id'])},
            )
        return jsonify({'user': serialize_user(user)})

    @app.route('/admin/users/<username>/rank', methods=['POST'])
    @require_login
    def adminchangerank(username):
        actor = get_session_user()
        if not has_permission(actor, 'manage_ranks'):
            return jsonify({'message': 'Moderator or admin login required'}), 403
        data = request.get_json(silent=True) or {}
        rank = data.get('rank')
        if not isinstance(rank, str):
            return jsonify({'message': 'Select an available rank'}), 400
        destination_role = find_role(rank)
        if not destination_role or not isinstance(destination_role.get('staff'), bool):
            return jsonify({'message': 'Select an available rank'}), 400
        destination_permissions = colpermissions.find_one({'rank_id': destination_role['_id']})
        destination_capabilities = validated_role_capabilities(
            destination_role,
            destination_permissions,
        )
        if (
            destination_capabilities is None
            or destination_capabilities['rank_immutable']
        ):
            return jsonify({'message': 'Select an available rank'}), 400
        target = colusers.find_one({'username': username}, {'_id': 1, 'rank_id': 1})
        if not target:
            return jsonify({'message': 'User not found'}), 404
        allowed, target_role = can_manage_target_role(
            actor,
            target,
            'edit_staff_role_ids',
            'edit_non_staff_rank',
        )
        actor_profile = role_permissions(actor)
        actor_capabilities = actor_profile.get('capabilities', {}) if actor_profile else {}
        is_admin_actor = actor_capabilities.get('admin_console') is True
        target_rank = target_role.get('rank') if target_role else None
        if not is_admin_actor and (
            not isinstance(target_rank, str)
            or target_rank.casefold() not in {'vip', 'user'}
        ):
            allowed = False
        is_special_rank = destination_role['rank'].casefold() in {
            'streamerling',
            'streamerling moderator',
        }
        if is_special_rank:
            can_assign_destination = (
                is_admin_actor
                and actor_capabilities.get('assign_special_rank') is True
            )
        elif destination_role['staff'] is False:
            can_assign_destination = (
                actor_capabilities.get('assign_non_staff_rank') is True
                and (
                    is_admin_actor
                    or destination_role['rank'].casefold() in {'vip', 'user'}
                )
            )
        else:
            can_assign_destination = (
                is_admin_actor
                and str(destination_role['_id']) in permitted_role_ids(actor, 'edit_staff_role_ids')
            )
        if (
            not allowed
            or target['_id'] == actor['_id'] and actor_capabilities.get('edit_self') is not True
            or not can_assign_destination
        ):
            return jsonify({'message': 'You cannot modify this user rank'}), 403

        user = colusers.find_one_and_update(
            {'_id': target['_id'], 'rank_id': target.get('rank_id')},
            {
                '$set': {'rank_id': destination_role['_id']},
                '$unset': {'rank': ''},
            },
            return_document=ReturnDocument.AFTER,
        )
        if not user:
            return jsonify({'message': 'User rank changed; reload and try again'}), 409
        current_rank = get_user_rank(user)
        color = get_rank_color(current_rank)
        record_activity(
            colactivityevents, user['_id'], 'rank_changed', str(current_rank).casefold(),
            meta={
                'from_rank_id': str(target.get('rank_id')),
                'to_rank_id': str(destination_role['_id']),
                'actor_id': str(actor['_id']),
            },
        )
        socketio.emit('rank_changed', {
            'username': user['username'],
            'rank': current_rank,
            'rank_color': color,
            'permissions': public_role_permissions(user),
            **public_usage_cost_fields(user),
        })
        emit_chat_activity(
            socketio,
            f"{moderation_activity_prefix(actor)}changed {username}'s rank to {current_rank}.",
        )
        return jsonify({'user': serialize_user(user)})

    @app.route('/admin/users/<username>/test-account', methods=['POST'])
    @require_login
    def adminsettestaccount(username):
        """Test accounts play normally, but do not count in how many people have an achievement."""
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True)
        enabled = data.get('enabled') if isinstance(data, dict) else None
        if not isinstance(enabled, bool):
            return jsonify({'message': 'enabled must be true or false'}), 400
        user = colusers.find_one_and_update(
            {'username': username},
            {'$set': {'test_account': True}} if enabled else {'$unset': {'test_account': ''}},
            return_document=ReturnDocument.AFTER,
        )
        if not user:
            return jsonify({'message': 'User not found'}), 404
        return jsonify({'user': serialize_user_profile(user)})

    @app.route('/admin/users/<username>/reset-password', methods=['POST'])
    @require_login
    def adminresetpassword(username):
        if not get_admin_user('reset_password'):
            return jsonify({'message': 'Admin login required'}), 403
        reset_token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + PASSWORD_RESET_TOKEN_TTL
        result = colusers.update_one(
            {'username': username},
            {'$set': {
                'password_hash': None,
                'password_reset_token_hash': generate_password_hash(reset_token),
                'password_reset_token_lookup': hashlib.sha256(reset_token.encode('utf-8')).hexdigest(),
                'password_reset_token_expires_at': expires_at,
                'password_reset_token_type': 'password',
                'password_reset_self_service': False,
            }},
        )
        if result.matched_count == 0:
            return jsonify({'message': 'User not found'}), 404
        user = colusers.find_one({'username': username})
        return jsonify({
            'user': serialize_user(user),
            'reset_token': reset_token,
            'reset_token_expires_at': expires_at.isoformat(),
        })

    @app.route('/admin/users/<username>/reset-email', methods=['POST'])
    @require_login
    def adminresetemail(username):
        if not get_admin_user('reset_password'):
            return jsonify({'message': 'Admin login required'}), 403
        reset_token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + PASSWORD_RESET_TOKEN_TTL
        result = colusers.update_one(
            {'username': username},
            {'$set': {
                'password_reset_token_hash': generate_password_hash(reset_token),
                'password_reset_token_lookup': hashlib.sha256(reset_token.encode('utf-8')).hexdigest(),
                'password_reset_token_expires_at': expires_at,
                'password_reset_token_type': 'email',
                'password_reset_self_service': False,
            }},
        )
        if result.matched_count == 0:
            return jsonify({'message': 'User not found'}), 404
        user = colusers.find_one({'username': username})
        return jsonify({
            'user': serialize_user(user),
            'reset_token': reset_token,
            'reset_token_expires_at': expires_at.isoformat(),
        })

    # MEME NEXT ROUTES
    @app.route('/facememe/next', methods=['GET', 'POST', 'OPTIONS', 'PUT'])
    def facememenext():
        try:
            meme = lastfacememe()
            return jsonify(meme or {})
        except Exception as e:
            logger.error(f"/facememe/next error: {e}")
            return jsonify({})

    @app.route('/imagememe/preview', methods=['POST'])
    @require_login
    def imagememe_preview():
        payload = request.get_json(silent=True)
        image_url = payload.get('url') if isinstance(payload, dict) else None
        if not isinstance(image_url, str) or len(image_url) > 4096:
            return jsonify({'message': 'Enter a valid image URL'}), 400
        try:
            parsed_url = urllib.parse.urlsplit(image_url)
        except ValueError:
            return jsonify({'message': 'Enter a valid image URL'}), 400
        if parsed_url.scheme.lower() not in {'http', 'https'} or not parsed_url.hostname:
            return jsonify({'message': 'Enter a valid image URL'}), 400
        try:
            prepared = prepare_imagememe_image(
                image_url,
                str(uuid.uuid4()),
                PUBLIC_DIR,
            )
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        response = Response(prepared.content, mimetype=prepared.mimetype)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/jumpscare/preview', methods=['POST'])
    @require_login
    def jumpscare_preview():
        if request.mimetype == 'multipart/form-data':
            if request.content_length and request.content_length > MAX_JUMPSCARE_IMAGE_BYTES + 1024 * 1024:
                return jsonify({'message': 'Jumpscare photos must be no larger than 16 MB'}), 413
            upload = request.files.get('file')
            if upload is None:
                return jsonify({'message': 'Choose a photo file'}), 400
            image_url = None
        else:
            upload = None
            payload = request.get_json(silent=True)
            image_url = payload.get('url') if isinstance(payload, dict) else None
            if not isinstance(image_url, str) or len(image_url) > 4096:
                return jsonify({'message': 'Enter a valid image URL'}), 400
            try:
                parsed_url = urllib.parse.urlsplit(image_url)
            except ValueError:
                return jsonify({'message': 'Enter a valid image URL'}), 400
            if parsed_url.scheme.lower() not in {'http', 'https'} or not parsed_url.hostname:
                return jsonify({'message': 'Enter a valid image URL'}), 400
        try:
            content, extension, _image_sha256 = read_jumpscare_photo(upload, image_url)
        except ValueError as error:
            return jsonify({'message': str(error)}), 400
        content_type = {
            'jpg': 'image/jpeg',
            'png': 'image/png',
            'gif': 'image/gif',
            'webp': 'image/webp',
            'bmp': 'image/bmp',
        }[extension]
        response = Response(content, mimetype=content_type)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/normalmeme/next', methods=['GET', 'POST', 'OPTIONS', 'PUT'])
    @app.route('/imagememe/next', methods=['GET', 'POST', 'OPTIONS', 'PUT'])
    def imagememenext():
        try:
            meme = lastimagememe()
            return jsonify(meme or {})
        except Exception as e:
            logger.error(f"/imagememe/next error: {e}")
            return jsonify({})

    @app.route('/ttsmeme/next')
    def ttsmemenext():
        try:
            doc = colttsmeme.find_one({'created': 'yes', 'done': {'$ne': True}}, sort=[('_id', 1)])
            if not doc:
                return jsonify({})
            username = doc.get('user', '')
            user = colusers.find_one({'username': username}) if isinstance(username, str) and username else None
            role = get_user_role(user)
            stored_filepath = doc.get('filepath')
            if not isinstance(stored_filepath, str):
                return jsonify({'message': 'TTS audio path is invalid'}), 503
            filename = os.path.basename(stored_filepath.replace('\\', '/'))
            message_id = str(doc['_id'])
            if filename not in {f'{message_id}_tts.mp3', f'{message_id}_tts.wav'}:
                logger.error('Unexpected TTS filepath for message %s', message_id)
                return jsonify({'message': 'TTS audio path is invalid'}), 503
            filepath = f'sounds/tts/{filename}'
            if socketio:
                try:
                    notification = colttsmeme.update_one(
                        {'_id': doc['_id'], 'local_audio_event_sent': {'$ne': True}},
                        {'$set': {'local_audio_event_sent': True}},
                    )
                except Exception:
                    logger.exception(
                        'Could not reserve the main-page audio event for TTS %s',
                        message_id,
                    )
                else:
                    if notification.matched_count == 1:
                        try:
                            socketio.emit(
                                'tts_generated',
                                {
                                    '_id': message_id,
                                    'filepath': filepath,
                                    'text': doc.get('text', ''),
                                    'user': username,
                                },
                                namespace='/',
                            )
                        except Exception:
                            logger.exception(
                                'Could not broadcast the main-page audio event for TTS %s',
                                message_id,
                            )
                            try:
                                colttsmeme.update_one(
                                    {'_id': doc['_id']},
                                    {'$unset': {'local_audio_event_sent': ''}},
                                )
                            except Exception:
                                logger.exception(
                                    'Could not release the main-page audio event for TTS %s',
                                    message_id,
                                )
            return jsonify({
                'id': message_id,
                'filepath': f"/{filepath}",
                'text': doc.get('text', ''),
                'user': username,
                'rank_color': role.get('color') if role else None,
            })
        except Exception as e:
            logger.error(f"/ttsmeme/next error: {e}")
            return jsonify({})

    # POST FORM HANDLER
    @app.route('/handle_post', methods=['POST'])
    @require_login
    def handlepost():
        account = get_session_user()
        if not account:
            return jsonify({'message': 'Login required'}), 401

        meme_action_type = request.form.get('meme_action_type', '').strip()
        if meme_action_type not in {'', 'facemememe', 'normalmeme'}:
            return jsonify({'message': 'Unsupported meme action'}), 400

        toptext = request.form.get('top_text_facememe', '')
        bottomtext = request.form.get('bottom_text_facememe', '')
        image = request.form.get('image_normalmeme', '')
        toptextn = request.form.get('top_text_normalmeme', '')
        bottomtextn = request.form.get('bottom_text_normalmeme', '')
        raw_tts = request.form.get('text_ttsmeme')
        has_face_content = bool(toptext.strip() or bottomtext.strip())
        has_image_content = bool(image.strip() or toptextn.strip() or bottomtextn.strip())

        actions = []
        if has_face_content or meme_action_type == 'facemememe':
            actions.append((
                colfacememe,
                'facemememe',
                {
                    'user': account['username'],
                    'toptext': toptext if has_face_content else '',
                    'bottomtext': bottomtext if has_face_content else '',
                    'timestamp': datetime.now(timezone.utc),
                },
            ))
        if has_image_content or meme_action_type == 'normalmeme':
            actions.append((
                colimagememe,
                'normalmeme',
                {
                    'user': account['username'],
                    'image': image if has_image_content else '',
                    'toptext': toptextn if has_image_content else '',
                    'bottomtext': bottomtextn if has_image_content else '',
                    'timestamp': datetime.now(timezone.utc),
                },
            ))
        if raw_tts and raw_tts.strip():
            actions.append((
                colttsmeme,
                'tts',
                {
                    'action_type': 'tts',
                    'user': account['username'],
                    'text': raw_tts.strip(),
                    'language': request.form.get('language', 'en'),
                    'filepath': '',
                    'timestamp': datetime.now(timezone.utc),
                    'created': 'reserved',
                },
            ))

        if not actions:
            return jsonify({'status': 'ok', 'points': account.get('points', 0)})
        if len(actions) != 1:
            return jsonify({'message': 'Submit one paid action at a time'}), 400
        request_id = normalize_request_id(request.form.get('request_id'))
        if not request_id:
            return jsonify({'message': 'A valid request ID is required'}), 400

        action_collection, action_type, document = actions[0]
        if action_type != 'tts':
            document['action_type'] = action_type
        imagememe_prepared = None
        imagememe_active_created = False
        imagememe_archive_required = False
        imagememe_input = document.get('image') or ''
        if action_type == 'normalmeme' and has_image_content:
            try:
                existing_imagememe = action_collection.find_one({
                    'user_id': account['_id'],
                    'request_id': request_id,
                })
                if existing_imagememe and 'image_sha256' in existing_imagememe:
                    image_digest = imagememe_image_digest(imagememe_input)
                    document['image_sha256'] = image_digest
                    if existing_imagememe.get('image_sha256') == image_digest:
                        document['image'] = existing_imagememe.get('image') or ''
                        document['normalmeme_archive_image'] = existing_imagememe.get(
                            'normalmeme_archive_image',
                            document['image'],
                        )
                        imagememe_archive_required = True
                elif not existing_imagememe:
                    document['image_sha256'] = imagememe_image_digest(imagememe_input)
                    imagememe_archive_required = True
                    try:
                        imagememe_prepared = prepare_imagememe_image(
                            imagememe_input,
                            request_id,
                            PUBLIC_DIR,
                        )
                    except ImageMemeDownloadError:
                        document['image'] = imagememe_input
                        document['normalmeme_archive_image'] = (
                            '/img/meme/imagememe/imagememe-template-placeholder.png'
                        )
                    else:
                        document['image'] = imagememe_prepared.active_url or ''
                        document['normalmeme_archive_image'] = document['image']
                        imagememe_active_created = create_active_imagememe_image(
                            imagememe_prepared,
                            request_id,
                            PUBLIC_DIR,
                        )
            except ValueError as error:
                return jsonify({'message': str(error)}), 400
            except Exception:
                logger.exception("Could not prepare Image Meme request %s", request_id)
                return jsonify({
                    'status': 'error',
                    'message': 'Image Meme image could not be prepared. Retry the request.',
                }), 503
        try:
            result, status = accept_paid_action(
                action_collection,
                account,
                request_id,
                document,
                socketio,
            )
        except Exception:
            if imagememe_active_created:
                try:
                    remove_active_imagememe_image(request_id, PUBLIC_DIR)
                except Exception:
                    logger.exception("Could not remove failed Image Meme image %s", request_id)
            logger.exception("Could not accept %s request %s", action_type, request_id)
            return jsonify({
                'status': 'error',
                'message': 'Action could not be confirmed. Retry the same request or check your balance.',
            }), 503
        if status != 200:
            if imagememe_active_created:
                try:
                    remove_active_imagememe_image(request_id, PUBLIC_DIR)
                except Exception:
                    logger.exception("Could not remove rejected Image Meme image %s", request_id)
            return jsonify(result), status
        if action_type == 'normalmeme' and imagememe_archive_required:
            if imagememe_prepared and imagememe_input:
                try:
                    store_imagememe_base_image(
                        imagememe_prepared,
                        request_id,
                        IMAGEMEME_BASE_DIR,
                    )
                except Exception:
                    logger.exception("Could not save Image Meme base image %s", request_id)
            result['normalmeme_archive'] = {
                'request_id': request_id,
                'image': document.get('normalmeme_archive_image', ''),
                'toptext': document.get('toptext') or '',
                'bottomtext': document.get('bottomtext') or '',
            }
        if action_type == 'facemememe' and _facememe_requires_visible_text(document):
            result['facememe_archive'] = {
                'request_id': request_id,
                'toptext': document.get('toptext') or '',
                'bottomtext': document.get('bottomtext') or '',
            }
        return jsonify(result)

    @app.route('/normalmeme/archive', methods=['POST'])
    @app.route('/imagememe/archive', methods=['POST'])
    @require_login
    @_serialize_meme_archive
    def archive_imagememe():
        user = get_session_user()
        request_id = normalize_request_id(request.form.get('request_id'))
        if not request_id:
            return jsonify({'message': 'A valid Image Meme request ID is required'}), 400
        action = colimagememe.find_one({
            'user_id': user['_id'],
            'request_id': request_id,
            'action_type': 'normalmeme',
            'state': 'accepted',
        })
        if not action:
            return jsonify({'message': 'Accepted Image Meme not found'}), 404
        if not any(
            isinstance(action.get(field), str) and action[field].strip()
            for field in ('image', 'toptext', 'bottomtext')
        ):
            return jsonify({'status': 'ok', 'skipped': True})

        archive_id = imagememe_archive_id(user['_id'], request_id)
        archive_name = f'normalmeme_{archive_id}'
        existing = colmemearchives.find_one({'_id': archive_id})
        if existing and existing.get('source_action_id') not in (None, action['_id']):
            return jsonify({'message': 'Image Meme archive identity conflicts'}), 409

        # The image is rendered here, not uploaded by the browser, so the archive
        # always matches the live meme (same fonts, same layout, GIFs stay animated).
        try:
            image_bytes, archive_extension, _ = _render_imagememe_archive_from(
                (action.get('image'), action.get('normalmeme_archive_image')),
                _historical_meme_text(action, 'top', 'normalmeme'),
                _historical_meme_text(action, 'bottom', 'normalmeme'),
            )
            filename = _timestamped_meme_archive_filename(
                action,
                'normalmeme',
                IMAGEMEME_ARCHIVE_DIR,
                existing,
                extension=archive_extension,
            )
        except ValueError as error:
            return jsonify({'message': str(error)}), 400

        record = {
            '_id': archive_id,
            'archive_id': archive_id,
            'name': archive_name,
            'kind': 'normalmeme',
            'user_id': user['_id'],
            'source_request_id': request_id,
            'source_action_id': action['_id'],
            'filename': filename,
            'created_at': datetime.now(timezone.utc),
        }
        try:
            existing_image = _imagememe_archive_image_for_action(
                action,
                archive_id,
                existing,
                filename,
            )
            if existing_image is not None and existing:
                store_archive_thumbnail(existing_image, IMAGEMEME_ARCHIVE_DIR, filename)
                return jsonify({
                    'status': 'ok',
                    'duplicate': True,
                    'archive_id': archive_id,
                    'name': archive_name,
                })
            if existing_image is None:
                store_imagememe_archive_image(
                    image_bytes,
                    archive_id,
                    IMAGEMEME_ARCHIVE_DIR,
                    filename=filename,
                )
                existing_image = image_bytes
            if existing:
                _set_imagememe_archive_filename(existing, filename)
            else:
                try:
                    colmemearchives.insert_one(record)
                except DuplicateKeyError:
                    existing = colmemearchives.find_one({'_id': archive_id})
                    if not existing or existing.get('filename') != filename:
                        logger.exception("Conflicting Image Meme archive record %s", archive_id)
                        return jsonify({'message': 'Image Meme archive identity conflicts'}), 409
            store_archive_thumbnail(existing_image, IMAGEMEME_ARCHIVE_DIR, filename)
        except Exception:
            logger.exception("Could not save Image Meme archive %s", archive_id)
            return jsonify({'message': 'Rendered Image Meme archive or thumbnail could not be saved'}), 503
        return jsonify({
            'status': 'ok',
            'duplicate': existing is not None,
            'archive_id': archive_id,
            'name': archive_name,
        }), 200 if existing is not None else 201

    @app.route('/facememe/archive', methods=['POST'])
    @require_login
    @_serialize_meme_archive
    def archive_facememe():
        user = get_session_user()
        request_id = normalize_request_id(request.form.get('request_id'))
        if not request_id:
            return jsonify({'message': 'A valid Facememe request ID is required'}), 400
        action = colfacememe.find_one({
            'user_id': user['_id'],
            'request_id': request_id,
            'action_type': 'facemememe',
            'state': 'accepted',
        })
        if not action:
            return jsonify({'message': 'Accepted Facememe not found'}), 404
        if not _facememe_requires_visible_text(action):
            return jsonify({'status': 'ok', 'skipped': True})
        try:
            # Rendered here, not uploaded by the browser (same fonts and layout as the live page).
            submitted_transparent_bytes = encode_facememe_archive(
                render_facememe_transparent(
                    _historical_meme_text(action, 'top', 'facemememe'),
                    _historical_meme_text(action, 'bottom', 'facemememe'),
                )
            )
            composite_bytes = compose_facememe_archive(
                submitted_transparent_bytes,
                FACEMEME_TEMPLATE_PATH,
            )
        except ValueError as error:
            return jsonify({'message': str(error)}), 400

        archive_id = facememe_archive_id(user['_id'], request_id)
        composite_id = facememe_composite_archive_id(archive_id)
        archive_name = f'facememe_{archive_id}'
        composite_name = f'{archive_name}_face'
        transparent_record = colmemearchives.find_one({'_id': archive_id})
        composite_record = colmemearchives.find_one({'_id': composite_id})
        try:
            filename = _timestamped_meme_archive_filename(
                action,
                'facememe_transparent',
                FACEMEME_ARCHIVE_DIR,
                transparent_record,
                expected_content=submitted_transparent_bytes,
            )
            composite_filename = _timestamped_meme_archive_filename(
                action,
                'facememe_face',
                FACEMEME_ARCHIVE_DIR,
                composite_record,
                suffix='_face',
                expected_content=composite_bytes,
            )
            transparent_bytes, created_transparent = _read_or_migrate_archive(
                os.path.join(FACEMEME_ARCHIVE_DIR, filename),
                [
                    os.path.join(FACEMEME_ARCHIVE_DIR, transparent_record.get('filename', ''))
                    if transparent_record else '',
                    os.path.join(FACEMEME_ARCHIVE_DIR, f'{archive_id}.png'),
                ],
                encode_facememe_archive,
                lambda content: store_facememe_archive_image(
                    content,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    filename=filename,
                ),
            )
            composite_bytes, created_composite = _read_or_migrate_archive(
                os.path.join(FACEMEME_ARCHIVE_DIR, composite_filename),
                [
                    os.path.join(FACEMEME_ARCHIVE_DIR, composite_record.get('filename', ''))
                    if composite_record else '',
                    os.path.join(FACEMEME_ARCHIVE_DIR, f'{archive_id}_face.png'),
                ],
                encode_imagememe_archive,
                lambda content: store_facememe_archive_image(
                    content,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    suffix='_face',
                    filename=composite_filename,
                ),
            )
            if transparent_bytes is None:
                transparent_bytes = submitted_transparent_bytes
            if composite_bytes is None:
                composite_bytes = compose_facememe_archive(
                    transparent_bytes,
                    FACEMEME_TEMPLATE_PATH,
                )
        except ValueError as error:
            return jsonify({'message': str(error)}), 409
        except Exception as error:
            logger.exception("Could not prepare Facememe archive %s", archive_id)
            return jsonify({
                'message': f'Facememe archive preparation failed: {_archive_failure_detail(error)}',
            }), 503
        records = [
            {
                '_id': archive_id,
                'archive_id': archive_id,
                'name': archive_name,
                'kind': 'facememe_transparent',
                'user_id': user['_id'],
                'source_request_id': request_id,
                'source_action_id': action['_id'],
                'filename': filename,
                'related_archive_id': composite_id,
                'state': 'ready',
                'created_at': datetime.now(timezone.utc),
            },
            {
                '_id': composite_id,
                'archive_id': composite_id,
                'name': composite_name,
                'kind': 'facememe_face',
                'user_id': user['_id'],
                'source_request_id': request_id,
                'source_action_id': action['_id'],
                'filename': composite_filename,
                'related_archive_id': archive_id,
                'state': 'ready',
                'created_at': datetime.now(timezone.utc),
            },
        ]
        try:
            if not os.path.isfile(os.path.join(FACEMEME_ARCHIVE_DIR, filename)):
                created_transparent = store_facememe_archive_image(
                    transparent_bytes,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    filename=filename,
                )
            if not os.path.isfile(os.path.join(FACEMEME_ARCHIVE_DIR, composite_filename)):
                created_composite = store_facememe_archive_image(
                    composite_bytes,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    suffix='_face',
                    filename=composite_filename,
                )
            already_complete = True
            for record in records:
                existing = colmemearchives.find_one({'_id': record['_id']})
                if existing is None:
                    try:
                        colmemearchives.insert_one(record)
                    except DuplicateKeyError:
                        existing = colmemearchives.find_one({'_id': record['_id']})
                        if existing is None:
                            existing = colmemearchives.find_one({
                                'user_id': user['_id'],
                                'source_request_id': request_id,
                                'kind': record['kind'],
                            })
                if existing is not None:
                    _migrate_archive_filename(existing, record['filename'])
                if existing is not None and any(
                    existing.get(key) != value
                    for key, value in record.items()
                    if key not in {'created_at', 'state', 'filename'}
                ):
                    return jsonify({'message': 'Facememe archive identity conflicts'}), 409
                if existing is not None and existing.get('state') != 'complete':
                    already_complete = False
            for record in reversed(records):
                updated = colmemearchives.update_one(
                    {'_id': record['_id']},
                    {'$set': {'state': 'complete'}},
                )
                if updated.matched_count != 1:
                    raise RuntimeError('Facememe archive identity could not be completed')
            store_archive_thumbnail(composite_bytes, FACEMEME_ARCHIVE_DIR, composite_filename)
        except Exception as error:
            logger.exception("Could not save Facememe archive %s", archive_id)
            return jsonify({
                'message': f'Rendered Facememe archive or thumbnail could not be saved: '
                f'{_archive_failure_detail(error)}',
            }), 503
        duplicate = already_complete and not created_transparent and not created_composite
        return jsonify({
            'status': 'ok',
            'duplicate': duplicate,
            'archive_id': archive_id,
            'name': archive_name,
            'related_archive_id': composite_id,
            'related_name': composite_name,
        }), 200 if duplicate else 201

    @app.route('/admin/meme-archives/backfill/next')
    @require_login
    @_serialize_meme_archive
    def next_meme_archive_backfill_item():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin permission required'}), 403
        kind = request.args.get('kind')
        if kind not in {'normalmeme', 'facemememe'}:
            return jsonify({'message': 'A valid meme archive type is required'}), 400
        after = request.args.get('after')
        query = {}
        if after:
            try:
                query = {'$expr': {'$gt': ['$_id', _decode_backfill_id(after)]}}
            except Exception:
                return jsonify({'message': 'The archive cursor is invalid'}), 400

        collection = colimagememe if kind == 'normalmeme' else colfacememe
        archive_kind = 'normalmeme' if kind == 'normalmeme' else 'facememe_transparent'
        skipped = 0
        scanned = 0
        last_cursor = after or ''
        scan_limit = 100
        try:
            actions = collection.find(query).sort('_id', 1)
            for action in actions:
                action_key = action['_id']
                action_id = str(action_key)
                action_token = _encode_backfill_id(action_key)
                scanned += 1
                last_cursor = action_token
                if (
                    action.get('state') != 'accepted'
                    and not (not action.get('state') and action.get('done') is True)
                ) or action.get('action_type') not in (None, kind):
                    skipped += 1
                    if scanned >= scan_limit:
                        return jsonify({
                            'item': None,
                            'cursor': last_cursor,
                            'skipped': skipped,
                            'done': False,
                        })
                    continue
                if kind == 'facemememe' and not _facememe_requires_visible_text(action):
                    skipped += 1
                    if scanned >= scan_limit:
                        return jsonify({
                            'item': None,
                            'cursor': last_cursor,
                            'skipped': skipped,
                            'done': False,
                        })
                    continue
                try:
                    archive_id = _historical_archive_id(kind, action)
                    record, archive_id = _find_backfill_archive_record(
                        action,
                        archive_kind,
                        archive_id,
                    )
                    if kind == 'normalmeme':
                        filename = _timestamped_meme_archive_filename(
                            action,
                            'normalmeme',
                            IMAGEMEME_ARCHIVE_DIR,
                            record,
                            extension=_archive_extension_for_record(record),
                        )
                        existing_image = _imagememe_archive_image_for_action(
                            action,
                            archive_id,
                            record,
                            filename,
                        )
                        if existing_image is not None:
                            archive_record = {
                                '_id': archive_id,
                                'archive_id': archive_id,
                                'name': f'normalmeme_{archive_id}',
                                'kind': 'normalmeme',
                                'user_id': action.get('user_id'),
                                'source_action_id': action['_id'],
                                'filename': filename,
                                'created_at': datetime.now(timezone.utc),
                            }
                            request_id = normalize_request_id(action.get('request_id'))
                            if request_id:
                                archive_record['source_request_id'] = request_id
                            _ensure_backfill_archive_records([archive_record])
                            store_archive_thumbnail(existing_image, IMAGEMEME_ARCHIVE_DIR, filename)
                            skipped += 1
                            return jsonify({
                                'item': None,
                                'cursor': last_cursor,
                                'skipped': skipped,
                                'done': False,
                            })

                        request_id = normalize_request_id(action.get('request_id'))
                        source_id = _historical_imagememe_source_id(action)
                        legacy_request_id = request_id or str(uuid.uuid5(
                            uuid.NAMESPACE_URL,
                            f'ats-historical-normalmeme:{action_id}',
                        ))
                        base_path = None
                        for base_name in dict.fromkeys((
                            source_id,
                            uuid.UUID(legacy_request_id).hex,
                        )):
                            for extension in (
                                'jpg', 'png', 'gif', 'webp', 'bmp', 'avif', 'svg',
                            ):
                                candidate_path = os.path.join(
                                    IMAGEMEME_BASE_DIR,
                                    f'{base_name}.{extension}',
                                )
                                if os.path.lexists(candidate_path):
                                    base_path = candidate_path
                                    break
                            if base_path:
                                break
                        if base_path:
                            if os.path.islink(base_path) or not os.path.isfile(base_path):
                                raise ValueError('An existing Image Meme source is not a regular file')
                            try:
                                source_bytes, _, extension = read_historical_imagememe_source(
                                    f"/img/meme/imagememe/base/{os.path.basename(base_path)}",
                                    PUBLIC_DIR,
                                )
                            except (ImageMemeDownloadError, ValueError):
                                image_url = '/img/meme/imagememe/imagememe-template-placeholder.png'
                                used_fallback = True
                            else:
                                if os.path.splitext(os.path.basename(base_path))[0] != source_id:
                                    filename = store_historical_imagememe_source(
                                        source_bytes,
                                        source_id,
                                        extension,
                                        IMAGEMEME_BASE_DIR,
                                    )
                                    base_path = os.path.join(IMAGEMEME_BASE_DIR, filename)
                                image_url = f'/img/meme/imagememe/base/{os.path.basename(base_path)}'
                                used_fallback = False
                        else:
                            template_image = '/img/meme/imagememe/imagememe-template-placeholder.png'
                            source_candidates = []
                            for source in (
                                action.get('image'),
                                action.get('normalmeme_archive_image'),
                            ):
                                if source and source not in source_candidates:
                                    source_candidates.append(source)
                            if not source_candidates:
                                source_candidates.append(template_image)

                            image_url = template_image
                            used_fallback = True
                            for source in source_candidates:
                                if source == template_image:
                                    break
                                try:
                                    source_bytes, _, extension = read_historical_imagememe_source(
                                        source,
                                        PUBLIC_DIR,
                                    )
                                    filename = store_historical_imagememe_source(
                                        source_bytes,
                                        source_id,
                                        extension,
                                        IMAGEMEME_BASE_DIR,
                                    )
                                except (ImageMemeDownloadError, ValueError):
                                    continue
                                image_url = f'/img/meme/imagememe/base/{filename}'
                                used_fallback = False
                                break
                        rendered_bytes, rendered_extension, render_fallback = _render_imagememe_archive_from(
                            (image_url,),
                            _historical_meme_text(action, 'top', kind),
                            _historical_meme_text(action, 'bottom', kind),
                        )
                        filename = _timestamped_meme_archive_filename(
                            action,
                            'normalmeme',
                            IMAGEMEME_ARCHIVE_DIR,
                            record,
                            extension=rendered_extension,
                        )
                        store_imagememe_archive_image(
                            rendered_bytes,
                            archive_id,
                            IMAGEMEME_ARCHIVE_DIR,
                            filename=filename,
                        )
                        if record:
                            _set_imagememe_archive_filename(record, filename)
                        archive_record = {
                            '_id': archive_id,
                            'archive_id': archive_id,
                            'name': f'normalmeme_{archive_id}',
                            'kind': 'normalmeme',
                            'user_id': action.get('user_id'),
                            'source_action_id': action['_id'],
                            'filename': filename,
                            'created_at': datetime.now(timezone.utc),
                        }
                        request_id = normalize_request_id(action.get('request_id'))
                        if request_id:
                            archive_record['source_request_id'] = request_id
                        _ensure_backfill_archive_records([archive_record])
                        store_archive_thumbnail(rendered_bytes, IMAGEMEME_ARCHIVE_DIR, filename)
                        return jsonify({
                            'item': {
                                'id': action_token,
                                'kind': kind,
                                'rendered': True,
                                'format': rendered_extension,
                                'fallback': used_fallback or render_fallback,
                            },
                            'cursor': action_token,
                            'skipped': skipped,
                        })

                    transparent_id = archive_id
                    composite_id = facememe_composite_archive_id(transparent_id)
                    transparent_record, transparent_id = _find_backfill_archive_record(
                        action,
                        'facememe_transparent',
                        transparent_id,
                    )
                    if transparent_id != archive_id:
                        composite_id = facememe_composite_archive_id(transparent_id)
                    composite_record, resolved_composite_id = _find_backfill_archive_record(
                        action,
                        'facememe_face',
                        composite_id,
                    )
                    if resolved_composite_id != composite_id:
                        raise ValueError('An existing Facememe archive record has a conflicting identity')
                    transparent_name = _timestamped_meme_archive_filename(
                        action,
                        'facememe_transparent',
                        FACEMEME_ARCHIVE_DIR,
                        transparent_record,
                    )
                    composite_name = _timestamped_meme_archive_filename(
                        action,
                        'facememe_face',
                        FACEMEME_ARCHIVE_DIR,
                        composite_record,
                        suffix='_face',
                    )
                    transparent_candidates = [
                        _archive_record_path(FACEMEME_ARCHIVE_DIR, transparent_record['filename'])
                        for _ in (0,)
                        if transparent_record and transparent_record.get('filename')
                    ]
                    composite_candidates = [
                        _archive_record_path(FACEMEME_ARCHIVE_DIR, composite_record['filename'])
                        for _ in (0,)
                        if composite_record and composite_record.get('filename')
                    ]
                    transparent_candidates.append(
                        _archive_record_path(FACEMEME_ARCHIVE_DIR, f'{transparent_id}.png')
                    )
                    composite_candidates.append(
                        _archive_record_path(FACEMEME_ARCHIVE_DIR, f'{transparent_id}_face.png')
                    )
                    transparent_bytes, _ = _read_or_migrate_archive(
                        _archive_record_path(FACEMEME_ARCHIVE_DIR, transparent_name),
                        transparent_candidates,
                        _facememe_archive_encoder(action),
                        lambda content: store_facememe_archive_image(
                            content,
                            transparent_id,
                            FACEMEME_ARCHIVE_DIR,
                            filename=transparent_name,
                        ),
                    )
                    composite_bytes, _ = _read_or_migrate_archive(
                        _archive_record_path(FACEMEME_ARCHIVE_DIR, composite_name),
                        composite_candidates,
                        encode_imagememe_archive,
                        lambda content: store_facememe_archive_image(
                            content,
                            transparent_id,
                            FACEMEME_ARCHIVE_DIR,
                            suffix='_face',
                            filename=composite_name,
                        ),
                    )
                    if transparent_bytes is not None and composite_bytes is not None:
                        request_id = normalize_request_id(action.get('request_id'))
                        records = [
                            {
                                '_id': transparent_id,
                                'archive_id': transparent_id,
                                'name': f'facememe_{transparent_id}',
                                'kind': 'facememe_transparent',
                                'user_id': action.get('user_id'),
                                'source_action_id': action['_id'],
                                'filename': transparent_name,
                                'related_archive_id': composite_id,
                                'state': 'complete',
                                'created_at': datetime.now(timezone.utc),
                            },
                            {
                                '_id': composite_id,
                                'archive_id': composite_id,
                                'name': f'facememe_{transparent_id}_face',
                                'kind': 'facememe_face',
                                'user_id': action.get('user_id'),
                                'source_action_id': action['_id'],
                                'filename': composite_name,
                                'related_archive_id': transparent_id,
                                'state': 'complete',
                                'created_at': datetime.now(timezone.utc),
                            },
                        ]
                        if request_id:
                            for archive_record in records:
                                archive_record['source_request_id'] = request_id
                        _migrate_archive_filename(transparent_record, transparent_name)
                        _migrate_archive_filename(composite_record, composite_name)
                        _ensure_backfill_archive_records(records)
                        store_archive_thumbnail(composite_bytes, FACEMEME_ARCHIVE_DIR, composite_name)
                        skipped += 1
                        return jsonify({
                            'item': None,
                            'cursor': last_cursor,
                            'skipped': skipped,
                            'done': False,
                        })

                    request_id = normalize_request_id(action.get('request_id'))
                    partial_records = []
                    if transparent_bytes is not None:
                        partial_records.append({
                            '_id': transparent_id,
                            'archive_id': transparent_id,
                            'name': f'facememe_{transparent_id}',
                            'kind': 'facememe_transparent',
                            'user_id': action.get('user_id'),
                            'source_action_id': action['_id'],
                            'filename': transparent_name,
                            'related_archive_id': composite_id,
                            'state': 'ready',
                            'created_at': datetime.now(timezone.utc),
                        })
                    if composite_bytes is not None:
                        partial_records.append({
                            '_id': composite_id,
                            'archive_id': composite_id,
                            'name': f'facememe_{transparent_id}_face',
                            'kind': 'facememe_face',
                            'user_id': action.get('user_id'),
                            'source_action_id': action['_id'],
                            'filename': composite_name,
                            'related_archive_id': transparent_id,
                            'state': 'ready',
                            'created_at': datetime.now(timezone.utc),
                        })
                    if request_id:
                        for archive_record in partial_records:
                            archive_record['source_request_id'] = request_id
                    _migrate_archive_filename(transparent_record, transparent_name)
                    _migrate_archive_filename(composite_record, composite_name)
                    _ensure_backfill_archive_records(partial_records)
                    return jsonify({
                        'item': {
                            'id': action_token,
                            'kind': kind,
                            'toptext': _historical_meme_text(action, 'top', kind),
                            'bottomtext': _historical_meme_text(action, 'bottom', kind),
                        },
                        'cursor': action_token,
                        'skipped': skipped,
                    })
                except Exception as error:
                    logger.exception(
                        'Could not prepare historical %s archive for action %s',
                        kind,
                        action_id,
                    )
                    return jsonify({
                        'item': {
                            'id': action_token,
                            'kind': kind,
                            'error': f'{kind} archive preparation failed: '
                            f'{_archive_failure_detail(error)}',
                        },
                        'cursor': action_token,
                        'skipped': skipped,
                    })
        except Exception:
            logger.exception('Could not scan historical %s archive actions', kind)
            return jsonify({
                'item': {
                    'id': last_cursor,
                    'kind': kind,
                    'error': 'Historical meme archive scan failed',
                },
                'cursor': last_cursor,
                'skipped': skipped,
                'done': False,
            })
        return jsonify({
            'item': None,
            'cursor': last_cursor,
            'skipped': skipped,
            'done': True,
        })

    @app.route('/admin/meme-archives/backfill/save', methods=['POST'])
    @require_login
    @_serialize_meme_archive
    def save_meme_archive_backfill_item():
        if not get_admin_user('admin_console'):
            return jsonify({'message': 'Admin permission required'}), 403
        kind = request.form.get('kind')
        if kind not in {'normalmeme', 'facemememe'}:
            return jsonify({'message': 'A valid meme archive type is required'}), 400
        try:
            action_id = _decode_backfill_id(request.form.get('action_id', ''))
        except Exception:
            return jsonify({'message': 'A valid archive action is required'}), 400
        collection = colimagememe if kind == 'normalmeme' else colfacememe
        action = collection.find_one({'_id': action_id})
        if (
            not action
            or (
                action.get('state') != 'accepted'
                and not (not action.get('state') and action.get('done') is True)
            )
            or action.get('action_type') not in (None, kind)
        ):
            return jsonify({'message': 'Historical meme action is not available'}), 404

        image = request.files.get('image')
        if kind == 'normalmeme':
            try:
                archive_id = _historical_archive_id(kind, action)
                record, archive_id = _find_backfill_archive_record(
                    action,
                    'normalmeme',
                    archive_id,
                )
                filename = _timestamped_meme_archive_filename(
                    action,
                    'normalmeme',
                    IMAGEMEME_ARCHIVE_DIR,
                    record,
                )
                existing_image = _imagememe_archive_image_for_action(
                    action,
                    archive_id,
                    record,
                    filename,
                )
                if existing_image is None:
                    if not image:
                        return jsonify({'message': 'Rendered Image Meme image is required'}), 400
                    archive_bytes = encode_imagememe_archive(
                        image.read(8 * 1024 * 1024 + 1)
                    )
                    store_imagememe_archive_image(
                        archive_bytes,
                        archive_id,
                        IMAGEMEME_ARCHIVE_DIR,
                        filename=filename,
                    )
                if record:
                    _set_imagememe_archive_filename(record, filename)
                archive_record = {
                    '_id': archive_id,
                    'archive_id': archive_id,
                    'name': f'normalmeme_{archive_id}',
                    'kind': 'normalmeme',
                    'user_id': action.get('user_id'),
                    'source_action_id': action['_id'],
                    'filename': filename,
                    'created_at': datetime.now(timezone.utc),
                }
                request_id = normalize_request_id(action.get('request_id'))
                if request_id:
                    archive_record['source_request_id'] = request_id
                _ensure_backfill_archive_records([archive_record])
                store_archive_thumbnail(
                    existing_image if existing_image is not None else archive_bytes,
                    IMAGEMEME_ARCHIVE_DIR,
                    filename,
                )
                duplicate = existing_image is not None and record is not None
                return jsonify({'status': 'ok', 'duplicate': duplicate}), 200 if duplicate else 201
            except ValueError as error:
                logger.exception('Could not save historical Image Meme archive for action %s', action_id)
                return jsonify({
                    'message': f'Image Meme archive could not be saved: '
                    f'{_archive_failure_detail(error)}',
                }), 409
            except Exception as error:
                logger.exception('Could not save historical Image Meme archive for action %s', action_id)
                return jsonify({
                    'message': f'Image Meme archive could not be saved: '
                    f'{_archive_failure_detail(error)}',
                }), 503

        try:
            archive_id = _historical_archive_id(kind, action)
            transparent_record, archive_id = _find_backfill_archive_record(
                action,
                'facememe_transparent',
                archive_id,
            )
            composite_id = facememe_composite_archive_id(archive_id)
            composite_record, resolved_composite_id = _find_backfill_archive_record(
                action,
                'facememe_face',
                composite_id,
            )
            if resolved_composite_id != composite_id:
                return jsonify({'message': 'Facememe archive identity conflicts'}), 409
            transparent_name = _timestamped_meme_archive_filename(
                action,
                'facememe_transparent',
                FACEMEME_ARCHIVE_DIR,
                transparent_record,
            )
            composite_name = _timestamped_meme_archive_filename(
                action,
                'facememe_face',
                FACEMEME_ARCHIVE_DIR,
                composite_record,
                suffix='_face',
            )
            transparent_candidates = [
                _archive_record_path(FACEMEME_ARCHIVE_DIR, transparent_record['filename'])
                for _ in (0,)
                if transparent_record and transparent_record.get('filename')
            ]
            composite_candidates = [
                _archive_record_path(FACEMEME_ARCHIVE_DIR, composite_record['filename'])
                for _ in (0,)
                if composite_record and composite_record.get('filename')
            ]
            transparent_candidates.append(
                _archive_record_path(FACEMEME_ARCHIVE_DIR, f'{archive_id}.png')
            )
            composite_candidates.append(
                _archive_record_path(FACEMEME_ARCHIVE_DIR, f'{archive_id}_face.png')
            )
            existing_transparent, created_transparent = _read_or_migrate_archive(
                _archive_record_path(FACEMEME_ARCHIVE_DIR, transparent_name),
                transparent_candidates,
                _facememe_archive_encoder(action),
                lambda content: store_facememe_archive_image(
                    content,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    filename=transparent_name,
                ),
            )
            existing_composite, created_composite = _read_or_migrate_archive(
                _archive_record_path(FACEMEME_ARCHIVE_DIR, composite_name),
                composite_candidates,
                encode_imagememe_archive,
                lambda content: store_facememe_archive_image(
                    content,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    suffix='_face',
                    filename=composite_name,
                ),
            )
            if existing_transparent is None:
                transparent_bytes = encode_facememe_archive(
                    render_facememe_transparent(
                        _historical_meme_text(action, 'top', 'facemememe'),
                        _historical_meme_text(action, 'bottom', 'facemememe'),
                    ),
                    require_visible_text=_facememe_requires_visible_text(action),
                )
            else:
                transparent_bytes = existing_transparent
            composite_bytes = (
                existing_composite
                if existing_composite is not None
                else compose_facememe_archive(
                    transparent_bytes,
                    FACEMEME_TEMPLATE_PATH,
                )
            )
            if existing_transparent is None:
                created_transparent = store_facememe_archive_image(
                    transparent_bytes,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    filename=transparent_name,
                )
            if existing_composite is None:
                created_composite = store_facememe_archive_image(
                    composite_bytes,
                    archive_id,
                    FACEMEME_ARCHIVE_DIR,
                    suffix='_face',
                    filename=composite_name,
                )
            request_id = normalize_request_id(action.get('request_id'))
            records = [
                {
                    '_id': archive_id,
                    'archive_id': archive_id,
                    'name': f'facememe_{archive_id}',
                    'kind': 'facememe_transparent',
                    'user_id': action.get('user_id'),
                    'source_action_id': action['_id'],
                    'filename': transparent_name,
                    'related_archive_id': composite_id,
                    'state': 'complete',
                    'created_at': datetime.now(timezone.utc),
                },
                {
                    '_id': composite_id,
                    'archive_id': composite_id,
                    'name': f'facememe_{archive_id}_face',
                    'kind': 'facememe_face',
                    'user_id': action.get('user_id'),
                    'source_action_id': action['_id'],
                    'filename': composite_name,
                    'related_archive_id': archive_id,
                    'state': 'complete',
                    'created_at': datetime.now(timezone.utc),
                },
            ]
            if request_id:
                for archive_record in records:
                    archive_record['source_request_id'] = request_id
            _migrate_archive_filename(transparent_record, transparent_name)
            _migrate_archive_filename(composite_record, composite_name)
            _ensure_backfill_archive_records(records)
            for record in records:
                updated = colmemearchives.update_one(
                    {'_id': record['_id']},
                    {'$set': {'state': 'complete'}},
                )
                if updated.matched_count != 1:
                    raise RuntimeError('Facememe archive identity could not be completed')
            store_archive_thumbnail(composite_bytes, FACEMEME_ARCHIVE_DIR, composite_name)
            duplicate = (
                existing_transparent is not None
                and existing_composite is not None
                and transparent_record is not None
                and composite_record is not None
                and not created_transparent
                and not created_composite
            )
            return jsonify({'status': 'ok', 'duplicate': duplicate}), 200 if duplicate else 201
        except ValueError as error:
            logger.exception('Could not save historical Facememe archive for action %s', action_id)
            return jsonify({
                'message': f'Facememe archive could not be saved: '
                f'{_archive_failure_detail(error)}',
            }), 409
        except Exception as error:
            logger.exception('Could not save historical Facememe archive for action %s', action_id)
            return jsonify({
                'message': f'Facememe archive could not be saved: '
                f'{_archive_failure_detail(error)}',
            }), 503

    @app.route('/chathistory')
    def chathistory():
        try:
            return dumps(add_current_ranks(list(lastmessages)))
        except Exception as e:
            logger.error(f"/chathistory error: {e}")
            return dumps([])

    @app.route('/chat-message', methods=['POST'])
    def send_chat_message():
        account = get_session_user()
        if not account:
            return jsonify({'status': 'error', 'message': 'Login required. Refresh and log in again.'}), 401
        result, chat_message = _save_chat_message(account, request.get_json(silent=True), socketio)
        if result['status'] != 'ok':
            return jsonify(result), 400
        return jsonify({**result, 'chat_message': chat_message})

    @app.route('/chat-message/delete', methods=['POST'])
    def delete_chat_message_http():
        # used when the chat socket is not connected
        account = get_session_user()
        if not account:
            return jsonify({'status': 'error', 'message': 'Login required. Refresh and log in again.'}), 401
        data = request.get_json(silent=True)
        message_id = data.get('messageId') if isinstance(data, dict) else None
        if not isinstance(message_id, str) or not ObjectId.is_valid(message_id):
            return jsonify({'status': 'error', 'message': 'Select a valid message'}), 400
        result = delete_chat_message_for(account, message_id, data.get('hideDeleted') is True)
        return jsonify(result), 200 if result['status'] == 'ok' else 400

    @app.route('/tts/done/<ttsmemeid>', methods=['PUT'])
    def ttsdonettsmemeid(ttsmemeid):
        try:
            oid = ObjectId(ttsmemeid)
            colttsmeme.update_one({'_id': oid}, {'$set': {'done': True}})
            return jsonify({'status': 'ok'})
        except Exception as e:
            logger.error(f"/tts done error: {e}")
            return jsonify({'status': 'bad id'}), 400

    @app.route('/img/<path:filename>')
    def servepublicimage(filename):
        public_path = normalize_imagememe_public_path(f'img/{filename}')
        for kind, directory in archive_dirs.items():
            prefix = f'img/meme/{kind}/archive/'
            if public_path.startswith(prefix):
                try:
                    image = open_archive_file(directory, public_path[len(prefix):])
                except ValueError:
                    return jsonify({'message': 'Image not found'}), 404
                except OSError as error:
                    if error.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
                        return jsonify({'message': 'Image not found'}), 404
                    logger.exception('Could not read archive image')
                    return jsonify({'message': 'Could not load image'}), 500
                return send_file(
                    image,
                    mimetype='image/gif' if public_path.lower().endswith('.gif') else 'image/png',
                    download_name=os.path.basename(public_path),
                )
        return send_from_directory(PUBLIC_DIR, public_path)

    @app.route('/sounds/<path:filename>')
    def servepublicsound(filename):
        return send_from_directory(os.path.join(PUBLIC_DIR, 'sounds'), filename)

    @app.route('/emoji/<name>')
    def emojiname(name):
        for ext in ['.jpg', '.png', '.gif']:
            filename = f"{name}{ext}"
            path = os.path.join(EMOJIDIR, filename)
            if os.path.isfile(path):
                return jsonify({'url': emoji_public_url(filename)})
        return jsonify({'url': None})

    @app.route('/api/list-emojis')
    def listemojis():
        if os.path.exists(EMOJIDIR):
            emojis = [os.path.splitext(f)[0] for f in os.listdir(EMOJIDIR)
                      if os.path.splitext(f)[1].lower() in ['.jpg', '.png', '.gif']]
            return jsonify(emojis)
        return jsonify([])

    @app.route('/public-emojis')
    def publicemojis():
        if not os.path.isdir(EMOJIDIR):
            return jsonify([])
        filenames = {}
        for filename in sorted(os.listdir(EMOJIDIR)):
            name, extension = os.path.splitext(filename)
            if extension.lower() not in {'.jpg', '.png', '.gif'}:
                continue
            if name not in filenames or extension.lower() == '.jpg':
                filenames[name] = filename
        response = jsonify([
            {
                'name': name,
                'url': emoji_public_url(filename),
            }
            for name, filename in sorted(filenames.items())
        ])
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/usable-emojis')
    @require_login
    def usableemojis():
        account = get_session_user()
        try:
            pricing = load_point_pricing()
            assets = list_usable_assets(account, 'emoji')
            return jsonify([serialize_asset(asset, 'emoji', pricing) for asset in assets])
        except ValueError as error:
            return jsonify({'message': str(error)}), 503
        except Exception:
            logger.exception("Could not load usable emojis for account %s", account.get('_id'))
            return jsonify({'message': 'Usable emojis could not be loaded'}), 503

    @app.route('/shop/catalog')
    @require_login
    def shopcatalog():
        account = get_session_user()
        try:
            pricing = load_point_pricing()
            catalog = list_shop_assets(account)
            catalog['proposal_prices'] = pricing['proposal_rewards']
            catalog['button_price'] = pricing['catalog']['button']['press']
            return jsonify(catalog)
        except ValueError as error:
            return jsonify({'message': str(error)}), 503
        except Exception:
            logger.exception("Could not load shop catalog for account %s", account.get('_id'))
            return jsonify({'message': 'Shop catalog could not be loaded'}), 503

    @app.route('/shop/button/press', methods=['POST'])
    @require_login
    def shop_button_press():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({
                'status': 'error',
                'message': 'Request body must be an object',
            }), 400
        try:
            result, status = press_point_shop_button(
                account,
                data.get('request_id'),
                socketio,
            )
        except Exception:
            logger.exception(
                'Button press failed for account %s',
                account.get('_id') if isinstance(account, dict) else None,
            )
            return jsonify({
                'status': 'error',
                'code': 'button_press_pending',
                'message': 'Button press could not be confirmed; retry it shortly.',
            }), 503
        return jsonify(result), status

    @app.route('/account/theme', methods=['GET', 'PUT'])
    @require_login
    def accounttheme():
        account = get_session_user()
        if not account:
            return jsonify({'message': 'Login required'}), 401
        try:
            themes = list_shop_assets(account)['theme']
            if request.method == 'GET':
                selected_theme_id = str(account.get('theme_id') or STANDARD_THEME_ID)
                selected = next(
                    (theme for theme in themes if theme['asset_id'] == selected_theme_id and theme['owned']),
                    None,
                )
                if not selected:
                    selected_theme_id = str(STANDARD_THEME_ID)
                return jsonify({
                    'themes': themes,
                    'selected_theme_id': selected_theme_id,
                })

            data = request.get_json(silent=True)
            theme_id = data.get('theme_id') if isinstance(data, dict) else None
            if not isinstance(theme_id, str) or not ObjectId.is_valid(theme_id):
                return jsonify({'message': 'Choose a valid theme'}), 400
            theme_object_id = ObjectId(theme_id)
            theme = colthemes.find_one({'_id': theme_object_id})
            if not theme:
                return jsonify({'message': 'Theme not found'}), 404
            if (
                theme.get('is_standard') is not True
                and not has_permission(account, 'admin_console')
                and not colassetownership.find_one({
                    'user_id': account['_id'],
                    'asset_type': 'theme',
                    'asset_id': theme_object_id,
                })
            ):
                return jsonify({'message': 'Purchase this theme before selecting it'}), 403
            colusers.update_one(
                {'_id': account['_id']},
                {'$set': {'theme_id': str(theme_object_id)}},
            )
            if str(account.get('theme_id') or '') != str(theme_object_id):
                record_activity(
                    colactivityevents, account['_id'], 'theme_equip', str(theme_object_id),
                    meta={'standard': theme.get('is_standard') is True},
                )
            return jsonify({'selected_theme_id': str(theme_object_id)})
        except ValueError as error:
            return jsonify({'message': str(error)}), 503
        except Exception:
            logger.exception("Could not load or save theme preference for account %s", account.get('_id'))
            return jsonify({'message': 'Theme preference could not be saved'}), 503

    @app.route('/shop/obs/reward', methods=['POST'])
    @require_login
    def shop_obs_reward():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'status': 'error', 'message': 'Request body must be an object'}), 400

        request_id = normalize_request_id(data.get('request_id'))
        reward_type = data.get('type')
        if not request_id or reward_type not in OBS_SHOP_REWARD_TYPES:
            return jsonify({'status': 'error', 'message': 'Choose a valid OBS reward'}), 400

        allowed_fields = {'request_id', 'type', 'expected_price'}
        if reward_type == 'resize':
            allowed_fields.update({'x_ratio', 'y_ratio'})
        elif reward_type == 'rotate':
            allowed_fields.add('degrees')
        elif reward_type == 'camera_filter':
            allowed_fields.update({'preset_name', 'filter_settings'})
        elif reward_type in {'video_show', 'video_hide'}:
            allowed_fields.add('video_slug')
        if set(data) - allowed_fields:
            return jsonify({'status': 'error', 'message': 'Unexpected OBS reward option'}), 400

        reward = {'type': reward_type}
        video_slug = None
        video_document = None
        if reward_type in {'video_show', 'video_hide'}:
            video_slug = data.get('video_slug')
            if (
                not isinstance(video_slug, str)
                or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', video_slug)
            ):
                return jsonify({'status': 'error', 'message': 'Choose a configured OBS video'}), 400
            reward['video_slug'] = video_slug
        filter_settings = None
        if reward_type == 'camera_filter':
            preset_name = data.get('preset_name')
            manual_settings = data.get('filter_settings')
            if (preset_name is None) == (manual_settings is None):
                return jsonify({
                    'status': 'error',
                    'message': 'Choose one camera filter preset or enter manual settings',
                }), 400
            if preset_name is not None:
                if (
                    not isinstance(preset_name, str)
                    or not preset_name.strip()
                    or len(preset_name) > 80
                ):
                    return jsonify({
                        'status': 'error',
                        'message': 'Choose a configured camera filter preset',
                    }), 400
                try:
                    preset = next(
                        (
                            item for item in load_obs_filter_presets()
                            if item['name'] == preset_name
                        ),
                        None,
                    )
                except Exception:
                    logger.exception('Could not load camera filter preset for purchase')
                    return jsonify({
                        'status': 'error',
                        'message': 'Camera filter presets could not be loaded.',
                    }), 503
                if preset is None:
                    return jsonify({
                        'status': 'error',
                        'code': 'action_unavailable',
                        'message': 'This camera filter preset is not configured.',
                    }), 403
                filter_settings = preset['settings']
                reward['preset_name'] = preset_name
            else:
                try:
                    filter_settings = validate_obs_filter_parameters(manual_settings)
                except ValueError as error:
                    return jsonify({'status': 'error', 'message': str(error)}), 400
                reward['filter_settings'] = filter_settings
        if reward_type == 'resize':
            for axis in ('x', 'y'):
                ratio = data.get(f'{axis}_ratio')
                if isinstance(ratio, bool):
                    return jsonify({
                        'status': 'error',
                        'message': f'Enter a valid camera {axis.upper()} ratio',
                    }), 400
                try:
                    ratio = float(ratio)
                except (TypeError, ValueError):
                    return jsonify({
                        'status': 'error',
                        'message': f'Enter a valid camera {axis.upper()} ratio',
                    }), 400
                if not math.isfinite(ratio) or not 0.5 <= ratio <= 5:
                    return jsonify({
                        'status': 'error',
                        'message': f'Camera {axis.upper()} ratio must be from 0.5 to 5.',
                    }), 400
                reward[f'{axis}_ratio'] = ratio
        elif reward_type == 'rotate':
            degrees = data.get('degrees')
            if (
                isinstance(degrees, bool)
                or not isinstance(degrees, int)
                or degrees not in {90, 180, 270}
            ):
                return jsonify({'status': 'error', 'message': 'Choose a rotation of 90, 180, or 270 degrees'}), 400
            reward['degrees'] = degrees

        try:
            pricing = load_point_pricing()['obs_rewards']
        except ValueError as error:
            logger.error('OBS reward pricing is invalid: %s', error)
            return jsonify({'status': 'error', 'message': 'OBS rewards are not configured correctly'}), 503
        expected_price = data.get('expected_price')
        profile = role_permissions(account)
        capabilities = profile.get('capabilities', {}) if profile else {}
        price_key = obs_reward_price_key(
            reward_type,
            preset=bool(reward.get('preset_name')),
        )
        price = apply_send_your_chaos_price(
            pricing['prices'][price_key],
            capabilities,
        )
        if isinstance(expected_price, bool) or not isinstance(expected_price, int):
            return jsonify({'status': 'error', 'message': 'A valid expected price is required'}), 400

        def finish_job(job, result):
            if job.get('execution_state') == 'pending':
                processor = (
                    process_obs_camera_filter_job
                    if reward_type == 'camera_filter'
                    else process_obs_video_bulk_reward_job
                    if reward_type in {'video_show_all', 'video_hide_all'}
                    else process_obs_reward_job
                )
                processor(job['_id'], socketio)
                job = colobsrewardjobs.find_one({'_id': job['_id']}) or job
            if (
                job.get('execution_state') == 'uncertain'
                and job.get('refund_status') not in {'refunded', 'not_required'}
            ):
                refund_uncertain_obs_reward(job, socketio)
                job = colobsrewardjobs.find_one({'_id': job['_id']}) or job
            response = {
                'status': 'ok',
                'points': result.get('points', account.get('points', 0)),
                'charged': result.get('charged', False),
                'execution_state': job.get('execution_state', 'unknown'),
            }
            if response['execution_state'] == 'uncertain':
                if job.get('refund_status') == 'refunded':
                    current_user = colusers.find_one({'_id': account['_id']}) or account
                    response['points'] = current_user.get('points', response['points'])
                    response['charged'] = False
                    response['message'] = (
                        'Purchase recorded, but OBS did not confirm the result. '
                        'Your points have been returned.'
                    )
                elif job.get('refund_status') == 'not_required':
                    response['charged'] = False
                    response['message'] = (
                        'OBS did not confirm the result. It will not be repeated automatically. '
                        'No points were charged.'
                    )
                else:
                    response['message'] = (
                        'Purchase recorded, but OBS did not confirm the result. '
                        'It will not be repeated automatically. Your points are being returned; '
                        'the refund will be retried.'
                    )
            elif response['execution_state'] == 'pending':
                response['message'] = 'Purchase recorded and queued for OBS.'
            elif response['execution_state'] == 'processing':
                response['message'] = 'Purchase recorded and OBS is processing it.'
            elif response['execution_state'] == 'applied':
                response['message'] = 'OBS reward applied.'
            elif response['execution_state'] == 'expired':
                response['message'] = (
                    'This OBS reward has expired and will not be replayed. '
                    'Submit a new purchase if you still want it.'
                )
            return jsonify(response), 200

        existing_job = colobsrewardjobs.find_one({
            'user_id': account['_id'],
            'request_id': request_id,
        })
        if existing_job:
            expected_action_type = (
                'obs_video_reward'
                if reward_type in {'video_show', 'video_hide'}
                else 'obs_video_bulk_reward'
                if reward_type in {'video_show_all', 'video_hide_all'}
                else 'obs_camera_filter'
                if reward_type == 'camera_filter'
                else 'obs_reward'
            )
            if (
                existing_job.get('action_type') != expected_action_type
                or existing_job.get('reward') != reward
            ):
                return jsonify({
                    'status': 'error',
                    'code': 'request_id_conflict',
                    'message': 'This request ID belongs to a different OBS reward.',
                }), 409
            duplicate_fields = (
                ('action_type', 'reward', 'video_targets', 'desired_enabled')
                if expected_action_type == 'obs_video_bulk_reward'
                else ('action_type', 'reward', 'target', 'video_slug', 'desired_enabled')
                if expected_action_type == 'obs_video_reward'
                else (
                    'action_type',
                    'reward',
                    'target',
                    'duration_seconds',
                    'filter_settings',
                )
                if expected_action_type == 'obs_camera_filter'
                else ('action_type', 'reward', 'target', 'duration_seconds')
            )
            duplicate_document = {
                key: existing_job[key]
                for key in duplicate_fields
                if key in existing_job
            }
            duplicate_document['timestamp'] = datetime.now(timezone.utc)
            try:
                result, status = accept_paid_action(
                    colobsrewardjobs,
                    account,
                    request_id,
                    duplicate_document,
                    socketio,
                    point_cost_override=existing_job['point_cost'],
                )
            except Exception:
                logger.exception('Could not confirm OBS reward retry for account %s', account.get('_id'))
                return jsonify({
                    'status': 'error',
                    'message': 'OBS reward status could not be confirmed. Retry the same request.',
                }), 503
            if status != 200:
                return jsonify(result), status
            if expected_action_type == 'obs_video_reward':
                return finish_obs_media_action(
                    existing_job,
                    result,
                    account,
                    socketio,
                    process_obs_video_reward_job,
                    'OBS video reward applied.',
                )
            if expected_action_type == 'obs_video_bulk_reward':
                return finish_obs_media_action(
                    existing_job,
                    result,
                    account,
                    socketio,
                    process_obs_video_bulk_reward_job,
                    'OBS video visibility updated.',
                )
            return finish_job(existing_job, result)

        if reward_type == 'resize':
            for axis in ('x', 'y'):
                ratio = reward[f'{axis}_ratio']
                minimum = pricing[f'minimum_{axis}_ratio']
                maximum = pricing[f'maximum_{axis}_ratio']
                if not minimum <= ratio <= maximum:
                    return jsonify({
                        'status': 'error',
                        'message': (
                            f"Camera {axis.upper()} ratio must be from "
                            f"{minimum} to {maximum}."
                        ),
                    }), 400
        if price == -1:
            return jsonify({
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'This OBS reward is currently unavailable.',
            }), 403
        if expected_price != price:
            return jsonify({
                'status': 'error',
                'code': 'price_changed',
                'message': 'The reward price changed. Refresh Annoy the Streamer and try again.',
            }), 409
        if reward_type == 'camera_on':
            active_camera_off = colobsrewardjobs.find_one({
                'action_type': 'obs_reward',
                'reward.type': 'camera_off',
                'execution_state': {'$in': ['pending', 'processing']},
            })
            if active_camera_off:
                return jsonify({
                    'status': 'error',
                    'code': 'camera_off_busy',
                    'message': 'Wait for the camera-off reward to finish before turning the camera on.',
                }), 409
        if reward_type in {'video_show', 'video_hide'}:
            video = colobsvideos.find_one({'slug': video_slug})
            video_document = serialize_obs_video(video)
            if video_document is None:
                return jsonify({
                    'status': 'error',
                    'code': 'action_unavailable',
                    'message': 'This OBS video is not configured.',
                }), 403
            active_job = colobsrewardjobs.find_one({
                'action_type': 'obs_video_reward',
                'video_slug': video_slug,
                'execution_state': {'$in': ['pending', 'processing', 'uncertain']},
            })
            if active_job:
                return jsonify({
                    'status': 'error',
                    'code': 'obs_video_busy',
                    'message': 'This OBS video already has a reward being processed.',
                }), 409
            try:
                get_scene_item_enabled(video_document['target'])
            except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
                logger.exception('Could not verify the configured OBS video for a reward')
                return jsonify({
                    'status': 'error',
                    'code': 'obs_unavailable',
                    'message': 'OBS is currently unavailable. No points were charged.',
                }), 503
            desired_enabled = reward_type == 'video_show'
            document = {
                'action_type': 'obs_video_reward',
                'reward': reward,
                'video_slug': video_slug,
                'target': video_document['target'],
                'desired_enabled': desired_enabled,
                'execution_state': 'pending',
                'timestamp': datetime.now(timezone.utc),
            }
            try:
                result, status = accept_paid_action(
                    colobsrewardjobs,
                    account,
                    request_id,
                    document,
                    socketio,
                    point_cost_override=price,
                )
            except Exception:
                logger.exception('Could not accept OBS video reward for account %s', account.get('_id'))
                return jsonify({
                    'status': 'error',
                    'message': 'OBS video reward purchase could not be confirmed. Retry the same request.',
                }), 503
            if status != 200:
                return jsonify(result), status
            job = colobsrewardjobs.find_one({
                'user_id': account['_id'],
                'request_id': request_id,
            })
            if not job:
                logger.error('Accepted OBS video reward could not be loaded for request %s', request_id)
                return jsonify({
                    'status': 'error',
                    'message': 'OBS video reward was accepted but its status could not be loaded.',
                }), 503
            return finish_obs_media_action(
                job,
                result,
                account,
                socketio,
                process_obs_video_reward_job,
                f"{video_document['display_name']} {'shown' if desired_enabled else 'hidden'}.",
            )
        if reward_type in {'video_show_all', 'video_hide_all'}:
            if has_active_obs_video_reward():
                return jsonify({
                    'status': 'error',
                    'code': 'obs_video_busy',
                    'message': 'Wait for outstanding OBS video rewards to finish.',
                }), 409
            desired_enabled = reward_type == 'video_show_all'
            video_targets = []
            try:
                configured_videos = colobsvideos.find({
                    'available': {'$ne': False},
                }).sort('created_at', 1)
                for video in configured_videos:
                    serialized = serialize_obs_video(video)
                    if serialized is None:
                        continue
                    previous_enabled = get_scene_item_enabled(serialized['target'])
                    video_targets.append({
                        'video_slug': serialized['slug'],
                        'target': serialized['target'],
                        'previous_enabled': previous_enabled,
                    })
            except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
                logger.exception('Could not verify configured OBS videos for a bulk reward')
                return jsonify({
                    'status': 'error',
                    'code': 'obs_unavailable',
                    'message': 'OBS is currently unavailable. No points were charged.',
                }), 503
            except Exception:
                logger.exception('Could not load configured OBS videos for a bulk reward')
                return jsonify({
                    'status': 'error',
                    'code': 'obs_unavailable',
                    'message': 'Configured OBS videos could not be verified. No points were charged.',
                }), 503
            if not video_targets:
                return jsonify({
                    'status': 'error',
                    'code': 'action_unavailable',
                    'message': 'No configured OBS videos are available.',
                }), 403
            document = {
                'action_type': 'obs_video_bulk_reward',
                'reward': reward,
                'video_targets': video_targets,
                'desired_enabled': desired_enabled,
                'execution_state': 'pending',
                'timestamp': datetime.now(timezone.utc),
            }
            try:
                result, status = accept_paid_action(
                    colobsrewardjobs,
                    account,
                    request_id,
                    document,
                    socketio,
                    point_cost_override=price,
                )
            except Exception:
                logger.exception('Could not accept OBS bulk video reward for account %s', account.get('_id'))
                return jsonify({
                    'status': 'error',
                    'message': 'OBS video reward purchase could not be confirmed. Retry the same request.',
                }), 503
            if status != 200:
                return jsonify(result), status
            job = colobsrewardjobs.find_one({
                'user_id': account['_id'],
                'request_id': request_id,
            })
            if not job:
                logger.error('Accepted OBS bulk video reward could not be loaded for request %s', request_id)
                return jsonify({
                    'status': 'error',
                    'message': 'OBS video reward was accepted but its status could not be loaded.',
                }), 503
            return finish_obs_media_action(
                job,
                result,
                account,
                socketio,
                process_obs_video_bulk_reward_job,
                f"All OBS videos {'shown' if desired_enabled else 'hidden'}.",
            )
        target = obs_target_document()
        if target is None:
            return jsonify({
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'OBS rewards are not available yet.',
            }), 503
        if reward_type == 'camera_filter':
            if not restore_expired_obs_camera_filter():
                return jsonify({
                    'status': 'error',
                    'code': 'obs_unavailable',
                    'message': 'The previous camera filter could not be reset. No points were charged.',
                }), 503
            active_filter_job = colobsrewardjobs.find_one({
                'action_type': 'obs_camera_filter',
                'execution_state': {'$in': ['pending', 'processing', 'uncertain']},
            })
            if active_filter_job:
                return jsonify({
                    'status': 'error',
                    'code': 'camera_filter_busy',
                    'message': 'A camera filter purchase is already being processed.',
                }), 409
        try:
            if reward_type == 'camera_filter':
                get_camera_filter_state(target)
            else:
                get_scene_item_state(target)
        except OBSRequestError:
            logger.exception('Could not verify the configured OBS camera for a reward')
            return jsonify({
                'status': 'error',
                'code': 'obs_configuration',
                'message': 'The configured OBS camera or filter is unavailable. No points were charged.',
            }), 503
        except (OBSConfigurationError, OBSConnectionError):
            logger.exception('Could not verify the configured OBS camera for a reward')
            return jsonify({
                'status': 'error',
                'code': 'obs_unavailable',
                'message': 'OBS is currently unavailable. No points were charged.',
            }), 503

        document = {
            'action_type': (
                'obs_camera_filter'
                if reward_type == 'camera_filter'
                else 'obs_reward'
            ),
            'reward': reward,
            'target': target,
            'duration_seconds': pricing['camera_effect_durations'][OBS_DURATION_CATEGORIES[reward_type]],
            'execution_state': 'pending',
            'timestamp': datetime.now(timezone.utc),
        }
        if reward_type == 'camera_filter':
            document['filter_settings'] = filter_settings
        owner = acquire_obs_effect_lock()
        if not owner:
            return jsonify({
                'status': 'error',
                'message': 'A camera reward is being processed. No points were charged.',
            }), 409
        try:
            if obs_target_document() != target:
                return jsonify({
                    'status': 'error',
                    'message': 'The OBS camera changed. Please retry. No points were charged.',
                }), 409
            result, status = accept_paid_action(
                colobsrewardjobs,
                account,
                request_id,
                document,
                socketio,
                point_cost_override=price,
            )
        except Exception:
            logger.exception('Could not accept OBS reward for account %s', account.get('_id'))
            return jsonify({
                'status': 'error',
                'message': 'OBS reward purchase could not be confirmed. Retry the same request.',
            }), 503
        finally:
            release_obs_effect_lock(owner)
        if status != 200:
            return jsonify(result), status

        job = colobsrewardjobs.find_one({
            'user_id': account['_id'],
            'request_id': request_id,
        })
        if not job:
            logger.error('Accepted OBS reward job could not be loaded for request %s', request_id)
            return jsonify({
                'status': 'error',
                'message': 'OBS reward purchase was accepted but its status could not be loaded.',
            }), 503

        return finish_job(job, result)

    @app.route('/shop/obs/mic-state', methods=['GET'])
    @require_login
    def shop_obs_mic_state():
        source_name = obs_mic_source()
        if source_name is None:
            return jsonify({'message': 'No OBS microphone is configured'}), 404
        try:
            muted = get_mic_state(source_name)['muted']
        except (OBSConfigurationError, OBSConnectionError, OBSRequestError):
            logger.exception('Could not read the configured OBS microphone state')
            return jsonify({'message': 'OBS microphone state could not be loaded'}), 503
        return jsonify({'muted': muted})

    @app.route('/shop/obs/mic', methods=['POST'])
    @require_login
    def shop_obs_mic():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'status': 'error', 'message': 'Request body must be an object'}), 400
        request_id = normalize_request_id(data.get('request_id'))
        reward_type = data.get('type')
        if not request_id or reward_type not in MIC_REWARD_TYPES:
            return jsonify({'status': 'error', 'message': 'Choose a valid microphone reward'}), 400
        allowed_fields = {'request_id', 'type', 'expected_price'}
        if reward_type == 'mic_filter':
            allowed_fields.add('preset_name')
        elif reward_type == 'mic_filter_custom':
            allowed_fields.add('semitones')
        if set(data) - allowed_fields:
            return jsonify({'status': 'error', 'message': 'Unexpected microphone reward option'}), 400
        reward = {'type': reward_type}
        if reward_type == 'mic_filter':
            preset_name = data.get('preset_name')
            if preset_name not in (MIC_DEFAULT_PRESET, *MIC_EFFECT_PRESETS):
                return jsonify({'status': 'error', 'message': 'Choose a microphone filter'}), 400
            reward['preset_name'] = preset_name
        elif reward_type == 'mic_filter_custom':
            semitones = data.get('semitones')
            if (
                isinstance(semitones, bool)
                or not isinstance(semitones, int)
                or not MIC_SEMITONE_RANGE[0] <= semitones <= MIC_SEMITONE_RANGE[1]
            ):
                return jsonify({
                    'status': 'error',
                    'message': 'Choose a pitch from -12 to 12 semitones',
                }), 400
            reward['semitones'] = semitones
        kind = MIC_REWARD_TYPES[reward_type]
        try:
            pricing = load_point_pricing()['obs_rewards']
        except ValueError as error:
            logger.error('OBS reward pricing is invalid: %s', error)
            return jsonify({'status': 'error', 'message': 'OBS rewards are not configured correctly'}), 503
        profile = role_permissions(account)
        capabilities = profile.get('capabilities', {}) if profile else {}
        price = apply_send_your_chaos_price(pricing['prices'][MIC_PRICE_KEYS[reward_type]], capabilities)
        expected_price = data.get('expected_price')
        if isinstance(expected_price, bool) or not isinstance(expected_price, int):
            return jsonify({'status': 'error', 'message': 'A valid expected price is required'}), 400
        if price == -1:
            return jsonify({
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'This microphone reward is currently unavailable.',
            }), 403
        if expected_price != price:
            return jsonify({
                'status': 'error',
                'code': 'price_changed',
                'message': 'The reward price changed. Refresh Annoy the Streamer and try again.',
            }), 409

        success_message = {
            'off': 'Microphone turned off.', 'on': 'Microphone turned on.',
        }.get(kind, 'Microphone filter applied.')
        existing_job = colobsrewardjobs.find_one({'user_id': account['_id'], 'request_id': request_id})
        if existing_job:
            if existing_job.get('action_type') != 'obs_mic_effect' or existing_job.get('reward') != reward:
                return jsonify({
                    'status': 'error',
                    'code': 'request_id_conflict',
                    'message': 'This request ID belongs to a different OBS reward.',
                }), 409
            document = {
                key: existing_job[key]
                for key in ('action_type', 'reward', 'source_name', 'duration_seconds')
                if key in existing_job
            }
            document['timestamp'] = datetime.now(timezone.utc)
            result, status = accept_paid_action(
                colobsrewardjobs, account, request_id, document, socketio,
                point_cost_override=price,
            )
            if status != 200:
                return jsonify(result), status
            job = colobsrewardjobs.find_one({'_id': existing_job['_id']}) or existing_job
            return jsonify(finish_obs_media_action(
                job, result, account, socketio, process_obs_mic_effect_job, success_message,
            ))

        source_name = obs_mic_source()
        if source_name is None:
            return jsonify({
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'Microphone rewards are not available yet.',
            }), 503
        if not restore_expired_obs_mic_effects():
            return jsonify({
                'status': 'error',
                'code': 'obs_unavailable',
                'message': 'The previous microphone effect could not be reset. No points were charged.',
            }), 503
        if colobsrewardjobs.find_one({
            'action_type': 'obs_mic_effect',
            'execution_state': {'$in': ['pending', 'processing']},
        }):
            return jsonify({
                'status': 'error',
                'code': 'mic_effect_busy',
                'message': 'A microphone purchase is already being processed.',
            }), 409
        try:
            mic_state = get_mic_state(source_name)
        except OBSRequestError:
            logger.exception('Could not verify the configured OBS microphone for a reward')
            return jsonify({
                'status': 'error',
                'code': 'obs_configuration',
                'message': 'The configured OBS microphone is unavailable. No points were charged.',
            }), 503
        except (OBSConfigurationError, OBSConnectionError):
            logger.exception('Could not verify the configured OBS microphone for a reward')
            return jsonify({
                'status': 'error',
                'code': 'obs_unavailable',
                'message': 'OBS is currently unavailable. No points were charged.',
            }), 503

        if kind in {'off', 'on'} and mic_state['muted'] == (kind == 'off'):
            return jsonify({
                'status': 'error',
                'code': 'mic_state_changed',
                'muted': mic_state['muted'],
                'message': f"The microphone is already {'off' if mic_state['muted'] else 'on'}. No points were charged.",
            }), 409
        if (
            reward_type == 'mic_filter'
            and reward['preset_name'] != MIC_DEFAULT_PRESET
            and reward['preset_name'] not in mic_state['filters']
        ):
            return jsonify({
                'status': 'error',
                'code': 'obs_configuration',
                'message': 'This microphone filter is not set up in OBS. No points were charged.',
            }), 503
        document = {
            'action_type': 'obs_mic_effect',
            'reward': reward,
            'source_name': source_name,
            'duration_seconds': pricing['mic_effect_durations'][kind],
            'execution_state': 'pending',
            'timestamp': datetime.now(timezone.utc),
        }
        owner = acquire_obs_effect_lock()
        if not owner:
            return jsonify({
                'status': 'error',
                'message': 'An OBS reward is being processed. No points were charged.',
            }), 409
        try:
            if obs_mic_source() != source_name:
                return jsonify({
                    'status': 'error',
                    'message': 'The OBS microphone changed. Please retry. No points were charged.',
                }), 409
            result, status = accept_paid_action(
                colobsrewardjobs, account, request_id, document, socketio,
                point_cost_override=price,
            )
        except Exception:
            logger.exception('Could not accept OBS microphone reward for account %s', account.get('_id'))
            return jsonify({
                'status': 'error',
                'message': 'Microphone reward purchase could not be confirmed. Retry the same request.',
            }), 503
        finally:
            release_obs_effect_lock(owner)
        if status != 200:
            return jsonify(result), status
        job = colobsrewardjobs.find_one({'user_id': account['_id'], 'request_id': request_id})
        if not job:
            logger.error('Accepted OBS microphone reward could not be loaded for request %s', request_id)
            return jsonify({
                'status': 'error',
                'message': 'Microphone reward was accepted but its status could not be loaded.',
            }), 503
        return jsonify(finish_obs_media_action(
            job, result, account, socketio, process_obs_mic_effect_job, success_message,
        ))

    @app.route('/shop/obs/jumpscare', methods=['POST'])
    @require_login
    def shop_obs_jumpscare():
        account = get_session_user()
        if request.content_length and request.content_length > MAX_JUMPSCARE_IMAGE_BYTES + 1024 * 1024:
            return jsonify({'status': 'error', 'message': 'Jumpscare photos must be no larger than 16 MB'}), 413
        request_id = normalize_request_id(request.form.get('request_id'))
        if not request_id:
            return jsonify({'status': 'error', 'message': 'A valid request ID is required'}), 400
        upload = request.files.get('file')
        source_url = request.form.get('source_url', '').strip()
        preset_name = request.form.get('preset_name', '').strip()
        selected_sources = int(bool(upload)) + int(bool(source_url)) + int(bool(preset_name))
        if selected_sources != 1:
            return jsonify({
                'status': 'error',
                'message': 'Choose a saved jumpscare, photo file, or image URL.',
            }), 400
        expected_price_raw = request.form.get('expected_price')
        try:
            expected_price = int(expected_price_raw)
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'A valid expected price is required'}), 400

        try:
            pricing = load_point_pricing()['obs_rewards']
        except ValueError as error:
            return jsonify({'status': 'error', 'message': str(error)}), 400
        except Exception:
            logger.exception('Could not prepare OBS jumpscare photo for account %s', account.get('_id'))
            return jsonify({'status': 'error', 'message': 'Jumpscare photo could not be prepared'}), 503

        profile = role_permissions(account)
        capabilities = profile.get('capabilities', {}) if profile else {}
        preset = None
        hold_seconds = pricing['jumpscare_hold_seconds']
        fade_seconds = pricing['jumpscare_fade_seconds']
        raw_price = pricing['prices'][obs_reward_price_key('jumpscare', preset=False)]
        if preset_name:
            try:
                preset = colobsjumpscarepresets.find_one({'name': preset_name})
            except Exception:
                logger.exception('Could not load OBS jumpscare preset for account %s', account.get('_id'))
                return jsonify({'status': 'error', 'message': 'Jumpscare photo could not be prepared'}), 503
            if not preset:
                return jsonify({
                    'status': 'error',
                    'message': 'The selected jumpscare is no longer available.',
                }), 404
            preset_settings = resolve_jumpscare_preset_settings(preset, pricing)
            raw_price = preset_settings['use_price']
            hold_seconds = preset_settings['hold_seconds']
            fade_seconds = preset_settings['fade_seconds']
        price = apply_send_your_chaos_price(raw_price, capabilities)
        if price == -1:
            return jsonify({
                'status': 'error',
                'code': 'action_unavailable',
                'message': 'The jumpscare reward is currently unavailable.',
            }), 403
        if expected_price != price:
            return jsonify({
                'status': 'error',
                'code': 'price_changed',
                'message': 'The reward price changed. Refresh Annoy the Streamer and try again.',
            }), 409
        if not jumpscare_overlay_clients:
            return jsonify({
                'status': 'error',
                'code': 'overlay_unavailable',
                'message': 'The Jumpscare overlay page is not connected. No points were charged.',
            }), 503
        try:
            if preset is not None:
                with open(jumpscare_preset_image_path(preset.get('filename')), 'rb') as image_file:
                    content = image_file.read(MAX_JUMPSCARE_IMAGE_BYTES + 1)
                content, extension, image_sha256 = validate_jumpscare_photo_content(content)
            else:
                content, extension, image_sha256 = read_jumpscare_photo(upload, source_url)
        except ValueError as error:
            return jsonify({'status': 'error', 'message': str(error)}), 400
        except Exception:
            logger.exception('Could not prepare OBS jumpscare photo for account %s', account.get('_id'))
            return jsonify({'status': 'error', 'message': 'Jumpscare photo could not be prepared'}), 503

        request_hex = uuid.UUID(request_id).hex
        account_prefix = hashlib.sha256(str(account['_id']).encode('utf-8')).hexdigest()[:16]
        image_filename = f'{account_prefix}{request_hex}{image_sha256[:16]}.{extension}'
        reward = {'type': 'jumpscare', 'image_sha256': image_sha256}
        existing_job = colobsrewardjobs.find_one({
            'user_id': account['_id'],
            'request_id': request_id,
        })
        if existing_job and (
            existing_job.get('action_type') != 'obs_jumpscare'
            or existing_job.get('reward') != reward
        ):
            return jsonify({
                'status': 'error',
                'code': 'request_id_conflict',
                'message': 'This request ID belongs to a different OBS reward.',
            }), 409

        os.makedirs(JUMPSCARE_DIR, exist_ok=True)
        photo_path = jumpscare_photo_path(image_filename)
        created_photo = False
        terminal_existing_job = existing_job and existing_job.get('execution_state') in {
            'applied', 'uncertain', 'expired',
        }
        if not terminal_existing_job:
            try:
                if not os.path.exists(photo_path):
                    temporary_path = None
                    with tempfile.NamedTemporaryFile(
                        mode='wb',
                        delete=False,
                        dir=JUMPSCARE_DIR,
                        prefix='.ats-jumpscare-',
                    ) as temporary:
                        temporary_path = temporary.name
                        temporary.write(content)
                    os.replace(temporary_path, photo_path)
                    created_photo = True
            except OSError:
                if temporary_path and os.path.exists(temporary_path):
                    os.remove(temporary_path)
                logger.exception('Could not store temporary OBS jumpscare photo')
                return jsonify({
                    'status': 'error',
                    'message': 'Jumpscare photo could not be stored',
                }), 503

        now = datetime.now(timezone.utc)
        if existing_job:
            document = {
                key: existing_job[key]
                for key in (
                    'action_type',
                    'reward',
                    'image_filename',
                    'hold_seconds',
                    'fade_seconds',
                )
                if key in existing_job
            }
            document['timestamp'] = now
        else:
            document = {
                'action_type': 'obs_jumpscare',
                'reward': reward,
                'image_filename': image_filename,
                'hold_seconds': hold_seconds,
                'fade_seconds': fade_seconds,
                'cleanup_at': now + timedelta(
                    seconds=hold_seconds + fade_seconds + 5,
                ),
                'execution_state': 'pending',
                'timestamp': now,
            }
        try:
            result, status = accept_paid_action(
                colobsrewardjobs,
                account,
                request_id,
                document,
                socketio,
                point_cost_override=price,
            )
        except Exception:
            logger.exception('Could not accept OBS jumpscare for account %s', account.get('_id'))
            if created_photo:
                remove_jumpscare_photo(image_filename)
            return jsonify({
                'status': 'error',
                'message': 'Jumpscare purchase could not be confirmed. Retry the same request.',
            }), 503
        if status != 200:
            if created_photo:
                remove_jumpscare_photo(image_filename)
            return jsonify(result), status
        job = colobsrewardjobs.find_one({
            'user_id': account['_id'],
            'request_id': request_id,
        })
        if not job:
            logger.error('Accepted OBS jumpscare could not be loaded for request %s', request_id)
            return jsonify({
                'status': 'error',
                'message': 'Jumpscare purchase was accepted but its status could not be loaded.',
            }), 503
        record_activity(
            colactivityevents, account['_id'], 'jumpscare_sent',
            'preset' if preset is not None else 'custom',
            meta={'job_id': str(job['_id'])},
            request_id=f'jumpscare_sent:{request_id}',
        )
        return jsonify(finish_obs_media_action(
            job,
            result,
            account,
            socketio,
            process_obs_jumpscare_job,
            'Jumpscare played.',
        )), 200

    @app.route('/shop/purchase', methods=['POST'])
    @require_login
    def shoppurchase():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'status': 'error', 'message': 'Request body must be an object'}), 400
        if 'expected_price' not in data:
            return jsonify({'status': 'error', 'message': 'Expected price is required'}), 400
        try:
            result, status = purchase_catalog_asset(
                account,
                data.get('asset_type'),
                data.get('asset_id'),
                data.get('request_id'),
                data.get('expected_price'),
                socketio,
            )
        except Exception:
            logger.exception(
                "Shop purchase failed for account %s",
                account.get('_id') if isinstance(account, dict) else None,
            )
            return jsonify({
                'status': 'error',
                'message': 'Purchase could not be confirmed; retry it shortly.',
            }), 503
        if status == 200 and result.get('status') == 'ok' and data.get('asset_type') == 'emoji':
            try:
                asset_id = data.get('asset_id')
                emoji = colemojis.find_one({
                    '_id': ObjectId(asset_id),
                }) if isinstance(asset_id, str) and ObjectId.is_valid(asset_id) else None
                if emoji and isinstance(emoji.get('name'), str):
                    emoji_name = emoji['name']
                    colchat.update_many(
                        {'literal_emojis': emoji_name},
                        {'$pull': {'literal_emojis': emoji_name}},
                    )
                    for message in lastmessages:
                        if emoji_name in message.get('literal_emojis', []):
                            message['literal_emojis'] = [
                                name for name in message['literal_emojis']
                                if name != emoji_name
                            ]
                    socketio.emit('chat_history', add_current_ranks(list(lastmessages)))
            except Exception:
                logger.exception("Could not refresh chat rendering after emoji purchase")
                return jsonify({
                    'status': 'error',
                    'message': 'Purchase completed, but chat could not be refreshed. Reload the page.',
                }), 503
        return jsonify(result), status

    @app.route('/shop/propose', methods=['POST'])
    @require_login
    def shoppropose():
        account = get_session_user()
        if not isinstance(account, dict) or not isinstance(account.get('_id'), ObjectId):
            return jsonify({'status': 'error', 'message': 'Login required'}), 401
        if request.content_length and request.content_length > 17 * 1024 * 1024:
            return jsonify({'status': 'error', 'message': 'Upload is too large'}), 413

        data = request.form
        asset_type = data.get('asset_type')
        if asset_type not in {'emoji', 'sound'}:
            return jsonify({'status': 'error', 'message': 'Unsupported asset type'}), 400
        request_id = normalize_request_id(data.get('request_id'))
        if not request_id:
            return jsonify({'status': 'error', 'message': 'A valid request ID is required'}), 400

        user_id = account['_id']
        operation_id = f'asset-proposal:{asset_type}:{request_id}'
        transaction_id = operation_id
        collection = asset_collection(asset_type)
        ownership = {
            'user_id': user_id,
            'asset_type': asset_type,
        }
        existing = collection.find_one({
            'proposal_user_id': user_id,
            'proposal_request_id': request_id,
        })
        if existing and existing.get('proposal_state') in {'processing', 'complete'}:
            filename = existing.get('file')
            directory = SOUNDDIR if asset_type == 'sound' else EMOJIDIR
            if (
                not isinstance(filename, str)
                or os.path.basename(filename) != filename
                or not os.path.isfile(os.path.join(directory, filename))
            ):
                return jsonify({
                    'status': 'error',
                    'message': 'The submitted asset is still being processed. Contact an administrator if this persists.',
                }), 503
            ownership['asset_id'] = existing['_id']
            ensure_asset_ownership(ownership)
            if existing.get('proposal_state') != 'complete':
                collection.update_one(
                    {'_id': existing['_id'], 'proposal_state': 'processing'},
                    {'$set': {'proposal_state': 'complete'}},
                )
            record_point_transaction(
                user_id,
                transaction_id,
                f'{asset_type}_proposal',
                -existing['proposal_cost'],
                existing['proposal_balance_after'],
                asset_id=existing['_id'],
            )
            colusers.update_one(
                {'_id': user_id, 'pending_point_operation': operation_id},
                {'$unset': {'pending_point_operation': ''}},
            )
            current_user = colusers.find_one({'_id': user_id}) or account
            broadcast_proposed_asset(asset_type, existing, socketio)
            return jsonify({
                'status': 'ok',
                'duplicate': True,
                'points': current_user.get('points', 0),
            })
        if existing:
            return jsonify({
                'status': 'error',
                'message': 'This proposal is still being processed. Retry shortly.',
            }), 409

        temp_path = None
        destination = None
        asset = None
        ownership_added = False
        stored_file = False
        charged = False
        charged_here = False
        completed = False
        cost = 0
        balance_after = account.get('points', 0)

        def rollback_proposal():
            if completed:
                return
            if ownership_added:
                colassetownership.delete_one({
                    **ownership,
                    'asset_id': asset['_id'],
                })
            if asset:
                collection.delete_one({'_id': asset['_id']})
            if stored_file and destination and os.path.exists(destination):
                os.remove(destination)
            if charged_here:
                refund = colusers.update_one(
                    {'_id': user_id, 'pending_point_operation': operation_id},
                    {
                        '$inc': {'points': cost},
                        '$unset': {'pending_point_operation': ''},
                    },
                )
                if not getattr(refund, 'matched_count', 0):
                    logger.error(
                        'Could not roll back proposal debit for account %s, request %s',
                        user_id,
                        request_id,
                    )

        try:
            pricing = load_point_pricing()
            raw_name = data.get('display_name') if asset_type == 'sound' else data.get('name')
            name = normalize_asset_name(raw_name)
            display_name = raw_name.strip() if isinstance(raw_name, str) else ''
            if asset_type == 'sound' and (not display_name or len(display_name) > 120):
                raise ValueError('Sound display name must be 1 to 120 characters')
            loudness = 1.0
            if asset_type == 'sound':
                try:
                    raw_loudness = data.get('loudness', '').strip() or '1'
                    loudness = float(raw_loudness)
                except (AttributeError, TypeError, ValueError) as error:
                    raise ValueError('Loudness must be a number from 0 to 2') from error
                if not math.isfinite(loudness) or not 0 <= loudness <= 2:
                    raise ValueError('Loudness must be a number from 0 to 2')

            rewards = pricing['proposal_rewards'][asset_type]
            exclusive = data.get('exclusive') == 'true'
            cost = rewards['exclusive'] if exclusive else resolve_proposal_reward(
                asset_type,
                name,
                pricing,
            )
            if cost == -1:
                return jsonify({
                    'status': 'error',
                    'code': 'proposal_unavailable',
                    'message': 'This proposal type is currently unavailable.',
                }), 403

            if collection.find_one({'name': name}):
                return jsonify({
                    'status': 'error',
                    'code': 'duplicate_asset_name',
                    'message': 'An asset with this name already exists.',
                }), 409

            upload = request.files.get('file')
            source_url = data.get('source_url', '').strip()
            if upload and source_url:
                raise ValueError('Choose a file or enter a URL, not both')
            if source_url:
                upload = fetch_admin_asset_url(source_url, asset_type)
            directory = SOUNDDIR if asset_type == 'sound' else EMOJIDIR
            temp_path, extension = validate_uploaded_asset(
                upload,
                asset_type,
                directory,
                upload_limit(
                    pricing,
                    asset_type,
                    has_permission(account, 'admin_console'),
                ),
            )
            filename = f'{name}.{extension}'
            destination = os.path.join(directory, filename)
            current_user = colusers.find_one({'_id': user_id}) or account
            retrying_charged_proposal = (
                current_user.get('pending_point_operation') == operation_id
            )
            try:
                os.link(temp_path, destination)
            except FileExistsError:
                same_retry_file = False
                if retrying_charged_proposal and os.path.isfile(destination):
                    with open(temp_path, 'rb') as uploaded_file:
                        uploaded_digest = hashlib.sha256(uploaded_file.read()).digest()
                    with open(destination, 'rb') as stored_asset:
                        stored_digest = hashlib.sha256(stored_asset.read()).digest()
                    same_retry_file = uploaded_digest == stored_digest
                if not same_retry_file:
                    return jsonify({
                        'status': 'error',
                        'code': 'duplicate_asset_file',
                        'message': 'A file with this normalized name already exists.',
                    }), 409
            else:
                stored_file = True

            if cost:
                current_user = colusers.find_one({'_id': user_id}) or account
                if current_user.get('pending_point_operation') == operation_id:
                    debited_user = current_user
                    charged = True
                elif current_user.get('pending_point_operation'):
                    rollback_proposal()
                    return jsonify({
                        'status': 'error',
                        'message': 'A previous point action is still being processed. Retry shortly.',
                        'points': current_user.get('points', 0),
                    }), 409
                else:
                    debited_user = colusers.find_one_and_update(
                        {
                            '_id': user_id,
                            '$expr': {'$gte': [{'$ifNull': ['$points', 0]}, cost]},
                            '$or': [
                                {'pending_point_operation': {'$exists': False}},
                                {'pending_point_operation': None},
                            ],
                        },
                        {
                            '$inc': {'points': -cost},
                            '$set': {'pending_point_operation': operation_id},
                        },
                        return_document=ReturnDocument.AFTER,
                    )
                    charged_here = debited_user is not None
                if not debited_user:
                    current_user = colusers.find_one({'_id': user_id}) or account
                    if current_user.get('pending_point_operation') == operation_id:
                        debited_user = current_user
                        charged = True
                    elif current_user.get('points', 0) < cost:
                        rollback_proposal()
                        return jsonify({
                            'status': 'error',
                            'code': 'insufficient_points',
                            'message': f"This proposal costs {_format_points(cost)} points. You have {_format_points(current_user.get('points', 0))} points.",
                            'points': current_user.get('points', 0),
                        }), 402
                    else:
                        rollback_proposal()
                        return jsonify({
                            'status': 'error',
                            'message': 'A previous point action is still being processed. Retry shortly.',
                            'points': current_user.get('points', 0),
                        }), 409
                charged = debited_user.get('pending_point_operation') == operation_id
                balance_after = debited_user.get('points', 0)

            asset = {
                '_id': ObjectId(),
                'name': name,
                'pricing_name': name,
                'file': filename,
                'exclusive': exclusive,
                'proposal_state': 'processing',
                'proposal_user_id': user_id,
                'proposal_request_id': request_id,
                'proposal_cost': cost,
                'proposal_balance_after': balance_after,
                'created_at': datetime.now(timezone.utc),
            }
            if asset_type == 'sound':
                asset.update({'display_name': display_name, 'loudness': loudness})
            collection.insert_one(asset)
            ownership['asset_id'] = asset['_id']
            ensure_asset_ownership(ownership)
            ownership_added = True
            result = collection.update_one(
                {'_id': asset['_id'], 'proposal_state': 'processing'},
                {'$set': {'proposal_state': 'complete'}},
            )
            if not getattr(result, 'matched_count', 0):
                raise RuntimeError('Proposal asset could not be finalized')
            asset['proposal_state'] = 'complete'
            completed = True
            record_point_transaction(
                user_id,
                transaction_id,
                f'{asset_type}_proposal',
                -cost,
                balance_after,
                asset_id=asset['_id'],
            )
            if charged:
                colusers.update_one(
                    {'_id': user_id, 'pending_point_operation': operation_id},
                    {'$unset': {'pending_point_operation': ''}},
                )
            current_user = colusers.find_one({'_id': user_id}) or account
            broadcast_proposed_asset(asset_type, asset, socketio)
            label = asset.get('display_name') or asset.get('name')
            article = 'an' if asset_type == 'emoji' else 'a'
            emit_chat_activity(
                socketio,
                f"added {article} {asset_type}: {label}.",
                actor=account['username'],
            )
            return jsonify({
                'status': 'ok',
                'points': current_user.get('points', balance_after),
                'asset': serialize_asset(asset, asset_type, pricing),
            }), 201
        except ValueError as error:
            rollback_proposal()
            return jsonify({'status': 'error', 'message': str(error)}), 400
        except Exception:
            rollback_proposal()
            logger.exception(
                'Could not submit %s proposal for account %s',
                asset_type,
                user_id,
            )
            return jsonify({
                'status': 'error',
                'message': 'Proposal could not be confirmed. Retry shortly.',
            }), 503
        finally:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)

    @app.route('/soundboardlist')
    @require_login
    def soundboardlist():
        account = get_session_user()
        try:
            pricing = load_point_pricing()
            assets = list_usable_assets(account, 'sound')
            favorite_documents = list(colsoundfavorites.find({
                'user_id': account['_id'],
                'asset_type': 'sound',
            }))
            def favorite_added_order(item):
                created_at = item.get('created_at')
                if not isinstance(created_at, datetime):
                    created_at = datetime.min.replace(tzinfo=timezone.utc)
                elif created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                else:
                    created_at = created_at.astimezone(timezone.utc)
                return created_at, str(item.get('_id', ''))

            favorite_documents.sort(key=favorite_added_order)
            favorite_order = {
                str(item['asset_id']): position
                for position, item in enumerate(favorite_documents)
            }
            assets.sort(key=lambda asset: (
                (0, favorite_order[str(asset['_id'])])
                if str(asset['_id']) in favorite_order
                else (
                    1,
                    natural_sort_key(asset.get('display_name') or asset['name']),
                    natural_sort_key(asset['name']),
                )
            ))
            result = []
            for asset in assets:
                item = serialize_asset(asset, 'sound', pricing)
                item['favorite'] = str(asset['_id']) in favorite_order
                item['play_cost'] = get_action_cost(
                    'soundmeme',
                    account,
                    sound_asset=asset,
                    pricing=pricing,
                )
                result.append(item)
            return jsonify(result)
        except ValueError as error:
            return jsonify({'message': str(error)}), 503
        except Exception:
            logger.exception("Could not load usable sounds for account %s", account.get('_id'))
            return jsonify({'message': 'Usable sounds could not be loaded'}), 503

    @app.route('/soundboard/favorites', methods=['POST'])
    @require_login
    def soundboardfavorites():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        asset_id = data.get('asset_id')
        favorite = data.get('favorite')
        if not isinstance(asset_id, str) or not ObjectId.is_valid(asset_id):
            return jsonify({'message': 'Select a valid sound'}), 400
        if not isinstance(favorite, bool):
            return jsonify({'message': 'Favorite must be true or false'}), 400
        try:
            asset = colsounds.find_one({'_id': ObjectId(asset_id)})
            if not asset:
                return jsonify({'message': 'Sound is no longer available'}), 404
            if not can_use_asset(account, 'sound', asset):
                return jsonify({'message': 'You do not own this sound'}), 403
            favorite_query = {
                'user_id': account['_id'],
                'asset_type': 'sound',
                'asset_id': asset['_id'],
            }
            if favorite:
                try:
                    colsoundfavorites.insert_one({
                        **favorite_query,
                        'created_at': datetime.now(timezone.utc),
                    })
                except DuplicateKeyError:
                    pass
            else:
                colsoundfavorites.delete_one(favorite_query)
            return jsonify({'favorite': favorite})
        except Exception:
            logger.exception("Could not update sound favorite for account %s", account.get('_id'))
            return jsonify({'message': 'Sound favorite could not be updated'}), 503

    @app.route('/running-memes/favorites', methods=['POST'])
    @require_login
    def runningmemefavorites():
        account = get_session_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Request body must be an object'}), 400
        asset_id = data.get('asset_id')
        favorite = data.get('favorite')
        if not isinstance(asset_id, str) or not ObjectId.is_valid(asset_id):
            return jsonify({'message': 'Select a valid running meme'}), 400
        if not isinstance(favorite, bool):
            return jsonify({'message': 'Favorite must be true or false'}), 400
        try:
            item = colrunningmemes.find_one({'_id': ObjectId(asset_id)})
            if not item:
                return jsonify({'message': 'Running meme is no longer available'}), 404
            if not can_use_asset(account, 'running_meme', item):
                return jsonify({'message': 'You do not own this running meme'}), 403
            favorite_query = {
                'user_id': account['_id'],
                'asset_type': 'running_meme',
                'asset_id': item['_id'],
            }
            if favorite:
                try:
                    colsoundfavorites.insert_one({
                        **favorite_query,
                        'created_at': datetime.now(timezone.utc),
                    })
                except DuplicateKeyError:
                    pass
            else:
                colsoundfavorites.delete_one(favorite_query)
            return jsonify({'favorite': favorite})
        except Exception:
            logger.exception(
                "Could not update running-meme favorite for account %s",
                account.get('_id'),
            )
            return jsonify({'message': 'Running-meme favorite could not be updated'}), 503

    @app.route('/debug/routes')
    def debugroutes():
        return jsonify([f"{rule.rule} {rule.methods}" for rule in app.url_map.iter_rules()])