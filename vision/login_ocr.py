"""Local, whitelist-only OCR callback for :class:`login_flow.LoginFlow`.

Usage::

    from vision.login_ocr import LoginOCR
    from vision.login import LoginFlow, candidate_template_matcher
    flow = LoginFlow(LoginOCR(), template_matcher=candidate_template_matcher)
    observation = flow.observe(window_image)

The caller must supply a current, correctly scoped PIL window screenshot. This
module never captures, stores, logs, or returns an image or raw OCR output. It
returns only fixed, non-secret UI labels and observed pixel boxes. The optional
recognizer is a local RapidOCR-compatible callable, useful for integration;
it must itself respect the caller's privacy requirements. Dependencies are
loaded lazily, and failure produces no hits.

Input fields are reported only when two distinct visible rectangular borders
can be associated unambiguously with external account and password labels.
There is deliberately no guessed field offset or inferred control from a label.
UI versions with borderless controls, labels inside the fields, or unclear
borders require a different verified adapter. Detection is not a guarantee that
an observed rectangle is an editable control; the input callback must still
verify its target window and controls before typing.
"""
import math

from vision.login import TextHit


# Only these constant strings may cross the OCR boundary. Never expose arbitrary
# recognized strings, including partial matches, account names, or passwords.
_LABELS = (
    "账号", "帐号", "用户名", "密码", "账号密码登录", "账号密码登陆", "登录", "登陆", "选择服务器", "服务器选择",
    "选择大区", "联通四区", "联通4区", "秋季军费注入", "关闭活动", "冒险模式",
    "战场", "主线关卡", "经典主线", "新纪主线", "正在加载资源", "加载中",
    "连接已断开", "网络连接断开", "与服务器断开连接", "房间列表",
)
_WHITELIST = {value: value for value in _LABELS}
_ACCOUNT = frozenset(("账号", "帐号", "用户名"))
_PASSWORD = frozenset(("密码",))


def _normalize(text):
    return "".join(text.split()).replace("：", "").replace(":", "")


def _box(polygon, width, height):
    try:
        if len(polygon) != 4 or any(len(point) != 2 for point in polygon):
            return None
        xs = [float(point[0]) for point in polygon]
        ys = [float(point[1]) for point in polygon]
        if not all(math.isfinite(v) for v in xs + ys):
            return None
        left, top = math.floor(min(xs)), math.floor(min(ys))
        right, bottom = math.ceil(max(xs)), math.ceil(max(ys))
        if 0 <= left < right <= width and 0 <= top < bottom <= height:
            return (left, top, right, bottom)
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _contains(box, inner):
    x = (inner[0] + inner[2]) / 2
    y = (inner[1] + inner[3]) / 2
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def _borders(rgb):
    """Find closed, axis-aligned field-sized borders in screenshot pixels."""
    import cv2
    import numpy as np

    height, width = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 60, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (max(70, width * .10) <= w <= width * .65 and
                max(18, height * .018) <= h <= height * .12 and 2.4 <= w / h <= 16):
            continue
        # Verify evidence along all four sides; a text baseline or a partial
        # decorative rectangle is not enough to nominate an input control.
        roi = edges[y:y+h, x:x+w] > 0
        band = max(2, min(4, h // 8))
        if min(np.mean(np.any(roi[:band, :], axis=0)),
               np.mean(np.any(roi[-band:, :], axis=0)),
               np.mean(np.any(roi[:, :band], axis=1)),
               np.mean(np.any(roi[:, -band:], axis=1))) < .70:
            continue
        candidates.append((x, y, x+w, y+h))
    # Canny normally yields inner and outer contours for the same border.
    # Merge only nearly identical rectangles; different candidates remain
    # distinct and consequently prevent an ambiguous association.
    merged = []
    for box in sorted(candidates, key=lambda b: (b[0], b[1], b[2], b[3])):
        if not any(max(abs(a-b) for a, b in zip(box, old)) <= 5 for old in merged):
            merged.append(box)
    return merged


def _adjacent(label, border):
    l, t, r, b = label
    x, y, x2, y2 = border
    height = y2 - y
    # The label must sit immediately left of the actual visible rectangle and
    # be vertically aligned. No positional extrapolation is used for clicks.
    return (0 <= x-r <= min((x2-x) * .35, height * 2.5)
            and abs((t+b) / 2 - (y+y2) / 2) <= height * .45)


def _field_hits(hits, borders):
    account = [h for h in hits if h.text in _ACCOUNT]
    password = [h for h in hits if h.text in _PASSWORD]
    if len(account) != 1 or len(password) != 1:
        return ()
    first = [box for box in borders if _adjacent(account[0].box, box)]
    second = [box for box in borders if _adjacent(password[0].box, box)]
    if len(first) != 1 or len(second) != 1 or first[0] == second[0]:
        return ()
    # A click is placed inside the observed border, not on its edge.
    def interior(box):
        l, t, r, b = box
        return (l+2, t+2, r-2, b-2)
    return (TextHit("<username_field>", interior(first[0]), account[0].confidence),
            TextHit("<password_field>", interior(second[0]), password[0].confidence))


class LoginOCR:
    """Callable returning whitelist-only ``TextHit`` objects in image pixels.

    ``recognizer`` uses RapidOCR's ``(results, elapsed)`` convention and each
    result must be ``(four_point_polygon, text, confidence)``. By default the
    on-device ``rapidocr_onnxruntime.RapidOCR`` is created on first use.
    ``min_confidence`` defaults to 0.55: only whitelisted interface labels
    are accepted, so the whitelist rather than the score keeps the reading
    strict, while a flat 0.9 gate would reject real labels. Exceptions and
    malformed results produce no hits without exposing error text.
    """
    def __init__(self, recognizer=None, *, min_confidence=0.55):
        if not isinstance(min_confidence, (int, float)) or not 0.30 <= min_confidence <= 1:
            raise ValueError("Invalid OCR confidence threshold")
        self._recognizer = recognizer
        self.min_confidence = float(min_confidence)

    def __call__(self, image):
        try:
            import numpy as np
            from PIL import Image
            if not isinstance(image, Image.Image) or image.width < 32 or image.height < 32:
                return ()
            rgb = np.asarray(image.convert("RGB"))
            if self._recognizer is None:
                from rapidocr_onnxruntime import RapidOCR
                self._recognizer = RapidOCR()
            result, _ = self._recognizer(rgb[:, :, ::-1].copy())
            if result is None:
                return ()
            hits = []
            for item in result:
                try:
                    polygon, text, score = item
                    if not isinstance(text, str) or not isinstance(score, (int, float)):
                        continue
                    score = float(score)
                    if not math.isfinite(score) or not self.min_confidence <= score <= 1:
                        continue
                    label = _WHITELIST.get(_normalize(text))
                    box = _box(polygon, image.width, image.height)
                    if label is not None and box is not None:
                        hits.append(TextHit(label, box, score))
                except (TypeError, ValueError):
                    continue
            try:
                fields = _field_hits(hits, _borders(rgb))
            except (ImportError, ValueError):
                fields = ()
            if fields:
                # A field value can coincidentally equal a UI label. Never
                # expose OCR hits originating inside an identified input.
                hits = [hit for hit in hits if not any(_contains(f.box, hit.box) for f in fields)]
            return tuple(hits) + fields
        except Exception:
            return ()
