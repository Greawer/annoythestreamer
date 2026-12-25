"""Clicker game: configuration, pricing, click budgets and HTTP routes.

Points are earned client-side into a pool and credited in batches by
`POST /clicker/cashout`.  Head clicks are recorded separately for achievements by
`POST /clicker/clicks`, which the drawer calls on the click that reaches the next
head-click achievement target; buying clicking power settles both at the old power.  The server never trusts the claimed amount: manual
clicks are limited by the admin-set minimum click interval and automatic
(exclamation point) clicks by the owned count, level and base interval, both
measured over *live stream time only*.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import logging
import time

from flask import jsonify, request
from pymongo import ReturnDocument

logger = logging.getLogger(__name__)

CONFIG_ID = 'clicker_config'
CLOCK_ID = 'clicker_clock'

DEFAULT_CONFIG = {
    'max_exclamations': 10,
    'max_speed_upgrades': 10,
    'exclamation_interval_ms': 5000,
    'exclamation_base_price': 100,
    'exclamation_price_multiplier': 2,
    'speed_base_price': 100,
    'speed_price_multiplier': 2,
    'speed_additional_multiplier': 0.2,
    'min_click_interval_ms': 100,
    'max_power_upgrades': 10,
    'power_base_price': 100,
    'power_price_multiplier': 2,
    'power_additional_clicks': 1,
}

MAX_PRICE = 10 ** 15
MAX_COUNT = 1000
MAX_CLAIM = 1_000_000
BUDGET_CAP = 10_000_000.0
INITIAL_BUDGET = 3.0
RECENT_REQUESTS = 20
INT_FIELDS = {
    'max_exclamations': (0, MAX_COUNT),
    'max_speed_upgrades': (0, MAX_COUNT),
    'exclamation_interval_ms': (100, 3_600_000),
    'exclamation_base_price': (0, MAX_PRICE),
    'speed_base_price': (0, MAX_PRICE),
    'min_click_interval_ms': (0, 1000),
    'max_power_upgrades': (0, MAX_COUNT),
    'power_base_price': (0, MAX_PRICE),
    'power_additional_clicks': (1, 1000),
}
DECIMAL_FIELDS = {
    'exclamation_price_multiplier': (Decimal('1'), Decimal('1000')),
    'speed_price_multiplier': (Decimal('1'), Decimal('1000')),
    'power_price_multiplier': (Decimal('1'), Decimal('1000')),
    'speed_additional_multiplier': (Decimal('0'), Decimal('100')),
}


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _to_decimal(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise ValueError('must be a number')
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValueError('must be a number') from None
    if not result.is_finite():
        raise ValueError('must be a number')
    return result


def price_at(base, multiplier, owned):
    """Price of the next purchase when `owned` have been bought: base*mult^owned."""
    price = (Decimal(base) * Decimal(str(multiplier)) ** owned).to_integral_value(ROUND_CEILING)
    return int(price)


def validate_config(data):
    if not isinstance(data, dict):
        raise ValueError('Clicker settings must be an object')
    config = {}
    for key, (low, high) in INT_FIELDS.items():
        value = data.get(key)
        if not _is_int(value):
            raise ValueError(f'{key} must be a whole number')
        if not low <= value <= high:
            raise ValueError(f'{key} must be between {low} and {high}')
        config[key] = value
    for key, (low, high) in DECIMAL_FIELDS.items():
        try:
            value = _to_decimal(data.get(key))
        except ValueError as error:
            raise ValueError(f'{key} {error}') from None
        if not low <= value <= high:
            raise ValueError(f'{key} must be between {low} and {high}')
        if value != value.quantize(Decimal('0.0001')):
            raise ValueError(f'{key} may have at most 4 decimal places')
        config[key] = int(value) if value == value.to_integral_value() else float(value)
    for count_key, base_key, mult_key in (
        ('max_exclamations', 'exclamation_base_price', 'exclamation_price_multiplier'),
        ('max_speed_upgrades', 'speed_base_price', 'speed_price_multiplier'),
        ('max_power_upgrades', 'power_base_price', 'power_price_multiplier'),
    ):
        if config[count_key] and price_at(
            config[base_key], config[mult_key], config[count_key] - 1
        ) > MAX_PRICE:
            raise ValueError(f'{base_key} and {mult_key} make the last price exceed {MAX_PRICE}')
    return config


def click_power(config, power_level):
    """Points per manual click: level 1 (no upgrades) is 1, each upgrade adds the set amount."""
    return 1 + power_level * config['power_additional_clicks']


def speed_factor(config, speed_level):
    """Additive speed multiplier: 1 + level * additional (not compounding)."""
    return 1 + speed_level * config['speed_additional_multiplier']


def effective_interval_ms(config, speed_level):
    """Interval between clicks of each exclamation point at `speed_level`."""
    return config['exclamation_interval_ms'] / speed_factor(config, speed_level)


def new_clicker_state(live_ms):
    return {
        'exclamations': 0,
        'speed_level': 0,
        'power_level': 0,
        'manual_budget': INITIAL_BUDGET,
        'auto_budget': 0.0,
        'live_mark_ms': live_ms,
        'lifetime_clicks': 0,
        'pool_manual': 0,
        'pool_auto': 0,
        'pool_unrecorded': 0,
        'record_budget': INITIAL_BUDGET,
        'recorded_clicks': 0,
        'recorded_value': 0,
        'recent_requests': [],
        'version': 0,
    }


def normalized_state(raw, live_ms):
    state = new_clicker_state(live_ms)
    if isinstance(raw, dict):
        for key in state:
            if key in raw:
                state[key] = raw[key]
    return state


def accrue(state, config, live_ms):
    """Add the click budget earned over live time since the last mark."""
    elapsed = max(0, live_ms - state['live_mark_ms'])
    if elapsed:
        if config['min_click_interval_ms'] > 0:
            state['manual_budget'] = min(
                BUDGET_CAP,
                state['manual_budget'] + elapsed / config['min_click_interval_ms'],
            )
            state['record_budget'] = min(
                BUDGET_CAP,
                state['record_budget'] + elapsed / config['min_click_interval_ms'],
            )
        if state['exclamations']:
            interval = effective_interval_ms(config, state['speed_level'])
            state['auto_budget'] = min(
                BUDGET_CAP,
                state['auto_budget'] + elapsed * state['exclamations'] / interval,
            )
    state['live_mark_ms'] = max(state['live_mark_ms'], live_ms)
    return state


def parse_claim(value):
    if not _is_int(value) or value < 0 or value > MAX_CLAIM:
        raise ValueError('Click counts must be whole numbers from 0 to 1000000')
    return value


def apply_cashout(state, config, live_ms, manual, auto):
    """Return (new_state, credited_manual_clicks, credited_auto_clicks)."""
    state = accrue(dict(state), config, live_ms)
    if config['min_click_interval_ms'] > 0:
        credited_manual = min(manual, int(state['manual_budget']))
        state['manual_budget'] -= credited_manual
    else:
        credited_manual = manual
    credited_auto = min(auto, int(state['auto_budget']))
    state['auto_budget'] -= credited_auto
    state['lifetime_clicks'] += credited_manual + credited_auto
    state['pool_manual'] = 0
    state['pool_auto'] = 0
    return state, credited_manual, credited_auto


def record_clicks(state, config, live_ms, clicks):
    """Record head clicks for achievements at the current power. Returns (new_state, recorded)."""
    state = accrue(dict(state), config, live_ms)
    if config['min_click_interval_ms'] > 0:
        recorded = min(clicks, int(state['record_budget']))
        state['record_budget'] -= recorded
    else:
        recorded = clicks
    state['recorded_clicks'] += recorded
    state['recorded_value'] += recorded * click_power(config, state['power_level'])
    state['pool_unrecorded'] = 0
    return state, recorded


def purchase_price(state, config, item):
    """Return the next price, or None when the maximum is already owned."""
    if item == 'exclamation':
        owned, limit = state['exclamations'], config['max_exclamations']
        base, mult = config['exclamation_base_price'], config['exclamation_price_multiplier']
    elif item == 'speed':
        owned, limit = state['speed_level'], config['max_speed_upgrades']
        base, mult = config['speed_base_price'], config['speed_price_multiplier']
    elif item == 'power':
        # Level 1 is free and unlocked by default, so max level N allows N-1 purchases.
        owned, limit = state['power_level'], max(0, config['max_power_upgrades'] - 1)
        base, mult = config['power_base_price'], config['power_price_multiplier']
    else:
        raise ValueError('Unknown item')
    if owned >= limit:
        return None
    return price_at(base, mult, owned)


def apply_purchase(state, config, live_ms, item):
    """Return (new_state, price); price is None when at the maximum."""
    state = accrue(dict(state), config, live_ms)
    price = purchase_price(state, config, item)
    if price is None:
        return state, None
    if item == 'exclamation':
        state['exclamations'] += 1
    elif item == 'speed':
        state['speed_level'] += 1
    else:
        state['power_level'] += 1
    return state, price


def sync_live_clock(colsettings, now=None):
    """Bring the live clock in line with the persisted streaming flag.

    Covers streams that started before the clock existed and any missed change.
    """
    now = now or datetime.now(timezone.utc)
    state = colsettings.find_one({'_id': 'stream_points'}) or {}
    clock = colsettings.find_one({'_id': CLOCK_ID}) or {}
    if state.get('streaming') is True and not clock.get('live_since'):
        record_stream_change(colsettings, True, state.get('stream_started_at') or now)
    elif state.get('streaming') is not True and clock.get('live_since'):
        record_stream_change(colsettings, False, now)


def live_total_ms(colsettings, now=None):
    now = now or datetime.now(timezone.utc)
    sync_live_clock(colsettings, now)
    clock = colsettings.find_one({'_id': CLOCK_ID}) or {}
    total = int(clock.get('live_total_ms', 0))
    since = clock.get('live_since')
    if since:
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        total += max(0, int((now - since).total_seconds() * 1000))
    return total


def record_stream_change(colsettings, streaming, now=None):
    """Keep the live-time clock in step with the persisted streaming flag."""
    now = now or datetime.now(timezone.utc)
    try:
        if streaming:
            colsettings.update_one(
                {'_id': CLOCK_ID, 'live_since': None},
                {'$set': {'live_since': now}},
                upsert=False,
            )
            colsettings.update_one(
                {'_id': CLOCK_ID},
                {'$setOnInsert': {'live_total_ms': 0, 'live_since': now}},
                upsert=True,
            )
        else:
            clock = colsettings.find_one({'_id': CLOCK_ID})
            if clock and clock.get('live_since'):
                since = clock['live_since']
                if since.tzinfo is None:
                    since = since.replace(tzinfo=timezone.utc)
                added = max(0, int((now - since).total_seconds() * 1000))
                colsettings.update_one(
                    {'_id': CLOCK_ID, 'live_since': clock['live_since']},
                    {'$inc': {'live_total_ms': added}, '$set': {'live_since': None}},
                )
    except Exception:
        logger.exception('Could not update the clicker live clock')


def load_config(colsettings):
    stored = colsettings.find_one({'_id': CONFIG_ID}) or {}
    config = dict(DEFAULT_CONFIG)
    for key in config:
        if key in stored:
            config[key] = stored[key]
    return config


def register_clicker_routes(app, socketio, deps):
    colusers = deps['colusers']
    colsettings = deps['colsettings']
    colpointtransactions = deps['colpointtransactions']
    get_session_user = deps['get_session_user']
    get_admin_user = deps['get_admin_user']
    require_login = deps['require_login']
    announce_config = deps['announce_config']
    emit_points_changed = deps['emit_points_changed']
    is_streaming = deps['is_streaming']
    click_targets = deps.get('click_targets') or (lambda: [])
    queue_achievement_check = deps.get('queue_achievement_check') or (lambda user_id: None)

    def no_store(payload, status=200):
        return jsonify(payload), status, {'Cache-Control': 'private, no-store'}

    def public_state(user, state, config):
        return {
            'config': config,
            'streaming': is_streaming(),
            'points': user.get('points', 0),
            'pool_manual': state['pool_manual'],
            'pool_auto': state['pool_auto'],
            'pool_unrecorded': state['pool_unrecorded'],
            'recorded_value': state['recorded_value'],
            # head-click achievement thresholds still ahead; the drawer records on the click that reaches one
            'click_targets': [t for t in click_targets() if t > state['recorded_value']],
            'exclamations': state['exclamations'],
            'speed_level': state['speed_level'],
            'power_level': state['power_level'],
            'click_power': click_power(config, state['power_level']),
            'next_power_price': purchase_price(state, config, 'power'),
            'effective_interval_ms': effective_interval_ms(config, state['speed_level']),
            'speed_factor': speed_factor(config, state['speed_level']),
            'next_exclamation_price': purchase_price(state, config, 'exclamation'),
            'next_speed_price': purchase_price(state, config, 'speed'),
        }

    def write_state(user, old_raw, new_state, extra_filter=None, inc=0):
        query = {'_id': user['_id']}
        if old_raw is None:
            query['clicker'] = {'$exists': False}
        else:
            query['clicker.version'] = old_raw.get('version', 0)
        query.update(extra_filter or {})
        new_state = dict(new_state)
        new_state['version'] = (old_raw or {}).get('version', 0) + 1
        update = {'$set': {'clicker': new_state}}
        if inc:
            update['$inc'] = {'points': inc}
        return colusers.find_one_and_update(
            query, update, return_document=ReturnDocument.AFTER
        )

    def log_transaction(user, request_id, action_type, amount, balance_after, **details):
        try:
            colpointtransactions.update_one(
                {'user_id': user['_id'], 'request_id': request_id},
                {'$setOnInsert': {
                    'user_id': user['_id'],
                    'request_id': request_id,
                    'action_type': action_type,
                    'amount': amount,
                    'balance_after': balance_after,
                    'state': 'applied',
                    'timestamp': datetime.now(timezone.utc),
                    **details,
                }},
                upsert=True,
            )
        except Exception:
            logger.exception('Could not record clicker point transaction')

    def request_id_from(data):
        request_id = data.get('request_id') if isinstance(data, dict) else None
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 80:
            return None
        return request_id

    @app.route('/clicker/state', methods=['GET'])
    @require_login
    def clicker_state():
        user = get_session_user()
        if not user:
            return no_store({'message': 'Login required'}, 401)
        config = load_config(colsettings)
        live_ms = live_total_ms(colsettings)
        raw = user.get('clicker')
        state = normalized_state(raw, live_ms)
        if raw is None:
            refreshed = write_state(user, None, state)
            if refreshed:
                user = refreshed
        return no_store(public_state(user, state, config))

    @app.route('/clicker/cashout', methods=['POST'])
    @require_login
    def clicker_cashout():
        data = request.get_json(silent=True)
        request_id = request_id_from(data)
        if not request_id:
            return no_store({'message': 'A request_id is required'}, 400)
        try:
            manual = parse_claim(data.get('manual', 0))
            auto = parse_claim(data.get('auto', 0))
        except ValueError as error:
            return no_store({'message': str(error)}, 400)
        config = load_config(colsettings)
        for _attempt in range(6):
            user = get_session_user()
            if not user:
                return no_store({'message': 'Login required'}, 401)
            raw = user.get('clicker')
            live_ms = live_total_ms(colsettings)
            state = normalized_state(raw, live_ms)
            if request_id in state['recent_requests']:
                return no_store({**public_state(user, state, config), 'credited': 0, 'duplicate': True})
            new_state, credited_manual, credited_auto = apply_cashout(
                state, config, live_ms, manual, auto
            )
            power = click_power(config, state['power_level'])
            credited = credited_manual * power + credited_auto
            new_state['recent_requests'] = (state['recent_requests'] + [request_id])[-RECENT_REQUESTS:]
            updated = write_state(user, raw, new_state, inc=credited)
            if updated:
                if credited:
                    log_transaction(
                        updated, request_id, 'clicker_cashout', credited,
                        updated.get('points', 0),
                        manual_clicks=credited_manual, auto_clicks=credited_auto,
                        click_power=power,
                    )
                    emit_points_changed(socketio, updated)
                if credited_manual < manual or credited_auto < auto:
                    logger.warning(
                        'Clicker claim clamped for %s: claimed %s, credited %s',
                        user.get('username') or user['_id'], manual + auto,
                        credited_manual + credited_auto,
                    )
                return no_store({
                    **public_state(updated, new_state, config),
                    'credited': credited,
                    'credited_manual': credited_manual * power,
                    'credited_auto': credited_auto,
                })
        return no_store({'message': 'Cash-out is busy. Try again.'}, 409)

    @app.route('/clicker/pool', methods=['POST'])
    @require_login
    def clicker_pool():
        """Persist the not-yet-cashed pool; it is only credited by /clicker/cashout."""
        data = request.get_json(silent=True)
        try:
            manual = parse_claim(data.get('manual', 0) if isinstance(data, dict) else None)
            auto = parse_claim(data.get('auto', 0) if isinstance(data, dict) else None)
            unrecorded = parse_claim(data.get('unrecorded', 0) if isinstance(data, dict) else None)
        except ValueError as error:
            return no_store({'message': str(error)}, 400)
        user = get_session_user()
        if not user:
            return no_store({'message': 'Login required'}, 401)
        colusers.update_one(
            {'_id': user['_id'], 'clicker': {'$exists': True}},
            {'$set': {'clicker.pool_manual': manual, 'clicker.pool_auto': auto,
                      'clicker.pool_unrecorded': unrecorded}},
        )
        return no_store({'saved': True})

    @app.route('/clicker/clicks', methods=['POST'])
    @require_login
    def clicker_record_clicks():
        data = request.get_json(silent=True)
        request_id = request_id_from(data)
        if not request_id:
            return no_store({'message': 'A request_id is required'}, 400)
        try:
            clicks = parse_claim(data.get('clicks', 0))
        except ValueError as error:
            return no_store({'message': str(error)}, 400)
        config = load_config(colsettings)
        for _attempt in range(6):
            user = get_session_user()
            if not user:
                return no_store({'message': 'Login required'}, 401)
            raw = user.get('clicker')
            live_ms = live_total_ms(colsettings)
            state = normalized_state(raw, live_ms)
            if request_id in state['recent_requests']:
                return no_store({**public_state(user, state, config), 'duplicate': True})
            new_state, recorded = record_clicks(state, config, live_ms, clicks)
            new_state['recent_requests'] = (state['recent_requests'] + [request_id])[-RECENT_REQUESTS:]
            updated = write_state(user, raw, new_state)
            if updated:
                if recorded:
                    queue_achievement_check(updated['_id'])
                return no_store({**public_state(updated, new_state, config), 'recorded': recorded})
        return no_store({'message': 'Clicks are busy. Try again.'}, 409)

    @app.route('/clicker/purchase', methods=['POST'])
    @require_login
    def clicker_purchase():
        data = request.get_json(silent=True)
        request_id = request_id_from(data)
        item = data.get('item') if isinstance(data, dict) else None
        if not request_id or item not in ('exclamation', 'speed', 'power'):
            return no_store({'message': 'A request_id and item are required'}, 400)
        try:
            # pending clicks are settled at the power they were clicked at
            manual = parse_claim(data.get('manual', 0)) if item == 'power' else 0
            auto = parse_claim(data.get('auto', 0)) if item == 'power' else 0
            unrecorded = parse_claim(data.get('unrecorded', 0)) if item == 'power' else 0
        except ValueError as error:
            return no_store({'message': str(error)}, 400)
        config = load_config(colsettings)
        for _attempt in range(6):
            user = get_session_user()
            if not user:
                return no_store({'message': 'Login required'}, 401)
            raw = user.get('clicker')
            live_ms = live_total_ms(colsettings)
            state = normalized_state(raw, live_ms)
            if request_id in state['recent_requests']:
                return no_store({**public_state(user, state, config), 'duplicate': True})
            if user.get('pending_point_operation'):
                return no_store({'message': 'A previous point action is still being processed.'}, 409)
            credited = recorded = 0
            settled = state
            if item == 'power' and purchase_price(accrue(dict(state), config, live_ms), config, 'power') is not None:
                old_power = click_power(config, state['power_level'])
                settled, credited_manual, credited_auto = apply_cashout(state, config, live_ms, manual, auto)
                credited = credited_manual * old_power + credited_auto
                settled, recorded = record_clicks(settled, config, live_ms, unrecorded)
                # clicks held back from before the upgrade can no longer be claimed at the new power
                settled['manual_budget'] = 0.0
                settled['record_budget'] = 0.0
            new_state, price = apply_purchase(settled, config, live_ms, item)
            if price is None:
                return no_store({'message': 'Maximum already purchased'}, 409)
            balance = user.get('points', 0) + credited
            if balance < price:
                return no_store({
                    'message': 'Not enough points',
                    'points': balance,
                    'price': price,
                }, 402)
            new_state['recent_requests'] = (state['recent_requests'] + [request_id])[-RECENT_REQUESTS:]
            updated = write_state(
                user, raw, new_state,
                extra_filter={
                    '$expr': {'$gte': [{'$ifNull': ['$points', 0]}, price - credited]},
                    '$or': [
                        {'pending_point_operation': {'$exists': False}},
                        {'pending_point_operation': None},
                    ],
                },
                inc=credited - price,
            )
            if updated:
                if credited:
                    log_transaction(
                        updated, f'{request_id}:cashout', 'clicker_cashout', credited,
                        updated.get('points', 0) + price,
                        manual_clicks=credited_manual, auto_clicks=credited_auto,
                        click_power=old_power,
                    )
                log_transaction(
                    updated, request_id, 'clicker_purchase', -price,
                    updated.get('points', 0), item=item,
                )
                if recorded:
                    queue_achievement_check(updated['_id'])
                emit_points_changed(socketio, updated)
                return no_store({**public_state(updated, new_state, config), 'price': price})
        return no_store({'message': 'Purchase is busy. Try again.'}, 409)

    @app.route('/admin/clicker', methods=['GET', 'PUT'])
    @require_login
    def admin_clicker():
        if not get_admin_user('admin_console'):
            return no_store({'message': 'Admin login required'}, 403)
        if request.method == 'GET':
            return no_store({'config': load_config(colsettings)})
        submitted = request.get_json(silent=True)
        try:
            if not isinstance(submitted, dict):
                raise ValueError('Clicker settings must be an object')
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
            announce_config('clicker')
        return no_store({'config': config})
