"""Casino minigames: Coin Flip, Dice (poker dice), Blackjack and Poker, with their HTTP routes.

Every flip, roll and card is decided here.  The browser is only told what the
player may already see: the house's dice and cards and the dealer's hidden card stay out
of the answers until the round is over.  A round that has started keeps the
payouts it started with, and stays saved until the player finishes it.
"""

from collections import Counter
from datetime import datetime, timezone
from itertools import combinations, combinations_with_replacement
import logging
from math import factorial, floor
import random

from flask import jsonify, request
from pymongo import ReturnDocument

logger = logging.getLogger(__name__)

CONFIG_ID = 'casino_config'
RECENT_REQUESTS = 20
MAX_BET = 10 ** 12
GAMES = ('coin', 'dice', 'poker', 'blackjack')
REROLLS = 2  # not adjustable: every dice and poker payout is calculated for two rerolls or swaps
# how long the page animates a result; the new balance is announced after that
REVEAL_SECONDS = {'coin': 1.1, 'dice': 0.9, 'blackjack': 1.2, 'poker': 0.9}

DEFAULT_CONFIG = {
    'coin_enabled': 1,
    'coin_start_bet': 1000,
    'coin_max_bet': 100000,
    'coin_up': 10,
    'coin_down': 0.1,
    'coin_payout': 2,
    'coin_gold_wins': 25,
    'dice_enabled': 1,
    'dice_bet_low': 1000,
    'dice_bet_high': 10000,
    'dice_payout': 2,
    'dice_result_bet': 1000,
    'dice_return_percent': 100,
    'dice_black_wins': 15,
    'dice_light_wins': 15,
    'dice_dark_chance': 5,
    'blackjack_enabled': 1,
    'blackjack_start_bet': 1000,
    'blackjack_max_bet': 100000,
    'blackjack_up': 10,
    'blackjack_down': 0.1,
    'blackjack_payout': 2,
    'blackjack_natural_payout': 2.5,
    'blackjack_double_enabled': 1,
    'blackjack_blue_wins': 15,
    'blackjack_yellow_streak': 3,
    'blackjack_green_doubles': 3,
    'blackjack_black_naturals': 3,
    'poker_enabled': 1,
    'poker_bet_low': 1000,
    'poker_bet_high': 10000,
    'poker_payout': 2,
    'poker_result_bet': 1000,
    'poker_return_percent': 100,
    'poker_rare_flushes_enabled': 0,  # bets on a straight flush or a royal flush, with their huge payouts
    'poker_stripes_wins': 15,
    'poker_grid_wins': 15,
    'poker_snake_streak': 3,
    'poker_checkered_chance': 5,
}
# key -> (lowest, highest, decimal places)
LIMITS = {
    **{key: (0, 1, 0) for key in DEFAULT_CONFIG if key.endswith('_enabled')},
    **{key: (1, MAX_BET, 0) for key in DEFAULT_CONFIG if key.endswith(('_bet', '_low', '_high'))},
    **{key: (1, 1000, 2) for key in DEFAULT_CONFIG if key.endswith(('_up', '_payout'))},
    **{key: (0.01, 1, 4) for key in DEFAULT_CONFIG if key.endswith('_down')},
    **{key: (1, 100_000, 0) for key in DEFAULT_CONFIG if key.endswith(('_wins', '_streak', '_doubles', '_naturals'))},
    **{key: (0.01, 100, 2) for key in DEFAULT_CONFIG if key.endswith('_chance')},
    **{key: (1, 1000, 0) for key in DEFAULT_CONFIG if key.endswith('_return_percent')},
}


class CasinoError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def validate_config(data):
    if not isinstance(data, dict):
        raise ValueError('Casino settings must be an object')
    config = {}
    for key in DEFAULT_CONFIG:
        value, (low, high, places) = data.get(key), LIMITS[key]
        label = key.replace('_', ' ')
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f'{label} must be a number between {low} and {high}')
        if round(value, places) != value:
            raise ValueError(f'{label} may have at most {places} decimal places' if places
                             else f'{label} must be a whole number')
        config[key] = int(value) if value == int(value) else value
    return config


def load_config(colsettings):
    stored = colsettings.find_one({'_id': CONFIG_ID}) or {}
    return {key: stored.get(key, default) for key, default in DEFAULT_CONFIG.items()}


def times(points, multiplier):
    """points x multiplier in whole points, without float surprises such as 300.00000000000006."""
    return floor(round(points * multiplier, 6))


# ---- dice ------------------------------------------------------------------
BUST, PAIR, TWO_PAIRS, THREE, FULL_HOUSE, STRAIGHT, FOUR, POKER = range(8)
HANDS = ('bust', 'pair', 'two_pairs', 'three', 'full_house', 'straight', 'four', 'poker')
HAND_NAMES = ('Bust', 'One pair', 'Two pairs', 'Three of a kind', 'Full house', 'Straight',
              'Four of a kind', 'Poker')
STRAIGHTS = {'low': (1, 2, 3, 4, 5), 'high': (2, 3, 4, 5, 6)}


def rank_dice(dice):
    """(hand, then the dice that decide between equal hands); a higher tuple wins."""
    dice = tuple(sorted(dice))
    groups = sorted(Counter(dice).items(), key=lambda item: (-item[1], -item[0]))
    shape = tuple(count for _value, count in groups)
    hand = {(5,): POKER, (4, 1): FOUR, (3, 2): FULL_HOUSE, (3, 1, 1): THREE,
            (2, 2, 1): TWO_PAIRS, (2, 1, 1, 1): PAIR}.get(shape)
    if hand is None:
        hand = STRAIGHT if dice in STRAIGHTS.values() else BUST
    return (hand, *(value for value, _count in groups))


def _decider(rank, other, known, names):
    """Between equal hands: the first value that differs, unless the text already names it."""
    if not other or rank[0] != other[0]:
        return ''
    index = next((index for index, pair in enumerate(zip(rank[1:], other[1:])) if pair[0] != pair[1]), 0)
    return f', then {names[index]}' if index >= known else ''


def _full_house_text(values, many):
    parts = [f'three {many[0]}', f'two {many[1]}']
    return ' and '.join(parts if values[0] < values[1] else parts[::-1])


def dice_hand_text(dice, other=None):
    """The exact hand, like "One pair: 6s". Next to an equal hand also the die that decides."""
    rank = rank_dice(dice)
    hand, *values = rank
    names = [str(value) for value in values]
    many = [f'{name}s' for name in names]
    if hand == BUST:
        text = f'{names[0]} high'
    elif hand == STRAIGHT:
        text = f'{names[-1]} to {names[0]}'
    elif hand == FULL_HOUSE:
        text = _full_house_text(values, many)
    elif hand == TWO_PAIRS:
        text = f'{many[1]} and {many[0]}'
    else:
        text = many[0]
    known = 2 if hand in (TWO_PAIRS, FULL_HOUSE) else 1
    return f'{HAND_NAMES[hand]}: {text}{_decider(rank, other and rank_dice(other), known, names)}'


def matches(dice, target):
    """Whether the final dice are exactly the hand that was bet on, such as 'pair' or 'pair:3'."""
    hand, _, values = target.partition(':')
    rank = rank_dice(dice)
    if HANDS[rank[0]] != hand:
        return False
    if not values:
        return True
    if hand == 'straight':
        return tuple(sorted(dice)) == STRAIGHTS[values]
    if hand == 'bust':  # always 6 high, so what can be chosen is the number that is missing
        return int(values) not in dice
    if hand in ('two_pairs', 'full_house'):
        return '-'.join(str(value) for value in sorted(rank[1:3], reverse=True)) == values
    return str(rank[1]) == values


def _targets():
    result = list(HANDS)
    result += [f'{hand}:{value}' for hand in ('pair', 'three', 'four', 'poker') for value in range(1, 7)]
    result += [f'{hand}:{a}-{b}' for hand in ('two_pairs', 'full_house') for a in range(1, 7) for b in range(1, a)]
    result += [f'bust:{missing}' for missing in range(2, 6)]
    return result + ['straight:low', 'straight:high']


TARGETS = frozenset(_targets())


def _calculate_chances():
    """Chance of ending with each kind of target after two rerolls with the best possible play."""
    faces = range(1, 7)

    def ways(dice):
        count = factorial(len(dice))
        for same in Counter(dice).values():
            count //= factorial(same)
        return count
    rolls = {n: [(dice, ways(dice) / 6 ** n) for dice in combinations_with_replacement(faces, n)] for n in range(6)}
    hands = [dice for dice, _chance in rolls[5]]
    keeps = {dice: {tuple(dice[i] for i in kept) for n in range(6) for kept in combinations(range(5), n)}
             for dice in hands}
    after = {kept: [(tuple(sorted(kept + new)), chance) for new, chance in rolls[5 - len(kept)]]
             for kept in {kept for options in keeps.values() for kept in options}}

    def chance(target):
        value = {dice: float(matches(dice, target)) for dice in hands}
        for _ in range(REROLLS):
            expected = {kept: sum(p * value[dice] for dice, p in results) for kept, results in after.items()}
            value = {dice: max(expected[kept] for kept in keeps[dice]) for dice in hands}
        return sum(p * value[dice] for dice, p in rolls[5])
    # every value of a hand is equally likely, so one stands for all
    examples = {'bust': '2', 'pair': '1', 'two_pairs': '2-1', 'three': '1', 'full_house': '2-1', 'straight': 'low',
                'four': '1', 'poker': '1'}
    return {**{hand: chance(hand) for hand in HANDS},
            **{f'{hand}:': chance(f'{hand}:{value}') for hand, value in examples.items()}}


CHANCES = _calculate_chances()


def chance_of(target):
    hand, separator, _values = target.partition(':')
    return CHANCES[hand + separator]


def target_payout(target, config):
    return round(config['dice_return_percent'] / 100 / chance_of(target), 2)


def house_keeps(dice):
    """The house's simple rule. It never looks at the player's dice."""
    dice = tuple(sorted(dice))
    hand = rank_dice(dice)[0]
    if hand in (FULL_HOUSE, STRAIGHT, POKER):
        return dice
    count = Counter(dice)
    same = tuple(die for die in dice if count[die] > 1)
    if same:
        return same
    for run in ((2, 3, 4, 5), (1, 2, 3, 4), (3, 4, 5, 6)):
        if set(run) <= set(dice):
            return run
    return dice[-1:]


def _roll(count, rng):
    return [rng.randint(1, 6) for _ in range(count)]


def play_house(rng):
    dice, rerolled = _roll(5, rng), []
    for _ in range(REROLLS):
        kept = list(house_keeps(dice))
        rerolled.append(5 - len(kept))
        dice = kept + _roll(5 - len(kept), rng)
    return sorted(dice), rerolled


# ---- cards -----------------------------------------------------------------
SUITS = ('clubs', 'diamonds', 'hearts', 'spades')
RANKS = ('ace', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'jack', 'queen', 'king')
DECK = tuple(f'{rank}-{suit}' for suit in SUITS for rank in RANKS)


def hand_value(cards):
    total = aces = 0
    for card in cards:
        rank = card.split('-')[0]
        aces += rank == 'ace'
        total += 1 if rank == 'ace' else 10 if rank in ('jack', 'queen', 'king') else int(rank)
    return total + 10 if aces and total + 10 <= 21 else total


def is_natural(cards):
    return len(cards) == 2 and hand_value(cards) == 21


def _draw(hand, rng):
    """A card nobody has yet: the same as taking the next one of a shuffled deck."""
    used = set(hand['player']) | set(hand['dealer'])
    return rng.choice([card for card in DECK if card not in used])


# ---- poker -----------------------------------------------------------------
(HIGH_CARD, CARD_PAIR, CARD_TWO_PAIRS, CARD_THREE, CARD_STRAIGHT, FLUSH, CARD_FULL_HOUSE, CARD_FOUR,
 STRAIGHT_FLUSH, ROYAL_FLUSH) = range(10)
CARD_HANDS = ('high_card', 'pair', 'two_pairs', 'three', 'straight', 'flush', 'full_house', 'four',
              'straight_flush', 'royal_flush')
CARD_HAND_NAMES = ('High card', 'One pair', 'Two pairs', 'Three of a kind', 'Straight', 'Flush', 'Full house',
                   'Four of a kind', 'Straight flush', 'Royal flush')
RARE_FLUSHES = ('straight_flush', 'royal_flush')
CARD_VALUES = RANKS[1:] + RANKS[:1]  # from the lowest, an ace is the highest


HIGH_CARDS = CARD_VALUES[5:]  # five different cards that are not a straight go at least up to a 7


def card_value(card):
    return CARD_VALUES.index(card.split('-')[0]) + 2


def rank_cards(cards):
    """(hand, then the cards that decide between equal hands); a higher tuple wins."""
    count = Counter(card_value(card) for card in cards)
    groups = sorted(count.items(), key=lambda item: (-item[1], -item[0]))
    shape, values = tuple(n for _value, n in groups), tuple(value for value, _n in groups)
    flush = len({card.split('-')[1] for card in cards}) == 1
    if values == (14, 5, 4, 3, 2):
        values = (5, 4, 3, 2, 1)  # the ace also starts the lowest straight
    straight = len(values) == 5 and values[0] - values[4] == 4
    if straight and flush:
        hand = ROYAL_FLUSH if values[0] == 14 else STRAIGHT_FLUSH
    else:
        hand = {(4, 1): CARD_FOUR, (3, 2): CARD_FULL_HOUSE, (3, 1, 1): CARD_THREE, (2, 2, 1): CARD_TWO_PAIRS,
                (2, 1, 1, 1): CARD_PAIR}.get(shape) or (FLUSH if flush else CARD_STRAIGHT if straight else HIGH_CARD)
    return (hand, *values)


def card_hand_text(cards, other=None):
    """The exact hand, like "High card: Ace". Next to an equal hand also the card that decides."""
    rank = rank_cards(cards)
    hand, *values = rank
    names = [CARD_VALUES[value - 2].capitalize() for value in values]  # 1 is an ace as well
    many = [f'{name}s' for name in names]
    suit = cards[0].split('-')[1].capitalize()
    if hand == ROYAL_FLUSH:
        text = suit
    elif hand == STRAIGHT_FLUSH:
        text = f'{names[4]} to {names[0]} of {suit}'
    elif hand == CARD_STRAIGHT:
        text = f'{names[4]} to {names[0]}'
    elif hand == FLUSH:
        text = f'{suit}, {names[0]} high'
    elif hand == CARD_FULL_HOUSE:
        text = _full_house_text(values, many)
    elif hand == CARD_TWO_PAIRS:
        text = f'{many[1]} and {many[0]}'
    else:
        text = names[0] if hand == HIGH_CARD else many[0]
    known = 2 if hand in (CARD_TWO_PAIRS, CARD_FULL_HOUSE) else 1
    return f'{CARD_HAND_NAMES[hand]}: {text}{_decider(rank, other and rank_cards(other), known, names)}'


def card_family(hand):
    """Straight and royal flushes are flushes too."""
    return 'flush' if hand in (STRAIGHT_FLUSH, ROYAL_FLUSH) else CARD_HANDS[hand]


def card_matches(cards, target):
    """Whether the final cards are the hand that was bet on, such as 'pair' or 'pair:king'.

    Hands have to be exact, except that a better flush also wins a bet on a lower one.
    """
    name, _, values = target.partition(':')
    rank = rank_cards(cards)
    if name in ('flush', *RARE_FLUSHES):
        return (rank[0] in (FLUSH, STRAIGHT_FLUSH, ROYAL_FLUSH) and rank[0] >= CARD_HANDS.index(name)
                and values in ('', cards[0].split('-')[1]))
    if CARD_HANDS[rank[0]] != name:
        return False
    if name in ('two_pairs', 'full_house'):
        return values in ('', '-'.join(CARD_VALUES[value - 2] for value in sorted(rank[1:3])))
    return values in ('', CARD_VALUES[rank[1] - 2])


def _card_targets():
    result = list(CARD_HANDS)
    result += [f'{hand}:{value}' for hand in ('pair', 'three', 'four') for value in CARD_VALUES]
    result += [f'{hand}:{low}-{high}' for hand in ('two_pairs', 'full_house')
               for low, high in combinations(CARD_VALUES, 2)]
    result += [f'straight:{top}' for top in CARD_VALUES[3:]]
    result += [f'high_card:{value}' for value in HIGH_CARDS]
    return frozenset(result + [f'{hand}:{suit}' for hand in ('flush', *RARE_FLUSHES) for suit in SUITS])


CARD_TARGETS = _card_targets()

# Chance of each bet with two swaps and the best possible play, calculated by tools/poker-odds.c.
# "pair:" is a pair of one chosen rank; every rank, pair of ranks, straight or suit is equally likely.
CARD_CHANCES = {
    'high_card': 0.9719, 'pair': 0.8505, 'two_pairs': 0.2739,
    'three': 0.1798, 'straight': 0.09722, 'flush': 0.1011,
    'full_house': 0.03525, 'four': 0.008953, 'straight_flush': 0.00167,
    'royal_flush': 0.0002714, 'pair:': 0.2495, 'two_pairs:': 0.0307,
    'three:': 0.03897, 'straight:': 0.02727, 'flush:': 0.04807,
    'full_house:': 0.003203, 'four:': 0.001497, 'straight_flush:': 0.0006521,
    'royal_flush:': 9.367e-05,
    # only a high card depends on the chosen value: the higher it is, the easier
    'high_card:7': 0.07109, 'high_card:8': 0.159, 'high_card:9': 0.2475, 'high_card:10': 0.3272,
    'high_card:jack': 0.4108, 'high_card:queen': 0.4942, 'high_card:king': 0.5711, 'high_card:ace': 0.6436,
}


def card_chance(target):
    hand, separator, _values = target.partition(':')
    return CARD_CHANCES.get(target) or CARD_CHANCES[hand + separator]


def card_payout(target, config):
    return round(config['poker_return_percent'] / 100 / card_chance(target), 2)


def card_bet_offered(target, config):
    return target.split(':')[0] not in RARE_FLUSHES or bool(config['poker_rare_flushes_enabled'])


def house_keeps_cards(cards):
    """The house's simple rule. It never looks at the player's cards."""
    hand = rank_cards(cards)[0]
    if hand in (CARD_STRAIGHT, FLUSH, CARD_FULL_HOUSE, STRAIGHT_FLUSH, ROYAL_FLUSH):
        return list(cards)
    values = [card_value(card) for card in cards]
    same = [card for card, value in zip(cards, values) if values.count(value) > 1]
    if hand > CARD_PAIR:
        return same
    for suit in SUITS:
        suited = [card for card in cards if card.endswith(suit)]
        if len(suited) == 4:
            return suited
    if same:
        return same
    for low in range(10, 1, -1):  # four in a row that can grow on both ends
        run = [card for card, value in zip(cards, values) if low <= value < low + 4]
        if len(run) == 4:
            return run
    return [max(cards, key=card_value)]


def play_card_house(deck):
    """Plays the house's whole round from the end of the deck."""
    cards, swapped = [deck.pop() for _ in range(5)], []
    for _ in range(REROLLS):
        kept = house_keeps_cards(cards)
        swapped.append(5 - len(kept))
        cards = kept + [deck.pop() for _ in range(5 - len(kept))]
    return sorted(cards, key=card_value), swapped


# ---- state -----------------------------------------------------------------
# Everything that can be chosen on the Customize screen: id and name, then what unlocks it, the
# game and counter it is about and the setting it has to reach. The first of each kind is always
# unlocked. Both card games use the same cards: poker unlocks their designs, blackjack their colors.
LOOKS = {
    'coin': (
        ('silver', 'Silver'),
        ('gold', 'Gold', 'Win {} coin flips', 'coin', 'wins', 'coin_gold_wins'),
    ),
    'dice': (
        ('white', 'White'),
        ('black', 'Black', 'Win against the house at dice {} times', 'dice', 'house_wins', 'dice_black_wins'),
        ('light', 'Light wood', 'Win {} bets on a dice hand', 'dice', 'result_wins', 'dice_light_wins'),
        ('dark', 'Dark wood', 'Win a bet on a dice hand with a chance of {}% or less', 'dice', 'lowest_chance',
         'dice_dark_chance'),
    ),
    'design': (
        ('classic', 'Classic'),
        ('stripes', 'Stripes', 'Win against the house at poker {} times', 'poker', 'house_wins', 'poker_stripes_wins'),
        ('grid', 'Grid', 'Win {} bets on a poker hand', 'poker', 'result_wins', 'poker_grid_wins'),
        ('snake', 'Snake', 'Win against the house at poker {} times in a row', 'poker', 'best_house_win_streak',
         'poker_snake_streak'),
        ('checkered', 'Checkered', 'Win a bet on a poker hand with a chance of {}% or less', 'poker', 'lowest_chance',
         'poker_checkered_chance'),
    ),
    'color': (
        ('red', 'Red'),
        ('blue', 'Blue', 'Win {} hands of blackjack', 'blackjack', 'wins', 'blackjack_blue_wins'),
        ('yellow', 'Yellow', 'Win {} hands of blackjack in a row', 'blackjack', 'best_win_streak',
         'blackjack_yellow_streak'),
        ('green', 'Green', 'Win {} hands of blackjack by doubling', 'blackjack', 'double_wins',
         'blackjack_green_doubles'),
        ('black', 'Black', 'Get {} natural blackjacks', 'blackjack', 'naturals', 'blackjack_black_naturals'),
    ),
}
LOOKS_TO_UNLOCK = sum(len(options) - 1 for options in LOOKS.values())


def _record():
    return {'wins': 0, 'losses': 0, 'win_streak': 0, 'lose_streak': 0, 'best_win_streak': 0, 'best_lose_streak': 0,
            'max_bet_wins': 0}


def new_casino():
    return {
        'version': 0,
        'coin': {**_record(), 'ceiling': 0, 'bet': 0, 'last': None},
        'dice': {'house_wins': 0, 'house_losses': 0, 'result_wins': 0, 'result_losses': 0,
                 'hands': [], 'pokers': 0, 'exact_poker_losses': 0,
                 'lowest_chance': 1, 'round': None},
        'blackjack': {**_record(), 'ceiling': 0, 'bet': 0, 'naturals': 0, 'double_wins': 0, 'round': None},
        'poker': {'house_wins': 0, 'house_losses': 0, 'result_wins': 0, 'result_losses': 0,
                  'hands': [], 'fours': 0, 'exact_four_losses': 0, 'house_win_streak': 0,
                  'best_house_win_streak': 0, 'lowest_chance': 1, 'round': None},
        'looks': {**{kind: options[0][0] for kind, options in LOOKS.items()}, 'unlocked': []},
        'won_total': 0,  # points gained in winning rounds; losses are never subtracted
        'lost_total': 0,  # and the other way around
        'recent_requests': [],
    }


def saved_casino(user):
    """The player's casino, with the games and counters that were added after it was saved."""
    casino, saved = new_casino(), user.get('casino') or {}
    result = {**casino, **saved}
    for game in GAMES:
        own = saved.get(game) or {}
        result[game] = {key: own.get(key, value) for key, value in casino[game].items()}
    result['looks'] = {**casino['looks'], **(saved.get('looks') or {})}
    if 'looks' not in saved and (saved.get('coin') or {}).get('skin') == 'gold':  # from before all looks were in one place
        result['looks'].update(coin='gold', unlocked=['coin:gold'])
    return result


def copy_state(value):
    if isinstance(value, dict):
        return {key: copy_state(item) for key, item in value.items()}
    return [copy_state(item) for item in value] if isinstance(value, list) else value


def looks(casino, config):
    """Every look of each kind with what unlocks it. Unlocked ones stay unlocked."""
    result = {}
    for kind, options in LOOKS.items():
        result[kind] = []
        for look, name, *rule in options:
            condition, have, need = '', 0, 0
            if rule:
                text, game, counter, setting = rule
                have, need = casino[game][counter], config[setting]
                condition = text.format(need)
                if setting.endswith('_chance'):
                    have, need = int(have <= need / 100), 1
            result[kind].append({
                'id': look, 'name': name, 'condition': condition, 'progress': min(have, need), 'needed': need,
                'unlocked': not rule or have >= need or f'{kind}:{look}' in casino['looks']['unlocked']})
    return result


def _unlocked(casino, config):
    return [f"{kind}:{look['id']}" for kind, options in looks(casino, config).items() for look in options
            if look['condition'] and look['unlocked']]


def _choose_look(casino, config, kind, name):
    look = next((look for look in looks(casino, config).get(str(kind), []) if look['id'] == name), None)
    if not look:
        raise CasinoError('Unknown look', 400)
    if not look['unlocked']:
        raise CasinoError(look['condition'])
    casino['looks'][kind] = name


def ceiling(own, config, game):
    """The highest bet allowed now; going lower is always possible down to the starting bet."""
    return max(config[f'{game}_start_bet'], min(own['ceiling'], config[f'{game}_max_bet']))


def _check_bet(own, config, game, bet):
    if isinstance(bet, bool) or not isinstance(bet, int):
        raise CasinoError('Choose a bet', 400)
    if not config[f'{game}_start_bet'] <= bet <= ceiling(own, config, game):
        raise CasinoError('This bet is not available right now')


def _count(casino, config, game, won, bet):
    """Streaks and the next allowed bet after a win or a loss."""
    own = casino[game]
    good, bad = ('win', 'lose') if won else ('lose', 'win')
    own['wins' if won else 'losses'] += 1
    own[f'{good}_streak'] += 1
    own[f'{bad}_streak'] = 0
    own[f'best_{good}_streak'] = max(own[f'best_{good}_streak'], own[f'{good}_streak'])
    if won:
        own['max_bet_wins'] += bet == config[f'{game}_max_bet']
        own['ceiling'] = min(config[f'{game}_max_bet'], max(bet, times(bet, config[f'{game}_up'])))
    else:
        own['ceiling'] = max(config[f'{game}_start_bet'], times(bet, config[f'{game}_down']))
    own['bet'] = min(bet, own['ceiling'])


# ---- actions ---------------------------------------------------------------
# Each returns (points the player has to have, points that change hands, finished).
def _coin(casino, config, action, data, rng):
    if action != 'flip':
        raise CasinoError('Unknown action', 400)
    side, bet, own = data.get('side'), data.get('bet'), casino['coin']
    if side not in ('heads', 'tails'):
        raise CasinoError('Choose heads or tails', 400)
    _check_bet(own, config, 'coin', bet)
    result = rng.choice(('heads', 'tails'))
    won = result == side
    paid = times(bet, config['coin_payout']) if won else 0
    _count(casino, config, 'coin', won, bet)
    own['last'] = {'side': side, 'result': result, 'won': won, 'bet': bet, 'paid': paid}
    return bet, paid - bet, True


def _settle(own):
    """Counts and pays a finished round of dice or poker."""
    turn = own['round']
    if turn['outcome'] != 'tie':
        own[f"{turn['mode']}_{'wins' if turn['outcome'] == 'win' else 'losses'}"] += 1
    turn['paid'] = {'win': times(turn['bet'], turn['payout']), 'tie': turn['bet'], 'lose': 0}[turn['outcome']]
    return 0, turn['paid'], True


def _finish_dice(own):
    turn = own['round']
    hand = rank_dice(turn['dice'])
    turn['rolls_left'] = 0
    if HANDS[hand[0]] not in own['hands']:
        own['hands'].append(HANDS[hand[0]])
    own['pokers'] += hand[0] == POKER
    if turn['mode'] == 'house':
        house = rank_dice(turn['house'])
        turn['outcome'] = 'win' if hand > house else 'lose' if hand < house else 'tie'
    else:
        turn['outcome'] = 'win' if matches(turn['dice'], turn['target']) else 'lose'
        own['exact_poker_losses'] += turn['outcome'] == 'lose' and turn['target'].startswith('poker:')
        if turn['outcome'] == 'win':
            own['lowest_chance'] = min(own['lowest_chance'], chance_of(turn['target']))
    return _settle(own)


def _dice(casino, config, action, data, rng):
    own = casino['dice']
    turn = own['round']
    active = bool(turn) and turn['outcome'] is None
    if action == 'roll':
        if active:
            raise CasinoError('Finish this round first')
        mode = data.get('mode')
        if mode == 'house':
            bet, payout, target = data.get('bet'), config['dice_payout'], None
            if isinstance(bet, bool) or bet not in (config['dice_bet_low'], config['dice_bet_high']):
                raise CasinoError('Choose a bet', 400)
        elif mode == 'result':
            bet, target = config['dice_result_bet'], data.get('target')
            if not isinstance(target, str) or target not in TARGETS:
                raise CasinoError('Choose a hand', 400)
            payout = target_payout(target, config)
        else:
            raise CasinoError('Choose what to bet on', 400)
        house, rerolled = play_house(rng) if mode == 'house' else (None, [])
        own['round'] = {'mode': mode, 'bet': bet, 'payout': payout, 'target': target, 'dice': _roll(5, rng),
                        'rolls_left': REROLLS, 'house': house, 'house_rerolled': rerolled,
                        'outcome': None, 'paid': 0}
        return bet, -bet, False
    if not active:
        raise CasinoError('Roll the dice first')
    if action == 'stand':
        return _finish_dice(own)
    if action == 'reroll':
        for index in _chosen_five(data.get('dice'), 'Choose the dice to reroll'):
            turn['dice'][index] = rng.randint(1, 6)
        turn['rolls_left'] -= 1
        return (0, 0, False) if turn['rolls_left'] else _finish_dice(own)
    raise CasinoError('Unknown action', 400)


def _chosen_five(chosen, message):
    """The positions the player picked out of five dice or cards."""
    if (not isinstance(chosen, list) or not chosen or len(set(map(str, chosen))) != len(chosen)
            or any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < 5 for i in chosen)):
        raise CasinoError(message, 400)
    return chosen


def _finish_poker(own):
    turn = own['round']
    hand = rank_cards(turn['cards'])
    turn['swaps_left'] = 0
    if card_family(hand[0]) not in own['hands']:
        own['hands'].append(card_family(hand[0]))
    own['fours'] += hand[0] == CARD_FOUR
    if turn['mode'] == 'house':
        house = rank_cards(turn['house'])
        turn['outcome'] = 'win' if hand > house else 'lose' if hand < house else 'tie'
    else:
        turn['outcome'] = 'win' if card_matches(turn['cards'], turn['target']) else 'lose'
        own['exact_four_losses'] += turn['outcome'] == 'lose' and turn['target'].startswith('four:')
        if turn['outcome'] == 'win':
            own['lowest_chance'] = min(own['lowest_chance'], card_chance(turn['target']))
    if turn['mode'] == 'house' and turn['outcome'] != 'tie':
        own['house_win_streak'] = own['house_win_streak'] + 1 if turn['outcome'] == 'win' else 0
        own['best_house_win_streak'] = max(own['best_house_win_streak'], own['house_win_streak'])
    return _settle(own)


def _poker(casino, config, action, data, rng):
    own = casino['poker']
    turn = own['round']
    active = bool(turn) and turn['outcome'] is None
    if action == 'deal':
        if active:
            raise CasinoError('Finish this round first')
        mode = data.get('mode')
        if mode == 'house':
            bet, payout, target = data.get('bet'), config['poker_payout'], None
            if isinstance(bet, bool) or bet not in (config['poker_bet_low'], config['poker_bet_high']):
                raise CasinoError('Choose a bet', 400)
        elif mode == 'result':
            bet, target = config['poker_result_bet'], data.get('target')
            if not isinstance(target, str) or target not in CARD_TARGETS or not card_bet_offered(target, config):
                raise CasinoError('Choose a hand', 400)
            payout = card_payout(target, config)
        else:
            raise CasinoError('Choose what to bet on', 400)
        # at most 15 cards each, so the player's end of the deck never meets the house's
        deck = rng.sample(DECK, len(DECK))
        cards, deck = deck[:5], deck[5:]
        house, swapped = play_card_house(deck) if mode == 'house' else (None, [])
        own['round'] = {'mode': mode, 'bet': bet, 'payout': payout, 'target': target, 'cards': cards,
                        'next': deck[:5 * REROLLS], 'swaps_left': REROLLS, 'house': house, 'house_swapped': swapped,
                        'outcome': None, 'paid': 0}
        return bet, -bet, False
    if not active:
        raise CasinoError('Deal the cards first')
    if action == 'stand':
        return _finish_poker(own)
    if action == 'swap':
        for index in _chosen_five(data.get('cards'), 'Choose the cards to swap'):
            turn['cards'][index] = turn['next'].pop(0)
        turn['swaps_left'] -= 1
        return (0, 0, False) if turn['swaps_left'] else _finish_poker(own)
    raise CasinoError('Unknown action', 400)


def _finish_blackjack(casino, config, hand, rng):
    player = hand_value(hand['player'])
    naturals = is_natural(hand['player']) and not hand['doubled'], is_natural(hand['dealer'])
    if player <= 21 and not any(naturals):
        while hand_value(hand['dealer']) < 17:
            hand['dealer'].append(_draw(hand, rng))
    dealer = hand_value(hand['dealer'])
    if naturals[0] != naturals[1]:
        outcome = 'win' if naturals[0] else 'lose'
    elif player > 21:
        outcome = 'lose'
    elif dealer > 21 or player > dealer:
        outcome = 'win'
    else:
        outcome = 'tie' if player == dealer else 'lose'
    stake = hand['bet'] * (2 if hand['doubled'] else 1)
    hand['outcome'], hand['natural'] = outcome, naturals[0]
    casino['blackjack']['naturals'] += naturals[0]
    casino['blackjack']['double_wins'] += outcome == 'win' and hand['doubled']
    payout = hand['natural_payout'] if naturals[0] else hand['payout']
    hand['paid'] = {'win': times(stake, payout), 'tie': stake, 'lose': 0}[outcome]
    if outcome != 'tie':
        _count(casino, config, 'blackjack', outcome == 'win', hand['bet'])
    return hand['paid']


def _blackjack(casino, config, action, data, rng):
    own = casino['blackjack']
    hand = own['round']
    active = bool(hand) and hand['outcome'] is None
    if action == 'deal':
        if active:
            raise CasinoError('Finish this hand first')
        bet = data.get('bet')
        _check_bet(own, config, 'blackjack', bet)
        cards = rng.sample(DECK, 4)
        hand = own['round'] = {
            'bet': bet, 'player': [cards[0], cards[2]], 'dealer': [cards[1], cards[3]], 'doubled': False,
            'can_double': bool(config['blackjack_double_enabled']), 'payout': config['blackjack_payout'],
            'natural_payout': config['blackjack_natural_payout'], 'natural': False, 'outcome': None, 'paid': 0}
        own['bet'] = bet
        if is_natural(hand['player']) or is_natural(hand['dealer']):
            return bet, _finish_blackjack(casino, config, hand, rng) - bet, True
        return bet, -bet, False
    if not active:
        raise CasinoError('Deal the cards first')
    stake = 0
    if action == 'double':
        if not hand['can_double'] or len(hand['player']) != 2:
            raise CasinoError('You can only double on your first two cards')
        stake, hand['doubled'] = hand['bet'], True
    elif action not in ('hit', 'stand'):
        raise CasinoError('Unknown action', 400)
    if action != 'stand':
        hand['player'].append(_draw(hand, rng))
    if action == 'hit' and hand_value(hand['player']) < 21:
        return 0, 0, False
    return stake, _finish_blackjack(casino, config, hand, rng) - stake, True


def _round_result(casino, game):
    """What the finished round paid on top of its stake; negative for a loss."""
    last = casino['coin']['last'] if game == 'coin' else casino[game]['round']
    return last['paid'] - last['bet'] * (2 if last.get('doubled') else 1)


PLAY = {'coin': _coin, 'dice': _dice, 'blackjack': _blackjack, 'poker': _poker}
STARTS = ('flip', 'roll', 'deal')


def apply_action(casino, config, data, rng=random):
    """Returns (new casino, points needed, change in points, whether a round finished)."""
    casino = copy_state(casino)
    game, action = data.get('game'), data.get('action')
    if game == 'looks':
        _choose_look(casino, config, data.get('kind'), data.get('look'))
        return casino, 0, 0, False
    if not isinstance(game, str) or game not in GAMES or not isinstance(action, str):
        raise CasinoError('Unknown game', 400)
    if action in STARTS and not config[f'{game}_enabled']:
        raise CasinoError('This game is closed')
    needed, points, finished = PLAY[game](casino, config, action, data, rng)
    if finished:
        result = _round_result(casino, game)
        casino['won_total'] += max(0, result)
        casino['lost_total'] += max(0, -result)
        casino['looks']['unlocked'] = _unlocked(casino, config)
    return casino, needed, points, finished


# ---- what the browser gets -------------------------------------------------
def _public_levels(own, config, game):
    top = ceiling(own, config, game)
    return {'start_bet': config[f'{game}_start_bet'], 'max_bet': config[f'{game}_max_bet'],
            'up': config[f'{game}_up'], 'down': config[f'{game}_down'],
            'ceiling': top, 'bet': min(max(own['bet'], config[f'{game}_start_bet']), top),
            'payout': config[f'{game}_payout']}


def _public_dice_round(turn):
    if not turn:
        return None
    done = turn['outcome'] is not None
    shown = {key: turn[key] for key in ('mode', 'bet', 'payout', 'target', 'dice', 'rolls_left', 'outcome', 'paid')}
    # the house rerolls alongside the player, who only sees how many dice it threw again
    seen = len(turn['house_rerolled']) if done else REROLLS - turn['rolls_left']
    house = turn['house'] if done else None
    return {**shown, 'hand': dice_hand_text(turn['dice'], house), 'house': house,
            'house_rerolled': turn['house_rerolled'][:seen],
            'house_hand': dice_hand_text(house, turn['dice']) if house else None}


def _public_poker_round(turn):
    if not turn:
        return None
    done = turn['outcome'] is not None
    shown = {key: turn[key] for key in ('mode', 'bet', 'payout', 'target', 'cards', 'swaps_left', 'outcome', 'paid')}
    seen = len(turn['house_swapped']) if done else REROLLS - turn['swaps_left']
    house = turn['house'] if done else None
    return {**shown, 'hand': card_hand_text(turn['cards'], house), 'house': house,
            'house_swapped': turn['house_swapped'][:seen],
            'house_hand': card_hand_text(house, turn['cards']) if house else None}


def _public_hand(hand):
    if not hand:
        return None
    done = hand['outcome'] is not None
    dealer = hand['dealer'] if done else hand['dealer'][:1]
    return {**{key: hand[key] for key in ('bet', 'player', 'doubled', 'natural', 'outcome', 'paid')},
            'dealer': dealer, 'player_value': hand_value(hand['player']), 'dealer_value': hand_value(dealer),
            'can_double': not done and hand['can_double'] and len(hand['player']) == 2}


def dice_payouts(config):
    """One row per hand: chance and payout, without and with chosen values."""
    rows = []
    for hand, name in zip(HANDS, HAND_NAMES):
        row = {'hand': hand, 'name': name, 'chance': CHANCES[hand], 'payout': target_payout(hand, config),
               'value_chance': None, 'value_payout': None}
        if f'{hand}:' in CHANCES:
            row.update(value_chance=CHANCES[f'{hand}:'], value_payout=target_payout(f'{hand}:', config))
        rows.append(row)
    return rows


def card_payouts(config):
    """One row per hand that can be bet on: chance and payout, without and with chosen values."""
    rows = []
    for hand, name in zip(CARD_HANDS, CARD_HAND_NAMES):
        if not card_bet_offered(hand, config):
            continue
        row = {'hand': hand, 'name': name, 'chance': card_chance(hand), 'payout': card_payout(hand, config),
               'value_chance': None, 'value_payout': None}
        if f'{hand}:' in CARD_CHANCES:
            row.update(value_chance=card_chance(f'{hand}:'), value_payout=card_payout(f'{hand}:', config))
        elif hand == 'high_card':  # the only one where every value has its own chance
            row['values'] = {value: {'chance': card_chance(f'{hand}:{value}'), 'payout': card_payout(f'{hand}:{value}', config)}
                             for value in HIGH_CARDS}
        rows.append(row)
    return rows


def public_state(user, casino, config):
    coin, dice, poker, blackjack = (casino[game] for game in GAMES)
    return {
        'version': casino['version'],
        'points': user.get('points', 0),
        'look': {kind: casino['looks'][kind] for kind in LOOKS},
        'looks': looks(casino, config),
        'coin': {**_public_levels(coin, config, 'coin'), 'enabled': bool(config['coin_enabled']),
                 'last': coin['last']},
        'dice': {'enabled': bool(config['dice_enabled']), 'bets': [config['dice_bet_low'], config['dice_bet_high']],
                 'payout': config['dice_payout'], 'result_bet': config['dice_result_bet'],
                 'results': dice_payouts(config), 'round': _public_dice_round(dice['round'])},
        'blackjack': {**_public_levels(blackjack, config, 'blackjack'), 'enabled': bool(config['blackjack_enabled']),
                      'natural_payout': config['blackjack_natural_payout'],
                      'double_enabled': bool(config['blackjack_double_enabled']),
                      'round': _public_hand(blackjack['round'])},
        'poker': {'enabled': bool(config['poker_enabled']), 'bets': [config['poker_bet_low'], config['poker_bet_high']],
                  'payout': config['poker_payout'], 'result_bet': config['poker_result_bet'],
                  'results': card_payouts(config), 'round': _public_poker_round(poker['round'])},
    }


METRICS = {
    'casino_coin_wins': ('coin', 'wins'),
    'casino_coin_losses': ('coin', 'losses'),
    'casino_coin_win_streak': ('coin', 'best_win_streak'),
    'casino_coin_lose_streak': ('coin', 'best_lose_streak'),
    'casino_coin_max_bet_wins': ('coin', 'max_bet_wins'),
    'casino_dice_house_wins': ('dice', 'house_wins'),
    'casino_dice_house_losses': ('dice', 'house_losses'),
    'casino_dice_result_wins': ('dice', 'result_wins'),
    'casino_dice_result_losses': ('dice', 'result_losses'),
    'casino_dice_pokers': ('dice', 'pokers'),
    'casino_dice_exact_poker_losses': ('dice', 'exact_poker_losses'),
    'casino_dice_hands': ('dice', 'hands'),
    'casino_blackjack_wins': ('blackjack', 'wins'),
    'casino_blackjack_losses': ('blackjack', 'losses'),
    'casino_blackjack_win_streak': ('blackjack', 'best_win_streak'),
    'casino_blackjack_lose_streak': ('blackjack', 'best_lose_streak'),
    'casino_blackjack_naturals': ('blackjack', 'naturals'),
    'casino_blackjack_double_wins': ('blackjack', 'double_wins'),
    'casino_blackjack_max_bet_wins': ('blackjack', 'max_bet_wins'),
    'casino_poker_house_wins': ('poker', 'house_wins'),
    'casino_poker_house_losses': ('poker', 'house_losses'),
    'casino_poker_result_wins': ('poker', 'result_wins'),
    'casino_poker_result_losses': ('poker', 'result_losses'),
    'casino_poker_exact_four_losses': ('poker', 'exact_four_losses'),
    'casino_poker_fours': ('poker', 'fours'),
    'casino_poker_hands': ('poker', 'hands'),
}


# Every way to play. A new game or betting mode belongs here, so that "win at every
# casino mode" and "lose at every casino mode" ask for it too.
MODES = (('coin', 'wins'), ('dice', 'house_wins'), ('dice', 'result_wins'),
         ('poker', 'house_wins'), ('poker', 'result_wins'), ('blackjack', 'wins'))


def casino_metric(casino, name, config=DEFAULT_CONFIG):
    """Achievement counters, derived from the stored casino."""
    if name == 'casino_looks_unlocked':
        return len(_unlocked(saved_casino({'casino': casino}), config))
    casino = casino if isinstance(casino, dict) else {}
    if name == 'casino_points_won':
        return casino.get('won_total', 0)
    if name == 'casino_points_lost':
        return casino.get('lost_total', 0)
    if name == 'casino_modes_won':
        return sum(1 for game, key in MODES if (casino.get(game) or {}).get(key, 0) > 0)
    if name == 'casino_modes_lost':
        return sum(1 for game, key in MODES if (casino.get(game) or {}).get(key.replace('wins', 'losses'), 0) > 0)
    game, key = METRICS[name]
    value = (casino.get(game) or {}).get(key, 0)
    return len(value) if isinstance(value, list) else value


# ---- routes ----------------------------------------------------------------
def register_casino_routes(app, socketio, deps):
    colusers = deps['colusers']
    colsettings = deps['colsettings']
    get_session_user = deps['get_session_user']
    get_admin_user = deps['get_admin_user']
    require_login = deps['require_login']
    announce_config = deps['announce_config']
    emit_points_changed = deps['emit_points_changed']
    record_point_transaction = deps['record_point_transaction']
    queue_achievement_check = deps.get('queue_achievement_check') or (lambda user_id: None)
    rng = deps.get('rng') or random.SystemRandom()

    def no_store(payload, status=200):
        return jsonify(payload), status, {'Cache-Control': 'private, no-store'}

    def announce(user, game, finished):
        """Tell open pages about the new balance, but not before the result is on screen."""
        def run():
            if socketio is not None and finished:
                socketio.sleep(REVEAL_SECONDS[game])
            emit_points_changed(socketio, user)
            if finished:
                queue_achievement_check(user['_id'])
        if socketio is None:
            run()
        else:
            socketio.start_background_task(run)

    @app.route('/casino/state', methods=['GET'])
    @require_login
    def casino_state():
        user = get_session_user()
        if not user:
            return no_store({'message': 'Login required'}, 401)
        return no_store(public_state(user, saved_casino(user), load_config(colsettings)))

    @app.route('/casino/action', methods=['POST'])
    @require_login
    def casino_action():
        data = request.get_json(silent=True)
        request_id = data.get('request_id') if isinstance(data, dict) else None
        if not isinstance(request_id, str) or not 8 <= len(request_id) <= 80:
            return no_store({'message': 'A request_id is required'}, 400)
        config = load_config(colsettings)
        for _attempt in range(6):
            user = get_session_user()
            if not user:
                return no_store({'message': 'Login required'}, 401)
            raw = user.get('casino')
            casino = saved_casino(user)
            if request_id in casino['recent_requests']:
                return no_store(public_state(user, casino, config))
            try:
                changed, needed, points, finished = apply_action(casino, config, data, rng)
            except CasinoError as error:
                return no_store({'message': str(error)}, error.status)
            if needed:
                if user.get('pending_point_operation'):
                    return no_store({'message': 'A previous point action is still being processed.'}, 409)
                if user.get('points', 0) < needed:
                    return no_store({'message': 'Not enough points'}, 402)
            changed['recent_requests'] = (changed['recent_requests'] + [request_id])[-RECENT_REQUESTS:]
            changed['version'] = casino['version'] + 1
            query = {'_id': user['_id']}
            if raw is None:
                query['casino'] = {'$exists': False}
            else:
                query['casino.version'] = casino['version']
            if needed:
                query['points'] = {'$gte': needed}
                query['$or'] = [{'pending_point_operation': {'$exists': False}}, {'pending_point_operation': None}]
            update = {'$set': {'casino': changed}}
            if points:
                update['$inc'] = {'points': points}
            updated = colusers.find_one_and_update(query, update, return_document=ReturnDocument.AFTER)
            if not updated:
                continue
            if points:
                try:
                    record_point_transaction(updated['_id'], request_id, f"casino_{data['game']}", points,
                                             updated.get('points', 0), action=data['action'])
                except Exception:
                    logger.exception('Could not record casino point transaction')
            if points or finished:
                announce(updated, data['game'], finished)
            return no_store(public_state(updated, changed, config))
        return no_store({'message': 'The casino is busy. Try again.'}, 409)

    @app.route('/admin/casino', methods=['GET', 'PUT'])
    @require_login
    def admin_casino():
        if not get_admin_user('admin_console'):
            return no_store({'message': 'Admin login required'}, 403)
        config = load_config(colsettings)
        if request.method == 'PUT':
            submitted = request.get_json(silent=True)
            try:
                if not isinstance(submitted, dict):
                    raise ValueError('Casino settings must be an object')
                previous, config = config, validate_config({**config, **submitted})
            except ValueError as error:
                return no_store({'message': str(error)}, 400)
            colsettings.update_one(
                {'_id': CONFIG_ID},
                {'$set': {**config, 'updated_at': datetime.now(timezone.utc)}},
                upsert=True,
            )
            if config != previous:
                announce_config('casino')
        return no_store({'config': config})
