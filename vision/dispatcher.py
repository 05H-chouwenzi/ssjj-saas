"""Dispatch one captured frame to the calibrated observers of this project.

No capture or input is performed unless the caller explicitly supplies a frame
source.  ``analyze(image, rect)`` and ``observe()`` return adventure.Observation;
``last_action_position`` is an absolute screen coordinate for the latest
observation only.  ``position_for(action, target)`` resolves supported decisions
from that same frame.  Re-observe and check the foreground window before acting.

Every element is located through the text that is drawn on the frame, so the
reading does not depend on the client being a particular size.  Missing or
ambiguous evidence is UNKNOWN, never a guessed battle, closed client, or
disconnection.
"""
from core.model import Action, Level, Observation, Screen
from vision.anchors import FrameText
from vision.settlement import VisualAdapter


class ScreenDispatcher:
    """Read-only adapter for a controller; it never clicks or starts a timer.

    frame_source, when supplied, must return (PIL image, screen rectangle) or
    None. A rectangle is (left, top, width, height), in absolute screen pixels.
    Optional injected observers are useful when the application already owns
    their OCR resources.  The text of one frame is read once and shared by
    every observer that can use it.
    last_diagnostic contains only fixed, semicolon-separated reason codes.
    """

    def __init__(self, frame_source=None, map_observer=None, visual_adapter=None, room_reader=None,
                 stage_observer=None):
        if frame_source is not None and not callable(frame_source):
            raise TypeError("frame_source must be callable")
        self.frame_source = frame_source
        self.map_observer = map_observer
        self.room_reader = room_reader
        self.stage_observer = stage_observer
        self.visual_adapter = visual_adapter if visual_adapter is not None else VisualAdapter()
        self.login_flow = None
        self.login_plan = None
        self.last_action_position = None
        self.last_action_source = None
        self.last_diagnostic = 'dispatch_not_run'
        self.frame_text = None
        self._frame = None
        self._observation = Observation(Screen.UNKNOWN)
        self._recognizer = None

    def _clear(self):
        self.last_diagnostic = ''
        for observer, code in ((self.map_observer, 'map_not_run'),
                               (self.stage_observer, 'stage_not_run')):
            if observer is not None:
                try:
                    observer.last_diagnostic = code
                except Exception:
                    pass
        self.last_action_position = None
        self.last_action_source = None
        self.login_plan = None
        self.frame_text = None
        self._frame = None
        self._observation = Observation(Screen.UNKNOWN)

    def _diagnose(self, code, observer=None):
        # Callers pass fixed codes only. Never copy OCR, details or exceptions.
        codes = self.last_diagnostic.split(';') if self.last_diagnostic else []
        if code not in codes:
            codes.append(code)
        self.last_diagnostic = ';'.join(codes)
        if observer is not None:
            try:
                observer.last_diagnostic = code
            except Exception:
                pass  # Optional diagnostic attribute on injected observers.

    @staticmethod
    def _valid_point(point, rect):
        return (isinstance(rect, (tuple, list)) and len(rect) == 4
                and all(type(n) is int for n in rect)
                and rect[2] > 0 and rect[3] > 0
                and isinstance(point, (tuple, list)) and len(point) == 2
                and all(type(n) is int for n in point)
                and rect[0] <= point[0] < rect[0] + rect[2]
                and rect[1] <= point[1] < rect[1] + rect[3])

    def _recognize_login(self, image, rect, frame):
        from vision.login import Action as LoginAction, LoginFlow, State
        from vision.login_ocr import LoginOCR
        if self.login_flow is None:
            shared = getattr(self.map_observer, 'recognizer', None)
            self.login_flow = LoginFlow(LoginOCR(shared))
        seen = self.login_flow.observe(image)
        plan = self.login_flow.plan(seen)
        state_map = {State.SERVER: Screen.SERVER, State.EVENT: Screen.ACTIVITY,
                     State.MODE: Screen.NAVIGATION,
                     State.BATTLE: Screen.NAVIGATION, State.STORY: Screen.NAVIGATION,
                     State.LOADING: Screen.LOADING, State.DISCONNECTED: Screen.DISCONNECTED}
        if plan.action is LoginAction.RESTART:
            return Observation(Screen.DISCONNECTED, detail='network_or_load_timeout'), None
        if seen.state is State.LOGIN:
            valid_rect = (isinstance(rect, (tuple, list)) and len(rect) == 4
                          and all(type(n) is int for n in rect) and tuple(rect[2:]) == image.size)
            ready = (plan.action is LoginAction.LOGIN and valid_rect
                     and plan.username_point is not None and plan.password_point is not None
                     and plan.submit_point is not None)
            self.login_plan = plan if ready else None
            detail = 'login_fields_recognized' if ready else '请在游戏中完成登录'
            return Observation(Screen.LOGIN, action_available=bool(ready), detail=detail), None
        screen = state_map.get(seen.state, Screen.UNKNOWN)
        if screen is Screen.UNKNOWN:
            return Observation(Screen.UNKNOWN, detail='登录或导航画面尚未确认'), None
        valid_rect = (isinstance(rect, (tuple, list)) and len(rect) == 4
                      and all(type(n) is int for n in rect) and tuple(rect[2:]) == image.size)
        point = None
        available = False
        if valid_rect and plan.action is LoginAction.CLICK and plan.point is not None:
            point = (rect[0] + plan.point[0], rect[1] + plan.point[1])
            available = self._valid_point(point, rect)
        elif valid_rect and plan.action is LoginAction.LOGIN:
            points = (plan.username_point, plan.password_point, plan.submit_point)
            available = all(p is not None and self._valid_point((rect[0] + p[0], rect[1] + p[1]), rect)
                            for p in points)
        self.login_plan = plan
        return Observation(screen, action_available=available,
                           detail=seen.state.value + ':' + plan.reason), point

    def observe(self):
        """Request one frame from the supplied source; failures yield UNKNOWN."""
        self._clear()
        if self.frame_source is None:
            self._diagnose('dispatch_no_frame_source')
            return self._observation
        try:
            frame = self.frame_source()
            if not isinstance(frame, (tuple, list)) or len(frame) != 2:
                self._diagnose('dispatch_invalid_frame')
                return self._observation
            return self.analyze(frame[0], frame[1])
        except Exception:
            self._clear()
            self._diagnose('dispatch_frame_error')
            return self._observation

    def _map_observer(self):
        if self.map_observer is None:
            from vision.battle import MapObserver
            self.map_observer = MapObserver(recognizer=self._recognizer)
        return self.map_observer

    def _room_reader(self):
        if self.room_reader is None:
            from vision.room_table import RoomLive
            observer = self.map_observer
            self.room_reader = RoomLive(recognizer=getattr(observer, 'recognizer', None))
        return self.room_reader

    def analyze(self, image, rect=None):
        """Recognize one frame; rect is required for actionable coordinates."""
        self._clear()
        try:
            from PIL import Image
            if not isinstance(image, Image.Image):
                self._diagnose('dispatch_invalid_image')
                return self._observation
            observer = self._map_observer()
            if self._recognizer is None:
                self._recognizer = getattr(observer, 'recognizer', None)
            frame = FrameText.detect(image, self._recognizer)
            self.frame_text = frame
            obs = Observation(Screen.UNKNOWN)
            source = None
            source_observer = observer
            login_point = None

            map_obs = None
            map_failed = False
            try:
                map_obs = observer.analyze(image, rect, frame)
                if not isinstance(map_obs, Observation) or not isinstance(map_obs.screen, Screen):
                    raise ValueError('invalid observation')
            except Exception:
                map_failed = True
                self._diagnose('map_error', observer)
                map_obs = None
            if not map_failed and map_obs.screen is Screen.UNKNOWN:
                self._diagnose('map_unknown', observer)
            elif not map_failed:
                self._diagnose('map_recognized', observer)
                obs = map_obs
                source = 'vision.battle.MapObserver'
                if obs.screen is Screen.ROOMS:
                    reading = self._room_reader().analyze(image, rect, frame)
                    if reading.list_visible:
                        from dataclasses import replace
                        obs = replace(obs, rooms=reading.rooms, rooms_at_end=reading.at_end)
                    else:
                        from dataclasses import replace
                        self._diagnose('room_header_unknown')
                        obs = replace(obs, detail='room_header_unknown')
                if obs.screen is Screen.FOCUS_REQUIRED:
                    # The focus prompt has priority over every other reading.
                    self._observation = obs
                    self._frame = (image, tuple(rect) if isinstance(rect, (tuple, list)) else rect)
                    self._diagnose('dispatch_recognized')
                    return obs

            stage = self._stage(image, rect)
            if stage is not None:
                if stage.detail == 'modal_uncertain':
                    # Explicit veto: no battle, settlement, login or action fallback.
                    self._diagnose('modal_uncertain')
                    self._observation = Observation(Screen.UNKNOWN, detail='modal_uncertain')
                    return self._observation
                if stage.screen is not Screen.UNKNOWN:
                    self._diagnose('stage_recognized')
                    if obs.screen is Screen.UNKNOWN:
                        obs = stage
                        source = 'stage_observer.StageObserver'
                        source_observer = self.stage_observer

            if obs.screen is Screen.UNKNOWN:
                try:
                    settlement = self.visual_adapter.analyze(image, rect)
                    if settlement.screen in (Screen.CONFIRM, Screen.EXIT):
                        obs = settlement
                        source = 'visual_adapter.VisualAdapter'
                        source_observer = self.visual_adapter
                        self._diagnose('visual_recognized')
                except Exception:
                    self._diagnose('visual_error')

            if obs.screen is Screen.UNKNOWN:
                try:
                    login_obs, login_point = self._recognize_login(image, rect, frame)
                    if login_obs.screen is not Screen.UNKNOWN:
                        obs = login_obs
                        source = 'login_flow'
                        self._diagnose('login_recognized')
                except Exception:
                    self._diagnose('login_error')

            if not isinstance(obs, Observation) or not isinstance(obs.screen, Screen):
                return self._observation
            point = (login_point if source == 'login_flow'
                     else getattr(source_observer, 'last_action_position', None))
            if obs.action_available and self._valid_point(point, rect):
                self.last_action_position = tuple(point)
                self.last_action_source = source
            elif obs.action_available:
                # A controller must never act on a coordinate-less observation.
                from dataclasses import replace
                obs = replace(obs, action_available=False)
            self._observation = obs
            self._frame = (image, tuple(rect) if isinstance(rect, (tuple, list)) else rect)
            self._diagnose('dispatch_unknown' if obs.screen is Screen.UNKNOWN else 'dispatch_recognized')
            return obs
        except Exception:
            # Preserve fixed diagnostic history, but revoke all coordinates.
            diagnostic = self.last_diagnostic
            self._clear()
            self.last_diagnostic = diagnostic
            self._diagnose('dispatch_error')
            return self._observation

    def _stage(self, image, rect):
        """The stage reading of one frame, or None when it cannot be made."""
        try:
            if self.stage_observer is None:
                from vision.stage import StageObserver
                shared = getattr(self.map_observer, 'recognizer', None)
                self.stage_observer = StageObserver(recognizer=shared)
            stage = self.stage_observer.analyze(image, rect)
            if not isinstance(stage, Observation) or not isinstance(stage.screen, Screen):
                raise ValueError('invalid observation')
            # Allowlist even injected observers: no arbitrary diagnostic strings.
            code = getattr(self.stage_observer, 'last_diagnostic', None)
            if code in ('stage_error', 'stage_ocr_error', 'stage_low_confidence',
                        'stage_invalid_image', 'stage_unsupported_geometry',
                        'stage_action_unavailable', 'stage_modal_uncertain'):
                self._diagnose(code, self.stage_observer)
            else:
                self._diagnose('stage_unknown', self.stage_observer)
            return stage
        except Exception:
            self._diagnose('stage_error', self.stage_observer)
            return None

    def position_for(self, action, target=None):
        """Return (absolute point, evidence source), or None if unsupported.

        SELECT_LEVEL uses the map node of the target label; JOIN_ROOM uses the
        position of an eligible room in that observation.  Other points are the
        state-specific control the observer found on the same frame.
        """
        obs = self._observation
        if self._frame is None:
            return None
        image, rect = self._frame
        observer = self.map_observer
        if action is Action.SELECT_LEVEL and obs.screen is Screen.MAP:
            if (isinstance(target, Level) and observer is not None
                    and not obs.outside_target_map
                    and (obs.chapter, obs.page) == (target.chapter, target.page)):
                point = observer.locate_level(image, rect, target, self.frame_text)
                if self._valid_point(point, rect):
                    return tuple(point), 'vision.battle.locate_level'
            return None
        if action is Action.SELECT_PAGE and obs.screen is Screen.MAP:
            if target in (-1, 1) and observer is not None:
                point = observer.locate_page_arrow(image, rect, target, self.frame_text)
                if self._valid_point(point, rect):
                    return tuple(point), 'vision.battle.locate_page_arrow'
            return None
        if action is Action.JOIN_ROOM and obs.screen is Screen.ROOMS:
            # Accept only a coordinate on a positively identified eligible room.
            for room in obs.rooms:
                if room.eligible() and room.position == target and self._valid_point(target, rect):
                    return tuple(target), "adventure.Room.position"
            return None
        if action is Action.SELECT_EXPERT and obs.screen is Screen.MAP:
            point = getattr(observer, 'expert_control_position', None)
            if obs.expert_control_available and self._valid_point(point, rect):
                return tuple(point), 'vision.battle.expert_control_position'
            return None
        expected = {
            Action.OPEN_ROOMS: Screen.MAP,
            Action.RESTORE_FOCUS: Screen.FOCUS_REQUIRED,
            Action.RETURN_LOBBY: Screen.ENTRY_TRANSITION,
            Action.CLOSE_ROOMS: Screen.ROOMS,
            Action.CHOOSE_EXPERT: Screen.DIFFICULTY_MENU,
            Action.CONFIRM: Screen.CONFIRM,
            Action.EXIT: Screen.EXIT,
            Action.LOGIN: Screen.LOGIN,
            Action.SELECT_SERVER: Screen.SERVER,
            Action.CLOSE_ACTIVITY: Screen.ACTIVITY,
            Action.NAVIGATE: Screen.NAVIGATION,
        }
        if action in expected and obs.screen is expected[action]:
            if obs.action_available and self.last_action_position is not None:
                return self.last_action_position, self.last_action_source
        return None
