"""First-stage local adapter for the verified game window.

Map observation, closing a recognized room list and selecting a recognized
level are wired. Other actions remain unavailable until their detectors are ready.
"""
import threading
import time

from core.model import Action, Observation, Screen, choose_room
from engine.trace import ActionReceipt
from desktop.client import client_process_running, launch_client, restart_verified_client
from desktop.credentials import Credential, CredentialError, CredentialStore
from desktop.obstruction import covered_window
from desktop.menu_pick import pick_expert
from desktop.game_popups import descendant_process_ids, window_process_id
from desktop.window import (capture_foreground, find_client_window, focus_game_window,
                         point_belongs_to_foreground_game)
from vision.dispatcher import ScreenDispatcher

# How often the foreground is asked for, and how long to wait between tries.
FOCUS_ATTEMPTS = 12
FOCUS_RETRY_DELAY = 0.4
# Reading a frame takes seconds.  When the decision was made from a picture
# that is still fresh, that picture is used again instead of taking a new
# one: the client closes a menu that loses the foreground, and a second
# reading would come too late to click it.
FRESH_OBSERVATION_SECONDS = 8.0


class LiveGameAdapter:
    def __init__(self, observer=None, locator=find_client_window, focuser=focus_game_window,
                 capture=capture_foreground, point_check=point_belongs_to_foreground_game,
                 click=None, double_click=None, scroll=None):
        self.observer = observer or ScreenDispatcher()
        self.locator = locator
        self.focuser = focuser
        self.capture = capture
        self.point_check = point_check
        self.click = click or self._click
        self.double_click = double_click or self._double_click
        self.scroll = scroll or self._scroll
        self._window = None
        self._frame = None
        self.frame_size = None
        self.diagnostic_code = 'window_missing'
        self.last_diagnostic = ''
        self._last_focus_failure = 0.0
        self._launch_requested = time.monotonic() - 31.0
        # The client and every process it started, so that the popups it puts
        # on top of itself count as the game being in front.
        self._process_ids = set()
        self._process_ids_for = None
        self._observed_at = 0.0
        self._game_credential = None
        self._credential_lock = threading.RLock()
        from desktop.input import NativeMouse
        self._mouse = NativeMouse()

    def set_game_credentials(self, username, password, remember=True):
        """Save game credentials for this Windows user; never used as app auth."""
        CredentialStore.windows().save('game', username, password)
        with self._credential_lock:
            self._game_credential = Credential(username, password)

    def load_game_credentials(self):
        """Read persisted game settings for the editor; never log their contents."""
        return CredentialStore.windows().get('game')

    def provide_game_credentials(self, username, password):
        self.set_game_credentials(username, password, remember=True)

    def _get_game_credential(self):
        with self._credential_lock:
            value = self._game_credential
        if value is not None:
            return value
        try:
            value = CredentialStore.windows().get('game')
        except CredentialError:
            return None
        if value is not None:
            with self._credential_lock:
                self._game_credential = value
        return value

    def _game_process_ids(self, window):
        """The client's own processes, so its popups count as the game."""
        hwnd = getattr(window, '_hWnd', None)
        if type(hwnd) is not int:
            return set()
        if self._process_ids_for != hwnd:
            try:
                root = window_process_id(hwnd)
                self._process_ids = descendant_process_ids(root)
            except Exception:
                self._process_ids = set()
            self._process_ids_for = hwnd
        return self._process_ids

    def _fresh_observation(self, previous):
        """The picture the decision was made from, when it is still current.

        Taking a new one costs seconds, and the client closes a menu that
        loses the foreground in the meantime.
        """
        if time.monotonic() - self._observed_at <= FRESH_OBSERVATION_SECONDS:
            return previous
        return self.observe()

    def _recognizer(self):
        """The text recognizer the observers use."""
        for observer in (self.observer, getattr(self.observer, 'map_observer', None)):
            value = getattr(observer, 'recognizer', None)
            if value is not None:
                return value
        return None

    def _focus_window(self, window):
        return self.focuser(window, self._game_process_ids(window))

    def _capture_window(self, window):
        return self.capture(window, self._game_process_ids(window))

    def _input_guard(self, point):
        return self.point_check(self._window, point, self._process_ids)

    def _click(self, point):
        self._mouse.click(point, self._input_guard)

    def _double_click(self, point):
        self._mouse.double_click(point, self._input_guard)

    def _scroll(self, point):
        self._mouse.scroll(point, self._input_guard)

    def prepare_start(self):
        """Called on the GUI input thread while the Start click is being handled."""
        window = self.locator()
        if window is None:
            return False
        self._last_focus_failure = 0.0
        return bool(self._focus_window(window))

    def _focus(self, window):
        """Bring the game forward, giving the user a moment to switch.

        Windows only lets a background process take the foreground when it was
        the last one to receive input, so a single refusal is common while the
        user is still in another window.  Asking again for a few seconds lets
        that switch happen without losing the run.
        """
        for attempt in range(FOCUS_ATTEMPTS):
            if self._focus_window(window):
                return True
            if attempt + 1 < FOCUS_ATTEMPTS:
                time.sleep(FOCUS_RETRY_DELAY)
        return False

    def _settle_foreground(self, window):
        """Put the game in front and give Windows a moment to finish it.

        The foreground changes a moment after the request, so clicking right
        away can land while the old window is still in front.
        """
        if window is None:
            return False
        for _ in range(3):
            if self.focuser(window):
                time.sleep(0.15)
                return True
            time.sleep(0.15)
        return False

    def observe(self):
        self._window = None
        self._frame = None
        self.frame_size = None
        self.last_diagnostic = ''
        window = self.locator()
        if window is None:
            running = client_process_running()
            if running is False and time.monotonic() - self._launch_requested >= 30:
                self.diagnostic_code = 'client_closed'
                return Observation(Screen.CLOSED)
            self.diagnostic_code = 'client_starting' if running else 'window_missing'
            return Observation(Screen.UNKNOWN)
        self._launch_requested = 0.0
        if time.monotonic() - self._last_focus_failure < 5:
            self.diagnostic_code = 'focus_backoff'
            return Observation(Screen.UNKNOWN)
        if not self._focus(window):
            self._last_focus_failure = time.monotonic()
            self.diagnostic_code = 'focus_failed'
            return Observation(Screen.UNKNOWN)
        self._last_focus_failure = 0.0
        window = self.locator() or window
        blocker = covered_window(window, self._game_process_ids(window))
        if blocker is not None:
            # The client can only be read from the screen, so a window on top
            # of it would be read instead of the game.
            self.diagnostic_code = 'window_covered'
            return Observation(Screen.UNKNOWN)
        frame = self._capture_window(window)
        if not isinstance(frame, tuple) or len(frame) != 2:
            # The reason tells a covered screen from a window that moved.
            self.diagnostic_code = frame if frame in ('focus_lost', 'window_moved')                 else 'capture_failed'
            return Observation(Screen.UNKNOWN)
        image, rect = frame
        self.frame_size = image.size
        self.diagnostic_code = 'frame_read'
        obs = self.observer.analyze(image, rect)
        self.last_diagnostic = getattr(self.observer, 'last_diagnostic', '')
        self._window = window
        self._frame = (image, rect)
        self._observed_at = time.monotonic()
        if obs.screen is Screen.FOCUS_REQUIRED:
            # The prompt means the game lost the mouse; go back into it now
            # instead of waiting for the next round.
            self._settle_foreground(window)
        if obs.screen is Screen.UNKNOWN:
            self.diagnostic_code = 'recognition_unknown'
        return obs

    def execute(self, decision, previous):
        if decision.action is Action.START_CLIENT:
            if self.locator() is not None or client_process_running() is not False:
                raise NotImplementedError('游戏或启动器状态无法确认')
            launch_client()
            self._launch_requested = time.monotonic()
            return ActionReceipt('launch')
        if decision.action is Action.RESTART_CLIENT:
            if previous.screen not in (Screen.LOADING, Screen.DISCONNECTED):
                raise NotImplementedError('重启触发状态未确认')
            fresh = self.observe()
            if fresh.screen is not previous.screen:
                raise NotImplementedError('重启前状态已变化')
            if previous.screen is Screen.LOADING and fresh.loading_progress != previous.loading_progress:
                raise NotImplementedError('加载仍有进展，不重启')
            if not restart_verified_client(self._window):
                raise NotImplementedError('无法确认并重启指定游戏客户端')
            login_flow = getattr(self.observer, 'login_flow', None)
            if login_flow is not None:
                login_flow.mark_restarted()
            self._launch_requested = time.monotonic()
            return ActionReceipt('restart')
        if decision.action is Action.LOGIN:
            if previous.screen is not Screen.LOGIN or not previous.action_available:
                raise NotImplementedError('尚未确认游戏登录表单控件')
            fresh = self.observe()
            if fresh.screen is not Screen.LOGIN or not fresh.action_available:
                raise NotImplementedError('登录画面已变化')
            credential = self._get_game_credential()
            if credential is None:
                from core.model import CredentialsRequired
                raise CredentialsRequired()
            plan = getattr(self.observer, 'login_plan', None)
            if plan is None or self._frame is None or plan.submit_point is None:
                raise NotImplementedError('登录输入框位置无法确认')
            rect = self._frame[1]
            try:
                import pyautogui
                for position, text in ((plan.username_point, credential.username),
                                       (plan.password_point, credential.password)):
                    if position is None:
                        raise NotImplementedError('登录输入框无法确认')
                    absolute = (rect[0] + int(position[0]), rect[1] + int(position[1]))
                    if not self.point_check(self._window, absolute):
                        raise NotImplementedError('游戏登录输入框未处于焦点窗口')
                    self.click(absolute)
                    pyautogui.hotkey('ctrl', 'a')
                    pyautogui.write(text, interval=0.04)
                submit = (rect[0] + int(plan.submit_point[0]), rect[1] + int(plan.submit_point[1]))
                if not self.point_check(self._window, submit):
                    raise NotImplementedError('游戏登录按钮无法确认')
                self.click(submit)
            finally:
                del credential
            return ActionReceipt('login')
        if decision.action in (Action.SELECT_SERVER, Action.CLOSE_ACTIVITY, Action.NAVIGATE):
            expected_login_screen = {
                Action.SELECT_SERVER: Screen.SERVER,
                Action.CLOSE_ACTIVITY: Screen.ACTIVITY, Action.NAVIGATE: Screen.NAVIGATION,
            }[decision.action]
            if previous.screen is not expected_login_screen or not previous.action_available:
                raise NotImplementedError('登录导航画面或目标控件未确认')
            fresh = self.observe()
            if fresh.screen is not expected_login_screen or fresh.detail != previous.detail:
                raise NotImplementedError('登录导航画面已变化')
            return self._execute_login_plan()
        expected_screens = {
            Action.RESTORE_FOCUS: Screen.FOCUS_REQUIRED,
            Action.RETURN_LOBBY: Screen.ENTRY_TRANSITION,
            Action.CLOSE_ROOMS: Screen.ROOMS, Action.OPEN_ROOMS: Screen.MAP,
            Action.SELECT_LEVEL: Screen.MAP, Action.SELECT_PAGE: Screen.MAP,
            Action.SELECT_EXPERT: Screen.MAP, Action.CHOOSE_EXPERT: Screen.DIFFICULTY_MENU,
            Action.SCROLL_ROOMS: Screen.ROOMS, Action.JOIN_ROOM: Screen.ROOMS,
            Action.CONFIRM: Screen.CONFIRM, Action.EXIT: Screen.EXIT,
        }
        expected = expected_screens.get(decision.action)
        if expected is None or previous.screen is not expected:
            raise NotImplementedError('该操作的画面尚未确认')
        fresh = self._fresh_observation(previous)
        # The lit node is read from a glow that flickers, and choosing a level
        # is meant to change it, so only the page and the chapter are compared.
        if (fresh.screen is not expected or fresh.chapter != previous.chapter or
                fresh.page != previous.page):
            raise NotImplementedError('游戏画面已变化')
        if decision.action in (Action.CLOSE_ROOMS, Action.OPEN_ROOMS):
            if not fresh.action_available:
                raise NotImplementedError('房间列表状态已变化')
            if (type(fresh.attempts) is int and type(previous.attempts) is int
                    and fresh.attempts != previous.attempts):
                raise NotImplementedError('房间列表状态已变化')
            if decision.action is Action.OPEN_ROOMS:
                if fresh.room_panel_open:
                    # The room list button is a switch; pressing it again
                    # would close the panel that is already open.
                    raise NotImplementedError('房间列表已打开')
                if (fresh.expert_selected is not True or
                        type(fresh.attempts) is not int or fresh.attempts <= 0):
                    raise NotImplementedError('尚未确认专家类别和剩余次数')
        elif decision.action is Action.SELECT_EXPERT:
            if (previous.expert_selected is not False or fresh.expert_selected is not False or
                    not fresh.expert_control_available):
                raise NotImplementedError('难度选择按钮尚未确认')
        elif decision.action is Action.CHOOSE_EXPERT and not fresh.action_available:
            raise NotImplementedError('专家选项尚未确认')
        elif decision.action is Action.JOIN_ROOM:
            # Re-check the exact room the controller chose, not just the best
            # one of the list, because the list holds rooms of every level.
            candidates = [room for room in fresh.rooms
                          if room.eligible() and room.position == decision.target]
            if not candidates:
                raise NotImplementedError('房间条件已变化')
        elif decision.action is Action.SCROLL_ROOMS:
            # Scrolling is only pointless once the end of the list is known.
            if fresh.rooms_at_end is True:
                raise NotImplementedError('无需滚动房间列表')
        locate = getattr(self.observer, 'position_for', None)
        if locate:
            position = locate(decision.action, decision.target)
        else:
            point = getattr(self.observer, 'last_action_position', None)
            if decision.action is Action.SELECT_LEVEL:
                finder = getattr(self.observer, 'locate_level', None)
                point = finder(*(self._frame or (None, None)), decision.target) if finder else None
            position = (point, 'injected-observer') if point is not None else None
        point = position[0] if position else None
        if point is None:
            raise NotImplementedError('目标不清楚、游戏未在前台或按钮被遮挡')
        # The click only reaches the game when the game is in front and the
        # point is not covered by another window, the tool's own window
        # included.
        self._settle_foreground(self._window)
        if not self.point_check(self._window, point):
            raise NotImplementedError('目标不清楚、游戏未在前台或按钮被遮挡')
        if decision.action in (Action.SELECT_SERVER, Action.CLOSE_ACTIVITY, Action.NAVIGATE):
            self._execute_login_plan()
        elif decision.action is Action.JOIN_ROOM:
            self.double_click(point)
            return ActionReceipt('double_click', point)
        elif decision.action is Action.SCROLL_ROOMS:
            room_reader = getattr(self.observer, 'room_reader', None)
            if room_reader is not None:
                room_reader.note_scroll()
            self.scroll(point)
            return ActionReceipt('scroll', point)
        else:
            self.click(point)
            if decision.action is Action.SELECT_EXPERT:
                # Opening the menu and picking the entry belong together: the
                # client closes the menu when it loses the foreground, and a
                # full reading of the screen would take long enough for that
                # to happen.  The entry is looked for in a small area right
                # below the box and clicked at once.
                entry = pick_expert(point, self._recognizer())
                if entry is not None and self.point_check(self._window, entry):
                    self.click(entry)
                    return ActionReceipt('click', entry)
            return ActionReceipt('click', point)

    def _execute_login_plan(self):
        plan = getattr(self.observer, 'login_plan', None)
        if plan is None or getattr(plan, 'point', None) is None or self._frame is None:
            raise NotImplementedError('导航按钮尚未确认')
        x, y = plan.point
        rect = self._frame[1]
        point = (rect[0] + int(x), rect[1] + int(y))
        if not self.point_check(self._window, point):
            raise NotImplementedError('导航按钮被遮挡或游戏未在前台')
        self.click(point)
        return ActionReceipt('click', point)
