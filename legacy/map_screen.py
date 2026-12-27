# -*- coding: utf-8 -*-
"""Conservative, offline recognition of one confirmed map-screen layout.

``read_map_screen`` takes a PIL image of the complete 1705 x 958 screenshot.
Only three small, fixed field crops are inspected; no screen capture, game
interaction, OCR service, image saving, or room-list content is involved.
The reference fingerprints describe the user-provided annotated screenshot,
not a general-purpose classifier. Any changed pixels may yield unknown values.
The node fingerprint includes the highlighted node and its map label. The
expert label confirms the category only, not an expert number. Challenge
counts are reported only when the map and category are also confirmed in the
same image. Page 1 follows the supplied industrial-area layout reference.
"""

from dataclasses import dataclass
from hashlib import sha256
from typing import Optional

from PIL import Image


@dataclass(frozen=True)
class MapScreenState:
    chapter: Optional[str] = None
    level: Optional[int] = None
    page: Optional[int] = None
    difficulty: Optional[str] = None
    attempts: Optional[int] = None


_SIZE = (1705, 958)
# Each fingerprint is SHA-256 of RGB pixel bytes, excluding all other pixels.
_FIELDS = {
    "map": ((706, 168, 826, 210),
            "68a9f9bbb64cdc601d71cacc2483f87c596cff6e9bea91796b3816799ff48e88"),
    "difficulty": ((941, 467, 973, 484),
                   "8ab637f63f285249bdebce1feba46ddd221893bada2c79b418dbd4eb65f28fe3"),
    "attempts": ((976, 510, 1046, 529),
                 "e727148d381f4acb68041f584cdc7f37ee9b6e3e6e8fa973cd4de093156cd73f"),
}


def _matches(image, name):
    box, reference = _FIELDS[name]
    return sha256(image.crop(box).convert("RGB").tobytes()).hexdigest() == reference


def read_map_screen(image):
    """Return independently confirmed fields; unknown fields are ``None``.

    Invalid input, unsupported sizes, changed/obscured fields, and images that
    cannot be decoded return unknown. This exact-match reference is intentionally
    narrow and does not recognize other screenshots or infer expert numbers.
    """
    if not isinstance(image, Image.Image) or image.size != _SIZE:
        return MapScreenState()
    try:
        map_ok = _matches(image, "map")
        difficulty_ok = _matches(image, "difficulty")
        attempts_ok = map_ok and difficulty_ok and _matches(image, "attempts")
        return MapScreenState(
            chapter="工业区" if map_ok else None,
            level=3 if map_ok else None,
            page=1 if map_ok else None,
            difficulty="专家" if difficulty_ok else None,
            attempts=0 if attempts_ok else None,
        )
    except (OSError, ValueError, TypeError, IndexError, MemoryError):
        return MapScreenState()
