import unittest

from PIL import Image

from core.model import Level, choose_room
from vision.room_table import RoomLive, recognize_lock


class FakeDetector:
    def __init__(self, runs):
        self.runs = list(runs)

    def __call__(self, image, **kwargs):
        rows = []
        for (left, top, right, bottom), text, score in self.runs:
            rows.append([[[left, top], [right, top], [right, bottom], [left, bottom]],
                         text, score])
        return rows, None


HEADERS = [
    ((1589, 578, 1619, 607), 'ID', 0.96),
    ((1687, 573, 1753, 611), '地图', 1.0),
    ((1802, 574, 1864, 608), '难度', 0.99),
    ((1920, 574, 1981, 609), '人数', 0.99),
    ((2031, 573, 2097, 611), '状态', 1.0),
]

ROWS = [
    ((1586, 627, 1617, 653), '177', 0.99),
    ((1669, 624, 1768, 651), '工业区06', 1.0),
    ((1803, 623, 1862, 655), '极速', 1.0),
    ((1925, 626, 1983, 654), '1/12', 1.0),
    ((2027, 623, 2107, 655), '刚开始', 1.0),
    ((1585, 866, 1627, 893), '698', 1.0),
    ((1667, 861, 1769, 892), '工业区06', 1.0),
    ((1800, 862, 1867, 894), '专家7', 1.0),
    ((1932, 864, 1978, 893), '3/6', 1.0),
    ((2030, 862, 2106, 889), '刚开始', 1.0),
]


class RoomLiveTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (2561, 1368), (30, 40, 50))
        self.rect = (0, 0, 2561, 1368)

    def reader(self, locked_rows=()):
        """A lock reader that reports a lock only where the image says so.

        The cell is painted white for a locked row, so the reader also proves
        that the cell was cropped from the right place.
        """
        for top in locked_rows:
            for y in range(top - 10, top + 50):
                for x in range(1618, 1687):
                    self.image.putpixel((x, y), (255, 255, 255))

        def lock_reader(crop):
            pixel = crop.getpixel((0, 0))
            return True if pixel[0] > 200 else False
        return RoomLive(recognizer=FakeDetector(HEADERS + ROWS), lock_reader=lock_reader)

    def test_rows_are_read_from_the_table_headers(self):
        reader = self.reader(locked_rows=(623,))
        reading = reader.analyze(self.image, self.rect)
        self.assertTrue(reading.list_visible)
        self.assertEqual(len(reading.rooms), 2)
        first, second = reading.rooms
        self.assertEqual(first.difficulty, None)
        self.assertEqual(first.players, None)
        self.assertTrue(first.just_started)
        self.assertTrue(first.locked)
        self.assertEqual(first.level, Level(0, 6))
        self.assertEqual(second.difficulty, 7)
        self.assertEqual(second.players, 3)
        self.assertTrue(second.just_started)
        self.assertFalse(second.locked)
        self.assertEqual(second.level, Level(0, 6))

    def test_the_only_matching_room_is_chosen(self):
        reader = self.reader(locked_rows=(623,))
        reading = reader.analyze(self.image, self.rect)
        chosen = choose_room(reading.rooms, Level(0, 6))
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.difficulty, 7)
        self.assertEqual(chosen.players, 3)
        self.assertFalse(chosen.locked)

    def test_a_room_of_another_level_is_never_chosen(self):
        reader = self.reader(locked_rows=(623,))
        reading = reader.analyze(self.image, self.rect)
        self.assertIsNone(choose_room(reading.rooms, Level(0, 5)))

    def test_rows_without_a_number_are_not_rooms(self):
        rows = [run for run in ROWS if run[1] != '698']
        reader = RoomLive(recognizer=FakeDetector(HEADERS + rows),
                          lock_reader=lambda crop: False)
        reading = reader.analyze(self.image, self.rect)
        # The number of the second row is gone, so only the first row is a room.
        self.assertEqual(len(reading.rooms), 1)
        self.assertEqual(reading.rooms[0].level, Level(0, 6))

    def test_missing_table_means_no_room_list(self):
        reader = RoomLive(recognizer=FakeDetector(HEADERS[:2]), lock_reader=lambda crop: False)
        reading = reader.analyze(self.image, self.rect)
        self.assertFalse(reading.list_visible)
        self.assertEqual(reading.rooms, ())
        self.assertEqual(reader.last_diagnostic, 'room_header_unknown')

    def test_room_without_a_screen_rectangle_has_no_position(self):
        reader = self.reader()
        reading = reader.analyze(self.image, None)
        self.assertIsNone(reading.rooms[0].position)
        self.assertFalse(reading.rooms[0].eligible())

    def test_lock_is_unknown_when_the_cell_cannot_be_read(self):
        reader = RoomLive(recognizer=FakeDetector(HEADERS + ROWS),
                          lock_reader=lambda crop: None)
        reading = reader.analyze(self.image, self.rect)
        self.assertTrue(all(room.locked is None for room in reading.rooms))
        self.assertIsNone(choose_room(reading.rooms, Level(0, 6)))

    def test_lock_recognizer_rejects_crops_that_are_too_small(self):
        self.assertIsNone(recognize_lock(Image.new('RGB', (4, 4))))
        self.assertIsNone(recognize_lock(None))


if __name__ == '__main__':
    unittest.main()
