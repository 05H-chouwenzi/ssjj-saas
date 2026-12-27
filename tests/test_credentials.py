import ctypes
import unittest
from unittest.mock import Mock, patch

from desktop.credentials import (
    Credential,
    CredentialError,
    CredentialStore,
    _CREDENTIAL,
    _WindowsCredentialBackend,
)


class CredentialStoreTests(unittest.TestCase):
    def test_memory_store_lifecycle_and_isolation(self):
        first, second = CredentialStore(), CredentialStore()
        self.assertIsNone(first.get("profile"))
        first.save("profile", "example-user", "example-password")
        self.assertEqual(first.get("profile"), Credential("example-user", "example-password"))
        self.assertIsNone(second.get("profile"))
        first.save("profile", "new-user", "")
        self.assertEqual(first.get("profile"), Credential("new-user", ""))
        first.delete("profile")
        first.delete("profile")
        self.assertIsNone(first.get("profile"))

    def test_repr_hides_login_fields(self):
        text = repr(Credential("example-user", "example-password"))
        self.assertNotIn("example-user", text)
        self.assertNotIn("example-password", text)

    def test_invalid_input_does_not_reach_backend(self):
        backend = Mock()
        store = CredentialStore(backend)
        for key in (None, "", "bad\0key", "\ud800", "x" * 32768):
            with self.subTest(key=repr(key)):
                with self.assertRaises(ValueError):
                    store.save(key, "user", "password")
        for username, password in ((None, "pass"), ("user", None), ("a\0b", "pass"),
                                   ("\ud800", "pass"), ("user", "\ud800"),
                                   ("x" * 514, "pass")):
            with self.subTest(username=repr(username), password=repr(password)):
                with self.assertRaises(ValueError):
                    store.save("profile", username, password)
        backend.save.assert_not_called()

    def test_backend_errors_are_sanitized(self):
        backend = Mock()
        backend.save.side_effect = RuntimeError("secret-token")
        backend.get.side_effect = RuntimeError("secret-token")
        backend.delete.side_effect = RuntimeError("secret-token")
        store = CredentialStore(backend)
        for action in (lambda: store.save("profile", "user", "password"),
                       lambda: store.get("profile"), lambda: store.delete("profile")):
            with self.assertRaises(CredentialError) as caught:
                action()
            self.assertNotIn("secret-token", str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)

    def test_windows_backend_requires_explicit_opt_in_and_no_fallback(self):
        with patch("desktop.credentials._WindowsCredentialBackend", side_effect=RuntimeError("secret-token")) as factory:
            CredentialStore().save("profile", "user", "password")
            factory.assert_not_called()
            with self.assertRaises(CredentialError) as caught:
                CredentialStore.windows()
            self.assertNotIn("secret-token", str(caught.exception))
            factory.assert_called_once_with()


class WindowsBackendTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.error = Mock(return_value=0)
        self.backend = _WindowsCredentialBackend(self.api, self.error)

    def test_write_uses_expected_windows_fields_and_clears_buffer(self):
        captured = {}

        def write(ptr, flags):
            entry = ctypes.cast(ptr, ctypes.POINTER(_CREDENTIAL)).contents
            captured.update(target=entry.TargetName, username=entry.UserName,
                            blob=ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize),
                            kind=entry.Type, persist=entry.Persist, flags=flags)
            return True

        self.api.CredWriteW.side_effect = write
        original_memset = ctypes.memset

        def clear_buffer(ptr, value, size):
            result = original_memset(ptr, value, size)
            captured["cleared"] = ctypes.string_at(ptr, size)
            return result

        with patch("desktop.credentials.ctypes.memset", side_effect=clear_buffer):
            self.backend.save("profile", Credential("user", "密码"))
        self.assertEqual(captured["cleared"], b"\0" * len("密码".encode("utf-8")))
        self.assertEqual(captured["target"], "ssjj-saas/profile")
        self.assertEqual(captured["username"], "user")
        self.assertEqual(captured["blob"], "密码".encode("utf-8"))
        self.assertEqual((captured["kind"], captured["persist"], captured["flags"]), (1, 2, 0))

    def test_read_and_free_simulated_windows_entry(self):
        secret = "示例".encode("utf-8")
        blob = (ctypes.c_ubyte * len(secret)).from_buffer_copy(secret)
        entry = _CREDENTIAL()
        entry.UserName = "user"
        entry.CredentialBlobSize = len(secret)
        entry.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
        entry_ptr = ctypes.pointer(entry)

        def read(target, kind, flags, out):
            self.assertEqual((target, kind, flags), ("ssjj-saas/profile", 1, 0))
            ctypes.cast(out, ctypes.POINTER(ctypes.POINTER(_CREDENTIAL)))[0] = entry_ptr
            return True

        self.api.CredReadW.side_effect = read
        self.assertEqual(self.backend.get("profile"), Credential("user", "示例"))
        self.api.CredFree.assert_called_once()

    def test_bad_read_frees_native_entry_and_is_sanitized(self):
        blob = (ctypes.c_ubyte * 1)(255)
        entry = _CREDENTIAL()
        entry.CredentialBlobSize = 1
        entry.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
        entry_ptr = ctypes.pointer(entry)

        def read(target, kind, flags, out):
            ctypes.cast(out, ctypes.POINTER(ctypes.POINTER(_CREDENTIAL)))[0] = entry_ptr
            return True

        self.api.CredReadW.side_effect = read
        with self.assertRaises(CredentialError):
            CredentialStore(self.backend).get("profile")
        self.api.CredFree.assert_called_once()

    def test_missing_and_failed_operations(self):
        self.api.CredReadW.return_value = False
        self.api.CredDeleteW.return_value = False
        self.error.return_value = 1168
        self.assertIsNone(self.backend.get("missing"))
        self.backend.delete("missing")
        self.error.return_value = 5
        with self.assertRaises(CredentialError):
            self.backend.get("profile")
        with self.assertRaises(CredentialError):
            self.backend.delete("profile")
        self.api.CredWriteW.return_value = False
        with self.assertRaises(CredentialError):
            self.backend.save("profile", Credential("user", "password"))
        with self.assertRaises(CredentialError):
            self.backend.save("profile", Credential("user", "x" * 2561))


if __name__ == "__main__":
    unittest.main()
