# -*- coding: utf-8 -*-
"""Read one conservatively calibrated challenge-count value from a still image.

This module never captures a screen, operates the game, logs pixels, or saves
images. ``read_attempts`` accepts a PIL image of the *unscaled* 1075 x 698
crop used for calibration. Its top-left was reported at physical screen
coordinate (640, 109), in a 2560 x 1368 screenshot. No other crop origin,
resolution, rescaling, or automatic window-coordinate conversion is verified.

The caller must independently establish that this very frame shows a selected
level and expert selected. These are explicit preconditions, not conclusions
of this recognizer. Only complete values 0 and 100 are calibrated. Their labels
are horizontally offset by 9 pixels, so each uses its own fixed layout. The
entire numeric field through the observed empty gap is checked for extra marks.
Other values, resolutions and scaled or annotated images are unknown. One
sample per value cannot establish accuracy on all game versions or prove the
absence of an occlusion that perfectly imitates the reference.
"""

from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

_ROOT = Path(__file__).resolve().parent
_CROP_SIZE = (1075, 698)
# Coordinates are relative to the original 1075 x 698, unscaled crop. For 0,
# the label and number shift 9 pixels right compared with 100. Both field guards
# end before the next observed control at x=998.
_LAYOUTS = (
    (100, (819, 662, 889, 680), (899, 662, 927, 680),
     (889, 659, 998, 683), "attempt_100.png", (28, 18),
     "5618b74513234ca516c13b839ea762e2eb05e35f873e8c3989b164e723aaac26"),
    (0, (828, 662, 898, 680), (907, 662, 917, 680),
     (898, 659, 998, 683), "attempt_0.png", (10, 18),
     "d0bc4f2b8963e16569811a493e475b8cb24f6cd26148321c2a24ba35166ded6b"),
)
_THRESHOLDS = (160, 200)
_LABEL_HASH = "ccfdb5ce7a7ec06613c1cea0deaaa5a9a92ca848c6a0cb663c641f3925399e4c"


def _mask(image, threshold):
    # All channels must be bright: colored highlights are not white glyphs.
    return np.asarray(image.convert("RGB"), dtype=np.uint8).min(axis=2) >= threshold


def _red_occlusion(image):
    a = np.asarray(image.convert("RGB"), dtype=np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    return bool(((r > 160) & (g < 80) & (b < 80) & (r - g > 120)).any())


def read_attempts(image, *, level_selected, expert_selected):
    """Return 0 or 100 only for a calibrated observation; otherwise None.

    Both keyword arguments must be the literal ``True``, independently verified
    for this image. Supplying a previous frame's state is unsafe. Wrong geometry,
    missing references, unsupported values, and changed glyphs all return None.
    This function does not validate the identity of the selected level.
    """
    if level_selected is not True or expert_selected is not True:
        return None
    if not isinstance(image, Image.Image) or image.size != _CROP_SIZE:
        return None
    try:
        with Image.open(_ROOT / "templates" / "attempt_label.png") as source:
            label = source.convert("RGB")
        if label.size != (70, 18):
            return None
        label_masks = tuple(_mask(label, t) for t in _THRESHOLDS)
        if sha256(b"".join(m.tobytes() for m in label_masks)).hexdigest() != _LABEL_HASH:
            return None
        matches = []
        for value, label_box, number_box, field_box, filename, size, expected_hash in _LAYOUTS:
            try:
                with Image.open(_ROOT / "templates" / filename) as source:
                    number = source.convert("RGB")
                if number.size != size:
                    continue
                number_masks = tuple(_mask(number, t) for t in _THRESHOLDS)
                if sha256(b"".join(m.tobytes() for m in number_masks)).hexdigest() != expected_hash:
                    continue
                observed_label = image.crop(label_box)
                observed_field = image.crop(field_box)
                if _red_occlusion(observed_label) or _red_occlusion(observed_field):
                    continue
                # Reject colored marks in the glyph row, which could otherwise
                # hide a digit from the white-only masks. The bottom 4 rows
                # contain a colored UI border in the observed zero sample.
                rgb = np.asarray(observed_field.convert("RGB"))[:20]
                if ((rgb.max(axis=2) >= 160) & (rgb.min(axis=2) < 160)).any():
                    continue
                x = number_box[0] - field_box[0]
                y = number_box[1] - field_box[1]
                for threshold, label_mask, number_mask in zip(_THRESHOLDS, label_masks, number_masks):
                    if not np.array_equal(_mask(observed_label, threshold), label_mask):
                        break
                    expected = np.zeros((field_box[3] - field_box[1], field_box[2] - field_box[0]), dtype=bool)
                    expected[y:y + number.height, x:x + number.width] = number_mask
                    if not np.array_equal(_mask(observed_field, threshold), expected):
                        break
                else:
                    matches.append(value)
            except (OSError, ValueError, TypeError, IndexError):
                continue
        return matches[0] if len(matches) == 1 else None
    except (OSError, ValueError, TypeError, IndexError, MemoryError):
        return None
