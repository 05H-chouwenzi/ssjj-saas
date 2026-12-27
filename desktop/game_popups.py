"""Treat the popups the client puts on top of itself as part of the game.

The difficulty menu is not drawn by the client window: it is a web overlay in
its own process (`AirLobbyPreloader.exe`, an Apollo window).  When it opens it
takes the foreground.  A tool that always pulls the client window back to the
front closes the menu again, and the run loops.

So the foreground is only taken when something outside the game has it, and a
click is accepted on the client window or on one of the client's own popups.
"""
import ctypes
from ctypes import wintypes
from pathlib import PureWindowsPath

from desktop import dpi  # noqa: F401 -- DPI awareness before window APIs


GAME_ROOT = PureWindowsPath(r'F:\Game\生死狙击\SSJJ-4399')
GAME_PROCESS = 'microclient.exe'


class _ProcessEntry(ctypes.Structure):
    _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', ctypes.c_long),
                ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]


def _processes():
    """Every running process as (pid, parent pid)."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    kernel.Process32FirstW.restype = wintypes.BOOL
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    kernel.Process32NextW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(0x00000002, 0)
    if snapshot in (None, ctypes.c_void_p(-1).value):
        return []
    entries = []
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(_ProcessEntry)
        if not kernel.Process32FirstW(snapshot, ctypes.byref(entry)):
            return []
        while True:
            entries.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID)))
            if not kernel.Process32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel.CloseHandle(snapshot)
    return entries


def descendant_process_ids(root_pid):
    """The process and everything it started."""
    if type(root_pid) is not int or root_pid <= 0:
        return set()
    children = {}
    for pid, parent in _processes():
        children.setdefault(parent, []).append(pid)
    found = {root_pid}
    queue = [root_pid]
    while queue:
        for child in children.get(queue.pop(), ()):
            if child not in found:
                found.add(child)
                queue.append(child)
    return found


def window_process_id(hwnd):
    """The process that owns a window, or None."""
    if not hwnd:
        return None
    try:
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


def foreground_belongs_to_game(process_ids):
    """Whether the foreground window is the game or one of its own popups."""
    if not process_ids:
        return False
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        return window_process_id(user32.GetForegroundWindow()) in process_ids
    except Exception:
        return False


def point_belongs_to_game(window, point, process_ids):
    """Whether a point lands on the client or on one of the client's popups."""
    if not process_ids:
        return False
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        top = user32.WindowFromPoint(wintypes.POINT(int(point[0]), int(point[1])))
        if not top:
            return False
        return window_process_id(top) in process_ids
    except Exception:
        return False
