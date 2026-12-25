"""Achievement engine tests. Need a disposable MongoDB: ATS_TEST_MONGODB_URI."""
import os
import sys
import threading
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from bson import ObjectId
from flask import Flask, jsonify
from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import achievements
import activity

URI = os.getenv('ATS_TEST_MONGODB_URI')


def record_point_transaction(db):
    def record(user_id, request_id, action_type, amount, balance_after, **details):
        db.point_transactions.update_one(
            {'user_id': user_id, 'request_id': request_id},
            {'$setOnInsert': {'action_type': action_type, 'amount': amount,
                              'balance_after': balance_after, **details}},
            upsert=True,
        )
    return record


@unittest.skipUnless(URI, 'ATS_TEST_MONGODB_URI not set')
class EngineTests(unittest.TestCase):
    def setUp(self):
        self.client = MongoClient(URI)
        self.db = self.client[f'ach_test_{uuid.uuid4().hex[:8]}']
        self.db.user_achievements.create_index([('user_id', 1), ('achievement_id', 1)], unique=True)
        self.db.activity_events.create_index([('user_id', 1), ('request_id', 1)], unique=True)
        self.uid = self.db.users.insert_one({'username': 'u', 'points': 0, 'password_hash': 'x'}).inserted_id
        achievements.seed_tiers(self.db.achievement_tiers)
        achievements.seed_definitions(self.db.achievements, self.db.settings)  # done by initialize_database in production
        self.unlocks = []
        self.engine = achievements.AchievementEngine({
            'colusers': self.db.users,
            'coluserachievements': self.db.user_achievements,
            'colachievementtiers': self.db.achievement_tiers,
            'colactivityevents': self.db.activity_events,
            'colsettings': self.db.settings,
            'record_point_transaction': record_point_transaction(self.db),
            'on_unlock': lambda user, ids: self.unlocks.append(ids),
        })

    def tearDown(self):
        self.client.drop_database(self.db.name)

    def points(self):
        return self.db.users.find_one({'_id': self.uid})['points']

    def test_full_catalog_loads(self):
        self.assertGreater(len(self.engine.catalog), 100)
        self.assertEqual(len({i['id'] for i in self.engine.catalog}), len(self.engine.catalog))

    def test_every_metric_resolves(self):
        user = self.db.users.find_one({'_id': self.uid})
        for item in self.engine.catalog:
            with self.subTest(metric=item['metric']):
                self.engine.target(item)
                self.engine.metric(user, item['metric'])

    def test_point_balance_specials(self):
        for balance, expected in ((2137, {'points_balance_2137'}), (4697679, {'points_balance_67_69'})):
            with self.subTest(balance=balance):
                self.db.user_achievements.delete_many({})
                self.db.users.update_one({'_id': self.uid}, {'$set': {'points': balance}})
                got = set(self.engine.check(self.uid)) & {'points_balance_2137', 'points_balance_67_69'}
                self.assertEqual(got, expected)

    def test_upgraded_clicks_count_full_value(self):
        # clicks are counted when they are made, not when they are cashed out
        self.db.users.update_one({'_id': self.uid}, {'$set': {'clicker': {'recorded_clicks': 100, 'recorded_value': 1000}}})
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'clicker_manual_clicks'), 1000)

    def test_an_admin_counts_as_vip(self):
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'vip_granted'), 0)
        self.engine.is_admin = lambda u: True
        self.assertEqual(self.engine.metric(user, 'vip_granted'), 1)

    def test_admin_self_mention_and_admin_ownership(self):
        self.engine.is_admin = lambda u: u.get('username') == 'u'
        self.db.chat.insert_one({'user': 'u', 'message': 'hi @U'})
        self.db.sounds.insert_many([{'name': 'a'}, {'name': 'b'}])
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'admin_mentions_received'), 1)
        self.assertEqual(self.engine.metric(user, 'sounds_owned'), 2)

    def test_camera_effects_at_once(self):
        from datetime import datetime, timedelta, timezone
        t0 = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
        types = ['camera_off', 'rotate', 'flip_vertical', 'resize', 'camera_filter']
        for i, kind in enumerate(types):
            self.db.obs_reward_jobs.insert_one({'user_id': self.uid, 'reward': {'type': kind}, 'state': 'accepted',
                                                'applied_at': t0 + timedelta(seconds=i), 'hold_seconds': 30})
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'camera_effect_types_used'), 5)
        self.assertEqual(self.engine.metric(user, 'camera_effects_all_at_once'), 1)
        self.db.obs_reward_jobs.update_one({'reward.type': 'camera_filter'},
                                           {'$set': {'applied_at': t0 + timedelta(minutes=5)}})
        self.assertEqual(self.engine.metric(user, 'camera_effects_all_at_once', {}), 0)

    def test_gex_and_archive_completed(self):
        self.db.chat.insert_many([{'user': 'u', 'message': 'Gexagon'}, {'user': 'u', 'message': 'please SAY GEX now'}])
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'gex_messages'), 1)
        self.db.asset_ownership.insert_many([{'user_id': self.uid, 'asset_type': 'archive', 'asset_id': a}
                                             for a in achievements.ARCHIVE_IDS])
        activity.record_activity(self.db.activity_events, self.uid, 'archive_download', 'facememe')
        self.assertEqual(self.engine.metric(user, 'archive_completed'), 0)
        activity.record_activity(self.db.activity_events, self.uid, 'archive_download', 'imagememe')
        self.assertEqual(self.engine.metric(user, 'archive_completed', {}), 1)

    def test_clicker_power_and_max(self):
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'clicker_power_level'), 0)  # starting level 1 is free
        self.db.settings.insert_one({'_id': 'clicker_config', 'max_exclamations': 2, 'max_speed_upgrades': 1,
                                     'max_power_upgrades': 3})
        self.db.users.update_one({'_id': self.uid}, {'$set': {'clicker': {
            'exclamations': 2, 'speed_level': 1, 'power_level': 1}}})
        self.assertEqual(self.engine.metric(self.db.users.find_one({'_id': self.uid}), 'clicker_maxed'), 0)
        self.db.users.update_one({'_id': self.uid}, {'$set': {'clicker.power_level': 2}})  # level 3 of 3
        self.assertEqual(self.engine.metric(self.db.users.find_one({'_id': self.uid}), 'clicker_maxed'), 1)

    def test_streams_count_once_per_day(self):
        from datetime import datetime, timezone
        for minute in range(3):  # same Warsaw day, two toggles
            self.db.point_transactions.insert_one({'user_id': self.uid, 'action_type': 'stream_award', 'amount': 100,
                                                   'timestamp': datetime(2026, 12, 1, 18, minute, tzinfo=timezone.utc)})
        self.db.point_transactions.insert_one({'user_id': self.uid, 'action_type': 'stream_award', 'amount': 100,
                                               'timestamp': datetime(2026, 12, 2, 23, 30, tzinfo=timezone.utc)})
        user = self.db.users.find_one({'_id': self.uid})
        self.assertEqual(self.engine.metric(user, 'streams_caught'), 2)
        self.assertEqual(self.engine.metric(user, 'stream_minutes'), 4)
        self.assertEqual(self.engine.metric(user, 'night_stream_minutes'), 1)  # 00:30 Warsaw

    def test_registration_needs_email_and_password(self):
        self.assertEqual(self.engine.check(self.uid), [])
        self.db.users.update_one({'_id': self.uid}, {'$set': {'email': 'a@b.c'}})
        self.assertEqual(self.engine.check(self.uid), ['registered'])
        self.assertEqual(self.points(), 1000)
        self.assertEqual(self.engine.check(self.uid), [])
        self.assertEqual(self.points(), 1000)

    def test_activity_unlock_and_single_reward(self):
        activity.record_activity(self.db.activity_events, self.uid, 'link_visit', 'plex')
        self.assertEqual(self.engine.check(self.uid), ['misc_plex'])
        tx = list(self.db.point_transactions.find({'action_type': 'achievement_reward'}))
        self.assertEqual([t['amount'] for t in tx], [1000])
        self.assertEqual(tx[0]['balance_after'], 1000)
        self.assertEqual(self.unlocks, [['misc_plex']])

    def test_tier_reward_from_collection(self):
        self.db.achievement_tiers.update_one({'_id': 'common'}, {'$set': {'reward': 5}})
        achievements.seed_tiers(self.db.achievement_tiers)  # must not overwrite
        activity.record_activity(self.db.activity_events, self.uid, 'chat_popout')
        self.engine.check(self.uid)
        self.assertEqual(self.points(), 5)

    def test_concurrent_checks_pay_once(self):
        activity.record_activity(self.db.activity_events, self.uid, 'chat_popout')
        threads = [threading.Thread(target=self.engine.check, args=(self.uid,)) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.points(), 1000)
        self.assertEqual(self.db.user_achievements.count_documents({}), 1)

    def test_crash_between_credit_and_ledger_is_healed_without_double_pay(self):
        self.db.user_achievements.insert_one({'user_id': self.uid, 'achievement_id': 'chat_popout',
                                              'reward_amount': 1000, 'reward_state': 'pending', 'notified_at': None})
        self.db.users.update_one({'_id': self.uid}, {'$inc': {'points': 1000},
                                                     '$addToSet': {'achievement_rewards_paid': 'chat_popout'}})
        self.engine.pay_pending(self.uid)
        self.assertEqual(self.points(), 1000)
        self.assertEqual(self.db.point_transactions.count_documents({}), 1)
        self.assertEqual(self.db.user_achievements.find_one()['reward_state'], 'paid')

    def test_pending_and_seeding(self):
        activity.record_activity(self.db.activity_events, self.uid, 'theme_preview', 'abc')
        self.engine.check(self.uid)
        self.assertEqual(self.engine.pending_for(self.uid), ['theme_preview'])
        # first import folds the old name overrides in; later imports add missing ids only
        fresh = self.db.achievements_fresh
        self.db.settings.update_one({'_id': 'achievement_overrides'},
                                    {'$set': {'names.theme_preview': 'Window shopping'}}, upsert=True)
        total = achievements.seed_definitions(fresh, self.db.settings)
        self.assertEqual(fresh.find_one({'_id': 'theme_preview'})['name'], 'Window shopping')
        self.assertEqual(fresh.find_one({'_id': 'registered'})['order'], 0)
        fresh.update_one({'_id': 'registered'}, {'$set': {'name': 'Edited'}})
        fresh.delete_one({'_id': 'misc_vip'})
        self.assertEqual(achievements.seed_definitions(fresh, self.db.settings), 1)
        self.assertEqual(fresh.find_one({'_id': 'registered'})['name'], 'Edited')
        self.assertEqual(fresh.find_one({'_id': 'misc_vip'})['order'], total)

    def test_disabled_and_granted(self):
        self.db.achievements.update_one({'_id': 'registered'}, {'$set': {'enabled': False}})
        self.assertEqual(self.engine.check(self.uid), [])
        self.db.users.update_one({'_id': self.uid}, {'$set': {'email': 'a@b'}})
        self.assertNotIn('registered', self.engine.check(self.uid))
        self.db.achievements.insert_one({'_id': 'gift', 'name': 'G', 'description': 'D', 'tier': 'rare',
                                         'metric': 'admin_grant', 'threshold': 1, 'glyph': 'gift', 'number': '',
                                         'enabled': True, 'order': 999})
        self.assertEqual(self.engine.check(self.uid), [])
        self.assertTrue(self.engine.grant(self.uid, 'gift'))
        self.assertFalse(self.engine.grant(self.uid, 'gift'))
        self.assertEqual(self.points(), 10000)

    def test_routes(self):
        app = Flask(__name__)
        current = {'user': self.db.users.find_one({'_id': self.uid}), 'admin': False}
        logs = []

        def require_login(handler):
            @wraps(handler)
            def wrapped(*a, **k):
                if not current['user']:
                    return jsonify({'message': 'Login required'}), 401
                return handler(*a, **k)
            return wrapped

        achievements.register_achievement_routes(app, {
            'engine': self.engine, 'colusers': self.db.users, 'colsettings': self.db.settings,
            'coluserachievements': self.db.user_achievements, 'require_login': require_login,
            'get_session_user': lambda: current['user'],
            'has_permission': lambda account, cap: current['admin'],
            'chat_log': logs.append,
        })
        c = app.test_client()
        activity.record_activity(self.db.activity_events, self.uid, 'chat_popout')
        self.assertEqual(c.get('/achievements/pending').get_json()['pending'], ['chat_popout'])
        self.assertEqual(c.post('/achievements/seen', json={'ids': ['chat_popout']}).status_code, 200)
        self.assertEqual(c.get('/achievements/pending').get_json()['pending'], [])
        self.assertIn('chat_popout', c.get('/achievements/user/U').get_json()['unlocked'])
        self.assertEqual(c.put('/admin/achievements/chat_popout', json={'name': 'X'}).status_code, 403)
        current['admin'] = True
        # an admin's own profile only counts when it is inspected, not when it is just shown
        inspected = lambda: self.db.activity_events.count_documents({'user_id': self.uid, 'kind': 'admin_inspected'})
        c.get('/achievements/user/U')
        self.assertEqual(inspected(), 0)
        c.get('/achievements/user/U?inspect=1')
        self.assertEqual(inspected(), 1)
        self.assertIn('progress', c.get('/achievements/user/U?inspect=1&details=1&refresh=1').get_json())
        self.engine._closeness = (0, None)  # kept for a minute, but checked again below
        self.assertEqual(inspected(), 1)
        self.assertEqual(c.get('/achievements/pending').get_json()['pending'], ['chat_admin_inspect'])
        c.post('/achievements/seen', json={'ids': ['chat_admin_inspect']})
        self.assertEqual(c.put('/admin/achievements/nope', json={'name': 'X'}).status_code, 404)
        self.assertEqual(c.put('/admin/achievements/chat_popout', json={'name': 'x' * 61}).status_code, 400)
        r = c.put('/admin/achievements/chat_popout', json={'name': '  Second   screen '}).get_json()
        self.assertEqual(r['achievement']['name'], 'Second screen')
        r = c.put('/admin/achievements/chat_popout', json={'name': ''}).get_json()
        self.assertEqual(r['achievement']['name'], 'Pop out the chat')
        listed = c.get('/admin/achievements').get_json()['achievements']
        self.assertEqual(next(i for i in listed if i['id'] == 'chat_popout')['unlocked_count'], 1)
        # a test account keeps its achievements, but is not counted
        count = lambda: next(i for i in c.get('/admin/achievements').get_json()['achievements'] if i['id'] == 'chat_popout')['unlocked_count']
        other = self.db.users.insert_one({'username': 'other'}).inserted_id
        self.db.user_achievements.insert_one({'user_id': other, 'achievement_id': 'chat_popout'})
        self.assertEqual(count(), 2)
        self.db.users.update_one({'_id': other}, {'$set': {'test_account': True}})
        self.assertEqual(count(), 1)
        self.db.users.update_one({'_id': other}, {'$unset': {'test_account': ''}})
        self.assertEqual(count(), 2)
        # actions in one stream count when they are sent, also for free
        now = datetime.now(timezone.utc)
        send = lambda collection, n, **fields: self.db[collection].insert_many(
            [{'user_id': self.uid, 'timestamp': now, 'state': 'accepted', 'point_cost': 0, **fields} for _ in range(n)])
        send('facememe', 4)
        send('sound_actions', 5, action_type='soundmeme')
        send('obs_reward_jobs', 3, execution_state='applied')
        send('obs_reward_jobs', 2, execution_state='failed')
        send('ttsmeme', 2, state='refunded')
        send('ttsmeme', 6, timestamp=now - timedelta(days=3))
        self.assertEqual(self.engine.metric(self.db.users.find_one({'_id': self.uid}), 'max_chaos_actions_in_one_stream'), 12)
        # the achievements page
        self.assertNotIn('progress', c.get('/achievements/user/u').get_json())
        self.db.user_achievements.insert_one({'user_id': self.uid, 'achievement_id': 'points_earned_10k',
                                              'unlocked_at': datetime.now(timezone.utc), 'reward_state': 'paid', 'notified_at': None})
        self.db.point_transactions.insert_one({'user_id': self.uid, 'request_id': 'e', 'action_type': 'clicker_cashout',
                                               'amount': 25000, 'balance_after': 25000, 'timestamp': datetime.now(timezone.utc)})
        page = c.get('/achievements/user/u?details=1').get_json()
        progress = page['progress']
        self.assertEqual(progress['points_earned_100k'], {'value': 25000, 'target': 100000, 'unit': 'points'})
        self.assertEqual(progress['points_earned_10k']['value'], 10000)  # unlocked ones are full
        self.assertEqual(progress['stream_hours_5'], {'value': 0, 'target': 300, 'unit': 'minutes'})
        self.assertEqual((progress['clicker_max']['value'], progress['archive_full']['target']), (0, 6))
        self.assertGreater(progress['misc_completionist']['target'], 100)
        for nothing_to_track in ('registered', 'misc_easter_egg', 'admin_granted', 'points_balance_2137', 'chat_first_message'):
            self.assertNotIn(nothing_to_track, progress)
        self.assertEqual(page['people']['chat_popout'], 2)
        self.assertEqual(page['closeness']['points_earned_100k'], 0.125)  # 25% of one person, 0% of the other
        # full edit + validation
        self.assertEqual(c.put('/admin/achievements/chat_popout', json={'threshold': 'all'}).status_code, 400)
        self.assertEqual(c.put('/admin/achievements/chat_popout', json={'metric': 'nope'}).status_code, 400)
        self.assertEqual(c.put('/admin/achievements/chat_popout', json={'metric': 'link_visits:x'}).status_code, 400)
        r = c.put('/admin/achievements/chat_popout', json={'tier': 'rare', 'threshold': 3, 'glyph': 'gift',
                                                           'number': '3', 'description': 'D'}).get_json()
        self.assertEqual((r['achievement']['tier'], r['achievement']['threshold']), ('rare', 3))
        # create, move, grant
        r = c.post('/admin/achievements', json={'name': 'Nice one', 'description': 'D', 'tier': 'common',
                                                'metric': 'admin_grant', 'threshold': 1})
        self.assertEqual(r.status_code, 201)
        new_id = r.get_json()['achievement']['id']
        self.assertEqual(new_id, 'nice_one')
        self.assertEqual(c.post(f'/admin/achievements/{new_id}/move', json={'position': 0}).get_json()['order'][0], new_id)
        self.assertEqual(c.post(f'/admin/achievements/{new_id}/grant', json={'username': 'U'}).status_code, 200)
        self.assertEqual(c.post(f'/admin/achievements/{new_id}/grant', json={'username': 'U'}).status_code, 409)
        self.assertEqual(c.post('/admin/achievements/chat_popout/grant', json={'username': 'U'}).status_code, 400)
        self.assertEqual(c.get('/achievements/user/U').get_json()['definitions'][0]['id'], new_id)
        # bulk names + order, delete
        ids = [i['id'] for i in c.get('/admin/achievements').get_json()['achievements']]
        r = c.post('/admin/achievements/bulk', json={'names': {'registered': 'Hello'}, 'order': ids[::-1]}).get_json()
        self.assertEqual(r['achievements'][0]['id'], ids[-1])
        self.assertEqual(next(i for i in r['achievements'] if i['id'] == 'registered')['name'], 'Hello')
        self.assertEqual(c.post('/admin/achievements/bulk', json={'names': {}, 'order': ids[:3]}).status_code, 400)
        self.assertEqual(c.delete('/admin/achievements/misc_vip').status_code, 200)
        self.assertEqual(achievements.seed_definitions(self.db.achievements, self.db.settings), 0)
        self.assertIsNone(self.db.achievements.find_one({'_id': 'misc_vip'}))
        self.assertEqual(logs, ['Achievement "Second screen" has been edited', 'Achievement "Pop out the chat" has been edited',
                                'Achievement "Pop out the chat" has been edited', 'A new achievement "Nice one" has been added',
                                'Achievements list has been updated', 'Achievement "Become a VIP" has been deleted'])


if __name__ == '__main__':
    unittest.main()
