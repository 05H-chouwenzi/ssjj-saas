import tkinter as tk
import unittest
from unittest.mock import patch

from desktop.credentials import Credential, CredentialStore
from ui.login_dialog import GameLoginDialog
from ui.progress import ProgressGUI


class GameLoginDialogTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.store = CredentialStore()
        self.dialogs = []
        self.addCleanup(self.close_dialogs)

    def close_dialogs(self):
        for dialog in self.dialogs:
            if dialog.window.winfo_exists():
                dialog.cancel()

    def dialog(self, credential=None, on_save=None):
        save = on_save or (lambda user, password: self.store.save('test', user, password))
        dialog = GameLoginDialog(self.root, save, credential)
        self.dialogs.append(dialog)
        return dialog

    def test_save_reopen_prefills_both_fields_and_updates(self):
        first = self.dialog()
        first.username.set('example-user')
        first.password.set('example-password')
        first.save()
        second = self.dialog(self.store.get('test'))
        self.assertEqual(second.username.get(), 'example-user')
        self.assertEqual(second.password.get(), 'example-password')
        self.assertEqual(second.password_entry.cget('show'), '')
        self.assertTrue(second.show_password.get())
        second.password.set('replacement')
        second.save()
        third = self.dialog(self.store.get('test'))
        self.assertEqual(third.password.get(), 'replacement')

    def test_cancel_does_not_modify_storage_and_clears_ui_values(self):
        self.store.save('test', 'example-user', 'original')
        dialog = self.dialog(self.store.get('test'))
        dialog.password.set('unsaved')
        dialog.cancel()
        self.assertEqual(self.store.get('test').password, 'original')
        self.assertEqual(dialog.password.get(), '')
        self.assertFalse(dialog.saved)

    def test_password_visibility_toggle(self):
        dialog = self.dialog(Credential('example-user', 'example-password'))
        dialog.show_password.set(True)
        dialog.toggle_password()
        self.assertEqual(dialog.password_entry.cget('show'), '')
        dialog.show_password.set(False)
        dialog.toggle_password()
        self.assertNotEqual(dialog.password_entry.cget('show'), '')

    def test_storage_failure_keeps_dialog_open_without_showing_exception(self):
        def fail(user, password):
            raise RuntimeError('do-not-display-this')
        dialog = self.dialog(Credential('example-user', 'example-password'), fail)
        dialog.save()
        self.assertTrue(dialog.window.winfo_exists())
        self.assertFalse(dialog.saved)
        self.assertNotIn('do-not-display-this', dialog.error.get())

    def test_secondary_password_is_saved_separately_and_prefilled(self):
        self.store.save('test', 'example-user', 'login-password')
        saved = []
        dialog = GameLoginDialog(self.root, lambda u, p: self.store.save('test', u, p),
                                 self.store.get('test'), secondary_password='reference-only',
                                 on_secondary_save=saved.append)
        self.dialogs.append(dialog)
        self.assertEqual(dialog.secondary_password.get(), 'reference-only')
        self.assertEqual(dialog.secondary_entry.cget('show'), '')
        dialog.secondary_password.set('new-reference')
        dialog.save()
        self.assertEqual(saved, ['new-reference'])
        self.assertEqual(self.store.get('test').password, 'login-password')
        self.assertEqual(dialog.secondary_password.get(), '')
        reopened = GameLoginDialog(self.root, lambda *args: None,
                                   self.store.get('test'), secondary_password=saved[-1])
        self.dialogs.append(reopened)
        self.assertEqual(reopened.secondary_password.get(), 'new-reference')
        reopened.show_password.set(False)
        reopened.toggle_password()
        self.assertNotEqual(reopened.secondary_entry.cget('show'), '')

    def test_secondary_password_cancel_does_not_save(self):
        saved = []
        dialog = GameLoginDialog(self.root, lambda *args: None, secondary_password='original',
                                 on_secondary_save=saved.append)
        self.dialogs.append(dialog)
        dialog.secondary_password.set('unsaved')
        dialog.cancel()
        self.assertEqual(saved, [])
        self.assertEqual(dialog.secondary_password.get(), '')

    def test_right_click_edit_commands_on_all_fields(self):
        dialog = self.dialog(Credential('example-user', 'example-password'))
        try:
            for entry in (dialog.username_entry, dialog.password_entry, dialog.secondary_entry):
                self.assertTrue(entry.bind('<Button-3>'))
                menu = dialog._entry_menus[entry]
                self.assertEqual([menu.entrycget(i, 'label') for i in (0, 1, 2, 4)],
                                 ['剪切', '复制', '粘贴', '全选'])
                entry.delete(0, 'end')
                entry.insert(0, 'test-only-text')
                menu.invoke(4)
                self.assertTrue(entry.selection_present())
                menu.invoke(1)
                self.root.update()
                self.assertEqual(self.root.clipboard_get(), 'test-only-text')
                menu.invoke(0)
                self.root.update()
                self.assertEqual(entry.get(), '')
                menu.invoke(2)
                self.root.update()
                self.assertEqual(entry.get(), 'test-only-text')
        finally:
            self.root.clipboard_clear()

    def test_empty_input_is_rejected(self):
        calls = []
        dialog = self.dialog(on_save=lambda *args: calls.append(True))
        dialog.save()
        self.assertEqual(calls, [])
        self.assertTrue(dialog.error.get())


class ProgressCredentialEditorTests(unittest.TestCase):
    def test_load_failure_does_not_open_blank_editor(self):
        gui = object.__new__(ProgressGUI)
        gui.root = None
        def fail():
            raise RuntimeError('private-backend-details')
        gui._load_credentials = fail
        with patch('ui.progress.messagebox.showerror') as error, patch('ui.progress.GameLoginDialog') as dialog:
            gui._ask_game_credentials(lambda *args: None)
        error.assert_called_once()
        dialog.assert_not_called()
        self.assertNotIn('private-backend-details', str(error.call_args))


if __name__ == '__main__':
    unittest.main()
