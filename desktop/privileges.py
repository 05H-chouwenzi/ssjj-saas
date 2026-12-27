"""Tell the user when the game runs with more rights than the tool.

Windows refuses to place the cursor over a window that runs with a higher
integrity level, and it does so without an error code.  A game that was
started as administrator therefore blocks a tool that was not, and the only
useful answer is to say so plainly instead of "Windows could not move the
mouse".
"""
import ctypes
import os
from ctypes import wintypes


TOKEN_QUERY = 0x0008
TOKEN_INTEGRITY_LEVEL = 0x0025
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ERROR_ACCESS_DENIED = 5


def _integrity_level(process_id):
    """The integrity level of a process, or None when it cannot be read."""
    if type(process_id) is not int or process_id <= 0:
        return None
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
        token = wintypes.HANDLE()
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False,
                                        process_id)
        if not process:
            return None
        try:
            advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                  ctypes.POINTER(wintypes.HANDLE)]
            advapi32.OpenProcessToken.restype = wintypes.BOOL
            if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
                return None
            advapi32.GetTokenInformation.argtypes = [
                wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD)]
            advapi32.GetTokenInformation.restype = wintypes.BOOL
            size = wintypes.DWORD()
            advapi32.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, None, 0,
                                         ctypes.byref(size))
            if not size.value:
                return None
            buffer = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, buffer,
                                                size, ctypes.byref(size)):
                return None
            sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p)).contents
            advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
            advapi32.GetSidSubAuthorityCount.restype = ctypes.c_int
            count = advapi32.GetSidSubAuthorityCount(sid)
            if count < 1:
                return None
            advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            advapi32.GetSidSubAuthority.restype = wintypes.DWORD
            return int(advapi32.GetSidSubAuthority(sid, count - 1))
        finally:
            if token:
                kernel32.CloseHandle(token)
            kernel32.CloseHandle(process)
    except Exception:
        return None


def _token_readable(process_id):
    """Whether the token of a process may be read from here.

    None when the question cannot be answered, True when it may, and False
    when the access was refused, which happens for a process that runs with
    more rights than this one.
    """
    if type(process_id) is not int or process_id <= 0:
        return None
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
        token = wintypes.HANDLE()
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False,
                                        process_id)
        if not process:
            return None
        try:
            advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                  ctypes.POINTER(wintypes.HANDLE)]
            advapi32.OpenProcessToken.restype = wintypes.BOOL
            ctypes.set_last_error(0)
            if advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
                return True
            return False if ctypes.get_last_error() == ERROR_ACCESS_DENIED else None
        finally:
            if token:
                kernel32.CloseHandle(token)
            kernel32.CloseHandle(process)
    except Exception:
        return None


def _can_open(process_id):
    """None when unknown, True when the process may be queried, False when denied."""
    if type(process_id) is not int or process_id <= 0:
        return None
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        ctypes.set_last_error(0)
        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False,
                                        process_id)
        if process:
            kernel32.CloseHandle(process)
            return True
        return False if ctypes.get_last_error() == ERROR_ACCESS_DENIED else None
    except Exception:
        return None


def owns_more_rights(process_id):
    """Whether the given process has more rights than this one.

    True when its integrity level is higher, and also when its token may not
    be read from here, because a process whose token is refused runs with
    more rights than this one.
    """
    if type(process_id) is not int or process_id <= 0:
        return None
    ours = _integrity_level(os.getpid())
    theirs = _integrity_level(process_id)
    if ours is not None and theirs is not None:
        return theirs > ours
    mine = _token_readable(os.getpid())
    other = _token_readable(process_id)
    if mine is True and other is False:
        return True
    if mine is False and other is True:
        return False
    return None


def window_process_id(window):
    """The process that owns a window, or None."""
    try:
        hwnd = getattr(window, '_hWnd', None)
        if not hwnd:
            return None
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                  ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        process_id = wintypes.DWORD()
        if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)):
            return None
        return int(process_id.value) or None
    except Exception:
        return None


def foreground_has_more_rights():
    """Whether the foreground window has more rights than this process."""
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        window = user32.GetForegroundWindow()
        if not window:
            return None
        return owns_more_rights(window_process_id(_Window(window)))
    except Exception:
        return None


class _Window:
    """Just enough of a window to look up the process that owns it."""

    def __init__(self, hwnd):
        self._hWnd = hwnd
