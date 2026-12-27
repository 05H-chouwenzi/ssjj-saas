"""Read independently located fields from a single room row.

The caller supplies field rectangles in row-local coordinates and must establish
screen/row identity and lock state independently. No screen capture, logging,
or image persistence is performed here.
"""
from PIL import Image

from adventure import Room
from field_ocr import FieldOCR


class RoomOCR:
    def __init__(self, recognizer=None, min_score=0.60):
        self.fields = FieldOCR(recognizer, min_score)

    @staticmethod
    def _crop(row, box):
        if not isinstance(row, Image.Image) or not isinstance(box, (tuple, list)) or len(box) != 4:
            return None
        if any(type(n) is not int for n in box):
            return None
        left, top, right, bottom = box
        if not (0 <= left < right <= row.width and 0 <= top < bottom <= row.height):
            return None
        return row.crop((left, top, right, bottom))

    def read(self, row, *, difficulty_box=None, players_box=None, status_box=None,
             locked=None, position=None, level=None):
        """Return a Room; invalid or unrecognized fields remain unknown.

        Rectangles must tightly enclose the complete individual field, including
        the '/6' capacity. `locked` is an independently confirmed boolean, not
        an inference from OCR or an absent lock detection. Its default is unknown.
        `position` is supplied by the caller in its own screen coordinates.
        `level` is the level the caller established the row belongs to; without
        it the room cannot be used, because the list holds rooms of every level.
        """
        difficulty = self.fields.expert(self._crop(row, difficulty_box))
        players = self.fields.players(self._crop(row, players_box))
        status = self.fields.starting(self._crop(row, status_box))
        if locked is not True and locked is not False:
            locked = None
        return Room(difficulty, players, locked, status, position, level)
