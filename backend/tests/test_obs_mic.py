import copy
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from bson import ObjectId

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
from memory_db import isolate_routes_collections
import routes

SOURCE = 'Audio Input Capture'


class ObsMicrophoneEffectTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        routes.colsettings.insert_one({'_id': 'obs_rewards', 'mic_source': SOURCE})
        for name, value in (
            ('acquire_obs_effect_lock', Mock(return_value='owner')),
            ('release_obs_effect_lock', Mock()),
            ('refund_uncertain_obs_reward', Mock(return_value='refunded')),
        ):
            patcher = patch.object(routes, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.set_mic_effect = Mock()
        self.get_mic_state = Mock(return_value={'muted': False, 'filters': list(routes.MIC_EFFECT_PRESETS)})
        for name, value in (('set_mic_effect', self.set_mic_effect), ('get_mic_state', self.get_mic_state)):
            patcher = patch.object(routes, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def add_job(self, reward, duration=60):
        job_id = ObjectId()
        routes.colobsrewardjobs.insert_one({
            '_id': job_id,
            'action_type': 'obs_mic_effect',
            'reward': reward,
            'source_name': SOURCE,
            'duration_seconds': duration,
            'execution_state': 'pending',
            'charged': True,
            'point_cost': 100,
        })
        return job_id

    def state(self):
        return routes.colsettings.find_one({'_id': 'obs_rewards'})

    def test_filter_job_creates_the_preset_filters_and_records_the_effect(self):
        job_id = self.add_job({'type': 'mic_filter', 'preset_name': 'Chipmunk'})
        self.assertEqual(routes.process_obs_mic_effect_job(job_id), 'applied')
        self.set_mic_effect.assert_called_once_with(
            SOURCE, filters=routes.mic_preset_filters('Chipmunk'), manual_semitones=None,
        )
        slot = self.state()['active_mic_filter']
        self.assertEqual(slot['job_id'], job_id)
        self.assertEqual(slot['preset_name'], 'Chipmunk')
        self.assertEqual(routes.colobsrewardjobs.find_one({'_id': job_id})['execution_state'], 'applied')

    def test_mic_off_mutes_and_restores_the_original_mute_state_after_expiry(self):
        job_id = self.add_job({'type': 'mic_off'}, duration=30)
        self.assertEqual(routes.process_obs_mic_effect_job(job_id), 'applied')
        self.set_mic_effect.assert_called_once_with(SOURCE, muted=True)
        self.assertIs(self.state()['active_mic_off']['baseline_muted'], False)

        slot = self.state()['active_mic_off']
        slot['expires_at'] = datetime.now(timezone.utc) - timedelta(seconds=1)
        routes.colsettings.update_one({'_id': 'obs_rewards'}, {'$set': {'active_mic_off': slot}})
        self.set_mic_effect.reset_mock()
        self.assertTrue(routes.restore_expired_obs_mic_effects())
        self.set_mic_effect.assert_called_once_with(SOURCE, muted=False)
        self.assertNotIn('active_mic_off', self.state())
        self.assertEqual(routes.colobsrewardjobs.find_one({'_id': job_id})['execution_state'], 'expired')

    def test_active_effect_is_not_restored_before_it_expires(self):
        job_id = self.add_job({'type': 'mic_filter', 'preset_name': 'Deep'})
        routes.process_obs_mic_effect_job(job_id)
        self.set_mic_effect.reset_mock()
        self.assertTrue(routes.restore_expired_obs_mic_effects())
        self.set_mic_effect.assert_not_called()
        self.assertIn('active_mic_filter', self.state())

    def test_second_mic_off_keeps_the_first_baseline(self):
        first = self.add_job({'type': 'mic_off'})
        routes.process_obs_mic_effect_job(first)
        self.get_mic_state.return_value = {'muted': True, 'filters': []}  # muted by the first purchase
        second = self.add_job({'type': 'mic_off'})
        routes.process_obs_mic_effect_job(second)
        self.assertIs(self.state()['active_mic_off']['baseline_muted'], False)
        self.assertEqual(routes.colobsrewardjobs.find_one({'_id': first})['execution_state'], 'expired')

    def test_obs_failure_marks_the_job_uncertain_and_refunds(self):
        self.set_mic_effect.side_effect = [routes.OBSRequestError('boom'), None]
        job_id = self.add_job({'type': 'mic_filter', 'preset_name': 'Helium'})
        self.assertEqual(routes.process_obs_mic_effect_job(job_id), 'uncertain')
        self.assertEqual(routes.colobsrewardjobs.find_one({'_id': job_id})['execution_state'], 'uncertain')
        routes.refund_uncertain_obs_reward.assert_called_once()
        self.assertNotIn('active_mic_filter', self.state())

    def test_changed_microphone_source_does_not_apply_the_job(self):
        job_id = self.add_job({'type': 'mic_filter', 'preset_name': 'Deep'})
        routes.colsettings.update_one({'_id': 'obs_rewards'}, {'$set': {'mic_source': 'Other mic'}})
        self.assertEqual(routes.process_obs_mic_effect_job(job_id), 'uncertain')
        self.set_mic_effect.assert_not_called()

    def test_reset_unmutes_and_removes_site_filters(self):
        routes.process_obs_mic_effect_job(self.add_job({'type': 'mic_off'}))
        routes.process_obs_mic_effect_job(self.add_job({'type': 'mic_filter', 'preset_name': 'Demon'}))
        self.set_mic_effect.reset_mock()
        self.assertEqual(routes.reset_obs_mic_effects(), 'ok')
        self.set_mic_effect.assert_any_call(SOURCE, muted=False)
        self.set_mic_effect.assert_any_call(SOURCE, filters=routes.mic_preset_filters())
        state = self.state()
        self.assertNotIn('active_mic_off', state)
        self.assertNotIn('active_mic_filter', state)


    def test_mic_on_unmutes_and_ends_an_active_mic_off(self):
        off = self.add_job({'type': 'mic_off'})
        routes.process_obs_mic_effect_job(off)
        self.set_mic_effect.reset_mock()
        on = self.add_job({'type': 'mic_on'})
        self.assertEqual(routes.process_obs_mic_effect_job(on), 'applied')
        self.set_mic_effect.assert_called_once_with(SOURCE, muted=False)
        self.assertNotIn('active_mic_off', self.state())
        self.assertEqual(routes.colobsrewardjobs.find_one({'_id': off})['execution_state'], 'expired')

    def test_default_preset_turns_every_filter_off(self):
        routes.process_obs_mic_effect_job(self.add_job({'type': 'mic_filter', 'preset_name': 'Deep'}))
        self.set_mic_effect.reset_mock()
        job = self.add_job({'type': 'mic_filter', 'preset_name': 'Default'})
        self.assertEqual(routes.process_obs_mic_effect_job(job), 'applied')
        self.set_mic_effect.assert_called_once_with(SOURCE, filters=routes.mic_preset_filters())
        self.assertNotIn('active_mic_filter', self.state())

    def test_manual_filter_sets_the_pitch_and_enables_only_manual(self):
        job = self.add_job({'type': 'mic_filter_custom', 'semitones': -7})
        self.assertEqual(routes.process_obs_mic_effect_job(job), 'applied')
        self.set_mic_effect.assert_called_once_with(
            SOURCE, filters=routes.mic_preset_filters('Manual'), manual_semitones=-7,
        )
        self.assertFalse(any(v for k, v in routes.mic_preset_filters('Manual').items() if k != 'Manual'))

    def test_manual_pitch_out_of_range_is_not_applied(self):
        job = self.add_job({'type': 'mic_filter_custom', 'semitones': 13})
        self.assertEqual(routes.process_obs_mic_effect_job(job), 'uncertain')
        self.set_mic_effect.assert_not_called()

    def test_mic_off_with_a_filter_on_is_marked_for_the_achievement(self):
        routes.process_obs_mic_effect_job(self.add_job({'type': 'mic_filter', 'preset_name': 'Helium'}))
        off = self.add_job({'type': 'mic_off'})
        routes.process_obs_mic_effect_job(off)
        self.assertIs(routes.colobsrewardjobs.find_one({'_id': off}).get('with_effect'), True)


class LegacyMemeClaimTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)

    def test_new_account_claims_only_its_unlinked_old_memes(self):
        other = ObjectId()
        routes.colimagememe.insert_many([
            {'user': 'SovietJesus'},
            {'user': 'SovietJesus', 'user_id': other},
            {'user': 'Jaro'},
        ])
        routes.colfacememe.insert_one({'user': 'SovietJesus'})
        user = {'_id': ObjectId(), 'username': 'SovietJesus'}
        self.assertEqual(routes.claim_legacy_memes(user), 2)
        self.assertEqual(routes.colimagememe.count_documents({'user_id': user['_id']}), 1)
        self.assertEqual(routes.colimagememe.count_documents({'user_id': other}), 1)
        self.assertEqual(routes.colimagememe.count_documents({'user': 'Jaro', 'user_id': {'$exists': False}}), 1)
        self.assertEqual(routes.colfacememe.count_documents({'user_id': user['_id']}), 1)


class MicrophonePricingTests(unittest.TestCase):
    def pricing(self):
        return copy.deepcopy(routes.DEFAULT_POINT_PRICING)

    def test_stored_pricing_without_microphone_settings_gets_defaults(self):
        legacy = self.pricing()
        del legacy['obs_rewards']['mic_effect_durations']
        for key in ('mic_filter_preset', 'mic_filter_custom', 'mic_power'):
            del legacy['obs_rewards']['prices'][key]
        legacy['obs_rewards']['prices'].update({'mic_filter': 100, 'mic_off': 1000})  # first release
        obs = routes.validate_point_pricing(legacy)['obs_rewards']
        self.assertEqual(obs['mic_effect_durations'], {'filter': 60, 'off': 60})
        self.assertEqual(
            {key: obs['prices'][key] for key in ('mic_filter_preset', 'mic_filter_custom', 'mic_power')},
            {'mic_filter_preset': 1000, 'mic_filter_custom': 1500, 'mic_power': 5000},
        )
        self.assertNotIn('mic_filter', obs['prices'])

    def test_invalid_microphone_duration_is_rejected(self):
        for invalid in (0, -2, 86_401, 1.5, True):
            candidate = self.pricing()
            candidate['obs_rewards']['mic_effect_durations']['off'] = invalid
            with self.assertRaises(ValueError):
                routes.validate_point_pricing(candidate)

    def test_no_time_limit_is_allowed(self):
        candidate = self.pricing()
        candidate['obs_rewards']['mic_effect_durations']['filter'] = -1
        self.assertEqual(
            routes.validate_point_pricing(candidate)['obs_rewards']['mic_effect_durations']['filter'], -1,
        )


if __name__ == '__main__':
    unittest.main()
