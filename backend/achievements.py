"""Achievements. Definitions live in the `achievements` collection; achievements_catalog.json
is the default list, imported when the collection is created (see client.initialize_database).

An achievement unlocks when metric(user) >= threshold. Metrics are computed from
stored data, so new definitions unlock retroactively. Unlocks are never revoked.
Rewards come from the tier documents in `achievement_tiers` and are paid once:
the user document's `achievement_rewards_paid` list guards the points $inc.
"""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
import time
from zoneinfo import ZoneInfo

from flask import jsonify, request

from activity import record_activity
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

CATALOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'achievements_catalog.json')
TIER_DEFAULTS = {'common': 1000, 'rare': 10000, 'super_rare': 100000, 'platinum': 1000000}
NAMES_SETTING_ID = 'achievement_overrides'
DELETED_SETTING_ID = 'achievement_deleted'
WARSAW = ZoneInfo('Europe/Warsaw')
FAILED_STATES = {'failed', 'rejected', 'refunded', 'reserved'}
EMOJI_CODE = re.compile(r':(\w+):')
MENTION = re.compile(r'@(\w+)')
ARCHIVE_IDS = ['facememe_access', 'facememe_download', 'imagememe_access', 'imagememe_download']
CAMERA_GROUPS = {
    'off': ['camera_off'], 'rotate': ['rotate'], 'flip': ['flip_horizontal', 'flip_vertical'],
    'resize': ['resize'], 'filter': ['camera_filter'],
}
ADMIN_OWNABLE = {'sound': 'sounds', 'emoji': 'emojis', 'running_meme': 'running_memes', 'theme': 'themes'}
CAMERA_TYPES = ['camera_off', 'rotate', 'flip_horizontal', 'flip_vertical', 'resize', 'camera_filter']
VIDEO_TYPES = ['video_show', 'video_show_all', 'video_hide', 'video_hide_all']
OBS_METRICS = {
    'jumpscares': ['jumpscare'],
    'camera_off': ['camera_off'],
    'camera_rotations': ['rotate'],
    'camera_flips': ['flip_horizontal', 'flip_vertical'],
    'camera_resizes': ['resize'],
    'camera_filters': ['camera_filter'],
    'videos_shown': ['video_show'],
    'videos_shown_all': ['video_show_all'],
    'videos_hidden': ['video_hide'],
    'videos_hidden_all': ['video_hide_all'],
    'camera_effect_changes': CAMERA_TYPES,
    'obs_effect_changes': CAMERA_TYPES + ['mic_filter', 'mic_filter_custom', 'mic_off', 'mic_on'],
    'mic_custom_filters': ['mic_filter_custom'],
    'mic_off': ['mic_off'],
    'mic_on': ['mic_on'],
}
# reward-job queries for the metrics that need more than the reward type
OBS_QUERY_METRICS = {
    'mic_filters': {'reward.type': {'$in': ['mic_filter', 'mic_filter_custom']}, 'reward.preset_name': {'$ne': 'Default'}},
    'camera_custom_filters': {'reward.type': 'camera_filter', 'reward.filter_settings': {'$exists': True}},
    'mic_off_with_effect': {'reward.type': 'mic_off', 'with_effect': True},
}
MIC_GROUPS = {
    'preset': {'reward.type': 'mic_filter', 'reward.preset_name': {'$ne': 'Default'}},
    'custom': {'reward.type': 'mic_filter_custom'},
    'off': {'reward.type': 'mic_off'},
    'on': {'reward.type': 'mic_on'},
}
GEX = re.compile(r'\b(say gex|gex|sesbian lex)\b', re.IGNORECASE)
CHAOS_COLLECTIONS = ('facememe', 'imagememe', 'ttsmeme', 'sound_actions', 'obs_reward_jobs')
TX_METRICS = {'points_earned', 'points_spent', 'max_balance', 'exact_balance', 'balance_contains_67_and_69',
              'admin_grants_received', 'clicker_cashed_out', 'clicker_manual_clicks'}
STEP_METRICS = {'clicker_maxed', 'archive_completed'}  # several things to finish, see _steps()
CLOSENESS_SECONDS = 60
MAX_NAME_LENGTH = 60
MAX_DESCRIPTION_LENGTH = 200
MAX_NUMBER_LENGTH = 6
GLYPHS = ['aperture', 'archive', 'camera', 'circle-dot', 'at-sign', 'award', 'ban', 'bar-chart-3', 'book-open', 'coins', 'dices', 'discord', 'egg',
          'external-link', 'film', 'flame', 'flower', 'footprints', 'ghost', 'gift', 'github', 'grid-3x3', 'image', 'info', 'leaf', 'message-square',
          'mic', 'mouse-pointer-click', 'package', 'palette', 'plex', 'points', 'smile', 'spade', 'sprout', 'star', 'trophy', 'tv', 'users',
          'volume-2']
CATEGORIES = ['start', 'chat', 'stream', 'points', 'spending', 'chaos', 'store', 'theme', 'badge', 'clicker', 'garden', 'casino',
              'archive', 'button', 'misc', 'meta', 'custom']
EDITABLE_FIELDS = ('name', 'description', 'tier', 'category', 'metric', 'threshold', 'glyph', 'number', 'enabled')

# Triggers the admin can choose. unit: what the threshold counts. all: "all" allowed.
# subjects: metric is written "<name>:<subject>".
METRICS = {
    'admin_grant': {'label': 'Granted by admin (manual)', 'unit': 'none'},
    'account_complete': {'label': 'Account has password and email', 'unit': 'none'},
    'link_visits': {'label': 'Toolbar link visited', 'unit': 'none', 'subjects': ['github', 'plex', 'discord', 'credits', 'achievements']},
    'chat_messages': {'label': 'Chat messages sent', 'unit': 'count'},
    'emoji_messages': {'label': 'Messages with an owned emoji', 'unit': 'count'},
    'locked_emoji_attempts': {'label': 'Tried to send a locked emoji', 'unit': 'count'},
    'mentions_sent': {'label': '@-mentions of other users sent', 'unit': 'count'},
    'admin_mentions_received': {'label': '@-mentioned by an admin', 'unit': 'count'},
    'chat_popouts': {'label': 'Chat popped out (days)', 'unit': 'count'},
    'timeouts_received': {'label': 'Timeouts received', 'unit': 'count'},
    'poll_votes': {'label': 'Poll votes', 'unit': 'count'},
    'bets_won': {'label': 'Bets won', 'unit': 'count'},
    'bets_lost': {'label': 'Bets lost', 'unit': 'count'},
    'bets_refunded': {'label': 'Bet stakes refunded (rolled back)', 'unit': 'count'},
    'max_bet_stake': {'label': 'Biggest single bet stake', 'unit': 'points'},
    'streams_caught': {'label': 'Streams watched (days)', 'unit': 'count'},
    'stream_minutes': {'label': 'Minutes watched in total', 'unit': 'minutes'},
    'max_stream_minutes_one_day': {'label': 'Minutes watched in one stream', 'unit': 'minutes'},
    'night_stream_minutes': {'label': 'Minutes watched 00:00-05:00', 'unit': 'minutes'},
    'points_earned': {'label': 'Points earned (streams, clicker, garden, casino, bets)', 'unit': 'points'},
    'admin_grants_received': {'label': 'Point grants from an admin', 'unit': 'count'},
    'max_balance': {'label': 'Highest balance held', 'unit': 'points'},
    'exact_balance': {'label': 'Had exactly this balance', 'unit': 'points'},
    'balance_contains_67_and_69': {'label': 'Balance containing 67 and 69', 'unit': 'none'},
    'facememes': {'label': 'Face Memes sent', 'unit': 'count'},
    'imagememes': {'label': 'Image Memes sent', 'unit': 'count'},
    'tts_sent': {'label': 'TTS messages sent', 'unit': 'count'},
    'tts_languages': {'label': 'TTS languages used', 'unit': 'count'},
    'sound_plays': {'label': 'Sounds played', 'unit': 'count'},
    'running_meme_runs': {'label': 'Running memes run', 'unit': 'count'},
    'random_running_meme_runs': {'label': 'Random running memes run', 'unit': 'count'},
    'random_favorite_running_meme_runs': {'label': 'Random favorite running memes run', 'unit': 'count'},
    'camera_effect_changes': {'label': 'Camera effects changed (any)', 'unit': 'count'},
    'obs_effect_changes': {'label': 'OBS effects changed (camera and microphone)', 'unit': 'count'},
    'mic_filters': {'label': 'Microphone filters applied', 'unit': 'count'},
    'mic_custom_filters': {'label': 'Custom microphone filters applied', 'unit': 'count'},
    'mic_off': {'label': 'Microphone turned off', 'unit': 'count'},
    'mic_on': {'label': 'Microphone turned on', 'unit': 'count'},
    'mic_effect_types_used': {'label': 'Microphone effect types used', 'unit': 'count', 'all': True},
    'mic_off_with_effect': {'label': 'Microphone turned off while a filter was on', 'unit': 'count'},
    'camera_custom_filters': {'label': 'Custom camera filters applied', 'unit': 'count'},
    'errors_received': {'label': 'Got an error message', 'unit': 'count'},
    'gex_messages': {'label': 'Said gex in chat', 'unit': 'count'},
    'admin_inspections': {'label': 'Profile inspected by an admin', 'unit': 'count'},
    'archive_completed': {'label': 'Both archives unlocked and downloaded', 'unit': 'none'},
    'jumpscares': {'label': 'Jumpscares sent', 'unit': 'count'},
    'custom_jumpscares': {'label': 'Custom jumpscares sent', 'unit': 'count'},
    'camera_off': {'label': 'Camera turned off', 'unit': 'count'},
    'camera_rotations': {'label': 'Camera rotated', 'unit': 'count'},
    'camera_flips': {'label': 'Camera flipped', 'unit': 'count'},
    'camera_resizes': {'label': 'Camera resized', 'unit': 'count'},
    'camera_filters': {'label': 'Camera filters applied', 'unit': 'count'},
    'camera_effect_types_used': {'label': 'Camera effect types used', 'unit': 'count', 'all': True},
    'camera_effects_all_at_once': {'label': 'All camera effects active at once', 'unit': 'none'},
    'videos_shown': {'label': 'Videos shown', 'unit': 'count'},
    'videos_shown_all': {'label': '"Show all videos" used', 'unit': 'count'},
    'videos_hidden': {'label': 'Videos hidden', 'unit': 'count'},
    'videos_hidden_all': {'label': '"Hide all videos" used', 'unit': 'count'},
    'chaos_categories_used': {'label': 'Send Your Chaos categories used', 'unit': 'count', 'all': True},
    'max_chaos_actions_in_one_stream': {'label': 'Chaos actions in one stream', 'unit': 'count'},
    'points_spent': {'label': 'Points spent', 'unit': 'points'},
    'store_items_bought': {'label': 'Store items bought', 'unit': 'count'},
    'sound_previews': {'label': 'Sounds previewed in the store', 'unit': 'count'},
    'sounds_owned': {'label': 'Sounds owned', 'unit': 'count'},
    'running_memes_owned': {'label': 'Running memes owned', 'unit': 'count'},
    'emojis_owned': {'label': 'Emojis owned', 'unit': 'count'},
    'emoji_proposals': {'label': 'Emojis added to the site', 'unit': 'count'},
    'sound_proposals': {'label': 'Sounds added to the site', 'unit': 'count'},
    'exclusive_emoji_proposals': {'label': 'Exclusive emojis added', 'unit': 'count'},
    'exclusive_sound_proposals': {'label': 'Exclusive sounds added', 'unit': 'count'},
    'theme_previews': {'label': 'Themes previewed', 'unit': 'count'},
    'theme_equips': {'label': 'Themes equipped', 'unit': 'count'},
    'themes_owned': {'label': 'Themes owned', 'unit': 'count'},
    'badges_owned': {'label': 'Badges owned', 'unit': 'count'},
    'badge_equips': {'label': 'Badges equipped', 'unit': 'count'},
    'clicker_power_level': {'label': 'Clicker power level', 'unit': 'count'},
    'clicker_exclamations': {'label': 'Clicker exclamation points', 'unit': 'count'},
    'clicker_speed_level': {'label': 'Clicker speed level', 'unit': 'count'},
    'clicker_cashed_out': {'label': 'Points cashed out from the clicker', 'unit': 'points'},
    'clicker_manual_clicks': {'label': 'Head clicks (upgraded value)', 'unit': 'count'},
    'clicker_maxed': {'label': 'Every clicker upgrade maxed', 'unit': 'none'},
    'garden_flowers_planted': {'label': 'Flowers planted', 'unit': 'count'},
    'garden_flowers_gathered': {'label': 'Flowers gathered', 'unit': 'count'},
    'garden_flowers_wilted': {'label': 'Flowers wilted', 'unit': 'count'},
    'garden_rarest_colors': {'label': 'Rarest flower colors gathered', 'unit': 'count'},
    'garden_flower_types_planted': {'label': 'Flower types planted', 'unit': 'count'},
    'garden_colors_of_one_flower': {'label': 'Colors of a single flower gathered', 'unit': 'count'},
    'garden_tiles_unlocked': {'label': 'Garden tiles unlocked (first one included)', 'unit': 'count'},
    'garden_planters_bought': {'label': 'Planters bought', 'unit': 'count'},
    'garden_planters_placed': {'label': 'Planters placed at the same time', 'unit': 'count'},
    'garden_encyclopedia': {'label': 'Flower encyclopedia entries', 'unit': 'count'},
    'casino_coin_wins': {'label': 'Coin flips won', 'unit': 'count'},
    'casino_coin_losses': {'label': 'Coin flips lost', 'unit': 'count'},
    'casino_coin_win_streak': {'label': 'Coin flips won in a row', 'unit': 'count'},
    'casino_coin_lose_streak': {'label': 'Coin flips lost in a row', 'unit': 'count'},
    'casino_coin_max_bet_wins': {'label': 'Coin flips won at the highest bet', 'unit': 'count'},
    'casino_dice_house_wins': {'label': 'Dice rounds won against the house', 'unit': 'count'},
    'casino_dice_house_losses': {'label': 'Dice rounds lost against the house', 'unit': 'count'},
    'casino_dice_result_wins': {'label': 'Dice bets on a hand won', 'unit': 'count'},
    'casino_dice_result_losses': {'label': 'Dice bets on a hand lost', 'unit': 'count'},
    'casino_dice_pokers': {'label': 'Pokers rolled (final hands)', 'unit': 'count'},
    'casino_dice_exact_poker_losses': {'label': 'Dice bets on a poker of a chosen number lost', 'unit': 'count'},
    'casino_dice_hands': {'label': 'Types of dice hands rolled (final hands)', 'unit': 'count'},
    'casino_poker_house_wins': {'label': 'Poker rounds won against the house', 'unit': 'count'},
    'casino_poker_house_losses': {'label': 'Poker rounds lost against the house', 'unit': 'count'},
    'casino_poker_result_wins': {'label': 'Poker bets on a hand won', 'unit': 'count'},
    'casino_poker_result_losses': {'label': 'Poker bets on a hand lost', 'unit': 'count'},
    'casino_poker_exact_four_losses': {'label': 'Poker bets on four of a chosen card lost', 'unit': 'count'},
    'casino_poker_fours': {'label': 'Four of a kind in poker (final hands)', 'unit': 'count'},
    'casino_poker_hands': {'label': 'Types of poker hands (final hands, all flushes count as one)', 'unit': 'count'},
    'casino_blackjack_wins': {'label': 'Blackjack hands won', 'unit': 'count'},
    'casino_blackjack_losses': {'label': 'Blackjack hands lost', 'unit': 'count'},
    'casino_blackjack_win_streak': {'label': 'Blackjack hands won in a row', 'unit': 'count'},
    'casino_blackjack_lose_streak': {'label': 'Blackjack hands lost in a row', 'unit': 'count'},
    'casino_blackjack_naturals': {'label': 'Natural blackjacks', 'unit': 'count'},
    'casino_blackjack_double_wins': {'label': 'Blackjack hands won after doubling', 'unit': 'count'},
    'casino_blackjack_max_bet_wins': {'label': 'Blackjack hands won at the highest bet', 'unit': 'count'},
    'casino_modes_won': {'label': 'Casino modes won at least once', 'unit': 'count', 'all': True},
    'casino_modes_lost': {'label': 'Casino modes lost at least once', 'unit': 'count', 'all': True},
    'casino_looks_unlocked': {'label': 'Casino cosmetics unlocked', 'unit': 'count', 'all': True},
    'casino_points_won': {'label': 'Points won in the casino (losses not subtracted)', 'unit': 'points'},
    'casino_points_lost': {'label': 'Points lost in the casino (wins not subtracted)', 'unit': 'points'},
    'archive_visits': {'label': 'Archive visited', 'unit': 'none', 'subjects': ['facememe', 'imagememe']},
    'archive_downloads': {'label': 'Archive downloaded', 'unit': 'none', 'subjects': ['facememe', 'imagememe']},
    'archive_unlocked': {'label': 'Archive feature unlocked', 'unit': 'none', 'subjects': ARCHIVE_IDS},
    'archive_unlocked_all': {'label': 'Archive features unlocked', 'unit': 'count'},
    'button_presses': {'label': 'Button presses', 'unit': 'count'},
    'vip_granted': {'label': 'Became VIP', 'unit': 'none'},
    'easter_eggs_found': {'label': 'Archive easter egg found', 'unit': 'none'},
    'achievements_unlocked': {'label': 'Other achievements unlocked', 'unit': 'count', 'all': True},
}


def metric_choices():
    return [{'id': key, **info} for key, info in METRICS.items()]


def validate_metric(metric):
    if not isinstance(metric, str):
        return False
    base, _, subject = metric.partition(':')
    info = METRICS.get(base)
    if not info:
        return False
    subjects = info.get('subjects')
    return (subject in subjects) if subjects else subject == ''


def clean_definition(data, current=None):
    """Validate admin input; returns (fields, error). `current` = existing doc for partial updates."""
    if not isinstance(data, dict):
        return None, 'Invalid data'
    out = {}
    for field in EDITABLE_FIELDS:
        if field not in data:
            continue
        value = data[field]
        if field in ('name', 'description', 'number'):
            if not isinstance(value, str):
                return None, f'{field} must be text'
            value = ' '.join(value.split())
            limit = {'name': MAX_NAME_LENGTH, 'description': MAX_DESCRIPTION_LENGTH, 'number': MAX_NUMBER_LENGTH}[field]
            if len(value) > limit:
                return None, f'{field} must be at most {limit} characters'
            if field != 'number' and not value:
                return None, f'{field} is required'
        elif field == 'tier' and value not in TIER_DEFAULTS:
            return None, 'Unknown tier'
        elif field == 'category' and value not in CATEGORIES:
            return None, 'Unknown category'
        elif field == 'glyph' and value not in GLYPHS:
            return None, 'Unknown icon'
        elif field == 'metric' and not validate_metric(value):
            return None, 'Unknown trigger'
        elif field == 'enabled':
            value = bool(value)
        out[field] = value
    merged = {**(current or {}), **out}
    if 'threshold' in out or 'metric' in out:
        threshold = merged.get('threshold')
        info = METRICS.get(str(merged.get('metric', '')).partition(':')[0], {})
        if threshold == 'all':
            if not info.get('all'):
                return None, 'This trigger cannot use "all"'
        elif isinstance(threshold, bool) or not isinstance(threshold, int) or not 1 <= threshold <= 10**12:
            return None, 'Threshold must be a whole number from 1'
        out['threshold'] = threshold
    return out, None


def slugify(name):
    slug = re.sub(r'[^a-z0-9]+', '_', name.casefold()).strip('_')[:40]
    return slug or 'achievement'


def seed_definitions(coldefs, colsettings=None, catalog=None):
    """Import the default list. Inserts missing ids only; never touches edited ones."""
    catalog = catalog if catalog is not None else load_catalog()
    names = name_overrides(colsettings) if colsettings is not None else {}
    deleted = set()
    if colsettings is not None:
        deleted = set((colsettings.find_one({'_id': DELETED_SETTING_ID}) or {}).get('ids') or [])
    last = coldefs.find_one(sort=[('order', -1)])
    next_order = (last['order'] + 1) if last else 0
    added = 0
    for index, item in enumerate(catalog):
        if item['id'] in deleted:
            continue  # deleted by the admin; do not bring it back
        doc = {k: v for k, v in item.items() if k != 'id'}
        doc.update({'default_name': item['name'], 'name': names.get(item['id']) or item['name'],
                    'enabled': True, 'order': (index if last is None else next_order)})
        result = coldefs.update_one({'_id': item['id']}, {'$setOnInsert': doc}, upsert=True)
        if result.upserted_id is not None:
            added += 1
            if last is not None:
                next_order += 1
    return added


def load_catalog(path=CATALOG_PATH):
    with open(path, encoding='utf-8') as handle:
        catalog = json.load(handle)
    seen = set()
    for item in catalog:
        if item['id'] in seen or item['tier'] not in TIER_DEFAULTS:
            raise ValueError(f"Invalid achievement definition {item['id']}")
        seen.add(item['id'])
    return catalog


def seed_tiers(coltiers):
    for tier, reward in TIER_DEFAULTS.items():
        coltiers.update_one({'_id': tier}, {'$setOnInsert': {'reward': reward}}, upsert=True)


def tier_rewards(coltiers):
    rewards = dict(TIER_DEFAULTS)
    for doc in coltiers.find({}):
        if isinstance(doc.get('reward'), int) and doc['reward'] >= 0:
            rewards[doc['_id']] = doc['reward']
    return rewards


def name_overrides(colsettings):
    doc = colsettings.find_one({'_id': NAMES_SETTING_ID}) or {}
    names = doc.get('names')
    return names if isinstance(names, dict) else {}


class AchievementEngine:
    def __init__(self, deps):
        self.colusers = deps['colusers']
        self.colachievements = deps['coluserachievements']
        self.coltiers = deps['colachievementtiers']
        self.colactivity = deps['colactivityevents']
        self.colsettings = deps['colsettings']
        self.record_point_transaction = deps['record_point_transaction']
        self.on_unlock = deps.get('on_unlock')
        # test doubles for the users collection may not expose .database
        self.db = getattr(self.colusers, 'database', None)
        self.is_admin = deps.get('is_admin') or (lambda user: False)
        self.rank_name = deps.get('rank_name') or (lambda user: '')
        self._coldefs = deps.get('colachievements')
        self._closeness = (0, None)
        try:
            # client.initialize_database imports the default list at startup; an
            # explicit catalog is only passed by tests.
            if self.coldefs is not None and deps.get('catalog') is not None:
                seed_definitions(self.coldefs, self.colsettings, deps.get('catalog'))
        except Exception:
            logger.exception('Could not import the default achievements')

    @property
    def coldefs(self):
        # Looked up on use, so engines built around test doubles never touch a database.
        if self._coldefs is None and self.db is not None:
            try:
                self._coldefs = self.db['achievements']
            except Exception:
                return None
        return self._coldefs

    def all_definitions(self):
        if self.coldefs is None:
            return []
        return [{**doc, 'id': doc['_id']} for doc in self.coldefs.find({}).sort([('order', 1), ('_id', 1)])]

    @property
    def catalog(self):
        return [item for item in self.all_definitions() if item.get('enabled', True)]

    @property
    def by_id(self):
        return {item['id']: item for item in self.catalog}

    # ---- metrics -------------------------------------------------------
    # Every metric is derived from stored data (retroactive). `all` thresholds
    # are resolved by all_target(); a target of 0 never unlocks.
    def metric(self, user, name, cache=None):
        cache = {} if cache is None else cache
        if name not in cache:
            cache[name] = int(self._metric(user, name, cache) or 0)
        return cache[name]

    def _tx(self, user, cache):
        if '_tx' not in cache:
            cache['_tx'] = list(self.db['point_transactions'].find(
                {'user_id': user['_id']},
                {'action_type': 1, 'amount': 1, 'balance_after': 1, 'timestamp': 1,
                 'manual_clicks': 1, 'click_power': 1, 'asset_type': 1},
            ))
        return cache['_tx']

    def _chat(self, user, cache):
        if '_chat' not in cache:
            cache['_chat'] = list(self.db['chat'].find(
                {'user': user.get('username'), 'system': {'$ne': True}},
                {'message': 1, 'literal_emojis': 1},
            ))
        return cache['_chat']

    def _awards_by_day(self, user, cache):
        if '_days' not in cache:
            days, night = {}, 0
            for tx in self._tx(user, cache):
                if tx.get('action_type') != 'stream_award' or not tx.get('timestamp'):
                    continue
                ts = tx['timestamp']
                ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
                local = ts.astimezone(WARSAW)
                days[local.date()] = days.get(local.date(), 0) + 1
                if local.hour < 5:
                    night += 1
            cache['_days'], cache['_night'] = days, night
        return cache['_days']

    def _sent(self, user, query=None):
        return {'$or': [{'user_id': user['_id']}, {'user': user.get('username'), 'user_id': {'$exists': False}}],
                'state': {'$nin': list(FAILED_STATES)}, **(query or {})}

    def _actions(self, collection, user, query=None):
        return self.db[collection].count_documents(self._sent(user, query))

    def _obs(self, user, types=None, query=None):
        return self.db['obs_reward_jobs'].count_documents({
            'user_id': user['_id'], **({'reward.type': {'$in': types}} if types is not None else {}),
            **(query or {}),
            'state': {'$nin': list(FAILED_STATES)}, 'execution_state': {'$ne': 'failed'},
        })

    def _owned(self, user, asset_type, ids=None):
        # the admin can use every asset without buying it
        if asset_type in ADMIN_OWNABLE and self.is_admin(user):
            if asset_type == 'theme':
                return len(self.purchasable_themes()) if ids is None else len(ids)
            return self.db[ADMIN_OWNABLE[asset_type]].count_documents({})
        q = {'user_id': user['_id'], 'asset_type': asset_type}
        if ids is not None:
            q['asset_id'] = {'$in': ids}
        return self.db['asset_ownership'].count_documents(q)

    def _bets(self, user, cache):
        if '_bets' not in cache:
            won = lost = refunded = max_stake = 0
            for event in self.db['chat_events'].find({'kind': 'bet', 'stakes.user_id': user['_id']},
                                                     {'stakes': 1, 'settlement': 1, 'status': 1}):
                for stake in event.get('stakes', []):
                    if stake.get('user_id') != user['_id']:
                        continue
                    max_stake = max(max_stake, int(stake.get('amount') or 0))
                    settlement = event.get('settlement') or {}
                    if event.get('status') == 'rolled_back' or settlement.get('void') is True:
                        refunded += 1
                    elif settlement.get('outcome'):
                        if stake.get('choice_id') == settlement['outcome']:
                            won += 1
                        else:
                            lost += 1
            cache['_bets'] = {'won': won, 'lost': lost, 'refunded': refunded, 'max_stake': max_stake}
        return cache['_bets']

    def _activity(self, user, kind, subject=None):
        query = {'user_id': user['_id'], 'kind': kind}
        if subject is not None:
            query['subject'] = subject
        return self.colactivity.count_documents(query)

    def _metric(self, user, name, cache):
        db, uid = self.db, user['_id']
        if name.startswith('activity:'):
            parts = name.split(':')
            return self._activity(user, parts[1], parts[2] if len(parts) > 2 else None)
        if name == 'admin_grant':
            return 0  # only unlocked by grant()
        if name == 'account_complete':
            email = user.get('email')
            return bool(user.get('password_hash')) and isinstance(email, str) and bool(email.strip())
        # -- points
        tx = self._tx(user, cache) if name in TX_METRICS else None
        if name == 'points_earned':
            earned = sum(t['amount'] for t in tx if t.get('action_type') in ('stream_award', 'clicker_cashout'))
            bets = sum(t['amount'] for t in tx if t.get('action_type') == 'bet_settlement') \
                - sum(-t['amount'] for t in tx if t.get('action_type') == 'bet_stake')
            # like bets, the garden counts by what it earned after paying for the seeds
            garden = sum(t['amount'] for t in tx if t.get('action_type') in ('garden_harvest', 'garden_seed'))
            casino = sum(t['amount'] for t in tx if str(t.get('action_type')).startswith('casino_'))
            return earned + max(0, bets) + max(0, garden) + max(0, casino)
        if name == 'points_spent':
            spent = sum(-t['amount'] for t in tx if t.get('amount', 0) < 0
                        and t.get('action_type') not in ('bet_stake', 'garden_seed')
                        and not str(t.get('action_type')).startswith('casino_'))
            refunds = sum(t['amount'] for t in tx if t.get('action_type') == 'action_refund')
            return max(0, spent - refunds)
        if name in ('max_balance', 'exact_balance', 'balance_contains_67_and_69'):
            balances = [t.get('balance_after') for t in tx if isinstance(t.get('balance_after'), int)]
            balances.append(int(user.get('points') or 0))
            if name == 'max_balance':
                return max(balances)
            if name == 'exact_balance':
                return 2137 if 2137 in balances else 0
            return any('67' in str(b) and '69' in str(b) for b in balances)
        if name == 'admin_grants_received':
            return sum(1 for t in tx if t.get('action_type') == 'admin_adjustment' and t.get('amount', 0) > 0)
        if name == 'clicker_cashed_out':
            return sum(t['amount'] for t in tx if t.get('action_type') == 'clicker_cashout')
        if name == 'clicker_manual_clicks':
            return int((user.get('clicker') or {}).get('recorded_value') or 0)
        if name == 'max_chaos_actions_in_one_stream':
            # counted by what was sent, not by what was paid: an admin sends for free
            per_day = {}
            for collection in CHAOS_COLLECTIONS:
                for action in db[collection].find(self._sent(user, {
                        'timestamp': {'$type': 'date'},
                        **({'execution_state': {'$ne': 'failed'}} if collection == 'obs_reward_jobs' else {})}), {'timestamp': 1}):
                    ts = action['timestamp']
                    ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
                    day = ts.astimezone(WARSAW).date()
                    per_day[day] = per_day.get(day, 0) + 1
            return max(per_day.values(), default=0)
        # -- chat
        if name == 'chat_messages':
            return len(self._chat(user, cache))
        if name == 'emoji_messages':
            return sum(1 for m in self._chat(user, cache)
                       if set(EMOJI_CODE.findall(m.get('message') or '')) - set(m.get('literal_emojis') or []))
        if name == 'locked_emoji_attempts':
            return sum(1 for m in self._chat(user, cache) if m.get('literal_emojis'))
        if name == 'mentions_sent':
            own = (user.get('username') or '').casefold()
            return sum(1 for m in self._chat(user, cache)
                       if any(n.casefold() != own for n in MENTION.findall(m.get('message') or '')))
        if name == 'admin_mentions_received':
            admins = [u['username'] for u in self.colusers.find({}, {'username': 1, 'rank_id': 1})
                      if self.is_admin(u)]
            if not admins:
                return 0
            pattern = re.compile(rf'@{re.escape(user.get("username") or "")}\b', re.IGNORECASE)
            return sum(1 for m in db['chat'].find({'user': {'$in': admins}, 'system': {'$ne': True}}, {'message': 1})
                       if pattern.search(m.get('message') or ''))
        if name == 'timeouts_received':
            return self._activity(user, 'timeout_received')
        if name == 'poll_votes':
            return db['chat_events'].count_documents({'kind': 'poll', 'votes.user_id': uid})
        if name in ('bets_won', 'bets_lost', 'bets_refunded', 'max_bet_stake'):
            bets = self._bets(user, cache)
            return {'bets_won': bets['won'], 'bets_lost': bets['lost'],
                    'bets_refunded': bets['refunded'], 'max_bet_stake': bets['max_stake']}[name]
        # -- send your chaos
        if name == 'facememes':
            return self._actions('facememe', user)
        if name == 'imagememes':
            return self._actions('imagememe', user)
        if name == 'tts_sent':
            return self._actions('ttsmeme', user)
        if name == 'tts_languages':
            return len(db['ttsmeme'].distinct('language', {
                '$or': [{'user_id': uid}, {'user': user.get('username'), 'user_id': {'$exists': False}}],
                'state': {'$nin': list(FAILED_STATES)}}))
        if name == 'sound_plays':
            return self._actions('sound_actions', user, {'action_type': 'soundmeme'})
        if name == 'running_meme_runs':
            return self._actions('sound_actions', user, {'action_type': 'running_meme'})
        if name == 'random_running_meme_runs':
            return self._actions('sound_actions', user, {
                'action_type': 'running_meme', 'requested_position_id': {'$in': ['random', 'random_favorite']}})
        if name == 'random_favorite_running_meme_runs':
            return self._actions('sound_actions', user, {
                'action_type': 'running_meme', 'requested_position_id': 'random_favorite'})
        if name == 'gex_messages':
            return db['chat'].count_documents({'user': user.get('username'), 'deleted': {'$ne': True},
                                               'message': {'$regex': GEX.pattern, '$options': 'i'}})
        if name == 'admin_inspections':
            return self._activity(user, 'admin_inspected')
        if name == 'archive_completed':
            return int(self._owned(user, 'archive', ARCHIVE_IDS) >= len(ARCHIVE_IDS)
                       and self._activity(user, 'archive_download', 'facememe') > 0
                       and self._activity(user, 'archive_download', 'imagememe') > 0)
        if name in OBS_METRICS:
            return self._obs(user, OBS_METRICS[name])
        if name in OBS_QUERY_METRICS:
            return self._obs(user, query=OBS_QUERY_METRICS[name])
        if name == 'mic_effect_types_used':
            return sum(1 for query in MIC_GROUPS.values() if self._obs(user, query=query))
        if name == 'errors_received':
            return self._activity(user, 'error_received')
        if name == 'camera_effect_types_used':
            return sum(1 for types in CAMERA_GROUPS.values() if self._obs(user, types))
        if name == 'camera_effects_all_at_once':
            return self._all_camera_effects_overlap(user)
        if name == 'custom_jumpscares':
            return self._activity(user, 'jumpscare_sent', 'custom')
        if name == 'chaos_categories_used':
            used = [
                self.metric(user, 'facememes', cache), self.metric(user, 'imagememes', cache),
                self.metric(user, 'jumpscares', cache), self.metric(user, 'sound_plays', cache),
                self.metric(user, 'running_meme_runs', cache), self._obs(user, CAMERA_TYPES),
                self._obs(user, VIDEO_TYPES), self.metric(user, 'tts_sent', cache),
            ]
            return sum(1 for value in used if value > 0)
        # -- store / themes / archive
        if name == 'store_items_bought':
            return db['shop_purchases'].count_documents({'user_id': uid, 'state': 'completed'})
        if name == 'sounds_owned':
            return self._owned(user, 'sound')
        if name == 'emojis_owned':
            return self._owned(user, 'emoji')
        if name == 'running_memes_owned':
            return self._owned(user, 'running_meme')
        if name == 'themes_owned':
            return self._owned(user, 'theme', [t['_id'] for t in self.purchasable_themes()])
        if name in ('emoji_proposals', 'sound_proposals', 'exclusive_emoji_proposals', 'exclusive_sound_proposals'):
            collection = 'emojis' if 'emoji' in name else 'sounds'
            query = {'proposal_user_id': uid, 'proposal_state': {'$nin': list(FAILED_STATES)}}
            if name.startswith('exclusive'):
                query['exclusive'] = True
            return db[collection].count_documents(query)
        if name == 'theme_equips':
            standard = str(user.get('theme_id') or '') in {'', *[str(t['_id']) for t in db['themes'].find({'is_standard': True}, {'_id': 1})]}
            return self.colactivity.count_documents({'user_id': uid, 'kind': 'theme_equip', 'meta.standard': {'$ne': True}}) + (0 if standard else 1)
        if name == 'button_presses':
            return db['button_actions'].count_documents({'user_id': uid})
        if name.startswith('archive_unlocked:'):
            return self._owned(user, 'archive', [name.split(':', 1)[1]])
        if name == 'archive_unlocked_all':
            return self._owned(user, 'archive', ARCHIVE_IDS)
        if name.startswith('archive_visits:'):
            return self._activity(user, 'archive_visit', name.split(':', 1)[1])
        if name.startswith('archive_downloads:'):
            return self._activity(user, 'archive_download', name.split(':', 1)[1])
        if name.startswith('link_visits:'):
            return self._activity(user, 'link_visit', name.split(':', 1)[1])
        if name == 'easter_eggs_found':
            return self._activity(user, 'easter_egg')
        if name == 'chat_popouts':
            return self._activity(user, 'chat_popout')
        if name == 'sound_previews':
            return self._activity(user, 'sound_preview')
        if name == 'theme_previews':
            return self._activity(user, 'theme_preview')
        # -- clicker
        clicker = user.get('clicker') if isinstance(user.get('clicker'), dict) else {}
        if name == 'clicker_power_level':
            return clicker.get('power_level', 0)
        if name == 'clicker_exclamations':
            return clicker.get('exclamations', 0)
        if name == 'clicker_speed_level':
            return clicker.get('speed_level', 0)
        if name == 'clicker_maxed':
            limits = self._clicker_limits()
            return int(any(limit > 0 for _, limit in limits)
                       and all(clicker.get(key, 0) >= limit for key, limit in limits))
        # -- garden
        if name.startswith('garden_'):
            from garden import garden_metric
            return garden_metric(user.get('garden'), name)
        # -- casino
        if name.startswith('casino_'):
            from casino import casino_metric, load_config
            return casino_metric(user.get('casino'), name, load_config(self.colsettings))
        # -- stream
        if name == 'streams_caught':
            return len(self._awards_by_day(user, cache))
        if name == 'stream_minutes':
            return sum(self._awards_by_day(user, cache).values())
        if name == 'max_stream_minutes_one_day':
            return max(self._awards_by_day(user, cache).values(), default=0)
        if name == 'night_stream_minutes':
            self._awards_by_day(user, cache)
            return cache['_night']
        # -- badges / misc
        if name == 'badges_owned':
            return len(user.get('badges') or [])
        if name == 'badge_equips':
            return self._activity(user, 'badge_equip') + (1 if user.get('visible_badge_id') else 0)
        if name == 'vip_granted':
            current = (self.rank_name(user) or '').casefold()
            # an admin has everything a VIP has
            return self._activity(user, 'rank_changed', 'vip') + (1 if current == 'vip' or self.is_admin(user) else 0)
        if name == 'achievements_unlocked':
            return self.colachievements.count_documents({
                'user_id': uid, 'achievement_id': {'$in': [i['id'] for i in self.catalog if i['metric'] != 'achievements_unlocked']}})
        raise ValueError(f'Unknown metric {name}')

    def _clicker_limits(self):
        import clicker as clicker_module
        config = {**clicker_module.DEFAULT_CONFIG, **(self.db['settings'].find_one({'_id': 'clicker_config'}) or {})}
        # power level 1 is free, so the last power level takes max_power_upgrades - 1 purchases
        return [('exclamations', int(config['max_exclamations'])),
                ('speed_level', int(config['max_speed_upgrades'])),
                ('power_level', max(0, int(config['max_power_upgrades']) - 1))]

    def _all_camera_effects_overlap(self, user):
        intervals = []
        type_to_group = {t: g for g, types in CAMERA_GROUPS.items() for t in types}
        for job in self.db['obs_reward_jobs'].find(
                {'user_id': user['_id'], 'reward.type': {'$in': list(type_to_group)},
                 'applied_at': {'$type': 'date'}, 'state': {'$nin': list(FAILED_STATES)}},
                {'reward.type': 1, 'applied_at': 1, 'cleanup_at': 1, 'hold_seconds': 1, 'fade_seconds': 1}):
            start = job['applied_at']
            end = job.get('cleanup_at') if isinstance(job.get('cleanup_at'), datetime) else None
            if end is None:
                seconds = float(job.get('hold_seconds') or 0) + float(job.get('fade_seconds') or 0)
                end = start + timedelta(seconds=seconds)
            if end > start:
                intervals.append((start, end, type_to_group[job['reward']['type']]))
        # sweep: at any moment, are all groups active?
        events = sorted([(a, 1, g) for a, _, g in intervals] + [(b, -1, g) for _, b, g in intervals],
                        key=lambda e: (e[0], e[1]))
        active = {g: 0 for g in CAMERA_GROUPS}
        for _, delta, group in events:
            active[group] += delta
            if delta > 0 and all(v > 0 for v in active.values()):
                return 1
        return 0

    def purchasable_themes(self):
        return list(self.db['themes'].find({'is_standard': {'$ne': True}, 'price': {'$ne': -1}}, {'_id': 1}))

    def all_target(self, metric):
        if metric == 'chaos_categories_used':
            return 8
        if metric == 'camera_effect_types_used':
            return len(CAMERA_GROUPS)
        if metric == 'mic_effect_types_used':
            return len(MIC_GROUPS)
        if metric == 'achievements_unlocked':
            return sum(1 for i in self.catalog if i['metric'] != 'achievements_unlocked')
        if metric in ('casino_modes_won', 'casino_modes_lost'):
            from casino import MODES
            return len(MODES)
        if metric == 'casino_looks_unlocked':
            from casino import LOOKS_TO_UNLOCK
            return LOOKS_TO_UNLOCK
        raise ValueError(f'No "all" target for {metric}')

    def target(self, item):
        return self.all_target(item['metric']) if item['threshold'] == 'all' else item['threshold']

    # ---- progress ------------------------------------------------------
    def tracked(self):
        """(id, metric, target, unit) of the achievements where being on the way can be shown."""
        items = []
        for item in self.catalog:
            unit = METRICS.get(item['metric'].split(':')[0], {}).get('unit', 'none')
            if item['metric'] in STEP_METRICS:
                items.append((item['id'], item['metric'], None, 'count'))
            elif unit != 'none' and item['metric'] != 'exact_balance':
                target = self.target(item)
                if target > 1:
                    items.append((item['id'], item['metric'], target, unit))
        return items

    def _steps(self, user, metric):
        """(done, all) of an achievement that is unlocked by finishing several things."""
        if metric == 'clicker_maxed':
            clicker = user.get('clicker') if isinstance(user.get('clicker'), dict) else {}
            limits = self._clicker_limits()
            return sum(min(clicker.get(key, 0), limit) for key, limit in limits), sum(limit for _, limit in limits)
        downloads = sum(self._activity(user, 'archive_download', kind) > 0 for kind in ('facememe', 'imagememe'))
        return self._owned(user, 'archive', ARCHIVE_IDS) + downloads, len(ARCHIVE_IDS) + 2

    def progress(self, user, tracked=None):
        """How far the user is: {id: {value, target, unit}}. What is already unlocked is full."""
        owned = {doc['achievement_id'] for doc in self.colachievements.find({'user_id': user['_id']}, {'achievement_id': 1})}
        result, cache = {}, {}
        for aid, metric, target, unit in self.tracked() if tracked is None else tracked:
            try:
                if metric in STEP_METRICS:
                    value, target = self._steps(user, metric)
                else:
                    value = target if aid in owned else self.metric(user, metric, cache)
            except Exception:
                logger.exception('Achievement progress %s failed', metric)
                continue
            if target > 0:
                result[aid] = {'value': target if aid in owned else max(0, min(value, target)), 'target': target, 'unit': unit}
        return result

    def closeness(self):
        """How close everyone is on average, 0 to 1. Counted for all users, so it is kept for a minute."""
        kept_at, kept = self._closeness
        if kept is not None and time.monotonic() - kept_at < CLOSENESS_SECONDS:
            return kept
        users = list(self.colusers.find({'test_account': {'$ne': True}}))
        tracked, total = self.tracked(), {}
        for user in users:
            for aid, step in self.progress(user, tracked).items():
                total[aid] = total.get(aid, 0) + step['value'] / step['target']
        result = {aid: round(value / len(users), 6) for aid, value in total.items()}
        self._closeness = (time.monotonic(), result)
        return result

    def unlocked_counts(self):
        """How many people have each achievement; test accounts can unlock, but are not counted."""
        test_accounts = [user['_id'] for user in self.colusers.find({'test_account': True}, {'_id': 1})]
        return {row['_id']: row['n'] for row in self.colachievements.aggregate([
            {'$match': {'user_id': {'$nin': test_accounts}}},
            {'$group': {'_id': '$achievement_id', 'n': {'$sum': 1}}},
        ])}

    # ---- unlocking -----------------------------------------------------
    def metric_targets(self, metric):
        """Sorted numeric thresholds of the enabled achievements that use `metric`."""
        if self.coldefs is None:
            return []
        targets = {
            item['threshold'] for item in self.coldefs.find({'metric': metric}, {'threshold': 1, 'enabled': 1})
            if item.get('enabled', True) and isinstance(item.get('threshold'), int) and not isinstance(item.get('threshold'), bool)
        }
        return sorted(targets)

    def check(self, user_id, only_metrics=None):
        """Unlock everything the user qualifies for; returns new unlock ids."""
        try:
            user = self.colusers.find_one({'_id': user_id})
            if not user:
                return []
            owned = {doc['achievement_id'] for doc in self.colachievements.find(
                {'user_id': user_id}, {'achievement_id': 1})}
            rewards = tier_rewards(self.coltiers)
            unlocked = []
            cache = {}
            ordered = sorted(self.catalog, key=lambda i: i['metric'] == 'achievements_unlocked')
            for item in ordered:
                if item['id'] in owned:
                    continue
                if only_metrics is not None and item['metric'] not in only_metrics \
                        and item['metric'] != 'achievements_unlocked':
                    continue
                if item['metric'] == 'achievements_unlocked':
                    cache.pop('achievements_unlocked', None)  # include unlocks from this pass
                try:
                    target = self.target(item)
                    if target <= 0 or self.metric(user, item['metric'], cache) < target:
                        continue
                except Exception:
                    logger.exception('Achievement metric %s failed', item['metric'])
                    continue
                now = datetime.now(timezone.utc)
                try:
                    self.colachievements.insert_one({
                        'user_id': user_id,
                        'achievement_id': item['id'],
                        'unlocked_at': now,
                        'reward_amount': rewards[item['tier']],
                        'reward_state': 'pending',
                        'notified_at': None,
                    })
                except DuplicateKeyError:
                    continue
                owned.add(item['id'])
                unlocked.append(item['id'])
            self.pay_pending(user_id)
            if unlocked and self.on_unlock:
                self.on_unlock(user, unlocked)
            return unlocked
        except Exception:
            logger.exception('Achievement check failed for %s', user_id)
            return []

    def grant(self, user_id, achievement_id):
        item = self.by_id.get(achievement_id)
        if not item:
            return False
        rewards = tier_rewards(self.coltiers)
        try:
            self.colachievements.insert_one({
                'user_id': user_id, 'achievement_id': achievement_id,
                'unlocked_at': datetime.now(timezone.utc), 'reward_amount': rewards[item['tier']],
                'reward_state': 'pending', 'notified_at': None, 'granted': True,
            })
        except DuplicateKeyError:
            return False
        self.pay_pending(user_id)
        user = self.colusers.find_one({'_id': user_id})
        if self.on_unlock and user:
            self.on_unlock(user, [achievement_id])
        self.check(user_id)  # collector / completionist
        return True

    def pay_pending(self, user_id):
        for doc in self.colachievements.find({'user_id': user_id, 'reward_state': 'pending'}):
            aid, amount = doc['achievement_id'], int(doc.get('reward_amount') or 0)
            updated = self.colusers.find_one_and_update(
                {'_id': user_id, 'achievement_rewards_paid': {'$ne': aid}},
                {'$inc': {'points': amount}, '$addToSet': {'achievement_rewards_paid': aid}},
                return_document=ReturnDocument.AFTER,
            )
            if updated is None:
                # already credited (e.g. crash before the ledger row); just finish the record
                updated = self.colusers.find_one({'_id': user_id}, {'points': 1}) or {}
            self.record_point_transaction(
                user_id, f'achievement:{aid}', 'achievement_reward', amount,
                updated.get('points', 0), achievement_id=aid,
            )
            self.colachievements.update_one({'_id': doc['_id']}, {'$set': {'reward_state': 'paid'}})

    # ---- presentation --------------------------------------------------
    def definitions(self, include_disabled=False):
        rewards = tier_rewards(self.coltiers)
        items = self.all_definitions() if include_disabled else self.catalog
        return [
            {
                'id': item['id'],
                'category': item.get('category', 'custom'),
                'tier': item['tier'],
                'name': item['name'],
                'default_name': item.get('default_name') or item['name'],
                'description': item['description'],
                'glyph': item.get('glyph', ''),
                'number': item.get('number', ''),
                'reward': rewards[item['tier']],
                **({'metric': item['metric'], 'threshold': item['threshold'], 'enabled': item.get('enabled', True),
                    'order': item.get('order', 0)} if include_disabled else {}),
            }
            for item in items
        ]

    def unlocked_for(self, user_id):
        known = self.by_id
        return {
            doc['achievement_id']: doc['unlocked_at'].isoformat()
            for doc in self.colachievements.find({'user_id': user_id})
            if doc['achievement_id'] in known
        }

    def pending_for(self, user_id):
        known = self.by_id
        return [
            doc['achievement_id']
            for doc in self.colachievements.find(
                {'user_id': user_id, 'notified_at': None}).sort('unlocked_at', 1)
            if doc['achievement_id'] in known
        ]


def register_achievement_routes(app, deps):
    engine = deps['engine']
    colusers = deps['colusers']
    colsettings = deps['colsettings']
    require_login = deps['require_login']
    get_session_user = deps['get_session_user']
    has_permission = deps['has_permission']
    chat_log = deps.get('chat_log') or (lambda message: None)

    def log(message):
        try:
            chat_log(message)
        except Exception:
            logger.exception('Could not write achievement chat log')

    def find_user(username):
        return colusers.find_one(
            {'username': {'$regex': f'^{re.escape(username)}$', '$options': 'i'}},
            {'_id': 1, 'username': 1},
        )

    @app.route('/achievements/user/<username>', methods=['GET'])
    @require_login
    def achievements_for_user(username):
        target = find_user(username)
        if not target:
            return jsonify({'message': 'User not found'}), 404
        viewer = get_session_user()
        # an admin who looks up their own account in the Users tab inspects an admin too
        # (the achievements page updating itself is not another inspection)
        refreshing = request.args.get('refresh') == '1'
        inspecting = viewer and not refreshing and (viewer['_id'] != target['_id'] or request.args.get('inspect') == '1')
        if inspecting and has_permission(viewer, 'admin_console'):
            record_activity(engine.colactivity, target['_id'], 'admin_inspected')
        details = {}
        if request.args.get('details') == '1':  # the achievements page
            if viewer and viewer['_id'] == target['_id'] and not refreshing:
                engine.check(target['_id'])
            details = {'progress': engine.progress(colusers.find_one({'_id': target['_id']})),
                       'people': engine.unlocked_counts(), 'closeness': engine.closeness()}
        return jsonify({
            'username': target['username'],
            'definitions': engine.definitions(),
            'unlocked': engine.unlocked_for(target['_id']),
            **details,
        })

    @app.route('/achievements/pending', methods=['GET'])
    @require_login
    def achievements_pending():
        user = get_session_user()
        engine.check(user['_id'])  # catch-up on every page load
        return jsonify({'definitions': engine.definitions(), 'pending': engine.pending_for(user['_id'])})

    @app.route('/achievements/seen', methods=['POST'])
    @require_login
    def achievements_seen():
        user = get_session_user()
        data = request.get_json(silent=True)
        ids = data.get('ids') if isinstance(data, dict) else None
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(ids) > 500:
            return jsonify({'message': 'ids must be a list'}), 400
        deps['coluserachievements'].update_many(
            {'user_id': user['_id'], 'achievement_id': {'$in': ids}, 'notified_at': None},
            {'$set': {'notified_at': datetime.now(timezone.utc)}},
        )
        return jsonify({'status': 'ok'})

    def admin_user():
        user = get_session_user()
        return user if user and has_permission(user, 'admin_console') else None

    def admin_item(achievement_id):
        return next((i for i in engine.definitions(include_disabled=True) if i['id'] == achievement_id), None)

    @app.route('/admin/achievements', methods=['GET'])
    @require_login
    def admin_achievements():
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        counts = engine.unlocked_counts()
        items = [{**item, 'unlocked_count': counts.get(item['id'], 0)}
                 for item in engine.definitions(include_disabled=True)]
        return jsonify({'achievements': items, 'metrics': metric_choices(), 'glyphs': GLYPHS,
                        'categories': CATEGORIES, 'tiers': list(TIER_DEFAULTS)})

    @app.route('/admin/achievements', methods=['POST'])
    @require_login
    def admin_create_achievement():
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'message': 'Invalid data'}), 400
        data = {'category': 'custom', 'number': '', 'enabled': True, 'glyph': 'trophy', **data}
        for field in ('name', 'description', 'tier', 'metric', 'threshold'):
            if field not in data:
                return jsonify({'message': f'{field} is required'}), 400
        fields, error = clean_definition(data)
        if error:
            return jsonify({'message': error}), 400
        base = slugify(fields['name'])
        achievement_id, n = base, 2
        while engine.coldefs.find_one({'_id': achievement_id}, {'_id': 1}):
            achievement_id, n = f'{base}_{n}', n + 1
        last = engine.coldefs.find_one(sort=[('order', -1)])
        engine.coldefs.insert_one({'_id': achievement_id, **fields, 'default_name': fields['name'],
                                   'order': (last['order'] + 1) if last else 0, 'created_by_admin': True})
        log(f'A new achievement "{fields["name"]}" has been added')
        return jsonify({'achievement': {**admin_item(achievement_id), 'unlocked_count': 0}}), 201

    @app.route('/admin/achievements/<achievement_id>', methods=['PUT'])
    @require_login
    def admin_update_achievement(achievement_id):
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        current = engine.coldefs.find_one({'_id': achievement_id})
        if not current:
            return jsonify({'message': 'Unknown achievement'}), 404
        data = request.get_json(silent=True)
        if isinstance(data, dict) and data.get('name') == '':
            data = {**data, 'name': current.get('default_name') or current['name']}  # empty name = reset
        fields, error = clean_definition(data, current)
        if error:
            return jsonify({'message': error}), 400
        changed = {k: v for k, v in fields.items() if current.get(k) != v}
        if changed:
            engine.coldefs.update_one({'_id': achievement_id}, {'$set': changed})
            log(f'Achievement "{changed.get("name", current["name"])}" has been edited')
        return jsonify({'achievement': admin_item(achievement_id)})

    @app.route('/admin/achievements/<achievement_id>', methods=['DELETE'])
    @require_login
    def admin_delete_achievement(achievement_id):
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        current = engine.coldefs.find_one({'_id': achievement_id})
        if not current:
            return jsonify({'message': 'Unknown achievement'}), 404
        # unlocks and paid points stay; the id is remembered so the default list never re-adds it
        colsettings.update_one({'_id': DELETED_SETTING_ID}, {'$addToSet': {'ids': achievement_id}}, upsert=True)
        engine.coldefs.delete_one({'_id': achievement_id})
        log(f'Achievement "{current["name"]}" has been deleted')
        return jsonify({'status': 'ok'})

    @app.route('/admin/achievements/bulk', methods=['POST'])
    @require_login
    def admin_bulk_achievements():
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True)
        names = data.get('names') if isinstance(data, dict) else None
        order = data.get('order') if isinstance(data, dict) else None
        existing = {i['id']: i for i in engine.all_definitions()}
        if not isinstance(names, dict) or not isinstance(order, list) \
                or sorted(order, key=str) != sorted(existing, key=str):
            return jsonify({'message': 'The list changed meanwhile; reload and try again'}), 400
        updates = {}
        for aid, name in names.items():
            if aid not in existing:
                return jsonify({'message': 'Unknown achievement'}), 400
            fields, error = clean_definition({'name': name or existing[aid].get('default_name') or existing[aid]['name']})
            if error:
                return jsonify({'message': f'{existing[aid]["name"]}: {error}'}), 400
            if fields['name'] != existing[aid]['name']:
                updates.setdefault(aid, {})['name'] = fields['name']
        for position, aid in enumerate(order):
            if existing[aid].get('order') != position:
                updates.setdefault(aid, {})['order'] = position
        for aid, fields in updates.items():
            engine.coldefs.update_one({'_id': aid}, {'$set': fields})
        if updates:
            log('Achievements list has been updated')
        counts = engine.unlocked_counts()
        return jsonify({'achievements': [{**item, 'unlocked_count': counts.get(item['id'], 0)}
                                         for item in engine.definitions(include_disabled=True)],
                        'changed': len(updates)})

    @app.route('/admin/achievements/<achievement_id>/move', methods=['POST'])
    @require_login
    def admin_move_achievement(achievement_id):
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        data = request.get_json(silent=True)
        position = data.get('position') if isinstance(data, dict) else None
        if isinstance(position, bool) or not isinstance(position, int):
            return jsonify({'message': 'Position must be a number'}), 400
        ids = [i['id'] for i in engine.all_definitions()]
        if achievement_id not in ids:
            return jsonify({'message': 'Unknown achievement'}), 404
        ids.remove(achievement_id)
        ids.insert(max(0, min(position, len(ids))), achievement_id)
        for order, aid in enumerate(ids):
            engine.coldefs.update_one({'_id': aid, 'order': {'$ne': order}}, {'$set': {'order': order}})
        return jsonify({'order': ids})

    @app.route('/admin/achievements/<achievement_id>/grant', methods=['POST'])
    @require_login
    def admin_grant_achievement(achievement_id):
        if not admin_user():
            return jsonify({'message': 'Admin login required'}), 403
        item = engine.by_id.get(achievement_id)
        if not item or item['metric'] != 'admin_grant':
            return jsonify({'message': 'Only enabled "Granted by admin" achievements can be granted'}), 400
        data = request.get_json(silent=True)
        username = data.get('username') if isinstance(data, dict) else None
        target = find_user(username.strip()) if isinstance(username, str) and username.strip() else None
        if not target:
            return jsonify({'message': 'User not found'}), 404
        if not engine.grant(target['_id'], achievement_id):
            return jsonify({'message': f"{target['username']} already has it"}), 409
        return jsonify({'status': 'ok', 'username': target['username']})
