import unittest

from core.parsing import (StableReading, parse_attempt_digits, parse_attempts,
                       parse_expert, parse_players, parse_room, parse_starting)


class OcrRuleTests(unittest.TestCase):
    def test_only_exact_expert_levels(self):
        self.assertEqual(parse_expert('专家 ７'), 7)
        for text in ('专家', '专家8', '专家7开始', '噩梦', '专家70'):
            self.assertIsNone(parse_expert(text))

    def test_full_capacity_is_required(self):
        for n in range(1, 7):
            self.assertEqual(parse_players(f'{n}/6'), n)
        for text in ('5/12', '3/3', '5', '55/6', '5/60', '5/6人', 'O/6'):
            self.assertIsNone(parse_players(text))

    def test_attempts_label_and_whole_value_required(self):
        self.assertEqual(parse_attempts('挑战次数：０'), 0)
        self.assertEqual(parse_attempts('挑战次数: 100'), 100)
        for text in ('剩余次数:0', '挑战次数:O', '挑战次数:001',
                     '挑战次数:101', '挑战次数:0次', '次数:0'):
            self.assertIsNone(parse_attempts(text))

    def test_digit_only_read_requires_verified_label_and_state(self):
        valid = dict(label_verified=True, level_selected=True, expert_selected=True)
        self.assertEqual(parse_attempt_digits(' 0 ', **valid), 0)
        self.assertEqual(parse_attempt_digits('100', **valid), 100)
        for text in ('O', '001', '101', '0次', ''):
            self.assertIsNone(parse_attempt_digits(text, **valid))
        for key in valid:
            flags = dict(valid)
            flags[key] = None
            self.assertIsNone(parse_attempt_digits('0', **flags))

    def test_unknown_lock_or_status_never_qualifies(self):
        from core.model import Level
        level = Level(0, 1)
        self.assertTrue(parse_room('专家7', '5/6', False, '刚开始', (1, 2), level).eligible())
        self.assertFalse(parse_room('专家7', '5/6', None, '刚开始', (1, 2), level).eligible())
        self.assertFalse(parse_room('专家7', '5/6', False, '等待中', (1, 2), level).eligible())
        # A room whose level is unknown cannot be told apart from a room of a
        # neighbouring level, so it is never used.
        self.assertFalse(parse_room('专家7', '5/6', False, '刚开始', (1, 2)).eligible())
        self.assertIsNone(parse_starting('刚开始游戏'))

    def test_reading_consensus_resets_on_context_or_uncertainty(self):
        reading = StableReading()
        self.assertIsNone(reading.update(0, ('工业区01', 1)))
        self.assertEqual(reading.update(0, ('工业区01', 1)), 0)
        self.assertIsNone(reading.update(0, ('工业区02', 1)))
        self.assertIsNone(reading.update(None, ('工业区02', 1)))
        self.assertIsNone(reading.update(0, ('工业区02', 1)))
        self.assertEqual(reading.update(0, ('工业区02', 1)), 0)


if __name__ == '__main__':
    unittest.main()
