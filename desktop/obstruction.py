"""Notice when another window covers the game.

The client is drawn with DirectX, so it can only be read from the screen
itself: PrintWindow and the other window APIs return an empty picture for it.
Whatever lies on top of the game is therefore read instead of the game, and
the recognition quietly works on the wrong picture.  Sampling the window
shows whether that is happening.
"""
import ctypes
from ctypes import wintypes

from desktop import dpi  # noqa: F401 -- DPI awareness before window APIs
from desktop.game_popups import window_process_id


# The points that are looked at, as a fraction of the window.
SAMPLE_COLUMNS = 7
SAMPLE_ROWS = 5
# More than this share of covered points means the game cannot be read.
COVERED_SHARE = 0.2
# The samples stay a little inside the window; the border may lie off screen.
SAMPLE_MARGIN = 0.03


def _samples(window, process_ids):
    """The windows that cover the game, one entry per sample point."""
    hwnd = getattr(window, '_hWnd', None)
    if not hwnd:
        return [], 0
    try:
        user32 = ctypes.windll.user32
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return [], 0
        left, top = rect.left, rect.top
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return [], 0
        blockers = []
        samples = 0
        for row in range(SAMPLE_ROWS):
            for column in range(SAMPLE_COLUMNS):
                x = left + int(width * (SAMPLE_MARGIN + (1 - 2 * SAMPLE_MARGIN)
                                        * column / max(SAMPLE_COLUMNS - 1, 1)))
                y = top + int(height * (SAMPLE_MARGIN + (1 - 2 * SAMPLE_MARGIN)
                                        * row / max(SAMPLE_ROWS - 1, 1)))
                samples += 1
                top_window = user32.WindowFromPoint(wintypes.POINT(x, y))
                if not top_window:
                    continue
                root = user32.GetAncestor(top_window, 2) or top_window
                if root == hwnd:
                    continue
                if process_ids and window_process_id(root) in process_ids:
                    continue
                blockers.append(top_window)
        return blockers, samples
    except Exception:
        return [], 0


def covered_window(window, process_ids=None):
    """The window that hides the game, or None when the game is readable.

    A window of the client itself does not hide it: the client draws the
    difficulty menu in a separate window of its own.
    """
    blockers, samples = _samples(window, process_ids)
    if not blockers or len(blockers) / max(samples, 1) < COVERED_SHARE:
        return None
    return blockers[0]


def covered_share(window, process_ids=None):
    """How much of the game is hidden by other windows, from 0 to 1."""
    blockers, samples = _samples(window, process_ids)
    return len(blockers) / max(samples, 1)
