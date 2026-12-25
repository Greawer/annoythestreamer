"""Garden game: tiles, flowers, planters, timers and HTTP routes.

Every price, colour, timer and payout is decided here; the browser only shows
the state.  All timers run on the garden's own clock (`clock_ms`), which moves
only while the site is open and the garden is not paused: the page reports in
through `GET /garden/state`, and a gap longer than `PRESENCE_GAP_MS` counts as
the site being closed.  Nothing has to run in the background, and pausing never
has to shift deadlines.
"""

from datetime import datetime, timezone
import logging
import random
import time

from flask import jsonify, request
from pymongo import ReturnDocument

from clicker import price_at

logger = logging.getLogger(__name__)

CONFIG_ID = 'garden_config'
SIZE = 3
TILE_COUNT = SIZE * SIZE
START_TILE = TILE_COUNT - 1  # the front corner
PRESENCE_GAP_MS = 180_000
RECENT_REQUESTS = 20
SECOND_MS = 1000
MAX_NAME = 30
MAX_PRICE = 10 ** 12
TALL_VARIANTS = 4
DIRT_VARIANTS = 3

# Colours from the most common to the rarest.
FLOWERS = {
    1: {'name': 'Pompon Dahlia', 'colors': ['yellow', 'orange', 'pink', 'red']},
    2: {'name': 'Daylily', 'colors': ['yellow', 'orange', 'red', 'purple']},
    3: {'name': 'Cosmos', 'colors': ['orange', 'pink', 'purple', 'blue']},
    4: {'name': 'Aster', 'colors': ['orange', 'pink', 'purple', 'blue']},
    5: {'name': 'Gerbera', 'colors': ['orange', 'pink', 'purple', 'blue']},
}
PLANTERS = {
    'oil_barrel': 'Oil Barrel',
    'pot': 'Pot',
    'rubber_tire': 'Rubber Tire',
    'toilet': 'Toilet',
}
TIERS = (1, 2, 3, 4)
PLANTED, SMALL, ALMOST, GROWN = range(4)

DEFAULT_CONFIG = {
    **{f'flower_name_{level}': flower['name'] for level, flower in FLOWERS.items()},
    'tile_base_price': 5000,
    'tile_price_multiplier': 2,
    'regrow_seconds': 3600,
    'seed_price_1': 100,
    'seed_price_2': 250,
    'seed_price_3': 1000,
    'seed_price_4': 2500,
    'seed_price_5': 10000,
    'phase_seconds_1': 600,
    'phase_seconds_2': 1200,
    'phase_seconds_3': 3600,
    'phase_seconds_4': 7200,
    'phase_seconds_5': 10800,
    'odds_1': 40,
    'odds_2': 30,
    'odds_3': 20,
    'odds_4': 10,
    'payout_1': 150,
    'payout_2': 200,
    'payout_3': 250,
    'payout_4': 300,
    'planter_price_oil_barrel': 10000,
    'planter_price_pot': 5000,
    'planter_price_rubber_tire': 25000,
    'planter_price_toilet': 25000,
    'planter_refund_percent': 50,
}


def _limits(key):
    if key.startswith('phase_seconds') or key == 'regrow_seconds':
        return 1, 6_000_000
    if key.startswith('odds') or key == 'planter_refund_percent':
        return 0, 100
    if key.startswith('payout'):
        return 0, 10_000
    return 0, MAX_PRICE


class GardenError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def validate_config(data):
    if not isinstance(data, dict):
        raise ValueError('Garden settings must be an object')
    config = {}
    for key in DEFAULT_CONFIG:
        value = data.get(key)
        if key.startswith('flower_name'):
            value = value.strip() if isinstance(value, str) else ''
            if not value or len(value) > MAX_NAME or not value.isprintable():
                raise ValueError(f'Every flower needs a name of up to {MAX_NAME} characters')
            config[key] = value
            continue
        if key == 'tile_price_multiplier':
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 1000:
                raise ValueError('Tile price multiplier must be between 1 and 1000')
            if round(value, 4) != value:
                raise ValueError('Tile price multiplier may have at most 4 decimal places')
            config[key] = int(value) if value == int(value) else value
            continue
        low, high = _limits(key)
        label = key.replace('_', ' ')
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f'{label} must be a whole number')
        if not low <= value <= high:
            raise ValueError(f'{label} must be between {low} and {high}')
        config[key] = value
    if sum(config[f'odds_{tier}'] for tier in TIERS) != 100:
        raise ValueError('The color odds must add up to 100')
    if price_at(config['tile_base_price'], config['tile_price_multiplier'], TILE_COUNT - 2) > MAX_PRICE:
        raise ValueError(f'The last tile would cost more than {MAX_PRICE}')
    return config


def load_config(colsettings):
    stored = colsettings.find_one({'_id': CONFIG_ID}) or {}
    return {key: stored.get(key, default) for key, default in DEFAULT_CONFIG.items()}


# ---- state -----------------------------------------------------------------
def new_garden(now_ms, rng=random):
    return {
        'version': 0,
        'clock_ms': 0,
        'seen_ms': now_ms,
        'paused': False,
        'tiles': [
            {'unlocked': index == START_TILE, 'ground': 'tall', 'variant': rng.randint(1, TALL_VARIANTS),
             'since': 0, 'planter': None, 'flower': None}
            for index in range(TILE_COUNT)
        ],
        'collected': [],
        'planted_levels': [],
        'planted': 0,
        'gathered': 0,
        'wilted': 0,
        'planters_bought': 0,
        'max_planters': 0,
        'recent_requests': [],
    }


def copy_garden(garden):
    return {
        **garden,
        'tiles': [
            {**tile,
             'planter': dict(tile['planter']) if tile['planter'] else None,
             'flower': dict(tile['flower']) if tile['flower'] else None}
            for tile in garden['tiles']
        ],
        'collected': list(garden['collected']),
        'planted_levels': list(garden['planted_levels']),
        'recent_requests': list(garden['recent_requests']),
    }


def neighbours(index):
    row, column = divmod(index, SIZE)
    return [
        r * SIZE + c
        for r, c in ((row - 1, column), (row + 1, column), (row, column - 1), (row, column + 1))
        if 0 <= r < SIZE and 0 <= c < SIZE
    ]


def tile_price(garden, config):
    bought = sum(tile['unlocked'] for tile in garden['tiles']) - 1
    if bought >= TILE_COUNT - 1:
        return None
    return price_at(config['tile_base_price'], config['tile_price_multiplier'], bought)


def can_unlock(garden, index):
    return not garden['tiles'][index]['unlocked'] and any(
        garden['tiles'][other]['unlocked'] for other in neighbours(index))


def flower_deadline(flower):
    """Garden time at which the flower's current step ends."""
    return flower['at'] + flower['phase_ms'] * (3 if flower['stage'] == GROWN else 1)


def _advance_flower(flower, clock):
    """Grow or wilt the flower up to `clock`; returns True if it wilted now."""
    while not flower['wilted'] and clock >= flower_deadline(flower):
        if flower['stage'] != GROWN and flower['watered']:
            flower.update(at=flower_deadline(flower), stage=flower['stage'] + 1, watered=False)
        else:
            flower['wilted'] = True
            return True
    return False


def advance(garden, config, now_ms, rng=random):
    """Move the garden clock to `now_ms` and apply everything that happened."""
    garden = copy_garden(garden)
    elapsed = max(0, now_ms - garden['seen_ms'])
    if not garden['paused'] and elapsed <= PRESENCE_GAP_MS:
        garden['clock_ms'] += elapsed
    garden['seen_ms'] = max(garden['seen_ms'], now_ms)
    clock = garden['clock_ms']
    regrow = config['regrow_seconds'] * SECOND_MS
    for tile in garden['tiles']:
        if tile['flower'] and _advance_flower(tile['flower'], clock):
            garden['wilted'] += 1
        # soil with a flower in it stays soil; soil next to a planter grows over
        if tile['flower'] and not tile['planter']:
            continue
        while tile['ground'] != 'tall' and clock >= tile['since'] + regrow:
            tile['since'] += regrow
            if tile['ground'] == 'dirt':
                tile['ground'] = 'short'
            else:
                tile['ground'], tile['variant'] = 'tall', rng.randint(1, TALL_VARIANTS)
    return garden


# ---- actions ---------------------------------------------------------------
def _free_for_seed(tile):
    return tile['unlocked'] and not tile['flower'] and (bool(tile['planter']) or tile['ground'] == 'dirt')


def _to_dirt(garden, tile, rng, variant=None):
    # the page already shows raked soil before the answer arrives, so it may pick which soil sprite
    if isinstance(variant, bool) or not isinstance(variant, int) or not 1 <= variant <= DIRT_VARIANTS:
        variant = rng.randint(1, DIRT_VARIANTS)
    tile.update(ground='dirt', variant=variant, since=garden['clock_ms'])


def apply_action(garden, config, action, data, rng=random):
    """Apply one action to an advanced garden.

    Returns (new_garden, points, transaction_type, details); raises GardenError.
    """
    garden = copy_garden(garden)
    if action in ('pause', 'resume'):
        # only the player's own button changes this; a closed site just stops the clock (see `advance`)
        garden['paused'] = action == 'pause'
        garden['pause_log'] = (garden.get('pause_log') or [])[-9:] + [{'at': garden['seen_ms'], 'action': action}]
        return garden, 0, None, {}
    if garden['paused']:
        raise GardenError('The garden is paused')
    index = data.get('tile')
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < TILE_COUNT:
        raise GardenError('Choose a tile', 400)
    tile = garden['tiles'][index]
    flower = tile['flower']

    if action == 'unlock':
        if not can_unlock(garden, index):
            raise GardenError('Only tiles next to your own can be unlocked')
        price = tile_price(garden, config)
        tile['unlocked'] = True
        return garden, -price, 'garden_tile', {'tile': index}

    if not tile['unlocked']:
        raise GardenError('This tile is locked')

    if action == 'rake':
        if tile['planter'] or flower or tile['ground'] == 'dirt':
            raise GardenError('Nothing to rake here')
        _to_dirt(garden, tile, rng, data.get('variant'))
        return garden, 0, None, {}

    if action == 'plant':
        level = data.get('level')
        if isinstance(level, bool) or not isinstance(level, int) or level not in FLOWERS:
            raise GardenError('Unknown flower', 400)
        if not _free_for_seed(tile):
            raise GardenError('Seeds need raked soil or an empty planter')
        price = config[f'seed_price_{level}']
        tier = rng.choices(TIERS, weights=[config[f'odds_{t}'] for t in TIERS])[0]
        tile['flower'] = {
            'level': level, 'tier': tier, 'paid': price, 'stage': PLANTED, 'watered': False,
            'wilted': False, 'at': garden['clock_ms'],
            'phase_ms': config[f'phase_seconds_{level}'] * SECOND_MS,
        }
        garden['planted'] += 1
        if level not in garden['planted_levels']:
            garden['planted_levels'].append(level)
        return garden, -price, 'garden_seed', {'tile': index, 'level': level}

    if action == 'water':
        if not flower or flower['wilted'] or flower['watered'] or flower['stage'] == GROWN:
            raise GardenError('Nothing to water here')
        flower.update(at=garden['clock_ms'], watered=True)
        return garden, 0, None, {}

    if action == 'gather':
        if not flower or not (flower['wilted'] or flower['stage'] == GROWN):
            raise GardenError('Nothing to gather here')
        tile['flower'] = None
        if not tile['planter']:
            _to_dirt(garden, tile, rng, data.get('variant'))
        if flower['wilted']:
            return garden, 0, None, {}
        key = f"{flower['level']}:{flower['tier']}"
        garden['gathered'] += 1
        if key not in garden['collected']:
            garden['collected'].append(key)
        payout = flower['paid'] * config[f"payout_{flower['tier']}"] // 100
        return garden, payout, 'garden_harvest', {
            'tile': index, 'level': flower['level'], 'tier': flower['tier'], 'seed_price': flower['paid']}

    if action == 'place_planter':
        planter = data.get('planter')
        if not isinstance(planter, str) or planter not in PLANTERS:
            raise GardenError('Unknown planter', 400)
        if tile['planter']:
            raise GardenError('There is already a planter here')
        # a flower that is already growing moves into the planter; the soil it leaves starts growing over
        if flower:
            tile['since'] = garden['clock_ms']
        price = config[f'planter_price_{planter}']
        tile['planter'] = {'type': planter, 'paid': price}
        garden['planters_bought'] += 1
        garden['max_planters'] = max(garden['max_planters'], sum(bool(t['planter']) for t in garden['tiles']))
        return garden, -price, 'garden_planter', {'tile': index, 'planter': planter}

    if action == 'sell_planter':
        if not tile['planter']:
            raise GardenError('There is no planter here')
        if flower:
            raise GardenError('Gather the flower in this planter first')
        refund = tile['planter']['paid'] * config['planter_refund_percent'] // 100
        details = {'tile': index, 'planter': tile['planter']['type']}
        tile['planter'] = None
        return garden, refund, 'garden_planter_sale', details

    raise GardenError('Unknown action', 400)


# ---- what the browser gets -------------------------------------------------
def public_tile(garden, config, index):
    tile, clock = garden['tiles'][index], garden['clock_ms']
    flower = tile['flower']
    shown = None
    if flower:
        shown = {
            'level': flower['level'], 'name': config[f"flower_name_{flower['level']}"], 'stage': flower['stage'],
            'watered': flower['watered'], 'wilted': flower['wilted'], 'color': None, 'worth': None,
            # what the remaining time counts down to
            'next': None if flower['wilted'] else (
                'gather' if flower['stage'] == GROWN else 'grow' if flower['watered'] else 'water'),
            'remaining_ms': None if flower['wilted'] else max(0, flower_deadline(flower) - clock),
        }
        # the colour stays secret until the flower is grown
        if flower['stage'] == GROWN and not flower['wilted']:
            shown['color'] = FLOWERS[flower['level']]['colors'][flower['tier'] - 1]
            shown['worth'] = flower['paid'] * config[f"payout_{flower['tier']}"] // 100
    growing_over = tile['unlocked'] and tile['ground'] != 'tall' and (not flower or bool(tile['planter']))
    return {
        'unlocked': tile['unlocked'],
        'can_unlock': can_unlock(garden, index),
        'ground': tile['ground'],
        'variant': tile['variant'],
        'planter': tile['planter']['type'] if tile['planter'] else None,
        'refund': tile['planter']['paid'] * config['planter_refund_percent'] // 100 if tile['planter'] else None,
        'plantable': _free_for_seed(tile),
        'flower': shown,
        'regrow_ms': max(0, tile['since'] + config['regrow_seconds'] * SECOND_MS - clock) if growing_over else None,
    }


def public_state(user, garden, config):
    return {
        'version': (user.get('garden') or {}).get('version', 0),
        'points': user.get('points', 0),
        'paused': garden['paused'],
        'tile_price': tile_price(garden, config),
        'tiles': [public_tile(garden, config, index) for index in range(TILE_COUNT)],
        'seeds': [
            {'level': level, 'name': config[f'flower_name_{level}'], 'colors': flower['colors'],
             'price': config[f'seed_price_{level}'], 'phase_ms': config[f'phase_seconds_{level}'] * SECOND_MS}
            for level, flower in FLOWERS.items()
        ],
        'planters': [
            {'type': kind, 'name': name, 'price': config[f'planter_price_{kind}']}
            for kind, name in PLANTERS.items()
        ],
        'payouts': [config[f'payout_{tier}'] for tier in TIERS],
        'collected': garden['collected'],
    }


def garden_metric(garden, name):
    """Achievement counters, derived from the stored garden."""
    garden = garden if isinstance(garden, dict) else {}
    collected = garden.get('collected') or []
    tiles = garden.get('tiles') or []
    if name == 'garden_flowers_planted':
        return garden.get('planted', 0)
    if name == 'garden_flowers_gathered':
        return garden.get('gathered', 0)
    if name == 'garden_flowers_wilted':
        return garden.get('wilted', 0)
    if name == 'garden_rarest_colors':
        return sum(key.endswith(':4') for key in collected)
    if name == 'garden_flower_types_planted':
        return len(garden.get('planted_levels') or [])
    if name == 'garden_colors_of_one_flower':
        return max((sum(key.startswith(f'{level}:') for key in collected) for level in FLOWERS), default=0)
    if name == 'garden_tiles_unlocked':
        return sum(bool(tile.get('unlocked')) for tile in tiles)
    if name == 'garden_planters_bought':
        return garden.get('planters_bought', 0)
    if name == 'garden_planters_placed':
        return garden.get('max_planters', 0)
    if name == 'garden_encyclopedia':
        return len(collected)
    raise ValueError(f'Unknown metric {name}')


# ---- routes ----------------------------------------------------------------
def register_garden_routes(app, socketio, deps):
    colusers = deps['colusers']
    colsettings = deps['colsettings']
    get_session_user = deps['get_session_user']
    get_admin_user = deps['get_admin_user']
    require_login = deps['require_login']
    announce_config = deps['announce_config']
    emit_points_changed = deps['emit_points_changed']
    record_point_transaction = deps['record_point_transaction']
    queue_achievement_check = deps.get('queue_achievement_check') or (lambda user_id: None)
    now_ms = deps.get('now_ms') or (lambda: int(time.time() * 1000))

    def no_store(payload, status=200):
        return jsonify(payload), status, {'Cache-Control': 'private, no-store'}

    def write_garden(user, raw, garden, points=0):
        query = {'_id': user['_id']}
        if raw is None:
            query['garden'] = {'$exists': False}
        else:
            query['garden.version'] = raw.get('version', 0)
        if points < 0:
            query['points'] = {'$gte': -points}
            query['$or'] = [{'pending_point_operation': {'$exists': False}}, {'pending_point_operation': None}]
        update = {'$set': {'garden': {**garden, 'version': (raw or {}).get('version', 0) + 1}}}
        if points:
            update['$inc'] = {'points': points}
        return colusers.find_one_and_update(query, update, return_document=ReturnDocument.AFTER)

    def current(user, config):
        raw = user.get('garden')
        now = now_ms()
        return raw, advance(raw if raw is not None else new_garden(now), config, now)

    @app.route('/garden/state', methods=['GET'])
    @require_login
    def garden_state():
        config = load_config(colsettings)
        for _attempt in range(6):
            user = get_session_user()
            if not user:
                return no_store({'message': 'Login required'}, 401)
            raw, garden = current(user, config)
            updated = write_garden(user, raw, garden)
            if updated:
                if garden['wilted'] > (raw or {}).get('wilted', 0):
                    queue_achievement_check(updated['_id'])
                return no_store(public_state(updated, garden, config))
        return no_store({'message': 'The garden is busy. Try again.'}, 409)

    @app.route('/garden/action', methods=['POST'])
    @require_login
    def garden_action():
        data = request.get_json(silent=True)
        request_id = data.get('request_id') if isinstance(data, dict) else None
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 80:
            return no_store({'message': 'A request_id is required'}, 400)
        config = load_config(colsettings)
        for _attempt in range(6):
            user = get_session_user()
            if not user:
                return no_store({'message': 'Login required'}, 401)
            raw, garden = current(user, config)
            if request_id in garden['recent_requests']:
                return no_store({**public_state(user, garden, config), 'duplicate': True})
            try:
                changed, points, kind, details = apply_action(garden, config, data.get('action'), data)
            except GardenError as error:
                return no_store({'message': str(error)}, error.status)
            if points < 0:
                if user.get('pending_point_operation'):
                    return no_store({'message': 'A previous point action is still being processed.'}, 409)
                if user.get('points', 0) < -points:
                    return no_store({'message': 'Not enough points'}, 402)
            changed['recent_requests'] = (changed['recent_requests'] + [request_id])[-RECENT_REQUESTS:]
            updated = write_garden(user, raw, changed, points)
            if updated:
                if points:
                    try:
                        record_point_transaction(
                            updated['_id'], request_id, kind, points, updated.get('points', 0), **details)
                    except Exception:
                        logger.exception('Could not record garden point transaction')
                    emit_points_changed(socketio, updated)
                if kind:
                    queue_achievement_check(updated['_id'])
                return no_store({**public_state(updated, changed, config), 'earned': max(0, points)})
        return no_store({'message': 'The garden is busy. Try again.'}, 409)

    @app.route('/admin/garden', methods=['GET', 'PUT'])
    @require_login
    def admin_garden():
        if not get_admin_user('admin_console'):
            return no_store({'message': 'Admin login required'}, 403)
        if request.method == 'GET':
            return no_store({'config': load_config(colsettings)})
        submitted = request.get_json(silent=True)
        try:
            if not isinstance(submitted, dict):
                raise ValueError('Garden settings must be an object')
            previous = load_config(colsettings)
            config = validate_config({**previous, **submitted})
        except ValueError as error:
            return no_store({'message': str(error)}, 400)
        colsettings.update_one(
            {'_id': CONFIG_ID},
            {'$set': {**config, 'updated_at': datetime.now(timezone.utc)}},
            upsert=True,
        )
        if config != previous:
            announce_config('garden')
        return no_store({'config': config})
