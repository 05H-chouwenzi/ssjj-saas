import unittest

from PIL import Image

from core.model import Level
from room_ocr import RoomOCR


LEVEL = Level(0, 1)


class FakeOCR:
    def __init__(self, *texts):
        self.responses = iter(texts)

    def __call__(self, image, **kwargs):
        assert kwargs == {'use_det': False, 'use_cls': False}
        return [[next(self.responses), .99]], None


class RoomOCRTests(unittest.TestCase):
    def setUp(self):
        self.row = Image.new('RGB', (120, 20), 'white')
        self.boxes = dict(difficulty_box=(0, 0, 40, 20),
                          players_box=(40, 0, 80, 20),
                          status_box=(80, 0, 120, 20))

    def test_all_fields_and_independent_lock(self):
        ocr = RoomOCR(FakeOCR('专家7', '专家7', '5/6', '5/6', '刚开始', '刚开始'))
        room = ocr.read(self.row, **self.boxes, locked=False, position=(10, 20), level=LEVEL)
        self.assertEqual((room.difficulty, room.players, room.just_started), (7, 5, True))
        self.assertTrue(room.eligible())

    def test_room_without_a_level_is_never_used(self):
        ocr = RoomOCR(FakeOCR('专家7', '专家7', '5/6', '5/6', '刚开始', '刚开始'))
        room = ocr.read(self.row, **self.boxes, locked=False, position=(10, 20))
        self.assertFalse(room.eligible())

    def test_unknown_lock_never_becomes_unlocked(self):
        for lock in (None, 0, 1, 'unlocked'):
            ocr = RoomOCR(FakeOCR('专家7', '专家7', '5/6', '5/6', '刚开始', '刚开始'))
            room = ocr.read(self.row, **self.boxes, locked=lock, position=(1, 2), level=LEVEL)
            self.assertIsNone(room.locked)
            self.assertFalse(room.eligible())

    def test_invalid_capacity_keeps_other_fields(self):
        ocr = RoomOCR(FakeOCR('专家7', '专家7', '5/12', '刚开始', '刚开始'))
        room = ocr.read(self.row, **self.boxes, level=LEVEL)
        self.assertEqual(room.difficulty, 7)
        self.assertIsNone(room.players)
        self.assertTrue(room.just_started)

    def test_invalid_rectangle_keeps_other_fields(self):
        ocr = RoomOCR(FakeOCR('5/6', '5/6', '刚开始', '刚开始'))
        room = ocr.read(self.row, difficulty_box=(-1, 0, 40, 20),
                        players_box=self.boxes['players_box'], status_box=self.boxes['status_box'],
                        level=LEVEL)
        self.assertIsNone(room.difficulty)
        self.assertEqual(room.players, 5)
        self.assertTrue(room.just_started)


if __name__ == '__main__':
    unittest.main()
