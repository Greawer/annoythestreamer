import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import clicker

CONFIG = dict(clicker.DEFAULT_CONFIG)


class FakeSettings:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        return self.docs.get(query['_id'])

    def update_one(self, query, update, upsert=False):
        doc = self.docs.get(query['_id'])
        if doc is None:
            if not upsert:
                return
            doc = {'_id': query['_id']}
            doc.update(update.get('$setOnInsert', {}))
            doc.update(update.get('$set', {}))
            self.docs[query['_id']] = doc
            return
        if 'live_since' in query and query['live_since'] is None and doc.get('live_since') is not None:
            return
        if 'live_since' in query and query['live_since'] is not None and doc.get('live_since') != query['live_since']:
            return
        doc.update(update.get('$set', {}))
        for key, value in update.get('$inc', {}).items():
            doc[key] = doc.get(key, 0) + value


class PricingTests(unittest.TestCase):
    def test_example_from_request(self):
        prices = [clicker.price_at(100, 10, n) for n in range(5)]
        self.assertEqual(prices, [100, 1000, 10000, 100000, 1000000])

    def test_fractional_multiplier_rounds_up(self):
        self.assertEqual(clicker.price_at(100, 1.5, 1), 150)
        self.assertEqual(clicker.price_at(10, 1.15, 1), 12)

    def test_limit_stops_purchases(self):
        state = clicker.new_clicker_state(0)
        config = {**CONFIG, 'max_exclamations': 2}
        for _ in range(2):
            state, price = clicker.apply_purchase(state, config, 0, 'exclamation')
            self.assertIsNotNone(price)
        _state, price = clicker.apply_purchase(state, config, 0, 'exclamation')
        self.assertIsNone(price)

    def test_speed_interval(self):
        config = {**CONFIG, 'exclamation_interval_ms': 5000, 'speed_additional_multiplier': 0.5}
        self.assertEqual(clicker.effective_interval_ms(config, 0), 5000)
        self.assertEqual(clicker.effective_interval_ms(config, 2), 2500)  # 1 + 2*0.5 = 2x, additive
        config = {**CONFIG, 'exclamation_interval_ms': 5000, 'speed_additional_multiplier': 0.2}
        self.assertAlmostEqual(clicker.speed_factor(config, 5), 2.0)


class PowerTests(unittest.TestCase):
    def test_power_levels(self):
        config = {**CONFIG, 'power_additional_clicks': 1}
        self.assertEqual([clicker.click_power(config, n) for n in range(4)], [1, 2, 3, 4])
        config = {**CONFIG, 'power_additional_clicks': 2}
        self.assertEqual([clicker.click_power(config, n) for n in range(4)], [1, 3, 5, 7])

    def test_power_purchase_limit_and_price(self):
        config = {**CONFIG, 'max_power_upgrades': 3, 'power_base_price': 10, 'power_price_multiplier': 3}
        state = clicker.new_clicker_state(0)
        state, price = clicker.apply_purchase(state, config, 0, 'power')
        self.assertEqual((state['power_level'], price), (1, 10))
        state, price = clicker.apply_purchase(state, config, 0, 'power')
        self.assertEqual((state['power_level'], price), (2, 30))
        _state, price = clicker.apply_purchase(state, config, 0, 'power')
        self.assertIsNone(price)  # max level 3 = level 1 (free) + 2 purchases

    def test_max_level_one_allows_no_purchase(self):
        config = {**CONFIG, 'max_power_upgrades': 1}
        _state, price = clicker.apply_purchase(clicker.new_clicker_state(0), config, 0, 'power')
        self.assertIsNone(price)


class ConfigValidationTests(unittest.TestCase):
    def test_defaults_valid(self):
        self.assertEqual(clicker.validate_config(CONFIG)['min_click_interval_ms'], 100)

    def test_rejects_bad_values(self):
        for key, value in (
            ('min_click_interval_ms', 1001), ('min_click_interval_ms', -1),
            ('min_click_interval_ms', True), ('max_exclamations', 1.5),
            ('speed_additional_multiplier', -0.5), ('exclamation_price_multiplier', 'x'),
            ('exclamation_interval_ms', 5),
        ):
            with self.assertRaises(ValueError, msg=(key, value)):
                clicker.validate_config({**CONFIG, key: value})

    def test_rejects_overflowing_price(self):
        with self.assertRaises(ValueError):
            clicker.validate_config({
                **CONFIG, 'max_exclamations': 1000, 'exclamation_price_multiplier': 1000,
            })


class CashoutTests(unittest.TestCase):
    def test_manual_limited_by_live_time(self):
        config = {**CONFIG, 'min_click_interval_ms': 1000}
        state = clicker.new_clicker_state(0)
        _s, manual, _a = clicker.apply_cashout(state, config, 10_000, 5000, 0)
        self.assertEqual(manual, 13)  # 10 s of live time + initial grace of 3

    def test_no_live_time_no_points(self):
        config = {**CONFIG, 'min_click_interval_ms': 1000}
        state = clicker.new_clicker_state(500)
        _s, manual, _a = clicker.apply_cashout(state, config, 500, 100, 0)
        self.assertEqual(manual, 3)

    def test_zero_interval_means_no_manual_limit(self):
        config = {**CONFIG, 'min_click_interval_ms': 0}
        _s, manual, _a = clicker.apply_cashout(clicker.new_clicker_state(0), config, 0, 777, 0)
        self.assertEqual(manual, 777)

    def test_auto_limited_by_owned_and_interval(self):
        config = {**CONFIG, 'exclamation_interval_ms': 5000}
        state = clicker.new_clicker_state(0)
        state['exclamations'] = 2
        _s, _m, auto = clicker.apply_cashout(state, config, 50_000, 0, 1000)
        self.assertEqual(auto, 20)

    def test_budget_is_consumed(self):
        config = {**CONFIG, 'min_click_interval_ms': 1000}
        state = clicker.new_clicker_state(0)
        state, first, _a = clicker.apply_cashout(state, config, 10_000, 100, 0)
        _s, second, _a = clicker.apply_cashout(state, config, 10_000, 100, 0)
        self.assertEqual((first, second), (13, 0))

    def test_purchase_accrues_before_changing_owned(self):
        config = {**CONFIG, 'exclamation_interval_ms': 1000}
        state = clicker.new_clicker_state(0)
        state, _price = clicker.apply_purchase(state, config, 100_000, 'exclamation')
        self.assertEqual(state['auto_budget'], 0)  # none owned during the 100 s

    def test_cashout_resets_stored_pool(self):
        state = clicker.new_clicker_state(0)
        state['pool_manual'], state['pool_auto'] = 5, 9
        state, _m, _a = clicker.apply_cashout(state, CONFIG, 0, 1, 0)
        self.assertEqual((state['pool_manual'], state['pool_auto']), (0, 0))

    def test_claims_validated(self):
        for bad in (-1, 1.5, True, 'x', 10 ** 7):
            with self.assertRaises(ValueError):
                clicker.parse_claim(bad)


class LiveClockTests(unittest.TestCase):
    def test_counts_only_live_time(self):
        settings = FakeSettings()
        settings.docs['stream_points'] = {'_id': 'stream_points', 'streaming': True}
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clicker.record_stream_change(settings, True, t0)
        self.assertEqual(clicker.live_total_ms(settings, t0 + timedelta(seconds=10)), 10_000)
        settings.docs['stream_points']['streaming'] = False
        clicker.record_stream_change(settings, False, t0 + timedelta(seconds=30))
        self.assertEqual(clicker.live_total_ms(settings, t0 + timedelta(seconds=500)), 30_000)
        settings.docs['stream_points']['streaming'] = True
        clicker.record_stream_change(settings, True, t0 + timedelta(seconds=600))
        self.assertEqual(clicker.live_total_ms(settings, t0 + timedelta(seconds=605)), 35_000)

    def test_sync_adopts_stream_started_before_clock(self):
        settings = FakeSettings()
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        settings.docs['stream_points'] = {'_id': 'stream_points', 'streaming': True, 'stream_started_at': t0}
        self.assertEqual(clicker.live_total_ms(settings, t0 + timedelta(seconds=20)), 20_000)
        settings.docs['stream_points']['streaming'] = False
        self.assertEqual(clicker.live_total_ms(settings, t0 + timedelta(seconds=30)), 30_000)
        self.assertEqual(clicker.live_total_ms(settings, t0 + timedelta(seconds=90)), 30_000)


class RecordedClicksTests(unittest.TestCase):
    def test_clicks_are_recorded_at_the_current_power(self):
        config = dict(CONFIG, min_click_interval_ms=1000, power_additional_clicks=1)
        state = clicker.new_clicker_state(0)
        state, recorded = clicker.record_clicks(state, config, 10_000, 10)  # 3 initial + 10 s of budget
        self.assertEqual((recorded, state['recorded_value']), (10, 10))
        state['power_level'] = 1  # level 2: clicks are worth 2
        state['record_budget'] = 0.0  # the upgrade resets the budget
        state, recorded = clicker.record_clicks(state, config, 30_000, 20)
        self.assertEqual((recorded, state['recorded_clicks'], state['recorded_value']), (20, 30, 50))

    def test_held_back_clicks_cannot_be_claimed_after_an_upgrade(self):
        config = dict(CONFIG, min_click_interval_ms=1000)
        state = clicker.new_clicker_state(0)
        state = clicker.accrue(state, config, 60_000)
        state['record_budget'] = 0.0
        state, recorded = clicker.record_clicks(state, config, 65_000, 50)
        self.assertEqual(recorded, 5)  # only what fits in the 5 s since the upgrade

    def test_old_state_gets_recording_defaults(self):
        state = clicker.normalized_state({'power_level': 2, 'version': 3}, 0)
        self.assertEqual((state['recorded_value'], state['pool_unrecorded']), (0, 0))


if __name__ == '__main__':
    unittest.main()
