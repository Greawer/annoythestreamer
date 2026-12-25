"""Activity log for achievements (Phase 1: data collection only).

Records user actions that no other collection keeps, so achievements can later
be granted retroactively. Writing an event must never break the action that
triggered it: every public helper swallows and logs its own errors.
"""
from collections import defaultdict, deque
from datetime import datetime, timezone
from threading import Lock
import logging
import re
import time
import uuid

from bson import ObjectId
from flask import jsonify, request
from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

# Kinds the browser may report. Value: allowed subjects (None = subject must be
# an asset id). Everything else is recorded by the server itself.
CLIENT_KINDS = {
    'chat_popout': {''},
    'easter_egg': {'archive'},
    'link_visit': {'github', 'plex', 'discord', 'credits', 'achievements'},
    'sound_preview': None,
    'theme_preview': None,
}
SERVER_KINDS = {
    'timeout_received',
    'rank_changed',
    'theme_equip',
    'badge_equip',
    'archive_visit',
    'archive_download',
    'jumpscare_sent',
    'admin_inspected',
    'error_received',
}
ALL_KINDS = set(CLIENT_KINDS) | SERVER_KINDS
_ASSET_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')

after_record = None  # optional callable(user_id), set by the app (achievement checks)

CLIENT_RATE_LIMIT = 30  # client events per user per minute
_rate_lock = Lock()
_rate_windows = defaultdict(deque)


def _utc_day(now):
    return now.strftime('%Y-%m-%d')


def record_activity(collection, user_id, kind, subject='', meta=None, request_id=None, now=None):
    """Insert one event; returns True if stored, False if duplicate or failed."""
    if kind not in ALL_KINDS or not isinstance(user_id, ObjectId):
        logger.warning('Refused activity event kind=%r', kind)
        return False
    now = now or datetime.now(timezone.utc)
    document = {
        'user_id': user_id,
        'kind': kind,
        'subject': subject or '',
        'request_id': request_id or f'{kind}:{uuid.uuid4()}',
        'created_at': now,
    }
    if meta:
        document['meta'] = meta
    try:
        collection.insert_one(document)
    except DuplicateKeyError:
        return False
    except Exception:
        logger.exception('Could not record activity event %s', kind)
        return False
    if after_record is not None:
        try:
            after_record(user_id)
        except Exception:
            logger.exception('Activity post-record hook failed')
    return True


def record_stream_session(collection, streaming, started_at=None, now=None):
    """Mirror stream start/stop into stream_sessions (one doc per stream)."""
    now = now or datetime.now(timezone.utc)
    try:
        if streaming:
            collection.update_one(
                {'started_at': started_at or now},
                {'$setOnInsert': {'started_at': started_at or now, 'ended_at': None}},
                upsert=True,
            )
        else:
            collection.update_many({'ended_at': None}, {'$set': {'ended_at': now}})
    except Exception:
        logger.exception('Could not record stream session change')


def _rate_limited(user_key):
    now = time.monotonic()
    with _rate_lock:
        window = _rate_windows[user_key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= CLIENT_RATE_LIMIT:
            return True
        window.append(now)
        return False


def validate_client_event(data):
    if not isinstance(data, dict):
        return None, 'Request body must be an object'
    kind = data.get('kind')
    subject = data.get('subject', '')
    if kind not in CLIENT_KINDS or not isinstance(subject, str):
        return None, 'Unknown activity'
    allowed = CLIENT_KINDS[kind]
    if allowed is None:
        if not _ASSET_ID.match(subject):
            return None, 'Unknown activity'
    elif subject not in allowed:
        return None, 'Unknown activity'
    return (kind, subject), None


def summarize_activity(collection, user_id):
    rows = collection.aggregate([
        {'$match': {'user_id': user_id}},
        {'$group': {
            '_id': {'kind': '$kind', 'subject': '$subject'},
            'count': {'$sum': 1},
            'first': {'$min': '$created_at'},
            'last': {'$max': '$created_at'},
        }},
        {'$sort': {'_id.kind': 1, '_id.subject': 1}},
    ])
    return [
        {
            'kind': row['_id']['kind'],
            'subject': row['_id'].get('subject') or '',
            'count': row['count'],
            'first': row['first'].isoformat() if row.get('first') else None,
            'last': row['last'].isoformat() if row.get('last') else None,
        }
        for row in rows
    ]


def register_activity_routes(app, deps):
    colactivity = deps['colactivityevents']
    colusers = deps['colusers']
    require_login = deps['require_login']
    get_session_user = deps['get_session_user']
    has_permission = deps['has_permission']

    @app.route('/activity', methods=['POST'])
    @require_login
    def report_activity():
        user = get_session_user()
        if not user:
            return jsonify({'message': 'Login required'}), 401
        parsed, error = validate_client_event(request.get_json(silent=True))
        if error:
            return jsonify({'message': error}), 400
        if _rate_limited(str(user['_id'])):
            return jsonify({'message': 'Too many requests'}), 429
        kind, subject = parsed
        now = datetime.now(timezone.utc)
        # at most one stored event per user, kind and subject per UTC day
        stored = record_activity(
            colactivity, user['_id'], kind, subject,
            request_id=f'{kind}:{subject}:{_utc_day(now)}', now=now,
        )
        unlocked = []
        on_recorded = deps.get('on_recorded')
        if stored and on_recorded:
            unlocked = on_recorded(user, kind, subject) or []
        return jsonify({'status': 'ok', 'stored': stored, 'unlocked': unlocked})

    @app.route('/admin/activity/<username>', methods=['GET'])
    @require_login
    def admin_user_activity(username):
        actor = get_session_user()
        if not has_permission(actor, 'admin_console'):
            return jsonify({'message': 'Admin login required'}), 403
        target = colusers.find_one(
            {'username': {'$regex': f'^{re.escape(username)}$', '$options': 'i'}},
            {'_id': 1, 'username': 1},
        )
        if not target:
            return jsonify({'message': 'User not found'}), 404
        return jsonify({
            'username': target['username'],
            'events': summarize_activity(colactivity, target['_id']),
        })

