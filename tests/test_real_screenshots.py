"""Regression tests against the real client captures.

These use the frames the client actually produced, so a change that breaks the
reading of the live interface is caught here instead of during a run.
"""
import unittest
from pathlib import Path

from PIL import Image

from core.model import Level, Screen, choose_room
from vision.battle import MapObserver
from vision.room_table import RoomLive
from vision.anchors import FrameText


ROOT = Path(__file__).resolve().parents[1]
# A capture of the battlefield screen with the room list of the level open.
LIVE = ROOT / 'samples' / 'battle_roomlist_2026-12-26.png'
# The same screen with the room list of another level open.
ROOM_OPEN = ROOT / 'samples' / 'battle_roomlist_open.png'
# The battlefield screen with the expert category chosen and the list closed.
EXPERT = ROOT / 'samples' / 'battle_expert_selected.png'
# The battlefield screen with the difficulty dropdown open.
MENU = ROOT / 'samples' / 'battle_difficulty_menu.png'

# What the room list of that capture really shows, read by eye.
EXPECTED_ROOMS = (
    # (room number, level, expert number, players of six, locked, just started)
    ('177', Level(0, 6), None, None, True, True),
    ('193', Level(0, 6), None, None, True, True),
    ('408', Level(0, 6), None, 1, False, True),
    ('523', Level(0, 6), 5, 1, True, True),
    ('531', Level(0, 6), 7, 1, True, True),
    ('635', Level(0, 6), 6, 1, False, True),
    ('698', Level(0, 6), 7, 3, False, True),
    ('715', Level(0, 6), None, None, False, True),
    ('723', None, 7, 1, True, None),
    ('931', Level(0, 6), None, 1, False, True),
)


def recognizer():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


class CaptureTestCase(unittest.TestCase):
    """Shared one frame reading for every capture."""

    path = None

    @classmethod
    def setUpClass(cls):
        cls.image = Image.open(cls.path).convert('RGB')
        cls.rect = (0, 0, cls.image.width, cls.image.height)
        cls.recognizer = recognizer()
        cls.frame = FrameText.detect(cls.image, cls.recognizer)
        cls.observer = MapObserver(recognizer=cls.recognizer)
        cls.observation = cls.observer.analyze(cls.image, cls.rect, cls.frame)


class LiveScreenshotTests(CaptureTestCase):
    path = LIVE

    def test_the_capture_is_the_size_of_the_live_client(self):
        # The client window is not exactly the size the old calibration used,
        # which is why nothing may depend on a fixed frame any more.
        self.assertEqual(self.image.size, (2559, 1440))

    def test_the_room_list_is_read_completely(self):
        reader = RoomLive(recognizer=self.recognizer)
        reading = reader.analyze(self.image, self.rect, self.frame)
        self.assertTrue(reading.list_visible)
        self.assertEqual(len(reading.rooms), len(EXPECTED_ROOMS))
        for room, expected in zip(reading.rooms, EXPECTED_ROOMS):
            number, level, expert, players, locked, started = expected
            with self.subTest(room=number):
                self.assertEqual(room.level, level)
                self.assertEqual(room.difficulty, expert)
                self.assertEqual(room.players, players)
                self.assertIs(room.locked, locked)
                if started is None:
                    self.assertIsNone(room.just_started)
                else:
                    self.assertIs(room.just_started, started)

    def test_only_the_matching_room_is_chosen(self):
        reader = RoomLive(recognizer=self.recognizer)
        reading = reader.analyze(self.image, self.rect, self.frame)
        chosen = choose_room(reading.rooms, Level(0, 6))
        self.assertIsNotNone(chosen)
        # Room 698 is the only one that is expert 7, has three of six players,
        # is not locked and just started.
        self.assertEqual((chosen.difficulty, chosen.players, chosen.locked,
                          chosen.just_started), (7, 3, False, True))
        self.assertEqual(chosen.position, (1606, 880))

    def test_a_different_level_finds_no_room(self):
        reader = RoomLive(recognizer=self.recognizer)
        reading = reader.analyze(self.image, self.rect, self.frame)
        self.assertIsNone(choose_room(reading.rooms, Level(0, 5)))
        self.assertIsNone(choose_room(reading.rooms, Level(1, 1)))

    def test_the_battlefield_screen_is_recognized(self):
        obs = self.observation
        self.assertEqual(obs.screen, Screen.ROOMS)
        self.assertEqual(obs.chapter, 0)
        self.assertEqual(obs.page, 1)
        self.assertTrue(obs.room_panel_open)

    def test_the_map_nodes_are_located(self):
        for level, expected in ((Level(0, 1), (939, 482)),
                                (Level(0, 2), (1109, 670)),
                                (Level(0, 3), (1401, 494)),
                                (Level(0, 6), (1976, 464))):
            with self.subTest(level=level.name):
                point = self.observer.locate_level(self.image, self.rect, level)
                self.assertIsNotNone(point)
                self.assertLessEqual(abs(point[0] - expected[0]), 40)
                self.assertLessEqual(abs(point[1] - expected[1]), 40)
        self.assertIsNone(self.observer.locate_level(self.image, self.rect, Level(0, 9)))


class OpenRoomListTests(CaptureTestCase):
    path = ROOM_OPEN

    def test_the_open_panel_is_recognized(self):
        self.assertEqual(self.observation.screen, Screen.ROOMS)
        self.assertTrue(self.observation.room_panel_open)

    def test_the_rooms_of_the_level_are_read(self):
        reader = RoomLive(recognizer=self.recognizer)
        reading = reader.analyze(self.image, self.rect, self.frame)
        self.assertTrue(reading.list_visible)
        # Every room of this list belongs to the level that is selected.
        self.assertTrue(reading.rooms)
        self.assertTrue(all(room.level == Level(0, 1) for room in reading.rooms))
        # The list holds expert 4, 5, 6 and 7 rooms; only the ones with three
        # to five players, no lock and a fresh start may be used.
        eligible = [room for room in reading.rooms if room.eligible()]
        self.assertEqual(sorted((room.difficulty, room.players) for room in eligible),
                         [(6, 3), (7, 5)])
        chosen = choose_room(reading.rooms, Level(0, 1))
        self.assertIsNotNone(chosen)
        # The fullest of the two wins.
        self.assertEqual((chosen.difficulty, chosen.players), (7, 5))

    def test_another_level_finds_no_room_here(self):
        reader = RoomLive(recognizer=self.recognizer)
        reading = reader.analyze(self.image, self.rect, self.frame)
        self.assertIsNone(choose_room(reading.rooms, Level(0, 6)))


class ExpertSelectedTests(CaptureTestCase):
    path = EXPERT

    def test_the_expert_category_and_the_challenge_count_are_read(self):
        self.assertEqual(self.observation.screen, Screen.MAP)
        self.assertIs(self.observation.expert_selected, True)
        # The challenge count of the level is what decides whether it is
        # still worth playing; it starts at one hundred.
        self.assertEqual(self.observation.attempts, 100)
        self.assertFalse(self.observation.room_panel_open)

    def test_the_room_list_button_is_located(self):
        self.assertTrue(self.observation.action_available)
        point = self.observer.last_action_position
        self.assertIsNotNone(point)
        self.assertLess(abs(point[0] - 1930), 40)
        self.assertLess(abs(point[1] - 1020), 40)

    def test_the_difficulty_box_is_located(self):
        self.assertTrue(self.observation.expert_control_available)
        point = self.observer.expert_control_position
        self.assertIsNotNone(point)
        self.assertLess(abs(point[0] - 1865), 40)
        self.assertLess(abs(point[1] - 1070), 40)


class CoveredMapLabelTests(unittest.TestCase):
    """A level label that the interface partly covers is still found."""

    def setUp(self):
        from rapidocr_onnxruntime import RapidOCR
        self.recognizer = recognizer()
        self.cut = Image.open(ROOT / 'samples' / 'map_level_cut.png').convert('RGB')
        self.misread = Image.open(ROOT / 'samples' / 'map_level_misread.png').convert('RGB')

    def locate(self, image, target):
        frame = FrameText.detect(image, self.recognizer)
        observer = MapObserver(recognizer=self.recognizer)
        rect = (0, 0, image.width, image.height)
        return observer.locate_level(image, rect, target, frame)

    def test_a_number_cut_by_a_panel_is_read_again(self):
        # The panel covers the last digit, so the text reads '工业区0'.
        frame = FrameText.detect(self.cut, self.recognizer)
        self.assertTrue(any('工业区0' == hit.text for hit in frame.hits))
        self.assertIsNotNone(self.locate(self.cut, Level(0, 6)))

    def test_a_lost_first_character_still_names_the_level(self):
        # The recognizer reads the chapter as '五业区09'.
        frame = FrameText.detect(self.misread, self.recognizer)
        self.assertTrue(any('业区09' in hit.text for hit in frame.hits))
        self.assertIsNotNone(self.locate(self.misread, Level(0, 9)))

    def test_another_level_is_not_confused_with_them(self):
        self.assertIsNone(self.locate(self.cut, Level(0, 5)))
        self.assertIsNone(self.locate(self.misread, Level(0, 8)))


class DifficultyMenuTests(CaptureTestCase):
    path = MENU

    def test_the_open_dropdown_is_recognized(self):
        self.assertEqual(self.observation.screen, Screen.DIFFICULTY_MENU)
        self.assertTrue(self.observation.action_available)

    def test_the_expert_entry_of_the_list_is_located(self):
        point = self.observer.last_action_position
        self.assertIsNotNone(point)
        # The list shows 挑战, 普通, 困难, 噩梦, 专家 and 极速 below the box
        # that shows the current category, so the expert entry is the fifth.
        self.assertLess(abs(point[0] - 1862), 40)
        self.assertLess(abs(point[1] - 1252), 40)

    def test_the_current_category_is_not_mistaken_for_the_list(self):
        # The value box shows the same word as the list entry; the box must
        # not be read as the list.
        self.assertIsNone(self.observation.expert_selected)


if __name__ == '__main__':
    unittest.main()
