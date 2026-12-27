"""Optional, local credential storage for future login integrations.

``CredentialStore()`` keeps credentials only in memory. To opt in to Windows
Credential Manager, explicitly create ``CredentialStore.windows()``. Creating
or importing this module never reads or writes credentials. The caller chooses
when to save, retrieve, and delete entries and must not log their contents.

Keys are application-defined identifiers, not secrets: Windows can expose the
target name as credential metadata. Persistence uses the current Windows user's
credential store and does not make credentials available to other users.
Python strings cannot be reliably erased from memory; keep their lifetime short.
"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import os


class CredentialError(Exception):
    """A credential operation failed; the message contains no credential data."""


@dataclass(frozen=True)
class Credential:
    """Login data. Its representation deliberately omits both fields."""

    username: str = field(repr=False)
    password: str = field(repr=False)


class _MemoryBackend:
    def __init__(self):
        self._entries = {}

    def save(self, key, credential):
        self._entries[key] = credential

    def get(self, key):
        return self._entries.get(key)

    def delete(self, key):
        self._entries.pop(key, None)


class _FILETIME(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", _FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


class _WindowsCredentialBackend:
    _PREFIX = "ssjj-saas/"
    _GENERIC = 1
    _LOCAL_MACHINE = 2  # Persists across logon sessions for this Windows user.
    _NOT_FOUND = 1168
    _MAX_BLOB = 2560

    def __init__(self, api=None, last_error=None):
        if api is None:
            if os.name != "nt":
                raise CredentialError("Windows Credential Manager is unavailable")
            try:
                api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
            except OSError:
                raise CredentialError("Windows Credential Manager is unavailable") from None
        self._api = api
        self._last_error = last_error if last_error is not None else ctypes.get_last_error
        api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None

    def save(self, key, credential):
        raw = credential.password.encode("utf-8")
        if len(raw) > self._MAX_BLOB:
            raise CredentialError("Credential exceeds Windows size limit")
        # Allocate even for an empty password so the pointer remains valid.
        blob = (ctypes.c_ubyte * max(1, len(raw)))()
        try:
            if raw:
                ctypes.memmove(blob, raw, len(raw))
            entry = _CREDENTIAL()
            entry.Type = self._GENERIC
            entry.TargetName = self._PREFIX + key
            entry.CredentialBlobSize = len(raw)
            entry.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
            entry.Persist = self._LOCAL_MACHINE
            entry.UserName = credential.username
            if not self._api.CredWriteW(ctypes.byref(entry), 0):
                raise CredentialError("Credential save failed")
        finally:
            ctypes.memset(blob, 0, len(blob))

    def get(self, key):
        entry_ptr = ctypes.POINTER(_CREDENTIAL)()
        if not self._api.CredReadW(self._PREFIX + key, self._GENERIC, 0,
                                   ctypes.byref(entry_ptr)):
            if self._last_error() == self._NOT_FOUND:
                return None
            raise CredentialError("Credential retrieval failed")
        try:
            entry = entry_ptr.contents
            if entry.CredentialBlobSize > self._MAX_BLOB:
                raise CredentialError("Stored credential is invalid")
            if entry.CredentialBlobSize and not entry.CredentialBlob:
                raise CredentialError("Stored credential is invalid")
            password = ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode("utf-8")
            return Credential(entry.UserName or "", password)
        finally:
            self._api.CredFree(entry_ptr)

    def delete(self, key):
        if not self._api.CredDeleteW(self._PREFIX + key, self._GENERIC, 0):
            if self._last_error() != self._NOT_FOUND:
                raise CredentialError("Credential deletion failed")


class CredentialStore:
    """Store credentials in memory by default, or use an injected backend.

    A backend implements ``save(key, credential)``, ``get(key)`` and
    ``delete(key)``. Missing entries return None; deletion is idempotent.
    ``windows()`` explicitly opts into persistence. Keys must not contain
    secrets because Windows stores them as metadata.
    """

    def __init__(self, backend=None):
        self._backend = _MemoryBackend() if backend is None else backend

    @classmethod
    def windows(cls):
        """Create a persistent store; never silently fall back to memory."""
        try:
            return cls(_WindowsCredentialBackend())
        except Exception:
            raise CredentialError("Windows Credential Manager is unavailable") from None

    @staticmethod
    def _check_key(key):
        # Windows generic target names are limited to 32767 UTF-16 code units.
        if not isinstance(key, str) or not key or "\0" in key:
            raise ValueError("Invalid credential key")
        try:
            size = len(key.encode("utf-16-le")) // 2
        except UnicodeError:
            raise ValueError("Invalid credential key") from None
        if size + len(_WindowsCredentialBackend._PREFIX) > 32767:
            raise ValueError("Invalid credential key")

    def save(self, key, username, password):
        """Save or replace an entry in the selected backend."""
        self._check_key(key)
        if not isinstance(username, str) or not isinstance(password, str) or "\0" in username:
            raise ValueError("Invalid credential")
        try:
            if len(username.encode("utf-16-le")) // 2 > 513:
                raise ValueError("Invalid credential")
            password.encode("utf-8")
        except UnicodeError:
            raise ValueError("Invalid credential") from None
        try:
            self._backend.save(key, Credential(username, password))
        except Exception:
            raise CredentialError("Credential save failed") from None

    def get(self, key):
        """Return a Credential, or None if the entry does not exist."""
        self._check_key(key)
        try:
            return self._backend.get(key)
        except Exception:
            raise CredentialError("Credential retrieval failed") from None

    def delete(self, key):
        """Remove an entry; deleting a missing entry succeeds."""
        self._check_key(key)
        try:
            self._backend.delete(key)
        except Exception:
            raise CredentialError("Credential deletion failed") from None
