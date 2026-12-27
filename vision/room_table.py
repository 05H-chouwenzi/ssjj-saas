# -*- coding: utf-8 -*-
"""Read the room list of the current section from the text drawn on screen.

The client lists every room of the section, so each row carries the level it
belongs to; a room is only usable once its own row has been read.  The table
is located through its column headers, which keeps the reading valid when the
client is resized or the interface is re-laid out.

No capture, input, logging, image persistence, room ID or chat recognition is
performed here.  The caller must separately verify the selected level and the
difficulty category.
"""
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from core.paths import ROOT as _PROJECT_ROOT
from core.model import Room
from vision.battle import _level, load_layout
from vision.anchors import FrameText


_ROOT = _PROJECT_ROOT
_LOCK_TEMPLATE = _ROOT / 'templates' / 'lock_icon_new.png'
# A template hit at or above this score proves a lock is drawn in the cell.
LOCK_SCORE = 0.55
# Below this score the cell clearly holds no lock; between the two it is
# unknown and the room cannot be used.
NO_LOCK_SCORE = 0.40
LOCK_SCALES = (0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.45)


@dataclass(frozen=True)
class RoomListReading:
    """Visible rooms and confirmed scrollbar state; None means unknown."""

    rooms: Tuple[Room, ...] = ()
    at_end: Optional[bool] = None
    list_visible: bool = False


def _template():
    """The lock template, loaded once and reused."""
    global _LOCK_TEMPLATE_CACHE
    if _LOCK_TEMPLATE_CACHE is None:
        try:
            with Image.open(_LOCK_TEMPLATE) as handle:
                _LOCK_TEMPLATE_CACHE = np.asarray(handle.convert('L'))
        except (OSError, ValueError):
            _LOCK_TEMPLATE_CACHE = np.empty((0, 0), dtype=np.uint8)
    return _LOCK_TEMPLATE_CACHE


_LOCK_TEMPLATE_CACHE = None


def recognize_lock(crop, template=None):
    """Whether a lock is drawn in the given cell.

    A lock template hit proves a lock.  A weak hit leaves the state unknown:
    the cell may hold a lock that is drawn differently, so a room whose lock
    cannot be ruled out is never joined.
    """
    if not isinstance(crop, Image.Image) or crop.width < 8 or crop.height < 8:
        return None
    if template is None:
        template = _template()
    if template is None or template.size == 0:
        return None
    gray = np.asarray(crop.convert('L'))
    best = 0.0
    for scale in LOCK_SCALES:
        width = max(3, round(template.shape[1] * scale))
        height = max(3, round(template.shape[0] * scale))
        if width > gray.shape[1] or height > gray.shape[0]:
            continue
        candidate = cv2.resize(template, (width, height),
                               interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        try:
            result = cv2.matchTemplate(gray, candidate, cv2.TM_CCOEFF_NORMED)
        except cv2.error:
            continue
        score = float(np.max(result))
        if score > best:
            best = score
    if best >= LOCK_SCORE:
        return True
    if best < NO_LOCK_SCORE:
        return False
    return None


class RoomLive:
    """Read the room table of one frame; this class never captures or clicks.

    The lock state is recognized independently of the text columns, so a row
    whose lock cannot be ruled out is never reported as usable.
    """

    def __init__(self, recognizer=None, min_score=0.60, *, layout=None, lock_reader=None):
        self.recognizer = recognizer
        self.min_score = min_score
        self.layout = layout or load_layout()
        self.lock_reader = lock_reader or recognize_lock
        self._lock_template = _template()
        self._scroll_baseline = None
        self._last_signature = None
        self._end_signature = None
        self.last_diagnostic = 'room_not_run'

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _columns(frame, names):
        """The column header runs, or None when the table is not shown."""
        headers = []
        for name in names:
            found = frame.find(name)
            if found is None:
                return None
            headers.append(found)
        centers = [(hit.box[0] + hit.box[2]) / 2.0 for hit in headers]
        if any(centers[i + 1] <= centers[i] for i in range(len(centers) - 1)):
            return None
        return headers, centers

    def _assign(self, frame, centers, header_bottom):
        """Split the runs below the header into rows and label their columns."""
        gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
        limit = min(gaps) * 0.75 if gaps else 80.0
        selected = []
        for hit in frame.hits:
            if hit.box[1] < header_bottom:
                continue
            middle = (hit.box[0] + hit.box[2]) / 2.0
            best = None
            for index, center in enumerate(centers):
                distance = abs(middle - center)
                if distance <= limit and (best is None or distance < best[0]):
                    best = (distance, index)
            if best is not None:
                selected.append((best[1], hit))
        # Rows are found from the vertical position of every column at once, so
        # a cell that could not be read does not shift the rows below it.
        ordered = sorted(selected, key=lambda item: item[1].mid_y)
        rows = []
        for index, hit in ordered:
            if rows and abs(hit.mid_y - rows[-1][0]) <= 18:
                rows[-1][1].append((index, hit))
                continue
            rows.append((hit.mid_y, [(index, hit)]))
        return rows

    def _signature(self, image, headers):
        """A fingerprint of the visible rows, used to detect the list end."""
        left = min(hit.box[0] for hit in headers)
        right = max(hit.box[2] for hit in headers)
        top = min(hit.box[1] for hit in headers)
        bottom = top + 12 * max(hit.box[3] - hit.box[1] for hit in headers)
        region = image.crop((max(0, left - 40), max(0, top),
                             min(image.width, right + 40), min(image.height, bottom)))
        return sha256(np.asarray(region.convert('RGB')).tobytes()).digest()

    def _lock_state(self, image, row_hits, map_header):
        """Read the lock cell that sits between the room number and the map."""
        identifier = row_hits.get('id')
        if identifier is None:
            return None
        left = identifier.box[2] + 1
        right = map_header.box[0]
        if right - left < 6:
            return None
        tops = [hit.box[1] for hit in row_hits.values()]
        bottoms = [hit.box[3] for hit in row_hits.values()]
        pad = max(4, int((max(bottoms) - min(tops)) * 0.25))
        crop = image.crop((max(0, left), max(0, min(tops) - pad),
                           min(image.width, right), min(image.height, max(bottoms) + pad)))
        try:
            return self.lock_reader(crop)
        except Exception:
            return None

    # -- public ----------------------------------------------------------

    def analyze(self, image, rect=None, frame=None) -> RoomListReading:
        """Return the visible rooms of the room list.

        rect is the screen rectangle (left, top, width, height) of the
        capture; without it the rows have no click position.
        """
        if not isinstance(image, Image.Image):
            self.last_diagnostic = 'room_invalid_image'
            return RoomListReading()
        if frame is None:
            frame = FrameText.detect(image, self.recognizer)
        names = self.layout['room_table']['columns']
        found = self._columns(frame, names)
        if found is None:
            self.last_diagnostic = 'room_header_unknown'
            self._scroll_baseline = None
            self._end_signature = None
            return RoomListReading()
        headers, centers = found
        self.last_diagnostic = 'room_recognized'
        header_bottom = max(hit.box[3] for hit in headers)
        grouped = self._assign(frame, centers, header_bottom)

        signature = self._signature(image, headers)
        at_end = True if signature == self._end_signature else None
        if signature != self._last_signature:
            self._end_signature = None
        if self._scroll_baseline is not None:
            at_end = signature == self._scroll_baseline
            self._end_signature = signature if at_end else None
            self._scroll_baseline = None
        self._last_signature = signature

        map_header = headers[names.index('地图')] if '地图' in names else headers[0]
        rooms = []
        for _, entries in grouped:
            row_hits = {}
            for index, hit in entries:
                row_hits.setdefault(names[index].lower(), hit)
            identifier = row_hits.get('id')
            if identifier is None:
                continue
            if not re.fullmatch(r'\d{1,6}', re.sub(r'\s+', '', identifier.text)):
                # Not a room row: the number column holds something else.
                continue
            level_text = row_hits.get('地图')
            difficulty_text = row_hits.get('难度')
            players_text = row_hits.get('人数')
            status_text = row_hits.get('状态')
            level = _level(level_text.text) if level_text is not None else None
            difficulty = self._expert_level(difficulty_text.text) if difficulty_text else None
            players = self._players(players_text.text) if players_text else None
            starting = self._starting(status_text.text) if status_text else None
            locked = self._lock_state(image, row_hits, map_header)
            position = self._position(image, rect, identifier)
            rooms.append(Room(difficulty, players, locked, starting, position, level))
        return RoomListReading(tuple(rooms), at_end, True)

    def read(self, image, rect=None, frame=None):
        """Return only the tuple of adventure.Room values for the visible page."""
        return self.analyze(image, rect, frame).rooms

    def note_scroll(self):
        """Compare the next viewport with the last one after a verified scroll."""
        self._scroll_baseline = self._last_signature

    # -- field parsing ---------------------------------------------------

    @staticmethod
    def _expert_level(text):
        """The expert number of a difficulty cell, or None."""
        compact = re.sub(r'\s+', '', text)
        match = re.fullmatch(r'专家([1-7])', compact)
        return int(match.group(1)) if match else None

    @staticmethod
    def _players(text):
        """The player count of a six-slot room, or None."""
        compact = re.sub(r'\s+', '', text)
        match = re.fullmatch(r'([1-6])/6', compact)
        return int(match.group(1)) if match else None

    @staticmethod
    def _starting(text):
        """True only for a room that just started."""
        compact = re.sub(r'\s+', '', text)
        return True if compact == '刚开始' else None

    @staticmethod
    def _position(image, rect, identifier):
        """The screen position of the room number, which joins the room."""
        if identifier is None:
            return None
        if (not isinstance(rect, (tuple, list)) or len(rect) != 4
                or any(type(value) is not int for value in rect)
                or tuple(rect[2:]) != image.size):
            return None
        middle = (identifier.box[0] + identifier.box[2]) / 2.0
        vertical = (identifier.box[1] + identifier.box[3]) / 2.0
        return (rect[0] + int(middle), rect[1] + int(vertical))
