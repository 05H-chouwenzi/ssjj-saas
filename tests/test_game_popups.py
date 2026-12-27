import unittest
from types import SimpleNamespace
from unittest.mock import patch

from desktop import game_popups
from desktop.window import (capture_foreground, focus_game_window,
                            point_belongs_to_foreground_game)


class Function:
    def __init__(self, callback):
        self.callback = callback

    def __call__(self, *args):
        return self.callback(*args)


GAME_HWND = 100
POPUP_HWND = 200
OTHER_HWND = 300
GAME_PID = 11
POPUP_PID = 12
OTHER_PID = 99


def user32(foreground=GAME_HWND, point_window=GAME_HWND, taken=None):
    return SimpleNamespace(
        GetForegroundWindow=Function(lambda: foreground),
        IsIconic=Function(lambda hwnd: False),
        SetForegroundWindow=Function(
            lambda hwnd: (taken.append(hwnd) if taken is not None else True)),
        BringWindowToTop=Function(lambda hwnd: True),
        ShowWindow=Function(lambda hwnd, mode: None),
        GetWindowThreadProcessId=Function(lambda hwnd, pid: None),
        AttachThreadInput=Function(lambda *args: True),
        WindowFromPoint=Function(lambda point: point_window),
        GetAncestor=Function(lambda hwnd, flag: hwnd),
    )


def kernel32():
    return SimpleNamespace(GetCurrentThreadId=Function(lambda: 1))


class GamePopupTests(unittest.TestCase):
    """The client's own popups count as the game being in front.

    The difficulty menu is drawn by a separate process of the client and it
    closes as soon as it loses the foreground, so the tool must leave it alone.
    """

    def test_a_popup_of_the_client_keeps_the_foreground(self):
        taken = []
        user = user32(foreground=POPUP_HWND, taken=taken)
        with patch('desktop.window.ctypes.windll',
                   SimpleNamespace(user32=user, kernel32=kernel32())), \
             patch('desktop.window.foreground_belongs_to_game', return_value=True):
            self.assertTrue(focus_game_window(
                SimpleNamespace(_hWnd=GAME_HWND), {GAME_PID, POPUP_PID}))
        self.assertEqual(taken, [])

    def test_the_foreground_is_taken_from_a_foreign_window(self):
        taken = []
        user = user32(foreground=OTHER_HWND, taken=taken)
        with patch('desktop.window.ctypes.windll',
                   SimpleNamespace(user32=user, kernel32=kernel32())), \
             patch('desktop.window.foreground_belongs_to_game', return_value=False):
            focus_game_window(SimpleNamespace(_hWnd=GAME_HWND), {GAME_PID})
        self.assertIn(GAME_HWND, taken)

    def test_a_click_on_a_popup_of_the_client_is_allowed(self):
        user = user32(foreground=POPUP_HWND, point_window=POPUP_HWND)
        with patch('desktop.window.ctypes.windll', SimpleNamespace(user32=user)), \
             patch('desktop.window.foreground_belongs_to_game', return_value=True), \
             patch('desktop.window.point_belongs_to_game', return_value=True):
            self.assertTrue(point_belongs_to_foreground_game(
                SimpleNamespace(_hWnd=GAME_HWND), (10, 10), {GAME_PID, POPUP_PID}))

    def test_a_click_on_a_foreign_window_is_still_refused(self):
        user = user32(foreground=POPUP_HWND, point_window=OTHER_HWND)
        with patch('desktop.window.ctypes.windll', SimpleNamespace(user32=user)), \
             patch('desktop.window.foreground_belongs_to_game', return_value=True), \
             patch('desktop.window.point_belongs_to_game', return_value=False):
            self.assertFalse(point_belongs_to_foreground_game(
                SimpleNamespace(_hWnd=GAME_HWND), (10, 10), {GAME_PID, POPUP_PID}))

    def test_the_process_tree_includes_the_children(self):
        processes = [(1, 0), (GAME_PID, 1), (POPUP_PID, GAME_PID), (OTHER_PID, 1)]
        with patch.object(game_popups, '_processes', return_value=processes):
            found = game_popups.descendant_process_ids(GAME_PID)
        self.assertEqual(found, {GAME_PID, POPUP_PID})

    def test_a_window_of_the_client_is_recognized(self):
        with patch.object(game_popups, 'window_process_id', return_value=POPUP_PID), \
             patch.object(game_popups, 'foreground_belongs_to_game', return_value=True):
            self.assertTrue(game_popups.foreground_belongs_to_game({GAME_PID, POPUP_PID}))


if __name__ == '__main__':
    unittest.main()
