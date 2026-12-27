"""Launch the user-supplied game client; this module never stores credentials."""
import ctypes
from ctypes import wintypes
from pathlib import Path, PureWindowsPath
import subprocess


DEFAULT_LAUNCHER = Path(r"F:\Game\生死狙击\SSJJ-4399\WDlauncher.exe")


def launch_client(path=DEFAULT_LAUNCHER):
    """Start the launcher in its own directory after validating the path.

    The caller is responsible for confirming that neither the game nor its
    launcher is already running.  No shell is involved.
    """
    path = Path(path)
    if path.name.lower() != "wdlauncher.exe" or not path.is_file():
        raise FileNotFoundError("游戏启动程序不存在，请检查启动路径")
    return subprocess.Popen([str(path)], cwd=str(path.parent), shell=False)


class _ProcessEntry(ctypes.Structure):
    _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]


def client_process_running():
    """Return True/False, or None if the process list could not be checked."""
    if not hasattr(ctypes, 'windll'):
        return None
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
        return None
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel.Process32FirstW(snapshot, ctypes.byref(entry)):
            return None
        while True:
            if entry.szExeFile.lower() in ('wdlauncher.exe', 'microclient.exe'):
                return True
            if not kernel.Process32NextW(snapshot, ctypes.byref(entry)):
                return False if ctypes.get_last_error() == 18 else None
    finally:
        kernel.CloseHandle(snapshot)


def restart_verified_client(window, path=DEFAULT_LAUNCHER):
    """Restart only the verified game process belonging to the configured install."""
    if not hasattr(ctypes, 'windll') or window is None:
        return False
    from desktop.window import GAME_ROOT, process_path
    hwnd = getattr(window, '_hWnd', None)
    executable = process_path(hwnd) if hwnd else None
    if executable is None:
        return False
    executable = PureWindowsPath(executable)
    if executable.name.lower() != 'microclient.exe' or GAME_ROOT not in executable.parents:
        return False
    user = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel.OpenProcess(0x0001 | 0x00100000, False, pid.value)
    if not handle:
        return False
    try:
        if process_path(hwnd) != executable or not kernel.TerminateProcess(handle, 0):
            return False
        if kernel.WaitForSingleObject(handle, 5000) != 0:
            return False
    finally:
        kernel.CloseHandle(handle)
    launch_client(path)
    return True
