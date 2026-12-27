"""Rules and state decisions for the six-chapter adventure workflow.

This module does not capture the screen or send input.  Observations must come
from verified visual recognition; an unknown field is never treated as a match.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Tuple


CHAPTERS = (
    ("工业区", 10),
    ("城市突袭", 10),
    ("玛雅迷踪", 10),
    ("沙漠奇兵", 10),
    ("地狱之城", 10),
    ("海岛魅影", 12),
)


@dataclass(frozen=True)
class Level:
    chapter: int
    number: int

    @property
    def chapter_name(self):
        return CHAPTERS[self.chapter][0]

    @property
    def page(self):
        return 1 if self.number <= (7 if self.chapter == 5 else 6) else 2

    @property
    def name(self):
        return f"{self.chapter_name}{self.number:02d}"

    def next(self):
        if self.number < CHAPTERS[self.chapter][1]:
            return Level(self.chapter, self.number + 1)
        if self.chapter + 1 < len(CHAPTERS):
            return Level(self.chapter + 1, 1)
        return None


@dataclass(frozen=True)
class Room:
    difficulty: Optional[int]
    players: Optional[int]
    locked: Optional[bool]
    just_started: Optional[bool]
    position: Optional[Tuple[int, int]] = None
    # The level the room belongs to.  The client lists every room of the
    # current section, so a room is only usable once its own level is known.
    level: Optional[Level] = None

    def eligible(self):
        return (type(self.difficulty) is int and self.difficulty in (4, 6, 7)
                and type(self.players) is int and self.players in (3, 4, 5)
                and self.locked is False and self.just_started is True
                and self.position is not None and self.level is not None)


def choose_room(rooms, level=None):
    """Choose the fullest positively identified room on the visible screen.

    When ``level`` is given only rooms of that level are considered, so a room
    of a neighbouring level in the same section is never joined.
    """
    candidates = [room for room in rooms
                  if room.eligible() and (level is None or room.level == level)]
    return max(candidates, key=lambda room: room.players, default=None)


class CredentialsRequired(RuntimeError):
    """The game login screen is visible and requires player credentials."""


class Screen(str, Enum):
    UNKNOWN = "unknown"
    CLOSED = "closed"
    FOCUS_REQUIRED = "focus_required"
    LOGIN = "login"
    SERVER = "server"
    ACTIVITY = "activity"
    NAVIGATION = "navigation"
    MAP = "map"
    DIFFICULTY_MENU = "difficulty_menu"
    ROOMS = "rooms"
    ENTRY_TRANSITION = "entry_transition"
    LOADING = "loading"
    BATTLE = "battle"
    CONFIRM = "confirm"
    EXIT = "exit"
    DISCONNECTED = "disconnected"


class Action(str, Enum):
    WAIT = "wait"
    START_CLIENT = "start_client"
    RESTORE_FOCUS = "restore_focus"
    LOGIN = "login"
    SELECT_SERVER = "select_server"
    CLOSE_ACTIVITY = "close_activity"
    NAVIGATE = "navigate"
    SELECT_PAGE = "select_page"
    SELECT_LEVEL = "select_level"
    SELECT_EXPERT = "select_expert"
    CHOOSE_EXPERT = "choose_expert"
    OPEN_ROOMS = "open_rooms"
    CLOSE_ROOMS = "close_rooms"
    SCROLL_ROOMS = "scroll_rooms"
    JOIN_ROOM = "join_room"
    CONFIRM = "confirm"
    EXIT = "exit"
    RETURN_LOBBY = "return_lobby"
    RESTART_CLIENT = "restart_client"
    COMPLETE = "complete"


@dataclass(frozen=True)
class Observation:
    screen: Screen
    chapter: Optional[int] = None
    page: Optional[int] = None
    selected_level: Optional[Level] = None
    expert_selected: Optional[bool] = None
    expert_control_available: bool = False
    attempts: Optional[int] = None
    rooms: Tuple[Room, ...] = ()
    # True only after the visible list has been searched through its end.
    rooms_at_end: Optional[bool] = None
    # A stable fingerprint of the loading progress, not the whole animated frame.
    loading_progress: Optional[str] = None
    # State-specific action has been positively located by the visual adapter.
    action_available: bool = False
    detail: Optional[str] = None
    outside_target_map: bool = False
    # True when the room list panel is open.  Its button is a switch, so it
    # must not be pressed again while the panel is showing.
    room_panel_open: bool = False


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str
    target: object = None
