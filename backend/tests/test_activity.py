import sys
import unittest
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from bson import ObjectId
from flask import Flask, jsonify
from pymongo.errors import DuplicateKeyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import activity


class FakeCollection:
    """Enough of a Mongo collection for the activity module."""

    def __init__(self, fail=False):
        self.docs = []
        self.fail = fail

    def insert_one(self, doc):
        if self.fail:
            raise RuntimeError('database down')
        if any(d['user_id'] == doc['user_id'] and d['request_id'] == doc['request_id'] for d in self.docs):
            raise DuplicateKeyError('dup')
        self.docs.append(dict(doc))

    def update_one(self, query, update, upsert=False):
        if not any(all(d.get(k) == v for k, v in query.items()) for d in self.docs) and upsert:
            self.docs.append({**query, **update.get('$setOnInsert', {})})

    def update_many(self, query, update):
        for d in self.docs:
            if all(d.get(k) == v for k, v in query.items()):
                d.update(update['$set'])

    def aggregate(self, pipeline):
        user_id = pipeline[0]['$match']['user_id']
        groups = {}
        for d in self.docs:
            if d['user_id'] != user_id:
                continue
            key = (d['kind'], d['subject'])
            g = groups.setdefault(key, {'_id': {'kind': key[0], 'subject': key[1]}, 'count': 0,
                                        'first': d['created_at'], 'last': d['created_at']})
            g['count'] += 1
            g['first'] = min(g['first'], d['created_at'])
            g['last'] = max(g['last'], d['created_at'])
        return [groups[k] for k in sorted(groups)]

    def find_one(self, query, projection=None):
        return None


class RecordActivityTests(unittest.TestCase):
    def test_stores_and_dedupes_by_request_id(self):
        col, uid = FakeCollection(), ObjectId()
        self.assertTrue(activity.record_activity(col, uid, 'archive_visit', 'facememe', request_id='a'))
        self.assertFalse(activity.record_activity(col, uid, 'archive_visit', 'facememe', request_id='a'))
        self.assertEqual(len(col.docs), 1)
        self.assertEqual(col.docs[0]['subject'], 'facememe')

    def test_unknown_kind_and_bad_user_refused(self):
        col = FakeCollection()
        self.assertFalse(activity.record_activity(col, ObjectId(), 'made_up', ''))
        self.assertFalse(activity.record_activity(col, 'not-an-id', 'archive_visit', ''))
        self.assertEqual(col.docs, [])

    def test_database_errors_never_raise(self):
        self.assertFalse(activity.record_activity(FakeCollection(fail=True), ObjectId(), 'badge_equip', 'x'))

    def test_stream_sessions_open_and_close(self):
        col = FakeCollection()
        start = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
        activity.record_stream_session(col, True, start)
        activity.record_stream_session(col, True, start)  # repeated start: no duplicate
        self.assertEqual(len(col.docs), 1)
        end = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)
        activity.record_stream_session(col, False, now=end)
        self.assertEqual(col.docs[0]['ended_at'], end)


class ValidateClientEventTests(unittest.TestCase):
    def test_whitelist(self):
        ok = [
            {'kind': 'chat_popout'},
            {'kind': 'link_visit', 'subject': 'github'},
            {'kind': 'link_visit', 'subject': 'plex'},
            {'kind': 'link_visit', 'subject': 'discord'},
            {'kind': 'link_visit', 'subject': 'credits'},
            {'kind': 'link_visit', 'subject': 'achievements'},
            {'kind': 'sound_preview', 'subject': '6ad92bfd1430f4f0439a708c'},
            {'kind': 'theme_preview', 'subject': '6b02dadc45aac3d4a7752da2'},
        ]
        for data in ok:
            with self.subTest(data=data):
                self.assertIsNone(activity.validate_client_event(data)[1])
        bad = [
            None, [], {'kind': 'timeout_received'}, {'kind': 'link_visit', 'subject': 'evil.com'},
            {'kind': 'sound_preview', 'subject': '../../etc'}, {'kind': 'sound_preview', 'subject': ''},
            {'kind': 'chat_popout', 'subject': 'x'}, {'kind': 'link_visit', 'subject': 5},
        ]
        for data in bad:
            with self.subTest(data=data):
                self.assertIsNotNone(activity.validate_client_event(data)[1])


class RouteTests(unittest.TestCase):
    def setUp(self):
        activity._rate_windows.clear()
        self.col = FakeCollection()
        self.user = {'_id': ObjectId(), 'username': 'test2'}
        self.current = {'user': self.user, 'admin': False}

        def require_login(handler):
            @wraps(handler)
            def wrapped(*a, **k):
                if not self.current['user']:
                    return jsonify({'message': 'Login required'}), 401
                return handler(*a, **k)
            return wrapped

        users = self

        class Users:
            def find_one(self, query, projection=None):
                return users.user

        app = Flask(__name__)
        activity.register_activity_routes(app, {
            'colactivityevents': self.col,
            'colusers': Users(),
            'require_login': require_login,
            'get_session_user': lambda: self.current['user'],
            'has_permission': lambda account, cap: self.current['admin'],
        })
        self.client = app.test_client()

    def test_requires_login(self):
        self.current['user'] = None
        self.assertEqual(self.client.post('/activity', json={'kind': 'chat_popout'}).status_code, 401)

    def test_one_event_per_day_per_subject(self):
        for _ in range(3):
            self.assertEqual(self.client.post('/activity', json={'kind': 'link_visit', 'subject': 'plex'}).status_code, 200)
        self.client.post('/activity', json={'kind': 'link_visit', 'subject': 'github'})
        self.assertEqual(len(self.col.docs), 2)

    def test_rejects_unknown(self):
        self.assertEqual(self.client.post('/activity', json={'kind': 'badge_equip'}).status_code, 400)
        self.assertEqual(self.col.docs, [])

    def test_rate_limit(self):
        codes = [self.client.post('/activity', json={'kind': 'chat_popout'}).status_code
                 for _ in range(activity.CLIENT_RATE_LIMIT + 1)]
        self.assertEqual(codes[-1], 429)

    def test_admin_summary_requires_admin(self):
        self.assertEqual(self.client.get('/admin/activity/test2').status_code, 403)
        self.client.post('/activity', json={'kind': 'chat_popout'})
        self.current['admin'] = True
        data = self.client.get('/admin/activity/test2').get_json()
        self.assertEqual(data['events'][0]['kind'], 'chat_popout')
        self.assertEqual(data['events'][0]['count'], 1)


if __name__ == '__main__':
    unittest.main()
