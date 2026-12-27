"""Checked standard Windows mouse input; never injects into a game process."""
import ctypes
import time


class InputRejected(RuntimeError):
    MESSAGES = {
        'move': 'Windows未能移动鼠标到目标位置',
        'position': '实际鼠标位置与目标不一致，已取消点击',
        'guard': '游戏前台或目标遮挡状态已变化，已取消点击',
        'send': 'Windows未接收鼠标输入，已暂停；可能与输入桌面或权限限制有关',
        'platform': '当前系统不支持此Windows输入接口',
    }

    def __init__(self, code, winerror=0, diagnostics=None):
        self.code = code if type(code) is str and code in self.MESSAGES else 'send'
        self.winerror = winerror if type(winerror) is int else 0
        self.diagnostics = diagnostics
        super().__init__(self.safe_message())

    def safe_message(self):
        reason = '，系统未提供原因' if self.winerror == 0 else ''
        message = self.MESSAGES[self.code] + f'（系统错误码={self.winerror}{reason}）'
        if type(self.diagnostics) is dict:
            labels = {True: '是', False: '否', None: '未知'}
            def flag(key):
                value = self.diagnostics.get(key)
                return labels[value] if type(value) is bool else labels[None]
            desktop = self.diagnostics.get('thread_desktop')
            desktop = desktop if type(desktop) is str and desktop in ('Default', '非Default') else '未知'
            message += (f'；只读诊断：GetCursorPos成功={flag("cursor_position_ok")}，'
                        f'线程desktop={desktop}，工具管理员={flag("is_admin")}')
            if self.diagnostics.get('foreground_has_more_rights') is True:
                message += ('；当前前台窗口以更高权限运行，Windows 因此拒绝移动鼠标，'
                            '请用「管理员启动.bat」以管理员身份启动本工具')
        return message


def input_diagnostics():
    """Read-only observations; never open or switch the input desktop."""
    result = {'cursor_position_ok': None, 'thread_desktop': None, 'is_admin': None,
              'foreground_has_more_rights': None}
    try:
        from desktop.privileges import foreground_has_more_rights
        result['foreground_has_more_rights'] = foreground_has_more_rights()
    except Exception:
        pass
    if not hasattr(ctypes, 'WinDLL'):
        return result
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetCursorPos.argtypes = [ctypes.POINTER(Point)]
        user32.GetCursorPos.restype = ctypes.c_int
        result['cursor_position_ok'] = bool(user32.GetCursorPos(ctypes.byref(Point())))
    except Exception:
        pass
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = ctypes.c_uint32
        user32.GetThreadDesktop.argtypes = [ctypes.c_uint32]
        user32.GetThreadDesktop.restype = ctypes.c_void_p
        user32.GetUserObjectInformationW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                                    ctypes.c_void_p, ctypes.c_uint32,
                                                    ctypes.POINTER(ctypes.c_uint32)]
        user32.GetUserObjectInformationW.restype = ctypes.c_int
        desktop = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        name = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint32()
        if desktop and user32.GetUserObjectInformationW(
                desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed)):
            result['thread_desktop'] = 'Default' if name.value.casefold() == 'default' else '非Default'
    except Exception:
        pass
    try:
        shell32 = ctypes.WinDLL('shell32', use_last_error=True)
        shell32.IsUserAnAdmin.argtypes = []
        shell32.IsUserAnAdmin.restype = ctypes.c_int
        result['is_admin'] = bool(shell32.IsUserAnAdmin())
    except Exception:
        pass
    return result


class MouseInput(ctypes.Structure):
    _fields_ = [('dx', ctypes.c_int32), ('dy', ctypes.c_int32),
                ('mouseData', ctypes.c_uint32), ('dwFlags', ctypes.c_uint32),
                ('time', ctypes.c_uint32), ('dwExtraInfo', ctypes.c_size_t)]


class KeyboardInput(ctypes.Structure):
    _fields_ = [('wVk', ctypes.c_uint16), ('wScan', ctypes.c_uint16),
                ('dwFlags', ctypes.c_uint32), ('time', ctypes.c_uint32),
                ('dwExtraInfo', ctypes.c_size_t)]


class InputUnion(ctypes.Union):
    _fields_ = [('mouse', MouseInput), ('keyboard', KeyboardInput)]


class Input(ctypes.Structure):
    _fields_ = [('type', ctypes.c_uint32), ('data', InputUnion)]


class Point(ctypes.Structure):
    _fields_ = [('x', ctypes.c_int32), ('y', ctypes.c_int32)]


class WindowsMouseBackend:
    def __init__(self):
        if not hasattr(ctypes, 'WinDLL'):
            raise InputRejected('platform')
        self.api = ctypes.WinDLL('user32', use_last_error=True)
        self.api.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        self.api.SetCursorPos.restype = ctypes.c_int
        self.api.GetCursorPos.argtypes = [ctypes.POINTER(Point)]
        self.api.GetCursorPos.restype = ctypes.c_int
        self.api.SendInput.argtypes = [ctypes.c_uint32, ctypes.POINTER(Input), ctypes.c_int]
        self.api.SendInput.restype = ctypes.c_uint32

    def move(self, point):
        ctypes.set_last_error(0)
        if not self.api.SetCursorPos(*point):
            raise InputRejected('move', ctypes.get_last_error())

    def position(self):
        point = Point()
        if not self.api.GetCursorPos(ctypes.byref(point)):
            raise InputRejected('position', ctypes.get_last_error())
        return point.x, point.y

    def send(self, flags, wheel=0):
        event = Input(type=0, data=InputUnion(mouse=MouseInput(
            0, 0, wheel & 0xffffffff, flags, 0, 0)))
        ctypes.set_last_error(0)
        if self.api.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input)) != 1:
            raise InputRejected('send', ctypes.get_last_error())


class NativeMouse:
    def __init__(self, backend=None, sleep=time.sleep, diagnostics=input_diagnostics):
        self.backend = backend
        self.sleep = sleep
        self.diagnostics = diagnostics

    def _call(self, method, *args):
        try:
            return method(*args)
        except InputRejected as error:
            try:
                observed = self.diagnostics()
            except Exception:
                observed = {}
            if type(observed) is not dict:
                observed = {}
            raise InputRejected(error.code, error.winerror, observed) from None

    def _prepare(self, point, guard):
        if not guard(point):
            raise InputRejected('guard')
        if self.backend is None:
            self.backend = WindowsMouseBackend()
        self._call(self.backend.move, point)
        self.sleep(.06)
        actual = self._call(self.backend.position)
        if any(abs(actual[i] - point[i]) > 2 for i in range(2)):
            raise InputRejected('position')
        if not guard(point):
            raise InputRejected('guard')

    def click(self, point, guard):
        self._prepare(point, guard)
        self._call(self.backend.send, 0x0002)  # LEFTDOWN
        try:
            self.sleep(.08)
        finally:
            self._call(self.backend.send, 0x0004)  # Always release after accepted LEFTDOWN.

    def double_click(self, point, guard):
        self.click(point, guard)
        self.sleep(.12)
        self.click(point, guard)

    def scroll(self, point, guard):
        self._prepare(point, guard)
        self._call(self.backend.send, 0x0800, -360)
