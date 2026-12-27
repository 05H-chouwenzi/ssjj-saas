import tkinter as tk
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from ui.progress import ProgressGUI


class ProgressGUITests(unittest.TestCase):
    def setUp(self):
        self.gui = ProgressGUI()
        self.gui.root.withdraw()
        self.gui.root.update_idletasks()
        self.addCleanup(self.gui._close)

    def log_text(self):
        return self.gui._log_view.get('1.0', 'end-1c')

    def test_topmost_defaults_on_and_can_be_toggled(self):
        self.assertTrue(self.gui._topmost.get())
        self.assertTrue(self.gui.root.attributes('-topmost'))
        self.assertEqual(self.gui._topmost_button.cget('text'), '已置顶')
        with patch.object(self.gui.root, 'attributes', wraps=self.gui.root.attributes) as attributes:
            self.gui._topmost_button.invoke()
            self.assertFalse(self.gui._topmost.get())
            attributes.assert_called_with('-topmost', False)
            self.assertEqual(self.gui._topmost_button.cget('text'), '窗口置顶')
            self.gui._topmost_button.invoke()
            self.assertTrue(self.gui._topmost.get())
            attributes.assert_called_with('-topmost', True)
            self.assertEqual(self.gui._topmost_button.cget('text'), '已置顶')
        self.gui.root.update_idletasks()
        self.assertTrue(self.gui.root.attributes('-topmost'))

    def test_topmost_button_matches_control_style_and_size_in_both_states(self):
        buttons = (self.gui._start_button, self.gui._pause_button, self.gui._topmost_button)
        for _ in range(3):
            self.gui.root.update_idletasks()
            for button in buttons:
                self.assertEqual(button.winfo_class(), 'TButton')
                # The three buttons must share one style so they scale together.
                self.assertEqual(button.cget('style'), self.gui._start_button.cget('style'))
                self.assertEqual(int(button.cget('width')), 10)
                self.assertEqual(button.winfo_reqwidth(), self.gui._start_button.winfo_reqwidth())
                self.assertEqual(button.winfo_reqheight(), self.gui._start_button.winfo_reqheight())
            self.gui._topmost_button.invoke()

    def test_the_window_scales_its_text_with_its_size(self):
        base = self.gui._style.lookup('App.TLabel', 'font')
        self.gui._apply_scale(width=1240, height=900)
        grown = self.gui._style.lookup('App.TLabel', 'font')
        self.assertNotEqual(base, grown)
        self.assertGreater(self.gui._scale, 1.0)
        self.assertIn('20', grown)
        self.gui._apply_scale(width=310, height=225)
        self.assertLess(self.gui._scale, 1.0)
        self.gui._apply_scale(width=620, height=450)
        self.assertAlmostEqual(self.gui._scale, 1.0, places=2)

    def test_a_drag_does_not_rebuild_the_interface_for_every_pixel(self):
        # Rebuilding the styles on every pixel of a drag makes the window
        # stutter, so the work is postponed until the size has settled.
        applied = []
        original = self.gui._style.configure

        def record(style, **kw):
            applied.append(style)
            return original(style, **kw)

        self.gui._style.configure = record
        for index in range(30):
            self.gui._on_resize(type('Event', (), {'widget': self.gui.root})())
        self.assertEqual(applied, [])
        self.gui._apply_scale(width=900, height=650)
        self.assertTrue(applied)

    def test_topmost_is_in_header_and_hint_is_in_footer(self):
        self.assertNotEqual(self.gui._topmost_button.master, self.gui._start_button.master)
        self.assertEqual(self.gui._topmost_button.pack_info()['side'], 'left')
        self.assertEqual(self.gui._hint_label.master, self.gui._footer)
        self.assertEqual(self.gui._footer.pack_info()['side'], 'bottom')

    def test_topmost_does_not_request_focus_or_capture_input(self):
        with patch.object(self.gui.root, 'focus_force') as focus_force, \
                patch.object(self.gui.root, 'focus_set') as focus_set, \
                patch.object(self.gui.root, 'grab_set') as grab_set, \
                patch.object(self.gui.root, 'bind_all') as bind_all:
            self.gui._topmost_button.invoke()
            self.gui._topmost_button.invoke()
        for operation in (focus_force, focus_set, grab_set, bind_all):
            operation.assert_not_called()

    def test_warning_is_visible_in_ui(self):
        def labels(widget):
            for child in widget.winfo_children():
                if child.winfo_class() == 'TLabel':
                    yield child.cget('text')
                yield from labels(child)
        text = '\n'.join(labels(self.gui.root))
        self.assertIn('F8 开始/恢复', text)
        self.assertIn('F9 暂停', text)
        self.assertIn('请勿遮挡游戏按钮', text)

    def test_timestamp_on_every_line_and_redaction(self):
        self.gui._clear_log()
        with patch('ui.progress.datetime') as clock:
            clock.now.return_value = datetime(2026, 12, 6, 9, 8, 7)
            self.gui._append_log('进度更新\npassword=test-only-password token=test-only-token\n密码：测试密码')
        lines = self.log_text().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(all(line.startswith('[09:08:07] ') for line in lines))
        self.assertNotIn('test-only-password', self.log_text())
        self.assertNotIn('test-only-token', self.log_text())
        self.assertNotIn('测试密码', self.log_text())
        self.assertEqual(self.log_text().count('[已隐藏]'), 3)
        self.assertEqual(self.gui._log_view.cget('state'), 'disabled')

    def test_selected_log_can_be_copied_while_readonly(self):
        # Only read clipboard content generated by this test, never existing content.
        self.gui.root.clipboard_clear()
        try:
            self.gui._clear_log()
            self.gui._append_log('测试日志可复制')
            view = self.gui._log_view
            view.tag_add('sel', '1.0', '1.end')
            view.event_generate('<<Copy>>')
            self.gui.root.update()
            self.assertEqual(self.gui.root.clipboard_get(), view.get('1.0', '1.end'))
            self.assertEqual(view.cget('state'), 'disabled')
        finally:
            self.gui.root.clipboard_clear()

    def test_clear_button_empties_log_and_future_queued_logs_still_work(self):
        self.gui._clear_log_button.invoke()
        self.assertEqual(self.log_text(), '')
        self.assertEqual(self.gui._log_view.cget('state'), 'disabled')
        self.gui.log('清空后的更新')
        self.gui._pump_events()
        self.assertRegex(self.log_text(), r'^\[\d{2}:\d{2}:\d{2}\] 清空后的更新\n$')

    def test_log_stays_bounded(self):
        self.gui._clear_log()
        self.gui._append_log('\n'.join(str(index) for index in range(600)))
        lines = self.log_text().splitlines()
        self.assertEqual(len(lines), 500)
        self.assertTrue(lines[0].endswith(' 100'))
        self.assertTrue(lines[-1].endswith(' 599'))

    def test_saved_dialog_logs_only_generic_confirmation(self):
        fake_credentials = Mock()
        self.gui._load_credentials = Mock(return_value=fake_credentials)
        self.gui._load_secondary = Mock(return_value='fake-secondary-secret')
        callback = Mock()
        self.gui._clear_log()
        with patch('ui.progress.GameLoginDialog') as dialog:
            dialog.return_value.show.return_value = True
            self.gui._ask_game_credentials(callback)
        dialog.assert_called_once_with(
            self.gui.root, callback, credential=fake_credentials,
            secondary_password='fake-secondary-secret', on_secondary_save=None,
        )
        self.assertRegex(self.log_text(), r'^\[\d{2}:\d{2}:\d{2}\] 游戏登录设置已保存。\n$')
        self.assertNotIn('fake-secondary-secret', self.log_text())
        callback.assert_not_called()

    def test_dialog_failure_does_not_log_exception_secrets(self):
        self.gui._load_credentials = Mock(side_effect=RuntimeError('fake-private-secret'))
        self.gui._clear_log()
        with patch('ui.progress.messagebox.showerror') as showerror:
            self.gui._ask_game_credentials(Mock())
        showerror.assert_called_once_with(
            '游戏登录', '无法读取已保存的登录信息，请稍后重试。', parent=self.gui.root,
        )
        self.assertEqual(self.log_text(), '')


if __name__ == '__main__':
    unittest.main()
