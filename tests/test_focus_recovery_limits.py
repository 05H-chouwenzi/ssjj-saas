import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.model import Observation, Screen
from engine.runner import AdventureRunner
from desktop.window import focus_game_window


class Sink:
    def __init__(self):
        self.states = []
        self.logs = []

    def report_state(self, state, message=''):
        self.states.append((state, message))

    def log(self, message):
        self.logs.append(message)


class Function:
    def __init__(self, callback):
        self.callback = callback

    def __call__(self, *args):
        return self.callback(*args)


class FocusRecoveryTests(unittest.TestCase):
    def runner(self, code=None):
        sink = Sink()
        adapter = SimpleNamespace(diagnostic_code=code)
        runner = AdventureRunner(adapter, sink)
        self.addCleanup(runner.close)
        return runner, sink

    def test_persistent_foreground_rejection_pauses_after_deadline(self):
        runner, sink = self.runner('focus_failed')
        obs = Observation(Screen.UNKNOWN)
        self.assertFalse(runner._focus_recovery_blocked(obs, 10))
        runner.adapter.diagnostic_code = 'focus_backoff'
        # The deadline runs from the first refusal, so it ends sixty seconds later.
        self.assertFalse(runner._focus_recovery_blocked(obs, 69.9))
        self.assertTrue(runner._focus_recovery_blocked(obs, 70))
        self.assertEqual(sink.states[-1][0], 'paused')
        self.assertIn('停止自动点击', sink.states[-1][1])

    def test_unconfirmed_two_clicks_pause_without_third_click(self):
        runner, sink = self.runner('frame_read')
        runner._focus_attempts = AdventureRunner(
            SimpleNamespace(diagnostic_code='frame_read'), Sink()).max_focus_attempts
        self.assertTrue(runner._focus_recovery_blocked(Observation(Screen.FOCUS_REQUIRED), 10))
        self.assertEqual(sink.states[-1][0], 'paused')

    def test_confirmed_map_resets_focus_attempts(self):
        runner, sink = self.runner('frame_read')
        runner._focus_attempts = 2
        self.assertFalse(runner._focus_recovery_blocked(Observation(Screen.MAP), 10))
        self.assertEqual(runner._focus_attempts, 0)
        self.assertEqual(sink.states, [])

    def test_foreground_request_never_maximizes_and_releases_the_input_queue(self):
        calls = []
        user = SimpleNamespace(
            GetForegroundWindow=Function(lambda: 999),
            IsIconic=Function(lambda hwnd: False),
            SetForegroundWindow=Function(
                lambda hwnd: calls.append(('foreground', hwnd)) or False),
            BringWindowToTop=Function(lambda hwnd: calls.append(('top', hwnd)) or False),
            ShowWindow=Function(lambda hwnd, mode: calls.append(('show', mode))),
            GetWindowThreadProcessId=Function(lambda hwnd, pid: 4242),
            AttachThreadInput=Function(
                lambda first, second, attach: calls.append(('attach', first, second, attach)) or True),
            keybd_event=Function(lambda *args: calls.append(('key', args))))
        kernel = SimpleNamespace(GetCurrentThreadId=Function(lambda: 7))
        with patch('desktop.window.ctypes.windll',
                   SimpleNamespace(user32=user, kernel32=kernel)):
            self.assertFalse(focus_game_window(SimpleNamespace(_hWnd=123)))
        # The window is never maximized.
        self.assertNotIn(('show', 9), calls)
        # The input queue of the foreground thread is joined and released again.
        attached = [call for call in calls if call[0] == 'attach']
        self.assertEqual([call[3] for call in attached], [True, False])
        self.assertTrue(any(call[0] == 'foreground' for call in calls))

    def test_minimized_window_is_restored_but_never_maximized(self):
        calls = []
        states = {'iconic': True, 'foreground': 999}

        def iconic(hwnd):
            return states['iconic']

        def show(hwnd, mode):
            calls.append(('show', mode))
            states['iconic'] = False

        def foreground(hwnd):
            states['foreground'] = hwnd
            return True

        user = SimpleNamespace(
            GetForegroundWindow=Function(lambda: states['foreground']),
            IsIconic=Function(iconic),
            SetForegroundWindow=Function(foreground),
            BringWindowToTop=Function(lambda hwnd: True),
            ShowWindow=Function(show),
            GetWindowThreadProcessId=Function(lambda hwnd, pid: 4242),
            AttachThreadInput=Function(lambda *args: True),
            keybd_event=Function(lambda *args: None))
        kernel = SimpleNamespace(GetCurrentThreadId=Function(lambda: 7))
        with patch('desktop.window.ctypes.windll',
                   SimpleNamespace(user32=user, kernel32=kernel)):
            self.assertTrue(focus_game_window(SimpleNamespace(_hWnd=123)))
        self.assertEqual(calls, [('show', 9)])


if __name__ == '__main__':
    unittest.main()
