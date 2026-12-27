import ctypes
import unittest

from unittest.mock import Mock, patch

from desktop.input import Input, InputRejected, NativeMouse, WindowsMouseBackend, input_diagnostics


class Backend:
    def __init__(self):
        self.point = (0, 0)
        self.events = []
        self.rejected = False
        self.wrong_position = False

    def move(self, point):
        self.point = point

    def position(self):
        return (0, 0) if self.wrong_position else self.point

    def send(self, flags, wheel=0):
        if self.rejected:
            raise InputRejected('send', 5)
        self.events.append((flags, wheel))


class NativeMouseTests(unittest.TestCase):
    def test_windows_input_structure_size(self):
        self.assertEqual(ctypes.sizeof(Input), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    def test_click_checks_real_position_and_sends_down_and_up(self):
        backend = Backend()
        NativeMouse(backend, lambda seconds: None).click((120, 230), lambda point: True)
        self.assertEqual(backend.point, (120, 230))
        self.assertEqual(backend.events, [(2, 0), (4, 0)])

    def test_bad_cursor_position_prevents_click(self):
        backend = Backend()
        backend.wrong_position = True
        with self.assertRaises(InputRejected) as error:
            NativeMouse(backend, lambda s: None).click((20, 30), lambda p: True)
        self.assertEqual(error.exception.code, 'position')
        self.assertEqual(backend.events, [])

    def test_guard_rechecked_after_movement(self):
        backend = Backend()
        checks = iter((True, False))
        with self.assertRaises(InputRejected):
            NativeMouse(backend, lambda s: None).click((20, 30), lambda p: next(checks))
        self.assertEqual(backend.events, [])

    def test_system_rejection_is_not_success(self):
        backend = Backend()
        backend.rejected = True
        with self.assertRaises(InputRejected) as error:
            NativeMouse(backend, lambda s: None).click((20, 30), lambda p: True)
        self.assertIn('5', error.exception.safe_message())
        self.assertEqual(backend.events, [])

    def test_move_error_zero_is_logged_and_never_retried(self):
        backend = Mock()
        backend.move.side_effect = InputRejected('move', 0)
        diagnostics = Mock(return_value={
            'cursor_position_ok': True, 'thread_desktop': 'Default', 'is_admin': False,
                                          'foreground_has_more_rights': None})
        mouse = NativeMouse(backend, lambda s: None, diagnostics)
        with self.assertRaises(InputRejected) as caught:
            mouse.click((20, 30), lambda p: True)
        with self.assertLogs('native_mouse_test', level='ERROR') as logs:
            import logging
            logging.getLogger('native_mouse_test').error(caught.exception.safe_message())
        self.assertIn('系统错误码=0', logs.output[0])
        self.assertIn('系统未提供原因', logs.output[0])
        self.assertIn('GetCursorPos成功=是', logs.output[0])
        self.assertIn('线程desktop=Default', logs.output[0])
        self.assertIn('工具管理员=否', logs.output[0])
        backend.move.assert_called_once_with((20, 30))
        backend.position.assert_not_called()
        backend.send.assert_not_called()
        diagnostics.assert_called_once_with()

    def test_error_text_and_diagnostics_are_sanitized(self):
        secret = 'private-desktop-password-path'
        error = InputRejected(secret, secret, {
            'cursor_position_ok': secret, 'thread_desktop': secret,
            'is_admin': secret, 'extra': secret})
        self.assertNotIn(secret, error.safe_message())
        self.assertNotIn(secret, str(error))
        self.assertIn('系统错误码=0', error.safe_message())
        self.assertIn('线程desktop=未知', error.safe_message())
        self.assertIn('GetCursorPos成功=未知', error.safe_message())
        self.assertIn('工具管理员=未知', error.safe_message())
        for code in InputRejected.MESSAGES:
            self.assertIn('系统错误码=0', InputRejected(code).safe_message())
        self.assertIn('系统错误码=5', InputRejected('move', 5).safe_message())

    def test_diagnostics_failure_preserves_original_rejection(self):
        backend = Mock()
        backend.move.side_effect = InputRejected('move', 5)
        diagnostics = Mock(side_effect=RuntimeError('private diagnostic details'))
        with self.assertRaises(InputRejected) as caught:
            NativeMouse(backend, lambda s: None, diagnostics).scroll((20, 30), lambda p: True)
        self.assertEqual(caught.exception.winerror, 5)
        self.assertNotIn('private', str(caught.exception))
        self.assertIn('线程desktop=未知', caught.exception.safe_message())
        backend.send.assert_not_called()

    def test_backend_preserves_zero_before_diagnostics(self):
        backend = WindowsMouseBackend.__new__(WindowsMouseBackend)
        backend.api = Mock()
        backend.api.SetCursorPos.return_value = 0
        with patch.object(ctypes, 'set_last_error', create=True), \
                patch.object(ctypes, 'get_last_error', return_value=0, create=True):
            with self.assertRaises(InputRejected) as caught:
                backend.move((20, 30))
        self.assertEqual(caught.exception.winerror, 0)
        backend.api.SendInput.assert_not_called()

    def test_read_only_diagnostics_classify_desktop_without_exposing_name(self):
        for desktop_name, expected in [('Default', 'Default'),
                                       ('private-desktop-name', '非Default')]:
            with self.subTest(desktop=expected):
                user32, kernel32, shell32 = Mock(), Mock(), Mock()
                user32.GetCursorPos.return_value = 1
                user32.GetThreadDesktop.return_value = 123
                def get_name(handle, index, buffer, size, needed):
                    buffer.value = desktop_name
                    return 1
                user32.GetUserObjectInformationW.side_effect = get_name
                shell32.IsUserAnAdmin.return_value = 0
                libraries = {'user32': user32, 'kernel32': kernel32, 'shell32': shell32}
                with patch.object(ctypes, 'WinDLL', side_effect=lambda name, **kw: libraries[name],
                                  create=True):
                    result = input_diagnostics()
                self.assertEqual(result, {'cursor_position_ok': True,
                                          'thread_desktop': expected, 'is_admin': False,
                                          'foreground_has_more_rights': None})
                user32.OpenInputDesktop.assert_not_called()
                user32.SetThreadDesktop.assert_not_called()
                user32.SwitchDesktop.assert_not_called()
                user32.SetCursorPos.assert_not_called()
                user32.SendInput.assert_not_called()

    def test_diagnostics_unavailable_is_unknown(self):
        with patch.object(ctypes, 'WinDLL', side_effect=OSError('private details'), create=True):
            self.assertEqual(input_diagnostics(), {'cursor_position_ok': None,
                                                   'thread_desktop': None, 'is_admin': None,
                                                   'foreground_has_more_rights': None})

    def test_release_sent_even_when_hold_is_interrupted(self):
        backend = Backend()
        def sleep(seconds):
            if seconds == .08:
                raise RuntimeError('interrupted')
        with self.assertRaises(RuntimeError):
            NativeMouse(backend, sleep).click((20, 30), lambda p: True)
        self.assertEqual(backend.events, [(2, 0), (4, 0)])

    def test_double_click_and_wheel_use_the_same_guard(self):
        backend = Backend()
        mouse = NativeMouse(backend, lambda s: None)
        mouse.double_click((20, 30), lambda p: True)
        mouse.scroll((20, 30), lambda p: True)
        self.assertEqual(backend.events, [(2, 0), (4, 0), (2, 0), (4, 0), (0x800, -360)])


if __name__ == '__main__':
    unittest.main()
