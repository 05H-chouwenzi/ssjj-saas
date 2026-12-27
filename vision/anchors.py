# -*- coding: utf-8 -*-
"""Locate game interface elements by the text that is actually drawn on screen.

The client is resized and re-laid out between versions, so absolute pixel
coordinates cannot be trusted.  Everything this project needs is found by
reading the text that is visible in one frame and using its position as the
anchor for the surrounding controls: the level label locates its map node, the
``难度选择`` label locates the difficulty value beside it, and the table
headers locate the room columns.

Nothing here captures the screen, sends input, or writes files.  The caller
supplies the image and receives coordinates in that image's own pixels; the
caller converts them to screen pixels using the capture rectangle.
"""
import re
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class TextHit:
    """One detected text run, in image pixels."""

    text: str
    score: float
    box: Tuple[int, int, int, int]  # left, top, right, bottom

    @property
    def center(self):
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)

    @property
    def width(self):
        return self.box[2] - self.box[0]

    @property
    def height(self):
        return self.box[3] - self.box[1]

    @property
    def mid_y(self):
        return (self.box[1] + self.box[3]) / 2.0


def _compact(text):
    return re.sub(r'\s+', '', text)


@dataclass(frozen=True)
class Recognized:
    """A text run together with the rectangle it was found in."""

    text: str
    score: float
    box: Tuple[int, int, int, int]

    @property
    def mid_y(self):
        return (self.box[1] + self.box[3]) / 2.0

    @property
    def height(self):
        return self.box[3] - self.box[1]


class FrameText:
    """All text detected in one frame, with queries used to locate controls.

    Detection mode is used because it copes with a whole frame; cropping a
    single field and asking for detection is unreliable at this text size,
    while recognition-only mode on the same crop is accurate.
    """

    def __init__(self, hits: Sequence[Recognized], size: Tuple[int, int]):
        self.hits = tuple(hits)
        self.size = size

    @classmethod
    def detect(cls, image, recognizer=None, min_score=0.5) -> "FrameText":
        """Run text detection over one frame; unreadable frames yield no hits."""
        if not isinstance(image, Image.Image):
            return cls((), (0, 0))
        if recognizer is None:
            from rapidocr_onnxruntime import RapidOCR
            recognizer = RapidOCR()
        try:
            rows, _ = recognizer(np.asarray(image.convert('RGB'))[:, :, ::-1].copy())
        except Exception:
            return cls((), image.size)
        hits = []
        for row in rows or ():
            if not isinstance(row, (list, tuple)) or len(row) < 3:
                continue
            points, text, score = row[0], row[1], row[2]
            if not isinstance(text, str) or not isinstance(score, (int, float)):
                continue
            if not np.isfinite(score) or float(score) < min_score:
                continue
            try:
                quad = np.asarray(points, dtype=np.float64)
            except (TypeError, ValueError):
                continue
            if quad.shape != (4, 2) or not np.isfinite(quad).all():
                continue
            left, top = int(np.floor(quad[:, 0].min())), int(np.floor(quad[:, 1].min()))
            right, bottom = int(np.ceil(quad[:, 0].max())), int(np.ceil(quad[:, 1].max()))
            if right <= left or bottom <= top:
                continue
            hits.append(Recognized(text, float(score), (left, top, right, bottom)))
        return cls(hits, image.size)

    # -- queries ---------------------------------------------------------

    def find_all(self, keyword: str, min_score: float = 0.5) -> List[Recognized]:
        """Every run containing ``keyword``."""
        needle = _compact(keyword)
        if not needle:
            return []
        found = [hit for hit in self.hits
                 if needle in _compact(hit.text) and hit.score >= min_score]
        found.sort(key=lambda hit: (hit.box[1], hit.box[0]))
        return found

    def find(self, keyword: str, min_score: float = 0.5) -> Optional[Recognized]:
        """The first run containing ``keyword``, topmost then leftmost."""
        found = self.find_all(keyword, min_score)
        return found[0] if found else None

    def match_all(self, pattern: str, min_score: float = 0.5) -> List[Recognized]:
        """Every run whose compacted text matches the regular expression."""
        try:
            expression = re.compile(pattern)
        except re.error:
            return []
        found = [hit for hit in self.hits
                 if expression.fullmatch(_compact(hit.text)) and hit.score >= min_score]
        found.sort(key=lambda hit: (hit.box[1], hit.box[0]))
        return found

    def match(self, pattern: str, min_score: float = 0.5) -> Optional[Recognized]:
        found = self.match_all(pattern, min_score)
        return found[0] if found else None

    def band(self, anchor: Recognized, tolerance: Optional[float] = None,
             below: bool = True) -> List[Recognized]:
        """Runs on the same horizontal line as ``anchor``.

        The band is limited to the anchor's own height unless ``tolerance`` is
        given.  ``below`` keeps only runs whose top edge is under the anchor,
        which separates a value written under a label from the next line.
        """
        height = anchor.box[3] - anchor.box[1]
        limit = height if tolerance is None else tolerance
        middle = (anchor.box[1] + anchor.box[3]) / 2.0
        found = []
        for hit in self.hits:
            if hit is anchor:
                continue
            if abs((hit.box[1] + hit.box[3]) / 2.0 - middle) > limit:
                continue
            if below and hit.box[1] < anchor.box[3] - height * 0.5:
                continue
            found.append(hit)
        found.sort(key=lambda hit: hit.box[0])
        return found

    def right_of(self, anchor: Recognized, pattern: Optional[str] = None,
                 max_gap: Optional[float] = None,
                 min_score: float = 0.5) -> Optional[Recognized]:
        """The nearest run to the right of ``anchor`` on the same line."""
        candidates = self.band(anchor, below=False)
        if pattern is not None:
            expression = re.compile(pattern)
            candidates = [hit for hit in candidates
                          if expression.fullmatch(_compact(hit.text)) and hit.score >= min_score]
        if not candidates:
            return None
        candidates = [hit for hit in candidates if hit.box[0] >= anchor.box[2] - 2]
        if not candidates:
            return None
        if max_gap is not None:
            candidates = [hit for hit in candidates
                          if hit.box[0] - anchor.box[2] <= max_gap]
        if not candidates:
            return None
        return min(candidates, key=lambda hit: hit.box[0])

    def columns(self, headers: Sequence[str], y_center: float,
                height: float) -> "FrameText":
        """The subset of runs that belong to a table with the given headers.

        Each header defines one column.  A run belongs to the column whose
        header centre is closest, and only runs between the outer column
        borders are kept, so unrelated panels next to the table are ignored.
        """
        anchors = []
        for name in headers:
            found = self.find(name)
            if found is None:
                return FrameText((), self.size)
            anchors.append((name, found))
        centers = [(hit.box[0] + hit.box[2]) / 2.0 for _, hit in anchors]
        steps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
        default_step = sum(steps) / len(steps) if steps else 100.0
        left_border = centers[0] - default_step * 0.75
        right_border = centers[-1] + default_step * 0.75
        kept = []
        for hit in self.hits:
            middle = (hit.box[1] + hit.box[3]) / 2.0
            if abs(middle - y_center) > height:
                continue
            if hit.box[0] < left_border or hit.box[2] > right_border:
                continue
            kept.append(hit)
        return FrameText(kept, self.size)

    def rows(self, tolerance: float) -> List[List[Recognized]]:
        """Group runs into horizontal rows, top to bottom."""
        ordered = sorted(self.hits, key=lambda hit: (hit.box[1] + hit.box[3]) / 2.0)
        grouped: List[List[Recognized]] = []
        for hit in ordered:
            middle = (hit.box[1] + hit.box[3]) / 2.0
            if grouped and abs(middle - grouped[-1][0].mid_y) <= tolerance:
                grouped[-1].append(hit)
                continue
            grouped.append([hit])
        for group in grouped:
            group.sort(key=lambda hit: hit.box[0])
        return grouped

    def texts(self) -> List[str]:
        return [hit.text for hit in self.hits]


def read_field(image, box, parser, recognizer, min_score=0.6,
               scale: int = 4) -> Optional[object]:
    """Read one already located field with recognition-only OCR.

    Detection fails on a narrow crop at this text size, so the crop is read
    directly.  Both the colour and the greyscale rendering are tried and the
    variant that parses with the highest score wins; a field that no variant
    can parse stays unknown.
    """
    if not isinstance(image, Image.Image) or recognizer is None:
        return None
    left, top, right, bottom = box
    if left < 0 or top < 0 or right > image.width or bottom > image.height:
        return None
    if right - left < 4 or bottom - top < 4:
        return None
    crop = image.crop((left, top, right, bottom)).convert('RGB')
    enlarged = crop.resize((crop.width * scale, crop.height * scale),
                           Image.Resampling.LANCZOS)
    best = None
    for variant in (enlarged, enlarged.convert('L').convert('RGB')):
        try:
            result, _ = recognizer(np.asarray(variant)[:, :, ::-1].copy(),
                                    use_det=False, use_cls=False)
        except Exception:
            continue
        if not (isinstance(result, (list, tuple)) and len(result) == 1):
            continue
        text, score = result[0]
        if not isinstance(text, str) or not isinstance(score, (int, float)):
            continue
        if not np.isfinite(score):
            continue
        value = parser(text)
        if value is None:
            continue
        if best is None or float(score) > best[1]:
            best = (value, float(score))
    if best is None or best[1] < min_score:
        return None
    return best[0]
