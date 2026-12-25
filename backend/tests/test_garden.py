import random
import sys
import unittest
from pathlib import Path

from bson import ObjectId
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import garden

CONFIG = dict(garden.DEFAULT_CONFIG)
MIN = 60 * garden.SECOND_MS
HOME = garden.START_TILE


class Game:
    """Plays the pure rules with a clock that reports in every minute."""
    def __init__(self, config=None):
        self.config = {**CONFIG, **(config or {})}
        self.rng = random.Random(7)
        self.now = 1_000_000
        self.garden = garden.new_garden(self.now, self.rng)

    def do(self, action, tile=HOME, **data):
        self.garden, points, _kind, _details = garden.apply_action(
            self.garden, self.config, action, {'tile': tile, **data}, self.rng)
        return points

    def wait(self, minutes):
        for _ in range(minutes):
            self.now += MIN
            self.garden = garden.advance(self.garden, self.config, self.now, self.rng)

    def close_site(self, minutes):
        self.now += minutes * MIN
        self.garden = garden.advance(self.garden, self.config, self.now, self.rng)

    def tile(self, index=HOME):
        return garden.public_tile(self.garden, self.config, index)

    def grow(self, tile=HOME, level=1):
        self.do('plant', tile, level=level)
        phase = self.config[f'phase_seconds_{level}'] // 60
        self.do('water', tile)
        self.wait(phase)
        self.do('water', tile)
        self.wait(phase)
        self.do('water', tile)
        self.wait(phase)


class RuleTests(unittest.TestCase):
    def refused(self, game, action, tile=HOME, **data):
        before = garden.copy_garden(game.garden)
        with self.assertRaises(garden.GardenError):
            game.do(action, tile, **data)
        self.assertEqual(game.garden, before)

    def test_starts_with_the_front_tile_in_tall_grass(self):
        game = Game()
        self.assertEqual([t['unlocked'] for t in game.garden['tiles']].index(True), 8)
        self.assertEqual(sum(t['unlocked'] for t in game.garden['tiles']), 1)
        self.assertEqual(game.tile()['ground'], 'tall')

    def test_unlocks_only_neighbours_and_doubles_the_price(self):
        game = Game()
        self.refused(game, 'unlock', 0)
        self.refused(game, 'unlock', HOME)
        prices = [-game.do('unlock', tile) for tile in (5, 7, 2, 4, 6, 1, 3, 0)]
        self.assertEqual(prices, [5000, 10000, 20000, 40000, 80000, 160000, 320000, 640000])
        self.assertIsNone(garden.tile_price(game.garden, game.config))

    def test_planting_needs_raked_soil(self):
        game = Game()
        self.refused(game, 'plant', level=1)
        game.do('rake')
        self.refused(game, 'rake')
        self.assertEqual(game.do('plant', level=1), -100)
        self.refused(game, 'plant', level=1)
        for level in (0, 6, True, '1', None, [1]):
            self.refused(game, 'plant', level=level)

    def test_full_life_of_a_flower(self):
        game = Game()
        game.do('rake')
        game.do('plant', level=1)
        self.assertEqual((game.tile()['flower']['next'], game.tile()['flower']['remaining_ms']), ('water', 10 * MIN))
        game.wait(9)
        game.do('water')
        self.refused(game, 'water')
        self.assertEqual(game.tile()['flower']['next'], 'grow')
        game.wait(10)
        self.assertEqual((game.tile()['flower']['stage'], game.tile()['flower']['next']), (garden.SMALL, 'water'))
        game.do('water')
        game.wait(10)
        self.assertEqual((game.tile()['flower']['stage'], game.tile()['flower']['next']), (garden.ALMOST, 'water'))
        self.refused(game, 'gather')
        self.assertIsNone(game.tile()['flower']['color'])
        game.do('water')
        flower = game.tile()['flower']
        self.assertEqual((flower['stage'], flower['next'], flower['remaining_ms']), (garden.ALMOST, 'grow', 10 * MIN))
        self.assertIsNone(flower['color'])
        self.refused(game, 'gather')
        game.wait(10)
        flower = game.tile()['flower']
        self.assertEqual((flower['stage'], flower['next'], flower['remaining_ms']), (garden.GROWN, 'gather', 30 * MIN))
        self.assertIn(flower['color'], garden.FLOWERS[1]['colors'])
        game.wait(29)
        self.assertEqual(game.do('gather'), flower['worth'])
        self.assertEqual((game.tile()['ground'], game.tile()['flower']), ('dirt', None))
        self.assertEqual(game.garden['gathered'], 1)

    def test_every_missed_deadline_wilts_once_and_pays_nothing(self):
        for waterings in range(4):
            game = Game()
            game.do('rake')
            game.do('plant', level=1)
            for _ in range(waterings):
                game.do('water')
                if game.tile()['flower']['next'] == 'grow':
                    game.wait(10)
            game.wait(29 if waterings == 3 else 9)
            self.assertFalse(game.tile()['flower']['wilted'])
            game.wait(5)
            self.assertTrue(game.tile()['flower']['wilted'], waterings)
            self.assertIsNone(game.tile()['flower']['color'])
            self.assertEqual(game.garden['wilted'], 1)
            self.refused(game, 'water')
            self.assertEqual(game.do('gather'), 0)
            self.assertEqual((game.garden['gathered'], game.garden['collected']), (0, []))
            self.assertEqual(game.tile()['ground'], 'dirt')

    def test_soil_grows_over_in_two_steps_but_not_under_a_flower(self):
        game = Game()
        game.do('rake')
        game.wait(59)
        self.assertEqual(game.tile()['ground'], 'dirt')
        game.wait(1)
        self.assertEqual(game.tile()['ground'], 'short')
        game.wait(60)
        self.assertEqual(game.tile()['ground'], 'tall')
        self.assertIsNone(game.tile()['regrow_ms'])
        game.do('rake')
        game.do('plant', level=5)
        game.do('water')
        game.wait(170)
        self.assertEqual(game.tile()['ground'], 'dirt')

    def test_pause_stops_everything(self):
        game = Game()
        game.do('rake')
        game.do('plant', level=1)
        game.wait(9)
        game.do('pause')
        game.wait(500)
        self.assertEqual(game.tile()['flower']['remaining_ms'], MIN)
        for action in ('water', 'gather', 'rake', 'plant', 'unlock', 'place_planter', 'sell_planter'):
            self.refused(game, action, 1)
        game.do('resume')
        game.do('water')
        self.assertEqual(game.tile()['flower']['next'], 'grow')

    def test_a_manual_pause_outlasts_closing_and_opening_the_site(self):
        game = Game()
        game.do('pause')
        for minutes in (1, 600, 1):
            game.close_site(minutes)
            self.assertTrue(game.garden['paused'])
        game.do('resume')
        self.assertFalse(game.garden['paused'])
        self.assertEqual([entry['action'] for entry in game.garden['pause_log']], ['pause', 'resume'])
        for _ in range(20):
            game.do('pause')
        self.assertEqual(len(game.garden['pause_log']), 10)

    def test_the_page_may_pick_the_soil_sprite(self):
        for sent, allowed in ((1, {1}), (3, {3}), (0, {1, 2, 3}), (4, {1, 2, 3}), (True, {1, 2, 3}), ('2', {1, 2, 3}), ([1], {1, 2, 3})):
            game = Game()
            game.do('rake', variant=sent)
            self.assertIn(game.tile()['variant'], allowed)
            self.assertIs(type(game.tile()['variant']), int)

    def test_a_closed_site_stops_the_clock_until_it_is_opened_again(self):
        game = Game()
        game.do('rake')
        game.do('plant', level=1)
        game.wait(2)
        game.close_site(600)
        self.assertEqual(game.tile()['flower']['remaining_ms'], 8 * MIN)
        game.wait(1)
        self.assertEqual(game.tile()['flower']['remaining_ms'], 7 * MIN)

    def test_clock_never_runs_backwards(self):
        game = Game()
        game.wait(5)
        clock, game.now = game.garden['clock_ms'], game.now - 60 * MIN
        game.close_site(0)
        self.assertEqual(game.garden['clock_ms'], clock)

    def test_planters_hold_flowers_without_raking(self):
        game = Game()
        self.assertEqual(game.do('place_planter', planter='toilet'), -25000)
        self.refused(game, 'place_planter', planter='pot')
        self.refused(game, 'rake')
        game.do('plant', level=1)
        self.refused(game, 'sell_planter')
        game.wait(11)
        game.do('gather')
        self.assertTrue(game.tile()['plantable'])
        self.assertEqual(game.do('sell_planter'), 12500)
        self.refused(game, 'sell_planter')
        self.assertEqual(game.tile()['ground'], 'tall')

    def test_planter_needs_an_unlocked_tile_without_a_planter(self):
        game = Game()
        self.refused(game, 'place_planter', 1, planter='pot')
        self.refused(game, 'place_planter', planter='bathtub')
        self.refused(game, 'place_planter', planter=['pot'])
        game.do('place_planter', planter='pot')
        self.refused(game, 'place_planter', planter='toilet')

    def test_planter_can_be_placed_around_a_growing_flower(self):
        game = Game()
        game.do('rake')
        game.do('plant', level=5)
        game.do('water')
        game.wait(70)
        before = dict(game.garden['tiles'][HOME]['flower'])
        self.assertEqual(game.do('place_planter', planter='pot'), -5000)
        self.assertEqual(game.garden['tiles'][HOME]['flower'], before)
        self.assertEqual(game.tile()['ground'], 'dirt')
        self.refused(game, 'sell_planter')
        game.wait(59)
        self.assertEqual(game.tile()['ground'], 'dirt')
        game.wait(2)
        self.assertEqual(game.tile()['ground'], 'short')
        self.assertEqual(game.tile()['flower']['stage'], garden.PLANTED)

    def test_refund_uses_the_price_that_was_paid(self):
        game = Game()
        game.do('place_planter', planter='pot')
        game.config['planter_price_pot'] = 999999
        self.assertEqual(game.do('sell_planter'), 2500)

    def test_bad_tiles_are_refused(self):
        game = Game()
        for tile in (-1, 9, True, '4', None, 4.0):
            self.refused(game, 'rake', tile)
        self.refused(game, 'explode')

    def test_odds_and_payouts(self):
        game = Game()
        counts, paid = {tier: 0 for tier in garden.TIERS}, {}
        game.do('place_planter', planter='pot')
        for _ in range(4000):
            game.do('plant', level=1)
            flower = game.garden['tiles'][HOME]['flower']
            flower['stage'] = garden.GROWN
            counts[flower['tier']] += 1
            paid[flower['tier']] = game.do('gather')
        self.assertEqual(paid, {1: 150, 2: 200, 3: 250, 4: 300})
        for tier, share in ((1, .4), (2, .3), (3, .2), (4, .1)):
            self.assertAlmostEqual(counts[tier] / 4000, share, delta=.03)

    def test_metrics(self):
        game = Game()
        metric = lambda name: garden.garden_metric(game.garden, name)
        self.assertEqual(garden.garden_metric(None, 'garden_encyclopedia'), 0)
        self.assertEqual(metric('garden_tiles_unlocked'), 1)
        for tile in (5, 7, 2, 4, 6, 1, 3, 0):
            game.do('unlock', tile)
        for tile in range(9):
            game.do('place_planter', tile, planter='pot')
        game.do('sell_planter', 0)
        self.assertEqual((metric('garden_tiles_unlocked'), metric('garden_planters_placed'),
                          metric('garden_planters_bought')), (9, 9, 9))
        game.garden['collected'] = ['1:1', '1:2', '1:3', '2:4', '3:4']
        self.assertEqual((metric('garden_rarest_colors'), metric('garden_colors_of_one_flower'),
                          metric('garden_encyclopedia')), (2, 3, 5))
        for level in garden.FLOWERS:
            game.do('plant', level, level=level)
        self.assertEqual((metric('garden_flower_types_planted'), metric('garden_flowers_planted')), (5, 5))


class ConfigTests(unittest.TestCase):
    def test_defaults_are_valid(self):
        self.assertEqual(garden.validate_config(CONFIG), CONFIG)

    def test_flowers_can_be_renamed(self):
        config = garden.validate_config({**CONFIG, 'flower_name_2': ' Rose '})
        state = garden.public_state({}, garden.new_garden(0), config)
        self.assertEqual([seed['name'] for seed in state['seeds']], ['Pompon Dahlia', 'Rose', 'Cosmos', 'Aster', 'Gerbera'])
        self.assertEqual([seed['phase_ms'] // 60_000 for seed in state['seeds']], [10, 20, 60, 120, 180])

    def test_bad_settings_are_refused(self):
        for change in ({'odds_1': 50}, {'odds_1': -10, 'odds_2': 80}, {'seed_price_1': -1}, {'seed_price_1': 1.5},
                       {'phase_seconds_1': 0}, {'flower_name_1': ' '}, {'flower_name_2': 5}, {'flower_name_3': 'x' * 31}, {'flower_name_4': 'a\nb'},
                       {'tile_price_multiplier': 0.5}, {'tile_price_multiplier': 1000},
                       {'tile_base_price': True}, {'planter_refund_percent': 101}, {'payout_1': '150'},
                       {'tile_price_multiplier': float('nan')}):
            with self.assertRaises(ValueError, msg=change):
                garden.validate_config({**CONFIG, **change})


class Users:
    """One user document with the optimistic locking the routes rely on."""
    def __init__(self, points):
        self.doc = {'_id': ObjectId(), 'username': 'u', 'points': points}
        self.interfere = 0

    def find_one_and_update(self, query, update, **_kwargs):
        if self.interfere:
            self.interfere -= 1
            self.doc['garden']['version'] += 1
        stored = self.doc.get('garden')
        if 'garden.version' in query and (stored or {}).get('version') != query['garden.version']:
            return None
        if query.get('garden') == {'$exists': False} and stored is not None:
            return None
        if 'points' in query and self.doc['points'] < query['points']['$gte']:
            return None
        self.doc = {**self.doc, 'garden': update['$set']['garden'],
                    'points': self.doc['points'] + update.get('$inc', {}).get('points', 0)}
        return self.doc


class Settings:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        return self.docs.get(query['_id'])

    def update_one(self, query, update, upsert=False):
        self.docs.setdefault(query['_id'], {}).update(update['$set'])


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.users, self.settings = Users(20000), Settings()
        self.now, self.admin, self.ledger, self.checks = 5_000_000, None, [], []
        app = Flask(__name__)
        self.announced = []
        garden.register_garden_routes(app, None, {
            'colusers': self.users, 'colsettings': self.settings,
            'get_session_user': lambda: self.users.doc, 'get_admin_user': lambda permission: self.admin,
            'require_login': lambda route: route, 'emit_points_changed': lambda socketio, user: None,
            'record_point_transaction': lambda *args, **details: self.ledger.append((args[2], args[3], args[4])),
            'announce_config': self.announced.append,
            'queue_achievement_check': self.checks.append, 'now_ms': lambda: self.now,
        })
        self.client = app.test_client()
        self.client.get('/garden/state')

    def act(self, action, tile=HOME, rid=None, **data):
        return self.client.post('/garden/action', json={
            'action': action, 'tile': tile, 'request_id': rid or str(ObjectId()), **data})

    def test_points_move_with_the_action_and_are_logged(self):
        self.act('rake')
        response = self.act('plant', level=2)
        self.assertEqual((response.status_code, response.get_json()['points']), (200, 19750))
        self.assertEqual(self.ledger, [('garden_seed', -250, 19750)])

    def test_the_colour_is_not_sent_before_the_flower_is_grown(self):
        self.act('rake')
        flower = self.act('plant', level=1).get_json()['tiles'][HOME]['flower']
        self.assertIsNone(flower['color'])
        self.assertNotIn('tier', flower)

    def test_a_repeated_request_counts_once(self):
        self.act('rake')
        for _ in range(2):
            self.assertEqual(self.act('plant', rid='same-request', level=1).status_code, 200)
        self.assertEqual(self.users.doc['points'], 19900)

    def test_gathering_twice_pays_once(self):
        self.act('rake')
        self.act('plant', level=1)
        self.users.doc['garden']['tiles'][HOME]['flower'].update(stage=garden.GROWN, tier=4)
        self.assertEqual(self.act('gather').get_json()['earned'], 300)
        self.assertEqual(self.act('gather').status_code, 409)
        self.assertEqual(self.users.doc['points'], 20200)

    def test_too_few_points_change_nothing(self):
        self.users.doc['points'] = 4999
        response = self.act('unlock', 5)
        self.assertEqual(response.status_code, 402)
        self.assertFalse(self.users.doc['garden']['tiles'][5]['unlocked'])
        self.assertEqual((self.users.doc['points'], self.ledger), (4999, []))

    def test_a_pending_purchase_blocks_spending(self):
        self.users.doc['pending_point_operation'] = 'x'
        self.assertEqual(self.act('unlock', 5).status_code, 409)
        self.assertEqual(self.act('rake').status_code, 200)

    def test_retries_when_another_tab_saved_first(self):
        self.users.interfere = 2
        self.assertEqual(self.act('rake').status_code, 200)
        self.users.interfere = 99
        self.assertEqual(self.act('unlock', 5).status_code, 409)
        self.assertEqual(self.users.doc['points'], 20000)

    def test_bad_requests(self):
        self.assertEqual(self.client.post('/garden/action', data='x').status_code, 400)
        self.assertEqual(self.client.post('/garden/action', json=[1]).status_code, 400)
        self.assertEqual(self.client.post('/garden/action', json={'action': 'rake', 'tile': 4}).status_code, 400)
        self.assertEqual(self.act(['rake']).status_code, 400)

    def test_wilting_is_noticed_without_any_action(self):
        self.act('rake')
        self.act('plant', level=1)
        self.checks.clear()
        for _ in range(11):
            self.now += MIN
            state = self.client.get('/garden/state').get_json()
        self.assertTrue(state['tiles'][HOME]['flower']['wilted'])
        self.assertEqual(len(self.checks), 1)

    def test_only_admins_change_settings(self):
        self.assertEqual(self.client.put('/admin/garden', json={'seed_price_1': 5}).status_code, 403)
        self.admin = {'_id': 1}
        self.assertEqual(self.client.put('/admin/garden', json={'odds_1': 41}).status_code, 400)
        self.assertEqual(self.announced, [])
        response = self.client.put('/admin/garden', json={'seed_price_1': 5})
        self.client.put('/admin/garden', json={'seed_price_1': 5})  # nothing new, nothing to announce
        self.assertEqual(self.announced, ['garden'])
        self.assertEqual(response.get_json()['config']['seed_price_1'], 5)
        self.assertEqual(self.client.get('/garden/state').get_json()['seeds'][0]['price'], 5)


if __name__ == '__main__':
    unittest.main()
