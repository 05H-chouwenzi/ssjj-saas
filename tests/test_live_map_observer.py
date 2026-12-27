import unittest

from PIL import Image

from core.model import Level, Screen
from vision.battle import MapObserver, _level, load_layout


class FakeDetector:
    """A detector that reports fixed text runs, as RapidOCR would."""

    def __init__(self, runs):
        self.runs = list(runs)
        self.calls = 0

    def __call__(self, image, **kwargs):
        self.calls += 1
        rows = []
        for (left, top, right, bottom), text, score in self.runs:
            rows.append([[[left, top], [right, top], [right, bottom], [left, bottom]],
                         text, score])
        return rows, None


def run(left, top, right, bottom):
    return ((left, top, right, bottom), 'x', 0.99)


def level_run(name, left, top):
    return ((left, top, left + 110, top + 30), name, 0.99)


class MapObserverTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (2561, 1368), (20, 30, 40))

    def observer(self, runs):
        return MapObserver(recognizer=FakeDetector(runs))

    def test_level_parsing(self):
        self.assertEqual(_level('工业区 03'), Level(0, 3))
        self.assertIsNone(_level('工业区13'))
        self.assertEqual(_level('海岛魅影11'), Level(5, 11))
        self.assertIsNone(_level('海岛魅影13'))

    def test_battle_screen_is_wait_only(self):
        observer = self.observer([
            ((930, 36, 1187, 68), '当前分数2225.6万', 0.99),
            ((1386, 36, 1497, 68), '剩余怪物', 0.96),
            ((1195, 9, 1366, 35), '第420回合', 0.94),
        ])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertEqual(obs.screen, Screen.BATTLE)
        self.assertFalse(obs.action_available)

    def test_battle_needs_more_than_the_score_label(self):
        observer = self.observer([((930, 36, 1187, 68), '当前分数', 0.99)])
        self.assertNotEqual(observer.analyze(self.image, (0, 0, 2561, 1368)).screen, Screen.BATTLE)

    def test_difficulty_and_attempts_are_read_next_to_their_label(self):
        observer = self.observer([
            ((1703, 1049, 1813, 1080), '难度选择：', 0.99),
            ((1835, 1050, 1890, 1082), '噩梦', 0.95),
            ((1543, 1215, 1683, 1245), '剩余次数：10', 0.99),
            level_run('工业区01', 981, 460),
        ])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertEqual(obs.screen, Screen.MAP)
        self.assertEqual(obs.chapter, 0)
        self.assertEqual(obs.page, 1)
        self.assertIs(obs.expert_selected, False)
        self.assertIsNone(obs.attempts)

    def test_expert_category_is_read_and_unlocks_the_attempts(self):
        observer = self.observer([
            ((1703, 1049, 1813, 1080), '难度选择：', 0.99),
            ((1835, 1050, 1890, 1082), '专家', 0.99),
            ((1907, 1154, 2077, 1185), '挑战次数：100', 0.99),
            level_run('工业区01', 981, 460),
        ])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertIs(obs.expert_selected, True)
        self.assertEqual(obs.attempts, 100)
        self.assertTrue(obs.expert_control_available)
        self.assertIsNotNone(observer.expert_control_position)

    def test_split_attempt_label_is_read_from_the_value_beside_it(self):
        observer = self.observer([
            ((1703, 1049, 1813, 1080), '难度选择：', 0.99),
            ((1835, 1050, 1890, 1082), '专家', 0.99),
            ((1907, 1154, 1990, 1185), '挑战次数：', 0.99),
            ((2000, 1154, 2040, 1185), '7', 0.99),
        ])
        self.assertEqual(observer.analyze(self.image, (0, 0, 2561, 1368)).attempts, 7)

    def test_the_merit_counter_is_not_the_challenge_count(self):
        # '剩余次数' belongs to the merit box and must never be read as the
        # challenge count that decides whether a level is still playable.
        observer = self.observer([
            ((1703, 1049, 1813, 1080), '难度选择：', 0.99),
            ((1835, 1050, 1890, 1082), '专家', 0.99),
            ((1543, 1215, 1683, 1245), '剩余次数：10', 0.99),
        ])
        self.assertIsNone(observer.analyze(self.image, (0, 0, 2561, 1368)).attempts)

    def test_attempts_are_read_next_to_the_requirements_label(self):
        # The difficulty label can be covered by a highlight and then not be
        # read; the requirements label below the value row is plain text.
        observer = self.observer([
            ((1838, 1054, 2077, 1087), '专家1.初始难度', 0.98),
            ((1704, 1104, 1818, 1139), '挑战要求：', 1.0),
            ((1907, 1154, 2077, 1185), '挑战次数：100', 1.0),
        ])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertIs(obs.expert_selected, True)
        self.assertEqual(obs.attempts, 100)

    def test_unknown_difficulty_never_becomes_a_category(self):
        observer = self.observer([
            ((1703, 1049, 1813, 1080), '难度选择：', 0.99),
            ((1835, 1050, 1890, 1082), '???', 0.95),
        ])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertIsNone(obs.expert_selected)

    def test_second_map_page_is_recognized(self):
        observer = self.observer([level_run('工业区08', 981, 460)])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertEqual(obs.page, 2)
        self.assertEqual(obs.chapter, 0)

    def test_room_table_headers_mean_the_room_list_is_open(self):
        observer = self.observer([
            ((1589, 578, 1619, 607), 'ID', 0.96),
            ((1687, 573, 1753, 611), '地图', 1.0),
            ((1802, 574, 1864, 608), '难度', 0.99),
            ((1920, 574, 1981, 609), '人数', 0.99),
            ((2031, 573, 2097, 611), '状态', 1.0),
        ])
        obs = observer.analyze(self.image, (0, 0, 2561, 1368))
        self.assertEqual(obs.screen, Screen.ROOMS)

    def test_frame_is_only_read_once_when_the_text_is_supplied(self):
        detector = FakeDetector([level_run('工业区01', 981, 460)])
        observer = MapObserver(recognizer=detector)
        from vision.anchors import FrameText
        frame = FrameText.detect(self.image, detector)
        observer.analyze(self.image, (0, 0, 2561, 1368), frame)
        self.assertEqual(detector.calls, 1)

    def test_layout_file_is_used_for_the_anchor_vocabulary(self):
        layout = load_layout()
        self.assertEqual(layout['room_table']['columns'],
                         ['ID', '地图', '难度', '人数', '状态'])
        self.assertEqual(layout['battle_panel']['difficulty_label'], '难度选择')


if __name__ == '__main__':
    unittest.main()
