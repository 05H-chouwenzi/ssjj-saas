import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from ui.hotkeys import GameHotkeys
from ui.progress import ProgressGUI
from app.game_adapter import LiveGameAdapter


class HotkeyTests(unittest.TestCase):
    def test_only_function_keys_emit_control_and_repeat_is_ignored(self):
        keyboard = SimpleNamespace(Key=SimpleNamespace(f8=object(), f9=object()))
        calls = []
        keys = GameHotkeys(calls.append, keyboard)
        keys._press('regular-key')
        keys._press(keyboard.Key.f8)
        keys._press(keyboard.Key.f8)
        keys._release(keyboard.Key.f8)
        keys._press(keyboard.Key.f8)
        keys._press(keyboard.Key.f9)
        self.assertEqual(calls, ['start', 'start', 'pause'])
        self.assertNotIn('regular-key', keys._pressed)

    def test_hotkey_requests_are_queued_without_tk_calls(self):
        gui = object.__new__(ProgressGUI)
        gui._events = queue.Queue()
        gui.request_control('start')
        gui.request_control('pause')
        gui.request_control('private-text')
        self.assertEqual(gui._events.get_nowait(), ('hotkey', 'start'))
        self.assertEqual(gui._events.get_nowait(), ('hotkey', 'pause'))
        self.assertTrue(gui._events.empty())

    def gui(self):
        gui = object.__new__(ProgressGUI)
        gui._connected = True
        gui._pending = None
        gui._state = 'idle'
        gui._values = {}
        gui._status = Mock()
        gui._append_log = Mock()
        gui._refresh_controls = Mock()
        gui._commands = queue.Queue()
        gui._prepare_start = Mock(return_value=True)
        gui._closed = False
        gui.root = Mock()
        return gui

    def test_start_button_prepares_foreground_before_queueing_worker(self):
        gui = self.gui()
        def prepare():
            self.assertTrue(gui._commands.empty())
            return True
        gui._prepare_start.side_effect = prepare
        gui._start()
        gui._prepare_start.assert_not_called()
        self.assertTrue(gui._commands.empty())
        delay, finish = gui.root.after.call_args.args
        self.assertEqual(delay, 150)
        finish()
        gui._prepare_start.assert_called_once()
        self.assertEqual(gui._commands.get_nowait(), ('start', False))

    def test_in_game_hotkey_does_not_request_foreground_again(self):
        gui = self.gui()
        gui._start(from_hotkey=True)
        gui._prepare_start.assert_not_called()
        self.assertEqual(gui._commands.get_nowait(), ('start', False))

    def test_adapter_prepare_start_does_not_capture_or_click(self):
        window = object()
        capture, click = Mock(), Mock()
        focuser = Mock(return_value=True)
        adapter = LiveGameAdapter(observer=object(), locator=lambda: window,
                                  focuser=focuser, capture=capture, click=click)
        self.assertTrue(adapter.prepare_start())
        focuser.assert_called_once()
        self.assertIs(focuser.call_args[0][0], window)
        capture.assert_not_called()
        click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
