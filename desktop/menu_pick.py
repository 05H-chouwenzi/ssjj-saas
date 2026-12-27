"""Pick the expert entry right after the difficulty menu opens.

The client closes the menu as soon as it loses the foreground, and a full
reading of the screen takes seconds.  So the entry is looked for in a small
area right below the value box and clicked at once, while the menu is still
open.  When the entry cannot be found the usual reading takes over.
"""
import ctypes
from ctypes import wintypes

import numpy as np

from desktop import dpi  # noqa: F401 -- DPI awareness before window APIs


# How long the menu is given to appear, and how much room around the value
# box is searched for the entry.
MENU_WAIT_SECONDS = 0.6
MENU_SEARCH_WIDTH = 320
MENU_SEARCH_HEIGHT = 340
MENU_SEARCH_SCORE = 0.5


def _grab(left, top, width, height):
    """A picture of a part of the screen."""
    import mss
    from PIL import Image
    if width <= 0 or height <= 0:
        return None
    with mss.mss() as screen:
        shot = screen.grab({'left': int(left), 'top': int(top),
                            'width': int(width), 'height': int(height)})
    return Image.frombytes('RGB', (shot.width, shot.height), shot.rgb)


def find_entry(image, left, top, name, recognizer):
    """The place of one menu entry, in screen coordinates."""
    if image is None or recognizer is None:
        return None
    try:
        rows, _ = recognizer(np.asarray(image)[:, :, ::-1].copy())
    except Exception:
        return None
    for entry in (rows or ()):
        if len(entry) < 3 or not isinstance(entry[1], str):
            continue
        if entry[2] < MENU_SEARCH_SCORE:
            continue
        if name not in entry[1]:
            continue
        try:
            quad = np.asarray(entry[0], dtype=np.float64)
        except (TypeError, ValueError):
            continue
        if quad.shape != (4, 2):
            continue
        x = left + float(quad[:, 0].mean())
        y = top + float(quad[:, 1].mean())
        return (int(x), int(y))
    return None


def pick_expert(value_point, recognizer, name='专家'):
    """Open the menu that belongs to the value box and click the entry.

    Returns the screen point of the entry that was found, or None.
    """
    if value_point is None:
        return None
    import time
    x, y = int(value_point[0]), int(value_point[1])
    # The list opens below the box; the area above is looked at as well
    # because a box near the lower edge opens upwards.
    time.sleep(MENU_WAIT_SECONDS)
    for offset in (0, -MENU_SEARCH_HEIGHT):
        region = _grab(x - MENU_SEARCH_WIDTH // 2, y + offset,
                       MENU_SEARCH_WIDTH, MENU_SEARCH_HEIGHT)
        found = find_entry(region, x - MENU_SEARCH_WIDTH // 2, y + offset,
                           name, recognizer)
        if found is not None:
            return found
    return None
