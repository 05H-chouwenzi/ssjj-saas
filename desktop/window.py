"""Locate and capture only the user's game window without saving frames."""
import ctypes
from ctypes import wintypes
from pathlib import PureWindowsPath

from desktop import dpi   # noqa: F401 -- establish DPI awareness before window APIs
from desktop.game_popups import (descendant_process_ids, foreground_belongs_to_game,
                               point_belongs_to_game, window_process_id)


GAME_ROOT = PureWindowsPath(r'F:\Game\生死狙击\SSJJ-4399')
GAME_PROCESS = 'microclient.exe'


def process_path(hwnd):
    """Return the executable path for a window, or None if it cannot be verified."""
    if not hasattr(ctypes, 'windll'):
        return None
    user = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                   wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        return PureWindowsPath(buffer.value)
    finally:
        kernel.CloseHandle(handle)


def select_game_window(windows, resolve=process_path, root=GAME_ROOT):
    """Select exactly one large window belonging to the configured installation."""
    candidates = []
    user = ctypes.windll.user32 if hasattr(ctypes, 'windll') else None
    for window in windows:
        hwnd = getattr(window, '_hWnd', None)
        if not hwnd:
            continue
        minimized = bool(user.IsIconic(hwnd)) if user is not None else False
        if not minimized and (window.width < 800 or window.height < 600):
            continue
        path = resolve(hwnd)
        if path is None:
            continue
        path = PureWindowsPath(path)
        if path.name.lower() == GAME_PROCESS and PureWindowsPath(root) in path.parents:
            candidates.append(window)
    return candidates[0] if len(candidates) == 1 else None


def find_game_window():
    import pygetwindow
    return select_game_window(pygetwindow.getWindowsWithTitle('生死狙击'))


def find_client_window():
    """Find the verified game window, or its launcher when no game is open."""
    import pygetwindow
    windows = pygetwindow.getAllWindows()
    game = select_game_window(windows)
    if game is not None:
        return game
    launchers = []
    for window in windows:
        hwnd = getattr(window, '_hWnd', None)
        if not hwnd or window.width < 320 or window.height < 240:
            continue
        path = process_path(hwnd)
        if path is not None:
            path = PureWindowsPath(path)
            if path.name.lower() == 'wdlauncher.exe' and GAME_ROOT in path.parents:
                launchers.append(window)
    return launchers[0] if len(launchers) == 1 else None


def focus_game_window(window, process_ids=None):
    """Put the game in the foreground; never repeatedly maximize it.

    The difficulty menu is a separate window of the client, and it closes as
    soon as it loses the foreground.  A popup of the client therefore counts
    as the game being in front, and the foreground is left alone.

    Windows keeps a foreground lock, so a background process is normally
    refused.  If that happens the input queue of the foreground thread is
    joined for the moment it takes to change the foreground and released
    again right away.  No key is pressed: a stray Alt would close the menu.
    The runner must still pause rather than turning a refusal into an
    unbounded focus and click loop.
    """
    if not hasattr(ctypes, 'windll') or window is None:
        return False
    user = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.SetForegroundWindow.restype = wintypes.BOOL
    user.BringWindowToTop.argtypes = [wintypes.HWND]
    user.BringWindowToTop.restype = wintypes.BOOL
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                              ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    user.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user.AttachThreadInput.restype = wintypes.BOOL
    kernel.GetCurrentThreadId.restype = wintypes.DWORD
    hwnd = getattr(window, '_hWnd', None)
    if not hwnd:
        return False
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 9)
    if user.IsIconic(hwnd):
        return False
    if user.GetForegroundWindow() == hwnd:
        return True
    if process_ids and foreground_belongs_to_game(process_ids):
        # One of the client's own popups is in front; taking the foreground
        # back would close it.
        return True
    user.SetForegroundWindow(hwnd)
    if user.GetForegroundWindow() == hwnd:
        return True
    # Join the input queue of the thread that owns the foreground window.
    foreground = user.GetForegroundWindow()
    if not foreground:
        return False
    current = kernel.GetCurrentThreadId()
    other = user.GetWindowThreadProcessId(foreground, None)
    attached = False
    if other and other != current:
        attached = bool(user.AttachThreadInput(current, other, True))
    try:
        user.BringWindowToTop(hwnd)
        user.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user.AttachThreadInput(current, other, False)
    return user.GetForegroundWindow() == hwnd


def capture_foreground(window, process_ids=None):
    """Capture one verified foreground game window; never fall back to full screen.

    A popup of the client counts as the client being in front, because the
    client draws the menu over its own window.
    """
    import mss
    from PIL import Image
    if not hasattr(ctypes, 'windll') or window is None:
        return None
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    hwnd = getattr(window, '_hWnd', None)
    if not hwnd or user.IsIconic(hwnd):
        return None
    if user.GetForegroundWindow() != hwnd and not (
            process_ids and foreground_belongs_to_game(process_ids)):
        return 'focus_lost'
    before = (int(window.left), int(window.top), int(window.width), int(window.height))
    x, y, width, height = before
    if width <= 0 or height <= 0:
        return None
    try:
        with mss.mss() as sct:
            shot = sct.grab({'left': x, 'top': y, 'width': width, 'height': height})
            image = Image.frombytes('RGB', (shot.width, shot.height), shot.rgb)
        after = (int(window.left), int(window.top), int(window.width), int(window.height))
        if user.GetForegroundWindow() != hwnd or user.IsIconic(hwnd):
            return 'focus_lost'
        if after != before:
            return 'window_moved'
        return image, before
    except Exception:
        return None


def point_belongs_to_foreground_game(window, point, process_ids=None):
    """Check the destination is not covered before any real mouse input.

    The client's own popups count as the client, so a click on the difficulty
    menu is allowed while that menu is in front.
    """
    if not hasattr(ctypes, 'windll') or window is None:
        return False
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.WindowFromPoint.restype = wintypes.HWND
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    hwnd = getattr(window, '_hWnd', None)
    if not hwnd:
        return False
    in_front = user.GetForegroundWindow() == hwnd
    if not in_front and not (process_ids and foreground_belongs_to_game(process_ids)):
        return False
    top = user.WindowFromPoint(wintypes.POINT(int(point[0]), int(point[1])))
    if top and (user.GetAncestor(top, 2) or top) == hwnd:
        return True
    return bool(process_ids) and point_belongs_to_game(window, point, process_ids)
