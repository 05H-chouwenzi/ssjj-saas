# -*- coding: utf-8 -*-
"""Local OCR for already identified, tightly cropped game UI fields.

OCR alone does not identify the screen, the selected level, a room's lock, or
whether a click is safe. The caller must establish these independently.

The confidence gate is per field: small interface text rarely scores above
0.9 when it is read from a crop, so a single flat gate would reject almost
every real field.  The parsers stay strict, which is what keeps a wrong read
from turning into a wrong action.
"""
from PIL import Image
import numpy as np

from ocr_rules import parse_attempt_digits, parse_expert, parse_players, parse_starting


# Real interface text in these crops scores between roughly 0.5 and 1.0.
DEFAULT_SCORE = 0.60
# A digit has to be read more confidently than a word.
DIGIT_SCORE = 0.70


class FieldOCR:
    def __init__(self, recognizer=None, min_score=DEFAULT_SCORE):
        if not 0.30 <= min_score <= 1:
            raise ValueError('confidence threshold must be between 0.3 and 1')
        if recognizer is None:
            # Imported lazily; neither image nor text is sent outside the machine.
            from rapidocr_onnxruntime import RapidOCR
            recognizer = RapidOCR()
        self.recognizer = recognizer
        self.min_score = min_score

    def _read(self, image, parser, min_score=None):
        if not isinstance(image, Image.Image) or image.width < 4 or image.height < 4:
            return None
        if image.width > 512 or image.height > 256:
            return None
        threshold = self.min_score if min_score is None else min_score
        rgb = image.convert('RGB')
        size = (rgb.width * 4, rgb.height * 4)
        variants = (rgb.resize(size, Image.Resampling.LANCZOS),
                    rgb.convert('L').convert('RGB').resize(size, Image.Resampling.LANCZOS))
        parsed = []
        for variant in variants:
            try:
                # Recognition only: field geometry was established by the caller.
                bgr = np.asarray(variant)[:, :, ::-1].copy()
                result, _ = self.recognizer(bgr, use_det=False, use_cls=False)
                if not isinstance(result, (list, tuple)) or len(result) != 1:
                    continue
                text, score = result[0]
                if (not isinstance(text, str) or not isinstance(score, (float, int))
                        or not np.isfinite(score) or float(score) < threshold):
                    continue
                value = parser(text)
                if value is None:
                    continue
                parsed.append((value, float(score)))
            except Exception:
                # Do not include OCR text or image details in exceptions or logs.
                continue
        if not parsed:
            return None
        # The variant that parses with the highest confidence wins; a field that
        # no variant can parse stays unknown.
        return max(parsed, key=lambda item: item[1])[0]

    def expert(self, image):
        return self._read(image, parse_expert)

    def players(self, image):
        return self._read(image, parse_players)

    def starting(self, image):
        return self._read(image, parse_starting)

    def attempts(self, image, *, label_verified, level_selected, expert_selected):
        if label_verified is not True or level_selected is not True or expert_selected is not True:
            return None
        return self._read(image, lambda text: parse_attempt_digits(
            text, label_verified=True, level_selected=True, expert_selected=True),
            min_score=DIGIT_SCORE)
