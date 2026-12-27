"""Strict parsing of text read from already located game UI fields.

OCR must operate on individual, verified fields. These parsers do not locate
screens, establish that a room is unlocked, or authorize any input action.
"""
import re
import unicodedata

from core.model import Room


def _compact(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def parse_expert(value):
    text = _compact(value)
    match = re.fullmatch(r"专家([1-7])", text)
    return int(match.group(1)) if match else None


def parse_players(value):
    text = _compact(value)
    # Match the complete field; 1/3 or 1/12 must never be treated as a six-slot room.
    match = re.fullmatch(r"([1-6])/6", text)
    return int(match.group(1)) if match else None


# The label may lose its first character to the recognizer; the '战次数' of
# '挑战次数' still tells it apart from the '剩余次数' of the merit box.
ATTEMPTS_PATTERN = r"(.{0,2}战)次数[:：]([0-9]{1,3})"


def parse_attempts(value):
    text = _compact(value)
    match = re.fullmatch(ATTEMPTS_PATTERN, text)
    if not match:
        return None
    count = int(match.group(2))
    return count if count <= 100 and str(count) == match.group(2) else None


def parse_attempt_digits(value, *, label_verified, level_selected, expert_selected):
    """Parse a digit-only crop after its label and current state are verified."""
    if label_verified is not True or level_selected is not True or expert_selected is not True:
        return None
    text = _compact(value)
    if not re.fullmatch(r"[0-9]{1,3}", text):
        return None
    count = int(text)
    return count if count <= 100 and str(count) == text else None


def parse_starting(value):
    return True if _compact(value) == "刚开始" else None


def parse_room(difficulty, players, locked, status, position, level=None):
    """Create a room from individually located fields and an independently checked lock."""
    if locked is not True and locked is not False:
        locked = None
    return Room(parse_expert(difficulty), parse_players(players), locked,
                parse_starting(status), position, level)


class StableReading:
    """Require the same non-unknown parsed value in consecutive observations."""

    def __init__(self, count=2):
        if type(count) is not int or count < 2:
            raise ValueError("at least two observations are required")
        self.count = count
        self.reset()

    def reset(self):
        self._value = None
        self._context = None
        self._seen = 0

    def update(self, value, context):
        if value is None or context is None:
            self.reset()
            return None
        if value == self._value and context == self._context:
            self._seen += 1
        else:
            self._value = value
            self._context = context
            self._seen = 1
        return value if self._seen >= self.count else None
