"""Independent, observation-driven login/navigation flow.

No capture, input, process control, credential lookup, or launch happens at
import time. The integrator supplies window captures and OCR and executes plans
explicitly. Coordinates in OCR results and plans are screenshot pixels.

Typical integration: capture a *verified game/launcher window* as a PIL image,
call ``flow.observe(image)``, then ``flow.plan(observation)``. Pass the plan to
``execute`` with callbacks scoped to that same window. Capture and observe again
before every subsequent action. ``credentials.CredentialStore.get`` may be passed
as the credential provider; ``client_launcher.DEFAULT_LAUNCHER`` is the default
path. Restart is delegated completely to a callback that must act only on the
client instance owned by the integration and must refuse unsafe restarts.

OCR callback: ``ocr(image) -> iterable[TextHit]``. Boxes are (left, top,
right, bottom), right/bottom exclusive, in the supplied image's pixels. It must
return individual actionable labels, not a page-wide text box. To identify login
inputs, the adapter must additionally return TextHits with the literal text
``<username_field>`` and ``<password_field>`` and boxes around the editable
controls. Sensitive login field contents must never be returned. Screenshots,
OCR results, and secrets
are never logged or saved by this module. The caller owns their handling.
"""
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import hashlib
import time
from typing import Callable, Iterable, Optional, Tuple

from desktop.client import DEFAULT_LAUNCHER


class State(str, Enum):
    UNKNOWN = "unknown"
    LOGIN = "login"
    SERVER = "server_selection"
    EVENT = "event_popup"
    MODE = "mode_selection"
    BATTLE = "battle"
    STORY = "story_selection"
    CLASSIC = "classic_mainline"
    LOADING = "loading"
    DISCONNECTED = "disconnected"


class Action(str, Enum):
    WAIT = "wait"
    CLICK = "click"
    LOGIN = "login"
    RESTART = "restart"
    DONE = "done"


@dataclass(frozen=True)
class TextHit:
    text: str = field(repr=False)
    box: Tuple[int, int, int, int]
    confidence: float


@dataclass(frozen=True)
class Observation:
    state: State
    # Only recognized, non-sensitive labels are retained, never raw OCR output.
    targets: Tuple[Tuple[str, Tuple[int, int]], ...] = ()
    reason: str = ""
    loading_stalled: bool = False


@dataclass(frozen=True)
class Plan:
    action: Action
    reason: str
    point: Optional[Tuple[int, int]] = None
    username_point: Optional[Tuple[int, int]] = None
    password_point: Optional[Tuple[int, int]] = None
    submit_point: Optional[Tuple[int, int]] = None


# Labels deliberately exclude generic OK/close buttons. A close is only used
# when the known event title is present as well.
_LABELS = {
    "username": ("账号", "帐号", "用户名"),
    "password": ("密码",),
    "account_password_mode": ("账号密码登录", "账号密码登陆"),
    # The OCR adapter must explicitly locate the editable controls; labels
    # alone cannot safely establish where typing will go.
    "username_field": ("<username_field>",),
    "password_field": ("<password_field>",),
    "login": ("登录", "登陆"),
    "server_header": ("选择服务器", "服务器选择", "选择大区"),
    "unicom_four": ("联通四区", "联通4区"),
    "event_title": ("秋季军费注入",),
    "event_close": ("关闭活动",),
    "adventure": ("冒险模式",),
    "battle": ("战场",),
    "mainline": ("主线关卡",),
    "classic": ("经典主线",),
    "new_story": ("新纪主线",),
    "loading": ("正在加载资源", "加载中"),
    "disconnected": ("连接已断开", "网络连接断开", "与服务器断开连接"),
    "classic_map": ("房间列表",),
}

# The repository's sanitized crops are candidate evidence, not verified assets.
# Only the event close crop can supply a target, and only with the event title.
_SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sanitized_docx_samples"
_TEMPLATE_FILES = {
    "server_header": "server_selection_header_20.png",
    "event_title": "event_title_21.png",
    "event_close": "event_close_21.png",
}


def _normalize(text):
    return "".join(str(text).split()).replace("：", "").replace(":", "")


def _center(box):
    left, top, right, bottom = box
    return ((left + right) // 2, (top + bottom) // 2)


def _valid_box(box, size):
    try:
        l, t, r, b = box
        return all(isinstance(v, int) and not isinstance(v, bool) for v in box) and 0 <= l < r <= size[0] and 0 <= t < b <= size[1]
    except (TypeError, ValueError):
        return False


def candidate_template_matcher(image, threshold=0.92):
    """Return candidate TextHits from local sanitized crops at native scale.

    Requires OpenCV and NumPy; missing libraries/assets simply yield no hits.
    Templates are unverified and may need replacement/calibration for the
    window version, DPI, and scale. Ambiguous multiple matches are discarded.
    This matcher never saves the screenshot.
    """
    try:
        import cv2
        import numpy as np
        frame = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    except (ImportError, AttributeError, ValueError):
        return ()
    results = []
    for label, filename in _TEMPLATE_FILES.items():
        try:
            from PIL import Image
            with Image.open(_SAMPLE_DIR / filename) as sample:
                template = np.asarray(sample.convert("L"))
            h, w = template.shape
            if h > frame.shape[0] or w > frame.shape[1] or float(template.std()) < 3:
                continue
            scores = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, location = cv2.minMaxLoc(scores)
            if score < threshold:
                continue
            # Suppress the neighborhood of the best match, then reject another
            # distinct high-scoring candidate instead of guessing its location.
            x, y = location
            scores[max(0, y-h//2):min(scores.shape[0], y+h//2+1),
                   max(0, x-w//2):min(scores.shape[1], x+w//2+1)] = -1
            if float(scores.max()) >= threshold:
                continue
            results.append((label, (x, y, x+w, y+h)))
        except (OSError, ValueError, cv2.error):
            continue
    return tuple(results)


class LoginFlow:
    """Observe one window and produce at most one action per observation.

    ``ocr`` is required; ``template_matcher`` is optional and returns iterable
    of (canonical label, pixel box). Set it to candidate_template_matcher to
    opt into the repository's unverified crops. Supply a monotonic ``clock``
    for integrations that need a custom time source. Loading is considered
    stalled only while a positively recognized loading screen remains visually
    unchanged for ``stall_seconds``. Unknown screens reset the timer.
    """
    def __init__(self, ocr: Callable, *, template_matcher: Optional[Callable] = None,
                 clock: Callable = time.monotonic, confidence: float = 0.90,
                 stall_seconds: float = 120.0):
        if not 0 < confidence <= 1 or stall_seconds <= 0:
            raise ValueError("Invalid recognition threshold or timeout")
        self.ocr = ocr
        self.template_matcher = template_matcher
        self.clock = clock
        self.confidence = confidence
        self.stall_seconds = stall_seconds
        self._loading_signature = None
        self._loading_since = None
        self._recovery_pending = False

    def mark_restarted(self):
        """Reset the loading clock after the integrator has restarted the client."""
        self._loading_signature = None
        self._loading_since = None
        self._recovery_pending = True

    def observe(self, image) -> Observation:
        """Classify a fresh window screenshot; errors and ambiguity are unknown."""
        try:
            size = image.size
            if len(size) != 2 or size[0] <= 0 or size[1] <= 0:
                raise ValueError
            hits = tuple(self.ocr(image))
            found = {}
            for hit in hits:
                if not isinstance(hit, TextHit) or not _valid_box(hit.box, size):
                    continue
                if not self.confidence <= hit.confidence <= 1:
                    continue
                text = _normalize(hit.text)
                for label, aliases in _LABELS.items():
                    if text in aliases:
                        found.setdefault(label, []).append(hit.box)
            if self.template_matcher is not None:
                for label, box in self.template_matcher(image):
                    if label in _TEMPLATE_FILES and _valid_box(box, size):
                        found.setdefault(label, []).append(box)
            # OCR and templates may both identify the same item.
            unique = {}
            for label, boxes in found.items():
                centers = [_center(box) for box in boxes]
                if all(abs(x-centers[0][0]) <= 8 and abs(y-centers[0][1]) <= 8 for x, y in centers):
                    unique[label] = centers[0]
            labels = set(unique)
            states = []
            if ({"username", "password", "username_field", "password_field", "login"} <= labels
                    or "account_password_mode" in labels):
                states.append(State.LOGIN)
            if "server_header" in labels and "unicom_four" in labels:
                states.append(State.SERVER)
            if {"event_title", "event_close"} <= labels:
                states.append(State.EVENT)
            if "adventure" in labels:
                states.append(State.MODE)
            if {"battle", "mainline"} <= labels:
                states.append(State.BATTLE)
            if {"classic", "new_story"} <= labels:
                states.append(State.STORY)
            if {"classic_map", "classic"} <= labels and "new_story" not in labels:
                states.append(State.CLASSIC)
            if "loading" in labels:
                states.append(State.LOADING)
            if "disconnected" in labels:
                states.append(State.DISCONNECTED)
            # A known modal overlays its background; only the modal wins.
            if State.DISCONNECTED in states:
                state = State.DISCONNECTED
            elif State.EVENT in states:
                state = State.EVENT
            elif State.LOADING in states:
                state = State.LOADING
            else:
                state = states[0] if len(states) == 1 else State.UNKNOWN
            stalled = False
            if state == State.LOADING:
                # Hash only the bar-shaped region; animated game art must not
                # mask a stalled resource bar. Pixels remain in memory only.
                width, height = size
                bar = image.convert("L").crop((int(width * .29), int(height * .32),
                                                int(width * .54), int(height * .39)))
                signature = hashlib.sha256(bar.resize((96, 24)).tobytes()).digest()
                now = self.clock()
                if signature != self._loading_signature or self._loading_since is None or now < self._loading_since:
                    self._loading_signature, self._loading_since = signature, now
                stalled = now - self._loading_since >= self.stall_seconds
            else:
                self._loading_signature = self._loading_since = None
            return Observation(state, tuple(sorted(unique.items())),
                               "ambiguous or insufficient evidence" if state == State.UNKNOWN else "recognized",
                               stalled)
        except Exception:
            self._loading_signature = self._loading_since = None
            return Observation(State.UNKNOWN, reason="observation unavailable")

    def plan(self, observation: Observation) -> Plan:
        """Plan one action. Re-observe after executing; never reuse stale plans."""
        targets = dict(observation.targets)
        state = observation.state
        if state == State.DISCONNECTED or (state == State.LOADING and observation.loading_stalled):
            if self._recovery_pending:
                return Plan(Action.WAIT, "restart already requested; await a fresh session")
            return Plan(Action.RESTART, "disconnected" if state == State.DISCONNECTED else "loading unchanged for timeout")
        if self._recovery_pending:
            if state in (State.LOGIN, State.SERVER, State.MODE, State.EVENT, State.BATTLE, State.STORY, State.CLASSIC):
                self._recovery_pending = False
            else:
                return Plan(Action.WAIT, "await a fresh session")
        if state == State.LOGIN and all(k in targets for k in ("username_field", "password_field", "login")):
            return Plan(Action.LOGIN, "enter credentials and submit", username_point=targets["username_field"],
                        password_point=targets["password_field"], submit_point=targets["login"])
        if state == State.LOGIN and 'account_password_mode' in targets:
            return Plan(Action.CLICK, 'account_password_mode', point=targets['account_password_mode'])
        click_targets = {State.SERVER: "unicom_four", State.EVENT: "event_close",
                         State.MODE: "adventure", State.BATTLE: "mainline", State.STORY: "classic"}
        label = click_targets.get(state)
        if label and label in targets:
            return Plan(Action.CLICK, label, point=targets[label])
        if state == State.CLASSIC:
            return Plan(Action.DONE, "classic mainline map recognized")
        return Plan(Action.WAIT, "waiting for an unambiguous actionable screen")

    def execute(self, plan: Plan, *, click: Callable, enter_login: Callable,
                credential_provider: Callable, credential_key: str,
                restart: Callable, launcher_path=DEFAULT_LAUNCHER) -> bool:
        """Execute a plan through injected, window-scoped callbacks.

        ``click(x, y)`` uses screenshot-relative coordinates. ``enter_login``
        receives (username_point, password_point, submit_point, credential),
        must securely replace field contents, and submit only to the verified
        target window. ``credential_provider(key)`` returns a credentials.Credential
        or None. ``restart(path)`` must safely stop only the owned client and
        launch that path; it returns True only when recovery was initiated.
        Callbacks must not log credentials. This method suppresses callback
        exception details, which might contain secrets. False means no action
        was completed. The integrator must prevent replay and stale screenshots.
        """
        try:
            if plan.action == Action.CLICK and plan.point is not None:
                return click(*plan.point) is not False
            if plan.action == Action.LOGIN and all(p is not None for p in
                    (plan.username_point, plan.password_point, plan.submit_point)):
                credential = credential_provider(credential_key)
                if credential is None:
                    return False
                try:
                    return enter_login(plan.username_point, plan.password_point,
                                       plan.submit_point, credential) is not False
                finally:
                    del credential
            if plan.action == Action.RESTART and not self._recovery_pending:
                if restart(Path(launcher_path)) is True:
                    self._recovery_pending = True
                    self._loading_signature = self._loading_since = None
                    return True
            return False
        except Exception:
            return False
