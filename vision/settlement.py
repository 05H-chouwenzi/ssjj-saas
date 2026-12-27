# -*- coding: utf-8 -*-
"""Conservative local recognition for adventure.Observation.

VisualAdapter().observe() does not capture anything and returns UNKNOWN. To opt
in to Windows capture, supply WindowCapture(title, allow_capture). The caller
must obtain explicit user permission, then call set_capture_authorized(True).
The caller-provided zero-argument allow_capture gate must also return exactly
True only when the game is past login and all three regions contain no account
or credential information::

    source = WindowCapture("生死狙击", allow_capture=is_safe_game_screen)
    # Only after the user has explicitly enabled capture:
    source.set_capture_authorized(True)
    visual = VisualAdapter(source)
    obs = visual.observe()
    point = visual.last_action_position  # absolute screen pixels, or None
    source.set_capture_authorized(False)  # revoke

Both gates are checked before every region capture. False/error captures nothing
further. The source captures only the settlement title and two button regions,
only from a unique foreground game window with validated 1920x1080 geometry;
it does not move, activate, restore, or click the window. It never saves or
prints pixels. These coordinates are not inherently private on other screens;
the privacy gate is essential and must be established independently, without
capturing a login screen. The three regions are captured sequentially twice; any
change between passes is rejected, but this is not an atomic screenshot.

Only the settlement confirmation and exit views have sufficient sample evidence.
They require a completion-title anchor, the corresponding button, and compatible
brightness; a dimmed exit behind the confirmation overlay is never actionable.
All other views, including battle/loading, are UNKNOWN. No level, chapter,
attempt, room, or loading-progress information is inferred. A still image or a
failed capture never proves that the client is closed.

last_action_position belongs ONLY to the latest observe/analyze call and must
not be reused after the scene changes. A caller must re-observe before acting.
Coordinate-bearing frames must use the exact 1920x1080 screenshot geometry and a
same-sized (left, top, width, height) screen rectangle. Offline analysis without
such a rectangle can recognize a screen but never marks an action available.
This module only observes; it contains no input or game-control operations.
"""

from pathlib import Path
from threading import Event

import numpy as np
from PIL import Image

from core.paths import ROOT as _PROJECT_ROOT
from core.model import Observation, Screen


_ROOT = _PROJECT_ROOT
# The reference capture the settlement samples were taken at.  Every region is
# scaled to the actual frame, so a client of another size is read as well.
_SIZE = (1920, 1080)
# A title crop from a verified settlement sample; excludes the account area.
_TITLE_BOX = (820, 43, 1100, 99)
# Exactly the pixels used by title comparison and the two button searches.
_CAPTURE_BOXES = (_TITLE_BOX, (898, 421, 1063, 482), (878, 630, 1018, 694))


def _scaled(box, size):
    """Scale a reference box to the size of the frame."""
    factor_x = size[0] / _SIZE[0]
    factor_y = size[1] / _SIZE[1]
    return (round(box[0] * factor_x), round(box[1] * factor_y),
            round(box[2] * factor_x), round(box[3] * factor_y))


def _resized(template, size):
    """Scale a template to the size of the frame."""
    factor_x = size[0] / _SIZE[0]
    factor_y = size[1] / _SIZE[1]
    width = max(3, round(template.shape[1] * factor_x))
    height = max(3, round(template.shape[0] * factor_y))
    import cv2
    return cv2.resize(template, (width, height), interpolation=cv2.INTER_AREA)


def _score(image, template):
    """Normalized correlation; uniform or missing patches cannot match."""
    if image.shape != template.shape:
        return -1.0
    a = image.astype(np.float32)
    b = template.astype(np.float32)
    a -= a.mean()
    b -= b.mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.sum(a * b) / denom) if denom > 1e-6 else -1.0


def _find_button(image, template, xs, ys):
    h, w = template.shape
    best = (-1.0, None)
    for y in ys:
        for x in xs:
            score = _score(image[y:y + h, x:x + w], template)
            if score > best[0]:
                best = (score, (x + w // 2, y + h // 2))
    return best


class WindowCapture:
    """Opt-in foreground-window capture. The privacy gate is mandatory."""

    def __init__(self, title, allow_capture):
        if not isinstance(title, str) or not title.strip() or not callable(allow_capture):
            raise ValueError("A nonempty window title and privacy gate are required")
        self.title = title
        self.allow_capture = allow_capture
        self._authorized = Event()

    def set_capture_authorized(self, authorized):
        """Enable only following explicit user consent; False revokes capture."""
        if type(authorized) is not bool:
            raise TypeError("authorized must be a bool")
        if authorized:
            self._authorized.set()
        else:
            self._authorized.clear()

    def _permitted(self):
        return (self._authorized.is_set() and self.allow_capture() is True
                and self._authorized.is_set())

    def __call__(self):
        # Refuse before importing or accessing any screen-capture API.
        if not self._permitted():
            return None
        # Imports are lazy so offline recognition works without Windows packages.
        import ctypes
        import mss
        import pygetwindow as gw

        if not hasattr(ctypes, "windll"):
            return None
        user32 = ctypes.windll.user32
        foreground = user32.GetForegroundWindow()
        windows = [w for w in gw.getWindowsWithTitle(self.title)
                   if w.title and getattr(w, "_hWnd", None) == foreground
                   and not any(word in w.title.lower() for word in
                       ("登录", "启动器", "launcher", "助手"))]
        if len(windows) != 1:
            return None
        window = windows[0]
        hwnd = getattr(window, "_hWnd", None)
        # This capture path only reads the bounded regions of the calibrated
        # client; the live path captures the window itself and scales there.
        if (not hwnd or user32.GetForegroundWindow() != hwnd or
                user32.IsIconic(hwnd) or (window.width, window.height) != _SIZE):
            return None
        rect = (int(window.left), int(window.top), int(window.width), int(window.height))

        def still_valid():
            return (self._permitted() and user32.GetForegroundWindow() == hwnd
                    and not user32.IsIconic(hwnd)
                    and (window.left, window.top, window.width, window.height) == rect)

        # Independent captures are not atomic. Reject if either pass differs or
        # authorization, focus or geometry changes during any capture.
        snapshots = []
        with mss.mss() as sct:
            for _ in range(2):
                patches = []
                for x0, y0, x1, y1 in _CAPTURE_BOXES:
                    if not still_valid():
                        return None
                    shot = sct.grab({"left": rect[0] + x0, "top": rect[1] + y0,
                                     "width": x1 - x0, "height": y1 - y0})
                    if (shot.width, shot.height) != (x1 - x0, y1 - y0):
                        return None
                    patches.append(shot.rgb)
                    if not still_valid():
                        return None
                snapshots.append(patches)
        if snapshots[0] != snapshots[1] or not still_valid():
            return None
        image = Image.new("RGB", _SIZE)
        for box, rgb in zip(_CAPTURE_BOXES, snapshots[1]):
            x0, y0, x1, y1 = box
            image.paste(Image.frombytes("RGB", (x1 - x0, y1 - y0), rgb), (x0, y0))
        return image, rect


class VisualAdapter:
    """Produce a fresh Observation from an optional frame source; never acts."""

    def __init__(self, frame_source=None):
        if frame_source is not None and not callable(frame_source):
            raise TypeError("frame_source must be callable")
        self.frame_source = frame_source
        self.last_action_position = None

    def observe(self):
        """Capture and recognize once. Unavailable/invalid capture is UNKNOWN."""
        self.last_action_position = None
        if self.frame_source is None:
            return Observation(Screen.UNKNOWN)
        try:
            frame = self.frame_source()
            if frame is None:
                return Observation(Screen.UNKNOWN)
            image, screen_rect = frame
            return self.analyze(image, screen_rect)
        except Exception:
            # Capture and input errors may contain private data; never log them.
            self.last_action_position = None
            return Observation(Screen.UNKNOWN)

    def analyze(self, image, screen_rect=None):
        """Recognize a PIL image; optional rect maps a verified button to screen pixels."""
        self.last_action_position = None
        try:
            if not isinstance(image, Image.Image):
                return Observation(Screen.UNKNOWN)
            width, height = image.size
            if width < 640 or height < 360:
                return Observation(Screen.UNKNOWN)
            with Image.open(_ROOT / "samples" / "loading.jpg") as ref:
                if ref.size != _SIZE:
                    return Observation(Screen.UNKNOWN)
                title = np.asarray(ref.convert("L").crop(_TITLE_BOX))
            with Image.open(_ROOT / "templates" / "btn_ok.png") as ref:
                ok = np.asarray(ref.convert("L"))
            with Image.open(_ROOT / "templates" / "btn_quit.png") as ref:
                quit_button = np.asarray(ref.convert("L"))
            if ok.shape != (54, 156) or quit_button.shape != (56, 122):
                return Observation(Screen.UNKNOWN)
            title = _resized(title, image.size)
            ok = _resized(ok, image.size)
            quit_button = _resized(quit_button, image.size)
            gray = np.asarray(image.convert("L"))
            x0, y0, x1, y1 = _scaled(_TITLE_BOX, image.size)
            title_patch = gray[y0:y1, x0:x1]
            if title_patch.shape != title.shape:
                return Observation(Screen.UNKNOWN)
            if _score(title_patch, title) < 0.90:
                return Observation(Screen.UNKNOWN)
            brightness = float(title_patch.mean()) / max(float(title.mean()), 1.0)
            point = None
            bx0, by0, bx1, by1 = _scaled(_CAPTURE_BOXES[1], image.size)
            cx0, cy0, cx1, cy1 = _scaled(_CAPTURE_BOXES[2], image.size)
            # The overlay dims the underlying exit button; do not classify it as EXIT.
            if 0.25 <= brightness <= 0.55:
                score, point = _find_button(gray, ok, range(bx0, bx0 + 10),
                                            range(by0, by0 + 8))
                screen = Screen.CONFIRM if score >= 0.78 else Screen.UNKNOWN
            elif 0.80 <= brightness <= 1.20:
                score, point = _find_button(gray, quit_button, range(cx0, cx0 + 19),
                                            range(cy0, cy0 + 9))
                screen = Screen.EXIT if score >= 0.85 else Screen.UNKNOWN
            else:
                screen = Screen.UNKNOWN
            if screen is Screen.UNKNOWN:
                return Observation(screen)
            if (isinstance(screen_rect, (tuple, list)) and len(screen_rect) == 4
                    and all(type(n) is int for n in screen_rect)
                    and tuple(screen_rect[2:]) == image.size):
                self.last_action_position = (screen_rect[0] + point[0], screen_rect[1] + point[1])
            return Observation(screen, action_available=self.last_action_position is not None)
        except (OSError, ValueError, TypeError, IndexError):
            return Observation(Screen.UNKNOWN)

