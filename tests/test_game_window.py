import unittest
from pathlib import PureWindowsPath
from types import SimpleNamespace

from desktop.window import GAME_ROOT, select_game_window


class WindowSelectionTests(unittest.TestCase):
    def window(self, hwnd, width=1200, height=800):
        return SimpleNamespace(_hWnd=hwnd, width=width, height=height)

    def test_ignores_explorer_and_wrong_installation(self):
        windows = [self.window(1), self.window(2), self.window(3)]
        paths = {1: PureWindowsPath(r'C:\Windows\explorer.exe'),
                 2: PureWindowsPath(r'F:\Game\生死狙击\SSJJ-4399\MicroClient.exe'),
                 3: PureWindowsPath(r'C:\Other\MicroClient.exe')}
        self.assertIs(select_game_window(windows, paths.get), windows[1])

    def test_ambiguous_or_unverifiable_windows_fail_closed(self):
        windows = [self.window(1), self.window(2)]
        self.assertIsNone(select_game_window(windows, lambda _: None))
        self.assertIsNone(select_game_window(windows, lambda _: GAME_ROOT / 'MicroClient.exe'))

    def test_small_windows_are_ignored(self):
        small = self.window(1, 200, 100)
        self.assertIsNone(select_game_window([small], lambda _: GAME_ROOT / 'MicroClient.exe'))


if __name__ == '__main__':
    unittest.main()
