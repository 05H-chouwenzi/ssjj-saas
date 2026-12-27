# -*- coding: utf-8 -*-
"""Recognize the battlefield screen from the text and shapes drawn on it.

The client is resized and re-laid out between versions, so no element is
located by a fixed pixel.  Every control is found through the text that is
visible in the frame: a level label locates its map node, the ``难度选择``
label locates the difficulty beside it, and the table headers locate the room
columns.

Nothing here captures the screen or sends input; the caller supplies the
image and the screen rectangle of the capture.
"""
import json
import re
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from core.paths import ROOT as _PROJECT_ROOT
from core.model import CHAPTERS, Level, Observation, Screen
from core.parsing import parse_attempts
from vision.anchors import FrameText, Recognized, read_field


_ROOT = _PROJECT_ROOT
_TEMPLATES = _ROOT / 'templates'

# The categories the difficulty dropdown offers, in the order it lists them.
DIFFICULTY_CATEGORIES = ('挑战', '普通', '困难', '噩梦', '专家', '极速')
# The last two characters of a chapter name tell it apart from the others
# even when the recognizer loses the first one.
CHAPTER_KEYS = {'工业区': '业区', '城市突袭': '突袭', '玛雅迷踪': '迷踪',
                '沙漠奇兵': '奇兵', '地狱之城': '之城', '海岛魅影': '魅影'}
# The categories the room list may show in its difficulty column.
ROOM_DIFFICULTIES = ('专家', '普通', '困难', '噩梦', '极速', '挑战')


def load_layout():
    """Read the anchor vocabulary; a missing or damaged file falls back."""
    default = {
        'room_table': {
            'title': ['房间列表', '方间列表'],
            'scope_label': '本节',
            'columns': ['ID', '地图', '难度', '人数', '状态'],
        },
        'battle_panel': {
            'difficulty_label': '难度选择',
            'difficulty_value': r'^(专家|普通|困难|噩梦|极速|挑战)([1-7]|\.|$).*',
            'attempts_label': '挑战次数',
            'attempts_pattern': r'(.{0,2}战)次数[:：]([0-9]{1,3})',
            'attempts_value': r'^[0-9]{1,3}$',
            'requirements_label': '挑战要求',
            'prerequisite_label': '前置关卡',
            'current_level_value': r'^章节[0-9]+关卡[0-9]+',
        },
        'difficulty_menu': {'options': list(DIFFICULTY_CATEGORIES), 'label': '专家'},
        'map': {
            'level_pattern': '^(工业区|城市突袭|玛雅迷踪|沙漠奇兵|地狱之城|海岛魅影)'
                             '(0[1-9]|1[0-2])$',
        },
        'loading': {'label': '正在加载资源'},
    }
    try:
        with open(_ROOT / 'config' / 'ui_layout.json', encoding='utf-8') as handle:
            loaded = json.load(handle)
    except (OSError, ValueError):
        return default
    if not isinstance(loaded, dict):
        return default
    for section, values in default.items():
        if isinstance(loaded.get(section), dict):
            values.update(loaded[section])
    return default


def _level(value):
    """Parse a chapter level label such as ``工业区03``."""
    text = re.sub(r'\s+', '', value)
    for index, (name, limit) in enumerate(CHAPTERS):
        match = re.fullmatch(re.escape(name) + r'(0[1-9]|1[0-2])', text)
        if match:
            number = int(match.group(1))
            return Level(index, number) if number <= limit else None
    return None


def _valid_rect(rect, image):
    if (not isinstance(rect, (tuple, list)) or len(rect) != 4
            or any(type(value) is not int for value in rect)):
        return None
    if rect[2] <= 0 or rect[3] <= 0:
        return None
    if tuple(rect[2:]) != image.size:
        return None
    return tuple(rect)


def _to_screen(point, rect):
    if rect is None or point is None:
        return None
    return (rect[0] + int(point[0]), rect[1] + int(point[1]))


def _match_template(gray, template, scales=(0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25)):
    """Best normalized-correlation hit of a template, as (score, x, y)."""
    best = (0.0, None)
    for scale in scales:
        width = max(3, round(template.shape[1] * scale))
        height = max(3, round(template.shape[0] * scale))
        if width > gray.shape[1] or height > gray.shape[0]:
            continue
        candidate = cv2.resize(template, (width, height),
                               interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        try:
            result = cv2.matchTemplate(gray, candidate, cv2.TM_CCOEFF_NORMED)
        except cv2.error:
            continue
        _, score, _, location = cv2.minMaxLoc(result)
        if score > best[0]:
            best = (float(score), (int(location[0]), int(location[1])))
    return best


def _load_template(name):
    try:
        with Image.open(_TEMPLATES / name) as handle:
            return np.asarray(handle.convert('L'))
    except (OSError, ValueError):
        return None


class MapObserver:
    """Read the battlefield screen of one captured frame.

    recognizer accepts a BGR ndarray and returns RapidOCR's (rows, timing).
    Injection needs no OCR model.  ``last_action_position`` is reset on every
    analyze and is only set when a target was positively located.
    """

    def __init__(self, recognizer=None, layout=None):
        if recognizer is None:
            from rapidocr_onnxruntime import RapidOCR
            recognizer = RapidOCR()
        self.recognizer = recognizer
        self.layout = layout or load_layout()
        self.last_action_position = None
        self.expert_control_position = None
        self.last_diagnostic = None
        self.frame_text = None
        self._image = None
        self._rect = None
        # The text of the frame that was read last, kept so that a second
        # question about the same picture does not read it again.
        self._cached_frame = None
        self._cached_image = None

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _battle(frame):
        """The combat screen, which only carries a wait-only meaning.

        The score label and the round counter are printed only while a round
        is running, so both together identify the screen without guessing.
        """
        if frame.find('当前分数') is None:
            return False
        return (frame.find('剩余怪物') is not None
                or frame.find('回合') is not None
                or frame.find('当前出现概率') is not None)

    def _levels(self, frame):
        """Every visible level label, as (Recognized, Level) pairs."""
        pattern = self.layout['map']['level_pattern']
        found = []
        for hit in frame.match_all(pattern, min_score=0.5):
            level = _level(hit.text)
            if level is not None:
                found.append((hit, level))
        return found

    @staticmethod
    def _difficulty_value(frame, label_hit, pattern, above=False):
        """The value written beside a label, or in the row above it.

        The difficulty value sits next to its own label, but that label can be
        covered by an annotation or a highlight and then not be read at all.
        The requirements label below the value row is plain text, so the row
        above that one is used as a second chance.
        """
        candidates = [hit for hit in frame.hits
                      if hit is not label_hit
                      and re.fullmatch(pattern, re.sub(r'\s+', '', hit.text))]
        if not candidates:
            return None
        if above:
            band = [hit for hit in candidates
                    if label_hit.box[1] - label_hit.height <= hit.box[3] <= label_hit.box[1]
                    and hit.box[1] >= label_hit.box[1] - label_hit.height * 2
                    and hit.box[0] >= label_hit.box[2] - 4]
        else:
            band = [hit for hit in candidates
                    if hit.box[0] >= label_hit.box[2] - 4
                    and abs(hit.mid_y - label_hit.mid_y) <= label_hit.height]
        return min(band, key=lambda hit: hit.box[0]) if band else None

    def _difficulty(self, frame):
        """The difficulty category the client shows, its label and its value."""
        panel = self.layout['battle_panel']
        label = frame.find(panel['difficulty_label'])
        if label is not None:
            value = self._difficulty_value(frame, label, panel['difficulty_value'])
            if value is not None:
                category = self._category(value)
                if category is not None:
                    return category, label, value
        anchor = frame.find(panel['requirements_label'])
        if anchor is not None:
            value = self._difficulty_value(frame, anchor, panel['difficulty_value'],
                                           above=True)
            if value is not None:
                category = self._category(value)
                if category is not None:
                    return category, label, value
        return None, label, None

    @staticmethod
    def _category(value):
        """The category a value box shows, or None when it shows something else."""
        text = re.sub(r'\s+', '', value.text)
        for category in ROOM_DIFFICULTIES:
            if text.startswith(category):
                return category
        return None

    def _attempts(self, frame):
        """The remaining challenge count, when the client prints it."""
        panel = self.layout['battle_panel']
        for hit in frame.match_all(panel['attempts_pattern'], min_score=0.5):
            count = parse_attempts(hit.text)
            if count is not None:
                return count
        label = frame.find(panel['attempts_label'])
        if label is None:
            return None
        value = self._difficulty_value(frame, label, panel['attempts_value'])
        if value is None:
            return None
        digits = re.fullmatch(r'(\d{1,3})', re.sub(r'\s+', '', value.text))
        return int(digits.group(1)) if digits else None

    def _room_panel(self, frame):
        """The table header of an open room list, or None."""
        table = self.layout['room_table']
        headers = []
        for name in table['columns']:
            found = frame.find(name)
            if found is None:
                return None
            headers.append(found)
        centers = [(hit.box[0] + hit.box[2]) / 2.0 for hit in headers]
        if any(centers[i + 1] - centers[i] <= 0 for i in range(len(centers) - 1)):
            return None
        title = frame.find(table['title'][0]) or frame.find(table['title'][1])
        return headers, title

    def _menu_point(self, frame):
        """The expert option of an expanded difficulty menu, or None.

        The closed dropdown shows only the current category next to its
        label; the open one lists every category in a column underneath that
        box.  Only the entries below the label therefore belong to the menu.
        """
        options = self.layout['difficulty_menu']['options']
        label = frame.find(self.layout['battle_panel']['difficulty_label'])
        if label is None:
            return None
        below = [hit for hit in frame.hits if hit.box[1] > label.box[3]]
        found = []
        for name in options:
            # A menu entry is the category itself; at most two neighbouring
            # characters of the background may be merged into it.
            matches = [hit for hit in below
                       if re.fullmatch('.{0,2}' + re.escape(name), re.sub(r'\s+', '', hit.text))]
            if not matches:
                return None
            found.append(min(matches, key=lambda hit: hit.box[1]))
        found.sort(key=lambda hit: hit.box[1])
        for first, second in zip(found, found[1:]):
            # Neighbouring entries of one list may touch but must not overlap.
            if second.box[1] < first.box[3] - first.height * 0.35:
                return None
        wanted = self.layout['difficulty_menu']['label']
        for hit in found:
            if wanted in re.sub(r'\s+', '', hit.text):
                return ((hit.box[0] + hit.box[2]) / 2.0, (hit.box[1] + hit.box[3]) / 2.0)
        return None

    def _panel_open(self, frame):
        """True when the room list panel is open rather than only its button.

        The open panel shows its title next to the scope selector, while the
        closed state only shows the button that opens it.
        """
        table = self.layout['room_table']
        scope = frame.find(table['scope_label'])
        if scope is None:
            return False
        title = frame.find(table['title'][0]) or frame.find(table['title'][1])
        if title is None:
            return False
        return abs(title.mid_y - scope.mid_y) <= max(title.height, scope.height)

    def _room_list_button(self, frame):
        """The button that opens the room list, which is not the panel title."""
        table = self.layout['room_table']
        titles = [frame.find(name) for name in table['title']]
        scope = frame.find(table['scope_label'])
        candidates = frame.find_all(table['title'][0])
        if not candidates:
            return None
        for hit in candidates:
            if scope is not None and abs(hit.mid_y - scope.mid_y) <= scope.height:
                continue
            if any(other is not None and other is not hit
                   and abs(other.mid_y - hit.mid_y) <= other.height
                   for other in titles):
                continue
            return ((hit.box[0] + hit.box[2]) / 2.0, (hit.box[1] + hit.box[3]) / 2.0)
        return None

    def _close_button(self, image, frame, headers):
        """The close control of an open room panel."""
        template = _load_template('panel_close.png')
        if template is None:
            return None
        right = max(hit.box[2] for hit in headers)
        title = frame.find(self.layout['room_table']['title'][0])
        top = min(hit.box[1] for hit in headers)
        if title is not None:
            top = min(top, title.box[1])
        gray = np.asarray(image.convert('L'))
        region = gray[max(0, top - 40):min(gray.shape[0], top + 60),
                      min(right, gray.shape[1] - 1):]
        if region.size == 0:
            return None
        score, location = _match_template(region, template)
        if score < 0.55 or location is None:
            return None
        return (min(right, gray.shape[1] - 1) + location[0] + template.shape[1] // 2,
                max(0, top - 40) + location[1] + template.shape[0] // 2)

    # -- public ----------------------------------------------------------

    def analyze(self, image, rect=None, frame=None):
        """Recognize one frame; coordinates are absolute screen pixels.

        ``frame`` may carry the text of the same image so the frame is not
        read twice.
        """
        self.last_action_position = None
        self.expert_control_position = None
        self.frame_text = None
        self._image = image
        self._rect = None
        if not isinstance(image, Image.Image):
            return Observation(Screen.UNKNOWN)
        valid_rect = _valid_rect(rect, image)
        if frame is None:
            frame = self._detect(image)
        self.frame_text = frame
        self._rect = valid_rect

        focus = self._focus_overlay(image, valid_rect)
        if focus is not None:
            self.last_action_position = focus
            return Observation(Screen.FOCUS_REQUIRED, action_available=True)

        if self._battle(frame):
            # The combat screen is a wait-only state; no input is offered.
            return Observation(Screen.BATTLE)

        loading = frame.find(self.layout['loading']['label'])
        if loading is not None:
            return Observation(Screen.LOADING, loading_progress=self._loading_progress(image))

        levels = self._levels(frame)
        chapter = levels[0][1].chapter if levels else None
        page = self._page(levels)

        difficulty, difficulty_label, difficulty_value = self._difficulty(frame)
        attempts = self._attempts(frame)
        if difficulty is not None and attempts is None:
            attempts = None

        menu = self._menu_point(frame)
        if menu is not None:
            point = _to_screen(menu, valid_rect)
            if point is not None:
                self.last_action_position = point
            return Observation(Screen.DIFFICULTY_MENU, chapter=chapter, page=page,
                               selected_level=self._selected_level(image, frame, levels),
                               expert_selected=None, action_available=point is not None)

        panel = self._room_panel(frame)
        if panel is not None:
            headers, title = panel
            close = self._close_button(image, frame, headers)
            point = _to_screen(close, valid_rect)
            if point is not None:
                self.last_action_position = point
            return Observation(Screen.ROOMS, chapter=chapter, page=page,
                               selected_level=self._selected_level(image, frame, levels),
                               expert_selected=(True if difficulty == '专家'
                                                else False if difficulty else None),
                               attempts=attempts,
                               action_available=point is not None,
                               room_panel_open=True)

        button = self._room_list_button(frame)
        control = self._difficulty_control(difficulty_value, difficulty)
        point = _to_screen(button, valid_rect)
        if point is not None:
            self.last_action_position = point
        if valid_rect is not None and control is not None:
            self.expert_control_position = _to_screen(control, valid_rect)
        if levels or difficulty is not None or attempts is not None:
            return Observation(Screen.MAP, chapter=chapter, page=page,
                               selected_level=self._selected_level(image, frame, levels),
                               expert_selected=(True if difficulty == '专家'
                                                else False if difficulty else None),
                               attempts=attempts,
                               expert_control_available=self.expert_control_position is not None,
                               action_available=point is not None,
                               room_panel_open=self._panel_open(frame))
        return Observation(Screen.UNKNOWN)

    @staticmethod
    def _page(levels):
        """The map page, from the lowest visible level number."""
        if not levels:
            return None
        lowest = min(level.number for _, level in levels)
        return 2 if lowest >= 7 else 1

    @staticmethod
    def _difficulty_control(value, category):
        """The click point of the value box that opens the difficulty list.

        The box may be read together with the box next to it, so the point is
        taken from the first characters, which belong to the category itself.
        """
        if value is None or category is None:
            return None
        compact = re.sub(r'\s+', '', value.text)
        width = value.box[2] - value.box[0]
        middle = (value.box[1] + value.box[3]) / 2.0
        if compact == category:
            return (value.box[0] + width / 2.0, middle)
        step = width / max(len(compact), 1)
        return (value.box[0] + step * len(category) / 2.0, middle)

    def _selected_level(self, image, frame, levels):
        """The level whose node is lit, when exactly one node is lit."""
        if not levels:
            return None
        lit = []
        for hit, level in levels:
            icon = self._node_icon(image, hit.box)
            if icon is None:
                continue
            if self._icon_is_lit(image, icon):
                lit.append(level)
        return lit[0] if len(lit) == 1 else None

    @staticmethod
    def _node_icon(image, label_box):
        """The blue node badge immediately left of a level label."""
        rgb = np.asarray(image.convert('RGB')).astype(np.int16)
        height, width = rgb.shape[:2]
        left = max(0, label_box[0] - 150)
        top = max(0, label_box[1] - 55)
        right = min(width, label_box[0] + 8)
        bottom = min(height, label_box[3] + 55)
        if right <= left or bottom <= top:
            return None
        crop = rgb[top:bottom, left:right]
        red, green, blue = crop[:, :, 0], crop[:, :, 1], crop[:, :, 2]
        mask = ((blue > 150) & (green > 120) & (blue * 5 > red * 6)).astype(np.uint8)
        mask = cv2.erode(mask, np.ones((2, 2), dtype=np.uint8))
        count, _, stats, centers = cv2.connectedComponentsWithStats(mask, 8)
        best = None
        for index in range(1, count):
            x, y, w, h, area = stats[index]
            if area < 40 or w > 90 or h > 90:
                continue
            center = centers[index]
            distance = label_box[0] - (left + center[0])
            if distance < 4:
                continue
            if best is None or distance < best[0]:
                best = (distance, (left + center[0], top + center[1]))
        return best[1] if best else None

    @staticmethod
    def _icon_is_lit(image, icon):
        """A lit node has a bright halo around its badge."""
        rgb = np.asarray(image.convert('RGB')).astype(np.int16)
        height, width = rgb.shape[:2]
        x = int(icon[0])
        y = int(icon[1])
        patch = rgb[max(0, y - 45):min(height, y + 45), max(0, x - 45):min(width, x + 45)]
        if patch.size == 0:
            return False
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        lit = (blue > 175) & (green > 145) & (blue * 5 > red * 6)
        return int(lit.sum()) >= 260

    def _focus_overlay(self, image, rect):
        """The focus prompt drawn over the map, when it is shown."""
        template = _load_template('overlay_focus.png')
        if template is None:
            return None
        gray = np.asarray(image.convert('L'))
        score, location = _match_template(gray, template)
        if score < 0.72 or location is None:
            return None
        point = (location[0] + template.shape[1] // 2, location[1] + template.shape[0] // 2)
        return _to_screen(point, rect)

    @staticmethod
    def _loading_progress(image):
        """A coarse fingerprint of the loading bar."""
        rgb = np.asarray(image.convert('RGB')).astype(np.int16)
        red, green, blue = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        bright = (red > 150) & (green > 150) & (blue > 150)
        rows = np.where(bright.sum(axis=1) > 100)[0]
        if rows.size == 0:
            return None
        return str(int(rows.size))

    def _detect(self, image):
        """The text of a frame, read once and kept for the same picture."""
        if self._cached_frame is not None and self._cached_image is image:
            return self._cached_frame
        frame = FrameText.detect(image, self.recognizer)
        self._cached_frame = frame
        self._cached_image = image
        return frame

    def locate_level(self, image, rect, target, frame=None):
        """Locate the node badge of one level so it can be selected."""
        if not isinstance(target, Level):
            return None
        if frame is None:
            frame = self._detect(image)
        for hit in self._level_labels(frame, target, image):
            icon = self._node_icon(image, hit.box)
            if icon is None:
                continue
            return _to_screen(icon, _valid_rect(rect, image))
        return None

    def _level_labels(self, frame, target, image):
        """The label runs of one level, cut labels included.

        A label whose number is cut off by a panel is read again from the
        pixels with recognition-only OCR, which sees the remaining half of
        the digit.
        """
        key = CHAPTER_KEYS.get(CHAPTERS[target.chapter][0], CHAPTERS[target.chapter][0])
        number = '%02d' % target.number
        complete = frame.match_all(r'.{0,2}' + re.escape(key) + r'(0[1-9]|1[0-2])',
                                  min_score=0.4)
        for hit in complete:
            if self._label_matches(hit.text, key, number):
                return [hit]
        # The number is incomplete; read the label again from the pixels.
        cut = frame.match_all(r'.{0,2}' + re.escape(key) + r'0', min_score=0.4)
        for hit in cut:
            text = self._read_cut_label(image, hit)
            if text is not None and self._label_matches(text, key, number):
                return [hit]
        return []

    @staticmethod
    def _label_matches(text, key, number):
        """Whether a label names the wanted level of the wanted chapter."""
        compact = re.sub(r'\s+', '', text)
        return compact.endswith(number) and key in compact

    def _read_cut_label(self, image, hit):
        """Read a label whose last character is covered by a panel."""
        # The crop stays inside the picture; a padded black border would
        # only confuse the recognizer.
        box = (max(0, hit.box[0] - 5), max(0, hit.box[1] - 5),
               min(image.width, hit.box[2] + 22), min(image.height, hit.box[3] + 6))
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            return None
        crop = image.crop(box)
        enlarged = crop.resize((crop.width * 4, crop.height * 4),
                               Image.Resampling.LANCZOS)
        for variant in (enlarged, enlarged.convert('L').convert('RGB')):
            try:
                result, _ = self.recognizer(np.asarray(variant)[:, :, ::-1].copy(),
                                            use_det=False, use_cls=False)
            except Exception:
                continue
            if not (isinstance(result, (list, tuple)) and len(result) == 1):
                continue
            text, score = result[0]
            if (not isinstance(text, str) or not isinstance(score, (int, float))
                    or not np.isfinite(score) or float(score) < 0.6):
                continue
            return re.sub(r'\s+', '', text)
        return None

    def locate_page_arrow(self, image, rect, direction, frame=None):
        """Locate the map arrow that turns the page."""
        if direction not in (-1, 1):
            return None
        name = 'map_arrow_left.png' if direction < 0 else 'map_arrow_right.png'
        template = _load_template(name)
        if template is None:
            return None
        gray = np.asarray(image.convert('L'))
        score, location = _match_template(gray, template)
        if score < 0.60 or location is None:
            return None
        point = (location[0] + template.shape[1] // 2, location[1] + template.shape[0] // 2)
        return _to_screen(point, _valid_rect(rect, image))

    def battle_state(self, image):
        """Recognize only the fixed score label plus the central red reticle."""
        gray = np.asarray(image.convert('L'))
        frame = FrameText.detect(image, self.recognizer)
        if frame.find('当前分数') is None:
            return False
        rgb = np.asarray(image.convert('RGB')).astype(np.int16)
        height, width = rgb.shape[:2]
        patch = rgb[int(height * 0.42):int(height * 0.47), int(width * 0.32):int(width * 0.38)]
        if patch.size == 0:
            return False
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        mask = (red > 120) & (red * 10 > green * 13) & (red * 10 > blue * 13)
        return 6 <= int(mask.sum()) <= 220
