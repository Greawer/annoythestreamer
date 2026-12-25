import random
import sys
import unittest
from pathlib import Path

from bson import ObjectId
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import casino

CONFIG = dict(casino.DEFAULT_CONFIG)


class Fixed:
    """Random source with scripted answers."""
    def __init__(self, *answers):
        self.answers = list(answers)

    def _next(self, *_args):
        return self.answers.pop(0)
    choice = randint = sample = _next


class Table:
    def __init__(self, **config):
        self.config, self.state = {**CONFIG, **config}, casino.new_casino()

    def do(self, game, action, *answers, rng=None, **data):
        self.state, needed, points, finished = casino.apply_action(
            self.state, self.config, {'game': game, 'action': action, **data}, rng or Fixed(*answers))
        self.needed, self.finished = needed, finished
        return points

    def flip(self, won, bet):
        return self.do('coin', 'flip', 'heads' if won else 'tails', side='heads', bet=bet)

    def public(self, game):
        return casino.public_state({'points': 0}, self.state, self.config)[game]


class RuleCase(unittest.TestCase):
    def refused(self, table, game, action, **data):
        before = casino.copy_state(table.state)
        with self.assertRaises(casino.CasinoError):
            table.do(game, action, rng=random.Random(1), **data)
        self.assertEqual(table.state, before)


class CoinTests(RuleCase):
    def test_win_and_loss(self):
        table = Table()
        self.assertEqual(table.flip(True, 1000), 1000)
        self.assertEqual((table.needed, table.finished), (1000, True))
        self.assertEqual(table.flip(False, 1000), -1000)
        self.assertEqual(table.public('coin')['last'],
                         {'side': 'heads', 'result': 'tails', 'won': False, 'bet': 1000, 'paid': 0})

    def test_bet_levels(self):
        table = Table()
        level = lambda: (table.public('coin')['bet'], table.public('coin')['ceiling'])
        self.assertEqual(level(), (1000, 1000))
        self.refused(table, 'coin', 'flip', side='heads', bet=10000)
        self.refused(table, 'coin', 'flip', side='heads', bet=100)
        table.flip(True, 1000)
        self.assertEqual(level(), (1000, 10000))
        table.flip(True, 10000)
        self.assertEqual(level(), (10000, 100000))
        self.refused(table, 'coin', 'flip', side='heads', bet=1000000)
        table.flip(False, 100000)
        self.assertEqual(level(), (10000, 10000))
        table.flip(True, 1000)  # going down is always possible, and a win there counts from there
        self.assertEqual(level(), (1000, 10000))
        table.flip(False, 1000)
        self.assertEqual(level(), (1000, 1000))

    def test_the_highest_bet(self):
        table = Table()
        for bet in (1000, 10000, 100000, 100000):
            table.flip(True, bet)
        self.assertEqual((table.public('coin')['bet'], table.public('coin')['ceiling']), (100000, 100000))
        self.refused(table, 'coin', 'flip', side='heads', bet=1000000)
        table.config['coin_max_bet'] = 5000  # a lower limit applies at once
        self.assertEqual((table.public('coin')['bet'], table.public('coin')['ceiling']), (5000, 5000))
        self.refused(table, 'coin', 'flip', side='heads', bet=10000)

    def test_a_raised_starting_bet_applies_at_once(self):
        table = Table()
        table.flip(True, 1000)
        table.config['coin_start_bet'] = 50000
        self.assertEqual((table.public('coin')['bet'], table.public('coin')['ceiling']), (50000, 50000))

    def test_bad_input(self):
        table = Table()
        for data in ({'side': 'edge', 'bet': 1000}, {'side': ['heads'], 'bet': 1000}, {'side': 'heads'},
                     {'side': 'heads', 'bet': True}, {'side': 'heads', 'bet': 1000.0}, {'side': 'heads', 'bet': '1000'}):
            self.refused(table, 'coin', 'flip', **data)
        self.refused(table, 'coin', 'roll')
        self.refused(table, ['coin'], 'flip')
        self.refused(table, 'coin', None)

    def test_streaks_and_gold_coin(self):
        table = Table(coin_gold_wins=3)
        self.refused(table, 'looks', 'choose', kind='coin', look='gold')
        for won in (True, True, False, False, False, True):
            table.flip(won, 1000)
        own = table.state['coin']
        self.assertEqual((own['best_win_streak'], own['best_lose_streak'], own['wins']), (2, 3, 3))
        table.config['coin_gold_wins'] = 99  # stays unlocked
        table.do('looks', 'choose', kind='coin', look='gold')
        self.assertEqual(table.public('look')['coin'], 'gold')
        self.refused(table, 'looks', 'choose', kind='coin', look='platinum')

    def test_the_coin_is_fair(self):
        table, rng = Table(), random.Random(3)
        for _ in range(4000):
            table.do('coin', 'flip', rng=rng, side='tails', bet=1000)
        self.assertAlmostEqual(table.state['coin']['wins'] / 4000, .5, delta=.03)

    def test_a_closed_game_refuses_new_rounds_only(self):
        table = Table(coin_enabled=0, dice_enabled=0)
        self.refused(table, 'coin', 'flip', side='heads', bet=1000)
        self.refused(table, 'dice', 'roll', mode='house', bet=1000)
        table.config['dice_enabled'] = 1
        table.do('dice', 'roll', rng=random.Random(1), mode='house', bet=1000)
        table.config['dice_enabled'] = 0
        table.do('dice', 'stand')
        self.assertTrue(table.finished)


class DiceTests(RuleCase):
    def test_hand_order(self):
        hands = [(1, 2, 3, 4, 6), (1, 3, 4, 5, 6), (1, 1, 2, 3, 4), (6, 6, 1, 2, 3), (1, 1, 2, 2, 3), (6, 6, 1, 1, 2),
                 (1, 1, 1, 2, 3), (1, 1, 1, 6, 6), (2, 2, 2, 1, 1), (1, 2, 3, 4, 5), (2, 3, 4, 5, 6), (1, 1, 1, 1, 2),
                 (1, 1, 1, 1, 1), (6, 6, 6, 6, 6)]
        ranks = [casino.rank_dice(hand) for hand in hands]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(len(set(ranks)), len(ranks))

    def test_targets_are_exact(self):
        for dice, target, expected in (
                ((3, 3, 1, 2, 5), 'pair', True), ((3, 3, 3, 2, 5), 'pair', False), ((3, 3, 1, 2, 5), 'pair:3', True),
                ((3, 3, 1, 2, 5), 'pair:2', False), ((2, 5, 2, 5, 1), 'two_pairs:5-2', True),
                ((5, 5, 5, 6, 6), 'full_house:6-5', True), ((6, 6, 5, 6, 5), 'full_house:6-5', True),
                ((5, 5, 5, 6, 6), 'three', False), ((5, 4, 3, 2, 1), 'straight:low', True),
                ((5, 4, 3, 2, 1), 'straight:high', False), ((4, 4, 4, 4, 4), 'four:4', False),
                ((4, 4, 4, 4, 4), 'poker:4', True), ((1, 2, 3, 4, 6), 'bust', True),
                ((6, 1, 3, 2, 4), 'bust:5', True), ((6, 1, 3, 2, 4), 'bust:4', False), ((1, 2, 3, 4, 5), 'bust:5', False),
                ((1, 3, 4, 5, 6), 'bust:2', True), ((1, 1, 3, 4, 6), 'bust:2', False)):
            self.assertEqual(casino.matches(dice, target), expected, (dice, target))

    def test_known_chances(self):
        for target, percent in (('bust', 38.32), ('pair', 91.62), ('two_pairs', 68.30), ('three', 62.04),
                                ('full_house', 36.29), ('straight', 26.11), ('four', 27.59), ('poker', 4.60),
                                ('pair:2', 43.45), ('two_pairs:5-2', 22.66), ('three:3', 27.89), ('four:6', 9.85),
                                ('full_house:6-5', 11.18), ('straight:high', 19.68), ('poker:3', 1.33),
                                ('bust:2', 19.68), ('bust:5', 19.68)):
            self.assertAlmostEqual(casino.chance_of(target) * 100, percent, places=2, msg=target)
        self.assertEqual(casino.target_payout('poker:3', CONFIG), 75.35)
        self.assertEqual(casino.target_payout('full_house', {**CONFIG, 'dice_return_percent': 95}), 2.62)
        self.assertEqual(len(casino.TARGETS), 8 + 24 + 30 + 2 + 4)

    def test_house_rule(self):
        for dice, kept in (((2, 2, 5, 5, 6), (2, 2, 5, 5)), ((3, 3, 3, 5, 5), (3, 3, 3, 5, 5)), ((4, 4, 4, 4, 1), (4,) * 4),
                           ((1, 2, 3, 4, 6), (1, 2, 3, 4)), ((1, 3, 4, 5, 6), (3, 4, 5, 6)), ((1, 2, 4, 5, 6), (6,)),
                           ((1, 2, 3, 4, 5), (1, 2, 3, 4, 5)), ((6, 1, 6, 2, 3), (6, 6))):
            self.assertEqual(casino.house_keeps(dice), kept, dice)

    def start(self, table, dice, house=(1, 1, 2, 2, 3), **data):
        table.do('dice', 'roll', rng=random.Random(1), **{'mode': 'house', 'bet': 1000, **data})
        table.state['dice']['round'].update(dice=list(dice))
        if table.state['dice']['round']['house']:
            table.state['dice']['round']['house'] = list(house)

    def test_against_the_house(self):
        for dice, points, outcome in (((6, 6, 6, 1, 2), 2000, 'win'), ((6, 6, 1, 2, 3), 0, 'lose'), ((1, 1, 2, 2, 3), 1000, 'tie')):
            table = Table()
            self.start(table, dice)
            self.assertEqual(table.do('dice', 'stand'), points)
            self.assertEqual(table.public('dice')['round']['outcome'], outcome)
            own = table.state['dice']
            self.assertEqual((own['house_wins'], own['house_losses']), (int(outcome == 'win'), int(outcome == 'lose')))

    def test_the_house_stays_hidden_until_the_end(self):
        table = Table()
        self.start(table, (1, 2, 3, 4, 6))
        for seen in range(2):
            shown = table.public('dice')['round']
            self.assertEqual((shown['house'], shown['house_hand'], len(shown['house_rerolled'])), (None, None, seen))
            table.do('dice', 'reroll', 6, dice=[0])
        self.assertTrue(table.finished)
        shown = table.public('dice')['round']
        self.assertEqual((len(shown['house']), len(shown['house_rerolled'])), (5, 2))

    def test_rerolls(self):
        table = Table()
        self.refused(table, 'dice', 'reroll', dice=[0])
        self.refused(table, 'dice', 'stand')
        self.start(table, (6, 6, 1, 2, 3))
        self.refused(table, 'dice', 'roll', mode='house', bet=1000)
        for bad in (None, [], [0, 0], [5], [-1], [True], ['0'], [[0]], 3):
            self.refused(table, 'dice', 'reroll', dice=bad)
        self.assertEqual(table.do('dice', 'reroll', 6, 5, dice=[2, 4]), 0)
        self.assertEqual(table.state['dice']['round']['dice'], [6, 6, 6, 2, 5])
        self.assertEqual(table.do('dice', 'reroll', 6, 6, dice=[3, 4]), 2000)
        self.assertEqual((table.state['dice']['pokers'], table.state['dice']['hands']), (1, ['poker']))
        self.refused(table, 'dice', 'reroll', dice=[0])

    def test_bet_on_a_result(self):
        table = Table()
        self.start(table, (5, 5, 5, 6, 6), mode='result', target='full_house:6-5')
        self.assertEqual(table.needed, 1000)
        table.config['dice_return_percent'] = 1  # a running round keeps its payout
        self.assertEqual(table.do('dice', 'stand'), 8940)
        self.start(table, (5, 5, 5, 6, 6), mode='result', target='three')
        self.assertEqual(table.do('dice', 'stand'), 0)
        own = table.state['dice']
        self.assertEqual((own['result_wins'], own['result_losses'], own['house_wins'], own['hands']), (1, 1, 0, ['full_house']))
        for bad in (None, 'pair:7', 'pair:', 'bust:1', 'bust:6', 'two_pairs:2-5', 'two_pairs:5-5', ['pair']):
            self.refused(table, 'dice', 'roll', mode='result', target=bad)

    def test_only_the_offered_bets(self):
        table = Table()
        for bet in (1, 5000, True, '1000', None, [1000]):
            self.refused(table, 'dice', 'roll', mode='house', bet=bet)
        self.refused(table, 'dice', 'roll', bet=1000)

    def test_playing_like_the_house_is_about_even(self):
        rng, score = random.Random(5), 0
        for _ in range(6000):
            mine, theirs = (casino.rank_dice(casino.play_house(rng)[0]) for _ in range(2))
            score += (mine > theirs) - (mine < theirs)
        self.assertAlmostEqual(score / 6000, 0, delta=.05)


def cards(text):
    """'KH 10S' -> ['king-hearts', '10-spades']"""
    ranks = {'A': 'ace', 'J': 'jack', 'Q': 'queen', 'K': 'king'}
    suits = {'C': 'clubs', 'D': 'diamonds', 'H': 'hearts', 'S': 'spades'}
    return [f'{ranks.get(card[:-1], card[:-1])}-{suits[card[-1]]}' for card in text.split()]


class PokerTests(RuleCase):
    LADDER = ('2C 3D 4H 5S 7C', '2C 3D 4H 6S AC', '2C 2D 3H 4S 5C', '2C 2D 3H 4S 6C', 'AC AD 2H 3S 4C', '3C 3D 2H 2S 4C',
              'AC AD 2H 2S 3C', '2C 2D 2H 3S 4C', 'AC 2D 3H 4S 5C', '2C 3D 4H 5S 6C', '10C JD QH KS AC', '2C 3C 4C 5C 7C',
              '2C 2D 2H 3S 3C', '3C 3D 3H 2S 2C', '2C 2D 2H 2S 3C', 'AH 2H 3H 4H 5H', '9H 10H JH QH KH', '10H JH QH KH AH')

    def deal(self, table, hand, house='2C 3D 4H 5S 7C', **data):
        points = table.do('poker', 'deal', rng=random.Random(1), **{'mode': 'house', 'bet': 1000, **data})
        turn = table.state['poker']['round']
        turn['cards'] = cards(hand)
        if turn['house']:
            turn['house'] = cards(house)
        return points

    def test_hand_order(self):
        ranks = [casino.rank_cards(cards(hand)) for hand in self.LADDER]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(len(set(ranks)), len(ranks))
        self.assertEqual({rank[0] for rank in ranks}, set(range(10)))
        self.assertEqual(casino.rank_cards(cards('2C 3C 4C 5C 7C')), casino.rank_cards(cards('2D 3D 4D 5D 7D')))
        self.assertEqual(casino.rank_cards(cards('QC KD AH 2S 3C'))[0], casino.HIGH_CARD)

    def test_targets(self):
        for hand, target, expected in (
                ('KH KD 2C 3S 4H', 'pair', True), ('KH KD 2C 3S 4H', 'pair:king', True), ('KH KD 2C 3S 4H', 'pair:2', False),
                ('KH KD KC 3S 4H', 'pair', False), ('AH AD 9C 9S 4H', 'two_pairs:9-ace', True), ('4H 4D KC KS KH', 'full_house:4-king', True),
                ('4H 4D 4C KS KH', 'full_house:4-king', True), ('4H 4D 4C KS KH', 'three', False), ('AH 2D 3C 4S 5H', 'straight:5', True),
                ('AH 2D 3C 4S 5H', 'straight:ace', False), ('AH 2H 3H 4H 5H', 'straight', False), ('2H 5H 7H 9H KH', 'flush:hearts', True),
                ('2H 5H 7H 9H KH', 'flush:clubs', False), ('2H 5H 7H 9H KH', 'straight_flush', False), ('AH 2H 3H 4H 5H', 'flush', True),
                ('10H JH QH KH AH', 'flush:hearts', True), ('10H JH QH KH AH', 'straight_flush', True),
                ('10H JH QH KH AH', 'royal_flush:hearts', True), ('9H 10H JH QH KH', 'royal_flush', False),
                ('7H 7D 7C 7S 2H', 'four:7', True), ('2C 3D 4H 5S 7C', 'high_card', True), ('2C 3D 4H 5S 7C', 'high_card:7', True),
                ('2C 3D 4H 5S AC', 'high_card:ace', False), ('2C 3D 4H 6S AC', 'high_card:ace', True), ('2C 3D 4H 6S AC', 'high_card:6', False),
                ('AH AD 9C 7S 4H', 'high_card:ace', False), ('2C 9D QH 6S KC', 'high_card:king', True), ('2C 9D QH 6S KC', 'high_card:queen', False)):
            self.assertEqual(casino.card_matches(cards(hand), target), expected, (hand, target))
        self.assertEqual(len(casino.CARD_TARGETS), 10 + 39 + 2 * 78 + 10 + 12 + 8)

    def test_rare_flushes_can_only_be_bet_on_when_turned_on(self):
        table = Table()
        hands = lambda: [row['hand'] for row in table.public('poker')['results']]
        self.assertEqual(hands(), list(casino.CARD_HANDS[:8]))
        for target in ('straight_flush', 'royal_flush', 'royal_flush:hearts'):
            self.refused(table, 'poker', 'deal', mode='result', target=target)
        table.config['poker_rare_flushes_enabled'] = 1
        self.assertEqual(hands(), list(casino.CARD_HANDS))
        self.deal(table, '10H JH QH KH AH', mode='result', target='royal_flush')
        table.config['poker_rare_flushes_enabled'] = 0  # a running round is finished as it started
        paid = casino.times(1000, casino.card_payout('royal_flush', CONFIG))
        self.assertGreater(paid, 3_000_000)
        self.assertEqual(table.do('poker', 'stand'), paid)
        self.assertEqual(table.state['poker']['hands'], ['flush'])

    def test_chances_fit_together(self):
        chances = casino.CARD_CHANCES
        for hand in casino.CARD_HANDS:
            self.assertLess(chances.get(f'{hand}:', 0), chances[hand])
        self.assertGreater(chances['flush'], chances['straight_flush'])
        self.assertGreater(chances['straight_flush'], chances['royal_flush'])
        for target in casino.CARD_TARGETS:
            self.assertGreater(casino.card_payout(target, CONFIG), 1)

    def test_a_chosen_high_card_has_its_own_payout(self):
        table = Table()
        row = table.public('poker')['results'][0]
        self.assertEqual((row['hand'], list(row['values'])), ('high_card', list(casino.HIGH_CARDS)))
        chances = [row['values'][value]['chance'] for value in casino.HIGH_CARDS]
        self.assertEqual(chances, sorted(chances))
        self.assertLess(chances[-1], row['chance'])
        self.deal(table, '2C 9D QH 6S KC', mode='result', target='high_card:king')
        paid = casino.times(1000, row['values']['king']['payout'])
        self.assertEqual(table.do('poker', 'stand'), paid)
        for target in ('high_card:6', 'high_card:2', 'high_card:'):
            self.refused(table, 'poker', 'deal', mode='result', target=target)

    def test_against_the_house(self):
        for hand, points, outcome in (('2S 2D 3H 4S 5C', 2000, 'win'), ('2S 3C 4D 5H 6C', 2000, 'win'), ('2H 3S 4C 5D 7H', 1000, 'tie')):
            table = Table()
            self.assertEqual(self.deal(table, hand), -1000)
            self.assertEqual(table.do('poker', 'stand'), points)
            self.assertEqual(table.public('poker')['round']['outcome'], outcome)
        table = Table()
        self.deal(table, '2C 2D 3H 4S 5C', house='AC AD 3S 4D 5H')
        self.assertEqual((table.do('poker', 'stand'), table.state['poker']['house_losses']), (0, 1))

    def test_nothing_hidden_is_sent(self):
        table = Table()
        table.do('poker', 'deal', rng=random.Random(3), mode='house', bet=1000)
        turn = table.state['poker']['round']
        text = str(casino.public_state({}, table.state, table.config))
        for card in turn['house'] + turn['next']:
            self.assertNotIn(card, text)
        self.assertEqual((table.public('poker')['round']['house_swapped'], len(turn['next'])), ([], 10))

    def test_swaps_never_repeat_a_card(self):
        for seed in range(300):
            table, rng, seen = Table(), random.Random(seed), []
            table.do('poker', 'deal', rng=rng, mode='house', bet=1000)
            seen += table.state['poker']['round']['cards']
            for _ in range(2):
                table.do('poker', 'swap', rng=rng, cards=[4, 0, 1, 2, 3])
                seen += table.state['poker']['round']['cards']
            self.assertTrue(table.finished)
            seen += table.state['poker']['round']['house']
            self.assertEqual(len(set(seen)), 20)

    def test_swap_rules(self):
        table = Table()
        self.refused(table, 'poker', 'swap', cards=[0])
        self.refused(table, 'poker', 'stand')
        self.deal(table, '7H 7D 7C 2S 3H')
        self.refused(table, 'poker', 'deal', mode='house', bet=1000)
        for bad in (None, [], [0, 0], [5], [-1], [True], ['0'], 3):
            self.refused(table, 'poker', 'swap', cards=bad)
        table.state['poker']['round']['next'] = cards('KS 7S') + cards('2H 3D')
        table.do('poker', 'swap', cards=[3])
        self.assertEqual(table.state['poker']['round']['cards'], cards('7H 7D 7C KS 3H'))
        self.assertEqual(table.do('poker', 'swap', cards=[4]), 2000)
        self.assertEqual((table.state['poker']['fours'], table.state['poker']['hands']), (1, ['four']))

    def test_only_the_offered_bets(self):
        table = Table()
        for bet in (1, 5000, True, '1000', None):
            self.refused(table, 'poker', 'deal', mode='house', bet=bet)
        for target in (None, 'pair:1', 'pair:', 'high_card:6', 'two_pairs:king-4', 'full_house:4-4', 'straight:4', 'flush:red', ['pair']):
            self.refused(table, 'poker', 'deal', mode='result', target=target)

    def test_house_rule(self):
        for hand, kept in (('KH KD 2C 3S 4H', 'KH KD'), ('KH KD 2C 2S 4H', 'KH KD 2C 2S'), ('2H 5H 7H 9H 9C', '2H 5H 7H 9H'),
                           ('4H 5D 6C 7S KH', '4H 5D 6C 7S'), ('2H 5D 9C JS KH', 'KH'), ('AH 2D 3C 4S 5H', 'AH 2D 3C 4S 5H'),
                           ('7H 7D 7C 7S 2H', '7H 7D 7C 7S')):
            self.assertEqual(casino.house_keeps_cards(cards(hand)), cards(kept), hand)

    def test_a_casino_saved_before_poker(self):
        old = casino.new_casino()
        old['coin']['wins'] = 7
        del old['poker']
        state = casino.saved_casino({'casino': old})
        self.assertEqual((state['coin']['wins'], state['poker']), (7, casino.new_casino()['poker']))
        self.assertEqual(casino.casino_metric(old, 'casino_poker_hands'), 0)


class BlackjackTests(RuleCase):
    def deal(self, player, dealer, bet=1000, **config):
        table = Table(**config)
        table.points = table.do('blackjack', 'deal', [player[0], dealer[0], player[1], dealer[1]], bet=bet)
        return table

    def test_values(self):
        for cards, value in ((('ace-spades', 'king-hearts'), 21), (('ace-spades', 'ace-hearts'), 12),
                             (('ace-spades', '9-hearts', '5-clubs'), 15), (('10-spades', 'queen-hearts', '2-clubs'), 22)):
            self.assertEqual(casino.hand_value(cards), value)
        self.assertEqual(len(set(casino.DECK)), 52)

    def test_naturals_end_the_hand(self):
        good, ten = ('ace-spades', 'king-spades'), ('10-hearts', '9-hearts')
        self.assertEqual(self.deal(good, ten).points, 1500)
        self.assertEqual(self.deal(ten, good).points, -1000)
        tied = self.deal(good, ('ace-hearts', 'king-hearts'))
        self.assertEqual((tied.points, tied.finished, tied.state['blackjack']['wins']), (0, True, 0))

    def test_the_dealer_card_stays_hidden(self):
        table = self.deal(('10-spades', '8-spades'), ('10-hearts', '7-hearts'))
        shown = table.public('blackjack')['round']
        self.assertEqual((shown['dealer'], shown['dealer_value']), (['10-hearts'], 10))
        self.assertNotIn('7-hearts', str(casino.public_state({}, table.state, table.config)))
        self.assertEqual(table.do('blackjack', 'stand'), 2000)
        self.assertEqual(table.public('blackjack')['round']['dealer'], ['10-hearts', '7-hearts'])

    def test_hit_bust_and_automatic_stand(self):
        table = self.deal(('10-spades', '6-spades'), ('10-hearts', '7-hearts'))
        self.assertEqual(table.do('blackjack', 'hit', '2-clubs'), 0)
        self.assertFalse(table.finished)
        self.assertFalse(table.public('blackjack')['round']['can_double'])
        self.refused(table, 'blackjack', 'double')
        self.assertEqual(table.do('blackjack', 'hit', 'king-clubs'), 0)
        self.assertEqual((table.finished, table.public('blackjack')['round']['outcome']), (True, 'lose'))
        self.assertEqual(len(table.state['blackjack']['round']['dealer']), 2)
        table = self.deal(('10-spades', '6-spades'), ('10-hearts', '7-hearts'))
        self.assertEqual(table.do('blackjack', 'hit', '5-clubs'), 2000)

    def test_dealer_draws_to_17(self):
        table = self.deal(('10-spades', '8-spades'), ('10-hearts', '2-hearts'))
        self.assertEqual(table.do('blackjack', 'stand', '4-clubs', '9-clubs'), 2000)
        table = self.deal(('10-spades', '7-spades'), ('ace-hearts', '6-hearts'))
        self.assertEqual(table.do('blackjack', 'stand'), 1000)
        self.assertEqual(table.public('blackjack')['round']['outcome'], 'tie')

    def test_double(self):
        table = self.deal(('6-spades', '5-spades'), ('10-hearts', '7-hearts'))
        self.assertEqual(table.do('blackjack', 'double', 'king-clubs'), 3000)
        self.assertEqual((table.needed, table.public('blackjack')['round']['paid']), (1000, 4000))
        self.assertEqual(table.public('blackjack')['ceiling'], 10000)
        self.refused(self.deal(('6-spades', '5-spades'), ('10-hearts', '7-hearts'), blackjack_double_enabled=0),
                     'blackjack', 'double')

    def test_ties_keep_bet_and_streaks(self):
        table = self.deal(('10-spades', '7-spades'), ('10-hearts', '7-hearts'))
        table.state['blackjack'].update(win_streak=2, ceiling=10000)
        table.do('blackjack', 'stand')
        own = table.state['blackjack']
        self.assertEqual((own['win_streak'], own['ceiling'], own['wins'], own['losses']), (2, 10000, 0, 0))

    def test_every_drawn_card_is_new(self):
        rng = random.Random(9)
        for _ in range(300):
            table = Table()
            table.do('blackjack', 'deal', rng=rng, bet=1000)
            while not table.finished:
                table.do('blackjack', 'hit', rng=rng)
            hand = table.state['blackjack']['round']
            cards = hand['player'] + hand['dealer']
            self.assertEqual(len(set(cards)), len(cards))


class CombinedTests(RuleCase):
    def test_points_won_ignore_losses_ties_and_stakes(self):
        table = Table()
        won = lambda: casino.casino_metric(table.state, 'casino_points_won')
        table.flip(True, 1000)
        table.flip(False, 10000)
        self.assertEqual(won(), 1000)
        table.do('blackjack', 'deal', ['6-spades', '10-hearts', '5-spades', '7-hearts'], bet=1000)
        table.do('blackjack', 'double', 'king-clubs')
        self.assertEqual(won(), 3000)
        table.do('blackjack', 'deal', ['10-spades', '10-hearts', '7-spades', '7-hearts'], bet=1000)
        table.do('blackjack', 'stand')
        self.assertEqual(won(), 3000)
        table.config['dice_return_percent'] = 50  # a "win" that pays less than its stake is no gain
        table.do('dice', 'roll', 1, 1, 2, 3, 4, mode='result', target='pair')
        table.do('dice', 'stand')
        self.assertEqual((won(), table.state['dice']['result_wins']), (3000, 1))

    def test_every_mode_counts_once(self):
        table = Table()
        counts = []
        for game, key in (*casino.MODES, casino.MODES[0]):
            table.state[game][key] += 1
            counts.append(casino.casino_metric(table.state, 'casino_modes_won'))
        self.assertEqual(counts, [1, 2, 3, 4, 5, 6, 6])
        self.assertEqual(casino.casino_metric(table.state, 'casino_modes_lost'), 0)
        for number, (game, key) in enumerate(casino.MODES, 1):
            table.state[game][key.replace('wins', 'losses')] += 1
            self.assertEqual(casino.casino_metric(table.state, 'casino_modes_lost'), number)

    def test_naturals_are_counted_even_in_a_tie(self):
        table = Table()
        naturals = lambda: casino.casino_metric(table.state, 'casino_blackjack_naturals')
        table.do('blackjack', 'deal', ['10-spades', '9-hearts', '7-spades', '10-hearts'], bet=1000)
        table.do('blackjack', 'stand')
        table.do('blackjack', 'deal', ['10-spades', 'ace-hearts', '7-spades', 'king-hearts'], bet=1000)
        self.assertEqual(naturals(), 0)  # only the dealer had one
        table.do('blackjack', 'deal', ['ace-spades', '9-hearts', 'king-spades', '10-hearts'], bet=1000)
        self.assertEqual(naturals(), 1)
        table.do('blackjack', 'deal', ['ace-spades', 'ace-hearts', 'king-spades', 'king-hearts'], bet=1000)
        self.assertEqual((naturals(), table.public('blackjack')['round']['outcome']), (2, 'tie'))

    def test_only_a_lost_bet_on_four_of_a_chosen_card_counts(self):
        own = casino.new_casino()['poker']
        for target, cards, losses in (
            ('four', '2-spades 4-hearts 6-clubs 8-spades king-hearts', 0), ('pair:king', '2-spades 4-hearts 6-clubs 8-spades king-hearts', 0),
            ('four:king', 'king-spades king-hearts king-clubs king-diamonds 2-hearts', 0), ('four:king', '2-spades 4-hearts 6-clubs 8-spades king-hearts', 1),
        ):
            own['round'] = {'mode': 'result', 'target': target, 'cards': cards.split(), 'bet': 1000, 'payout': 2, 'swaps_left': 0}
            casino._finish_poker(own)
            self.assertEqual(own['exact_four_losses'], losses, target)

    def test_only_a_lost_bet_on_a_poker_of_a_chosen_number_counts(self):
        own = casino.new_casino()['dice']
        for target, dice, losses in (('poker', [1, 1, 2, 3, 4], 0), ('pair:2', [1, 1, 2, 3, 4], 0),
                                     ('poker:6', [6, 6, 6, 6, 6], 0), ('poker:6', [1, 1, 1, 1, 1], 1)):
            own['round'] = {'mode': 'result', 'target': target, 'dice': dice, 'bet': 1000, 'payout': 2, 'rolls_left': 0}
            casino._finish_dice(own)
            self.assertEqual(own['exact_poker_losses'], losses, target)

    def test_wins_at_the_highest_bet(self):
        table = Table()
        wins = lambda game: casino.casino_metric(table.state, f'casino_{game}_max_bet_wins')
        for won, bet, expected in ((True, 1000, 0), (True, 10000, 0), (False, 100000, 0), (True, 10000, 0), (True, 100000, 1)):
            table.flip(won, bet)
            self.assertEqual(wins('coin'), expected)
        table.state['blackjack']['ceiling'] = 100000
        for player, bet, expected in (('7', 100000, 0), ('10', 1000, 0), ('10', 100000, 1)):
            table.state['blackjack']['ceiling'] = 100000
            table.do('blackjack', 'deal', ['10-spades', '9-hearts', f'{player}-spades', '10-hearts'], bet=bet)
            table.do('blackjack', 'stand')
            self.assertEqual(wins('blackjack'), expected)

    def test_wins_after_doubling_and_points_lost(self):
        table = Table()
        have = lambda: tuple(casino.casino_metric(table.state, f'casino_{name}') for name in ('blackjack_double_wins', 'points_won', 'points_lost'))
        deal = lambda: table.do('blackjack', 'deal', ['6-spades', '10-hearts', '5-spades', '7-hearts'], bet=1000)
        deal()
        table.do('blackjack', 'double', '2-clubs')  # 13 against 17
        self.assertEqual(have(), (0, 0, 2000))
        deal()
        table.do('blackjack', 'double', '6-clubs')  # a tie is neither
        self.assertEqual(have(), (0, 0, 2000))
        deal()
        table.do('blackjack', 'double', 'king-clubs')
        self.assertEqual(have(), (1, 2000, 2000))
        deal()
        table.do('blackjack', 'hit', 'king-clubs')
        self.assertEqual(have(), (1, 3000, 2000))
        table.flip(False, 1000)
        self.assertEqual(have(), (1, 3000, 3000))

    def test_a_casino_saved_before_a_counter_existed_still_works(self):
        saved = casino.new_casino()
        del saved['poker']['exact_four_losses'], saved['blackjack']['naturals'], saved['dice']
        del saved['lost_total'], saved['coin']['max_bet_wins']
        saved['poker']['fours'] = 3
        loaded = casino.saved_casino({'casino': saved})
        self.assertEqual((loaded['poker']['exact_four_losses'], loaded['blackjack']['naturals'], loaded['poker']['fours']), (0, 0, 3))
        self.assertEqual(loaded['dice'], casino.new_casino()['dice'])
        self.assertEqual((loaded['lost_total'], loaded['coin']['max_bet_wins']), (0, 0))


class Users:
    def __init__(self, points):
        self.doc, self.interfere = {'_id': ObjectId(), 'points': points}, 0

    def find_one_and_update(self, query, update, **_kwargs):
        if self.interfere:
            self.interfere -= 1
            return None
        stored = self.doc.get('casino')
        if 'casino.version' in query and (stored or {}).get('version') != query['casino.version']:
            return None
        if query.get('casino') == {'$exists': False} and stored is not None:
            return None
        if 'points' in query and self.doc['points'] < query['points']['$gte']:
            return None
        self.doc = {**self.doc, 'casino': update['$set']['casino'],
                    'points': self.doc['points'] + update.get('$inc', {}).get('points', 0)}
        return self.doc


class Settings:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        return self.docs.get(query['_id'])

    def update_one(self, query, update, upsert=False):
        self.docs.setdefault(query['_id'], {}).update(update['$set'])


class InfoTests(unittest.TestCase):
    def test_the_info_panel_gets_the_settings(self):
        config = casino.validate_config({**casino.DEFAULT_CONFIG, 'coin_max_bet': 5000, 'blackjack_double_enabled': 0})
        state = casino.public_state({}, casino.new_casino(), config)
        self.assertEqual((state['coin']['start_bet'], state['coin']['max_bet']), (1000, 5000))
        self.assertEqual((state['blackjack']['max_bet'], state['blackjack']['double_enabled']), (100000, False))
        self.assertIn('results', state['poker'])


class LookTests(RuleCase):
    def have(self, table):
        return {f"{kind}:{look['id']}" for kind, looks in table.public('looks').items() for look in looks if look['unlocked']}

    def test_each_look_has_its_own_rule(self):
        default = {'coin:silver', 'dice:white', 'design:classic', 'color:red'}
        self.assertEqual(self.have(Table()), default)
        for look, game, counter, enough in (
            ('coin:gold', 'coin', 'wins', 25), ('dice:black', 'dice', 'house_wins', 15), ('dice:light', 'dice', 'result_wins', 15),
            ('dice:dark', 'dice', 'lowest_chance', 0.05), ('design:stripes', 'poker', 'house_wins', 15), ('design:grid', 'poker', 'result_wins', 15),
            ('design:snake', 'poker', 'best_house_win_streak', 3), ('design:checkered', 'poker', 'lowest_chance', 0.05),
            ('color:blue', 'blackjack', 'wins', 15), ('color:yellow', 'blackjack', 'best_win_streak', 3),
            ('color:green', 'blackjack', 'double_wins', 3), ('color:black', 'blackjack', 'naturals', 3),
        ):
            table = Table()
            table.state[game][counter] = 0.051 if 'chance' in counter else enough - 1
            self.assertEqual(self.have(table), default, look)
            table.state[game][counter] = enough
            self.assertEqual(self.have(table), default | {look})

    def test_all_of_them_count_for_the_achievement(self):
        table = Table()
        count = lambda: casino.casino_metric(table.state, 'casino_looks_unlocked', table.config)
        self.assertEqual((count(), casino.casino_metric(None, 'casino_looks_unlocked')), (0, 0))
        table.state['coin'].update(wins=25)
        table.state['dice'].update(house_wins=15, result_wins=15, lowest_chance=0.01)
        table.state['poker'].update(house_wins=15, result_wins=15, lowest_chance=0.01, best_house_win_streak=3)
        table.state['blackjack'].update(wins=15, best_win_streak=3, naturals=3, double_wins=2)
        self.assertEqual((count(), casino.LOOKS_TO_UNLOCK), (11, 12))
        table.flip(True, 1000)  # a finished round saves them, so stricter rules later take nothing away
        table.config['coin_gold_wins'] = table.config['dice_black_wins'] = 100
        self.assertEqual(count(), 11)
        table.state['blackjack']['double_wins'] = 3
        self.assertEqual(count(), 12)

    def test_only_unlikely_hands_and_house_streaks(self):
        table = Table()
        dice, poker = table.state['dice'], table.state['poker']
        for target, roll, chance in (('poker', [1] * 5, casino.CHANCES['poker']), ('pair', [1, 1, 2, 3, 4], casino.CHANCES['poker']),
                                     ('poker:2', [1] * 5, casino.CHANCES['poker'])):
            dice['round'] = {'mode': 'result', 'target': target, 'dice': roll, 'bet': 1000, 'payout': 2, 'rolls_left': 0}
            casino._finish_dice(dice)
            self.assertEqual(dice['lowest_chance'], chance)
        low, high = '2-spades 4-hearts 6-clubs 8-spades 9-hearts', 'ace-spades ace-hearts 6-diamonds 8-clubs 9-clubs'
        for mine, house, streak in ((high, low, (1, 1)), (high, low, (2, 2)), (low, low, (2, 2)), (low, high, (0, 2)), (high, low, (1, 2))):
            poker['round'] = {'mode': 'house', 'target': None, 'cards': mine.split(), 'house': house.split(), 'bet': 1000, 'payout': 2, 'swaps_left': 0}
            casino._finish_poker(poker)
            self.assertEqual((poker['house_win_streak'], poker['best_house_win_streak']), streak)

    def test_looks_saved_before_they_were_in_one_place(self):
        saved = casino.new_casino()
        del saved['looks']
        self.assertEqual(casino.saved_casino({'casino': saved})['looks'], casino.new_casino()['looks'])
        saved['coin'].update(skin='gold', skins=['gold'])
        saved['blackjack'].update(skin='back-2', skins=['back-2'])
        loaded = casino.saved_casino({'casino': saved})
        self.assertEqual((loaded['looks']['coin'], loaded['looks']['color'], loaded['looks']['unlocked']), ('gold', 'red', ['coin:gold']))
        self.assertNotIn('skin', loaded['blackjack'])


class HandTextTests(unittest.TestCase):
    def test_every_dice_hand_says_what_it_is(self):
        for dice, text in (
            ((1, 2, 3, 4, 6), 'Bust: 6 high'), ((6, 6, 1, 2, 3), 'One pair: 6s'), ((4, 4, 3, 3, 1), 'Two pairs: 3s and 4s'),
            ((5, 5, 5, 1, 2), 'Three of a kind: 5s'), ((4, 4, 4, 3, 3), 'Full house: two 3s and three 4s'),
            ((3, 3, 3, 4, 4), 'Full house: three 3s and two 4s'), ((5, 1, 2, 3, 4), 'Straight: 1 to 5'),
            ((2, 3, 4, 5, 6), 'Straight: 2 to 6'), ((2, 2, 2, 2, 6), 'Four of a kind: 2s'), ((6,) * 5, 'Poker: 6s'),
        ):
            self.assertEqual(casino.dice_hand_text(dice), text)
        self.assertEqual(casino.dice_hand_text((6, 6, 5, 2, 1), (6, 6, 4, 2, 1)), 'One pair: 6s, then 5')
        self.assertEqual(casino.dice_hand_text((1, 2, 3, 4, 6), (1, 2, 3, 5, 6)), 'Bust: 6 high, then 4')
        self.assertEqual(casino.dice_hand_text((6, 6, 5, 2, 1), (6, 6, 5, 2, 1)), 'One pair: 6s')

    def text(self, cards, other=None):
        suits = dict(c='clubs', d='diamonds', h='hearts', s='spades')
        ranks = dict(A='ace', J='jack', Q='queen', K='king')
        full = lambda hand: [f'{ranks.get(card[:-1], card[:-1])}-{suits[card[-1]]}' for card in hand.split()]
        return casino.card_hand_text(full(cards), full(other) if other else None)

    def test_every_hand_says_what_it_is(self):
        for cards, text in (
            ('Ah Js 2c 5s 10d', 'High card: Ace'), ('Kh Ks 2c 5s 10d', 'One pair: Kings'),
            ('Kh Ks 4c 4s 10d', 'Two pairs: 4s and Kings'), ('7h 7s 7c 4s 10d', 'Three of a kind: 7s'),
            ('Ah 2s 3c 4s 5d', 'Straight: Ace to 5'), ('10h Js Qc Ks Ad', 'Straight: 10 to Ace'),
            ('Kh 2h 3h 4h 9h', 'Flush: Hearts, King high'), ('4h 4s 4c Ks Kd', 'Full house: three 4s and two Kings'),
            ('Kh Ks Kc 4s 4d', 'Full house: two 4s and three Kings'), ('9h 9s 9c 9d Kd', 'Four of a kind: 9s'),
            ('5h 6h 7h 8h 9h', 'Straight flush: 5 to 9 of Hearts'), ('10s Js Qs Ks As', 'Royal flush: Spades'),
        ):
            self.assertEqual(self.text(cards), text)

    def test_an_equal_hand_also_names_the_card_that_decides(self):
        mine, house = 'Ah Js 2c 5s 10d', '3d 7d 8c Jd Ac'
        self.assertEqual((self.text(mine, house), self.text(house, mine)), ('High card: Ace, then 10', 'High card: Ace, then 8'))
        self.assertEqual(self.text('Kh Ks 2c 5s 10d', 'Kd Kc 2h 5h 9d'), 'One pair: Kings, then 10')
        self.assertEqual(self.text('Kh Ks 4c 4s 10d', 'Kd Kc 4h 4d 9d'), 'Two pairs: 4s and Kings, then 10')
        self.assertEqual(self.text('Kh 2h 3h 4h 9h', 'Kd 2d 3d 4d 8d'), 'Flush: Hearts, King high, then 9')
        # already visible, a different hand, or a real tie
        self.assertEqual(self.text(mine, '3d 7d 8c Jd Kc'), 'High card: Ace')
        self.assertEqual(self.text(mine, 'Kd Kc 2h 5h 9d'), 'High card: Ace')
        self.assertEqual(self.text(mine, 'Ad Jd 2h 5h 10c'), 'High card: Ace')


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.users, self.settings, self.rng = Users(5000), Settings(), Fixed()
        self.admin, self.ledger, self.checks, self.emitted, self.announced = None, [], [], [], []
        app = Flask(__name__)
        casino.register_casino_routes(app, None, {
            'colusers': self.users, 'colsettings': self.settings, 'rng': self.rng,
            'get_session_user': lambda: self.users.doc, 'get_admin_user': lambda permission: self.admin,
            'require_login': lambda route: route,
            'emit_points_changed': lambda socketio, user: self.emitted.append(user['points']),
            'record_point_transaction': lambda *args, **details: self.ledger.append((args[2], args[3], args[4])),
            'queue_achievement_check': self.checks.append, 'announce_config': self.announced.append,
        })
        self.client = app.test_client()

    def act(self, game, action, *answers, rid=None, **data):
        self.rng.answers = list(answers)
        return self.client.post('/casino/action', json={
            'game': game, 'action': action, 'request_id': rid or str(ObjectId()), **data})

    def test_a_flip_moves_points_once(self):
        for _ in range(2):
            response = self.act('coin', 'flip', 'heads', rid='same-request', side='heads', bet=1000)
            self.assertEqual((response.status_code, response.get_json()['points']), (200, 6000))
            self.assertTrue(response.get_json()['coin']['last']['won'])
        self.assertEqual((self.ledger, len(self.checks), self.emitted), ([('casino_coin', 1000, 6000)], 1, [6000]))

    def test_the_whole_bet_has_to_be_there_even_for_a_win(self):
        self.users.doc['points'] = 999
        self.assertEqual(self.act('coin', 'flip', 'heads', side='heads', bet=1000).status_code, 402)
        self.assertEqual((self.users.doc['points'], self.users.doc.get('casino'), self.ledger), (999, None, []))

    def test_doubling_needs_the_points(self):
        self.users.doc['points'] = 1500
        self.act('blackjack', 'deal', ['6-spades', '10-hearts', '5-spades', '7-hearts'], bet=1000)
        self.assertEqual(self.act('blackjack', 'double', 'king-clubs').status_code, 402)
        self.assertEqual((self.users.doc['points'], len(self.users.doc['casino']['blackjack']['round']['player'])), (500, 2))
        self.assertEqual(self.act('blackjack', 'stand').status_code, 200)

    def test_dice_round_across_requests(self):
        self.assertEqual(self.act('dice', 'roll', 1, 1, 2, 3, 6, mode='result', target='pair:1').get_json()['points'], 4000)
        self.assertEqual(self.client.get('/casino/state').get_json()['dice']['round']['dice'], [1, 1, 2, 3, 6])
        self.assertEqual(self.act('dice', 'stand').get_json()['points'], 6300)
        self.assertEqual(self.ledger, [('casino_dice', -1000, 4000), ('casino_dice', 2300, 6300)])
        self.assertEqual(len(self.checks), 1)

    def test_pending_operations_and_competing_tabs(self):
        self.users.doc['pending_point_operation'] = 'x'
        self.assertEqual(self.act("coin", "flip", "heads", side="heads", bet=1000).status_code, 409)
        self.users.doc['pending_point_operation'] = None
        self.users.interfere = 2
        self.assertEqual(self.act('coin', 'flip', 'heads', 'heads', 'tails', side='heads', bet=1000).status_code, 200)
        self.assertEqual(self.users.doc['points'], 4000)
        self.users.interfere = 99
        self.assertEqual(self.act('coin', 'flip', *['heads'] * 6, side='heads', bet=1000).status_code, 409)
        self.assertEqual(self.users.doc['points'], 4000)

    def test_bad_requests(self):
        self.assertEqual(self.client.post('/casino/action', data='x').status_code, 400)
        self.assertEqual(self.client.post('/casino/action', json=[1]).status_code, 400)
        self.assertEqual(self.act('poker', 'deal').status_code, 400)
        self.assertEqual(self.act('looks', 'choose', kind='dice', look='x').status_code, 400)
        self.assertEqual(self.act('looks', 'choose', kind=['dice'], look=None).status_code, 400)

    def test_only_admins_change_settings(self):
        self.assertEqual(self.client.put('/admin/casino', json={'coin_payout': 3}).status_code, 403)
        self.admin = {'_id': 1}
        for bad in ({'coin_payout': 0}, {'coin_down': 0}, {'coin_down': 2}, {'coin_start_bet': 1.5}, {'coin_enabled': 2},
                    {'coin_enabled': True}, {'coin_payout': '2'}, {'coin_payout': 2.005}, {'dice_return_percent': 0}):
            self.assertEqual(self.client.put('/admin/casino', json=bad).status_code, 400, bad)
        self.assertEqual(self.announced, [])
        for _ in range(2):  # saving the same again announces nothing
            response = self.client.put('/admin/casino', json={'coin_payout': 1.95, 'dice_return_percent': 50}).get_json()
        self.assertEqual(self.announced, ['casino'])
        self.assertEqual((response['config']['coin_payout'], response['config']['dice_return_percent']), (1.95, 50))
        self.assertEqual(self.act('coin', 'flip', 'heads', side='heads', bet=1000).get_json()['points'], 5950)

    def test_metrics(self):
        for name in casino.METRICS:
            self.assertEqual(casino.casino_metric(None, name), 0)
            self.assertEqual(casino.casino_metric(casino.new_casino(), name), 0)
        self.act('coin', 'flip', 'heads', side='heads', bet=1000)
        self.act('dice', 'roll', 1, 1, 2, 3, 6, mode='result', target='pair:1')
        self.act('dice', 'stand')
        stored = self.users.doc['casino']
        self.assertEqual([casino.casino_metric(stored, name) for name in (
            'casino_coin_wins', 'casino_coin_win_streak', 'casino_dice_result_wins', 'casino_dice_hands')], [1, 1, 1, 1])


if __name__ == '__main__':
    unittest.main()
