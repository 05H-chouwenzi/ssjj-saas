"""Read-only local recognition of public stage UI.

Only the named, small UI regions below reach RapidOCR. No screenshots, OCR
strings, player names, chat, or accounts are retained or logged. Coordinates are
screen coordinates only when rect=(left, top, width, height) matches the image.
"""
import re

import numpy as np
from PIL import Image

from core.model import Observation, Screen


REFERENCE = (2560, 1440)
SUPPORTED = {(2560, 1440), (2000, 1125), (2560, 1368)}
# Public fields only; never scan the chat, account panel, or result player list.
REGIONS = {
    'glory': (875, 300, 1220, 365),
    'confirm': (950, 565, 1130, 640),
    'task': (920, 45, 1160, 125),
    'task_inner': (930, 55, 1145, 118),
    'exit': (940, 845, 1100, 915),
    'unity': (620, 485, 1160, 535),
    'download': (780, 560, 1000, 620),
    'return': (1200, 650, 1400, 710),
    'lobby_loading': (955, 520, 1140, 565),
    'lobby_bar': (740, 475, 1345, 508),
    'files': (330, 1095, 840, 1155),
    'load_percent': (720, 1095, 850, 1155),
    'percent': (1150, 1095, 1410, 1155),
    'battle_bar': (420, 1268, 2345, 1286),
    'score': (1010, 10, 1150, 65),
    'monsters': (1310, 10, 1470, 65),
    'minimap': (35, 55, 260, 270),
    'skills': (710, 1290, 1240, 1410),
}


def _compact(text):
    return re.sub(r'\s+', '', text).replace('％', '%')


class StageObserver:
    """analyze(PIL.Image, rect=None) -> adventure.Observation.

    recognizer accepts a BGR ndarray and returns RapidOCR's (rows, timing),
    rows being [quadrilateral, text, confidence]. Injection needs no OCR model.
    last_action_position is reset on EVERY analyze; it never targets download.
    """

    def __init__(self, recognizer=None, min_score=0.90):
        if not 0.90 <= min_score <= 1:
            raise ValueError('confidence threshold must be at least 0.90')
        if recognizer is None:
            from rapidocr_onnxruntime import RapidOCR
            recognizer = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
        self.recognizer = recognizer
        self.min_score = min_score
        self.last_action_position = None
        self.last_diagnostic = 'stage_not_run'

    @staticmethod
    def _box(image, name):
        x0, y0, x1, y1 = REGIONS[name]
        return (round(x0 * image.width / 2560), round(y0 * image.height / 1440),
                round(x1 * image.width / 2560), round(y1 * image.height / 1440))

    def _read(self, image, name, *, gray=False, scale=2, min_score=None):
        box = self._box(image, name)
        crop = image.crop(box).convert('RGB')
        if gray:
            crop = crop.convert('L').convert('RGB')
        # Upscale only this public field, with a fixed reference crop size.
        ref = REGIONS[name]
        size = ((ref[2] - ref[0]) * scale, (ref[3] - ref[1]) * scale)
        threshold = self.min_score if min_score is None else min_score
        crop = crop.resize(size, Image.Resampling.LANCZOS)
        try:
            rows, _ = self.recognizer(np.asarray(crop)[:, :, ::-1].copy())
            hits = []
            for row in rows or []:
                if not isinstance(row, (list, tuple)) or len(row) < 3:
                    continue
                points, text, score = row[:3]
                if (not isinstance(text, str) or not isinstance(score, (float, int))
                        or not np.isfinite(score)):
                    continue
                if score < threshold:
                    if self.last_diagnostic != 'stage_ocr_error':
                        self.last_diagnostic = 'stage_low_confidence'
                    if name == 'glory' and score >= .5 and '本局获得荣耀' in _compact(text):
                        hits.append(('_possible_glory', None))
                    continue
                # Text can establish state without a box, but cannot enable input.
                point = None
                try:
                    pts = np.asarray(points, dtype=float)
                    if (pts.shape == (4, 2) and np.isfinite(pts).all()
                            and (pts[:, 0] >= 0).all() and (pts[:, 0] <= size[0]).all()
                            and (pts[:, 1] >= 0).all() and (pts[:, 1] <= size[1]).all()
                            and np.ptp(pts[:, 0]) > 0 and np.ptp(pts[:, 1]) > 0):
                        point = (box[0] + pts[:, 0].mean() / size[0] * (box[2] - box[0]),
                                 box[1] + pts[:, 1].mean() / size[1] * (box[3] - box[1]))
                except (ValueError, TypeError):
                    pass
                hits.append((_compact(text), point))
            return hits
        except Exception:
            # Never include OCR content in errors or logs.
            self.last_diagnostic = 'stage_ocr_error'
            return []

    @staticmethod
    def _has(hits, text):
        return any(text in value for value, _ in hits)

    def _action(self, screen, hits, label, image, rect):
        matches = [point for text, point in hits if text == label]
        valid_rect = (isinstance(rect, (tuple, list)) and len(rect) == 4
                      and all(type(v) is int for v in rect)
                      and tuple(rect[2:]) == image.size)
        if valid_rect and len(matches) == 1 and matches[0] is not None:
            x, y = matches[0]
            self.last_action_position = (rect[0] + round(x), rect[1] + round(y))
        return Observation(screen, action_available=self.last_action_position is not None)

    def _bar(self, image, name):
        rgb = np.asarray(image.crop(self._box(image, name)).convert('RGB')).astype(np.int16)
        red, green, blue = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        orange = (red > 90) & (green > 40) & (red > green * 1.15) & (green > blue * 1.2)
        columns = orange.sum(axis=0) >= max(2, round(rgb.shape[0] * .15))
        # Quantized fill, independent of window resolution and background animation.
        return round(int(columns.sum()) / len(columns) * 100)

    def _hud_patch(self, image, name):
        rgb = np.asarray(image.crop(self._box(image, name)).convert('RGB'))
        # Require a structured, multicolour minimap AND a separate skills panel.
        # Neither patch is passed to OCR (map labels and player data stay private).
        gray = rgb.astype(float).mean(axis=2)
        edges = (np.abs(np.diff(gray, axis=0)) > 25).mean()
        colour = (rgb.max(axis=2).astype(int) - rgb.min(axis=2).astype(int) > 35).mean()
        return edges > .025 and colour > .03

    def analyze(self, image, rect=None):
        """Return only fixed diagnostic codes; never retain OCR or exception text."""
        self.last_action_position = None
        self.last_diagnostic = 'stage_unknown'
        try:
            obs = self._analyze(image, rect)
            if obs.detail == 'modal_uncertain':
                self.last_diagnostic = 'stage_modal_uncertain'
            elif obs.screen is not Screen.UNKNOWN:
                self.last_diagnostic = 'stage_recognized'
                if obs.screen in (Screen.CONFIRM, Screen.EXIT, Screen.ENTRY_TRANSITION) and not obs.action_available:
                    self.last_diagnostic = 'stage_action_unavailable'
            return obs
        except Exception:
            self.last_action_position = None
            self.last_diagnostic = 'stage_error'
            return Observation(Screen.UNKNOWN)

    def _analyze(self, image, rect=None):
        if not isinstance(image, Image.Image):
            self.last_diagnostic = 'stage_invalid_image'
            return Observation(Screen.UNKNOWN)
        if not any(abs(image.width - w) <= 3 and abs(image.height - h) <= 3
                   for w, h in SUPPORTED):
            self.last_diagnostic = 'stage_unsupported_geometry'
            return Observation(Screen.UNKNOWN)

        glory = self._read(image, 'glory')
        if self._has(glory, '本局获得荣耀'):
            # Even without a readable confirm button, block the underlying exit.
            return self._action(Screen.CONFIRM, self._read(image, 'confirm'),
                                '确定', image, rect)

        if self._has(glory, '_possible_glory'):
            return Observation(Screen.UNKNOWN, detail='modal_uncertain')

        task = self._read(image, 'task')
        task_found = self._has(task, '任务完成')
        exit_hits = None
        if not task_found:
            exit_hits = self._read(image, 'exit')
            if any(text == '退出' for text, _ in exit_hits):
                # Gold artwork changes OCR segmentation when scaled. Require two
                # exact grayscale readings; never accept a misspelling alias.
                # The lower title threshold NEVER applies to the exit button.
                threshold = max(.85, self.min_score - .05)
                confirmations = 0
                variants = (('task', 4), ('task_inner', 3), ('task', 3),
                            ('task_inner', 2), ('task', 2), ('task_inner', 4))
                for name, scale in variants:
                    hits = self._read(image, name, gray=True, scale=scale, min_score=threshold)
                    confirmations += self._has(hits, '任务完成')
                    if confirmations == 2:
                        task_found = True
                        break
        if task_found:
            if exit_hits is None:
                exit_hits = self._read(image, 'exit')
            return self._action(Screen.EXIT, exit_hits, '退出', image, rect)

        unity = self._read(image, 'unity')
        if any('unity' in text.lower() or '生死狙击' in text for text, _ in unity):
            download = self._read(image, 'download')
            back = self._read(image, 'return')
            if self._has(download, '立即下载') and self._has(back, '返回游戏大厅'):
                return self._action(Screen.ENTRY_TRANSITION, back, '返回游戏大厅', image, rect)

        lobby = self._read(image, 'lobby_loading')
        if self._has(lobby, '正在加载资源'):
            return Observation(Screen.LOADING,
                               loading_progress=f'lobby:bar={self._bar(image, "lobby_bar")}')

        score = self._read(image, 'score')
        monsters = self._read(image, 'monsters')
        if (self._has(score, '当前分数') and self._has(monsters, '剩余怪物')
                and self._hud_patch(image, 'minimap') and self._hud_patch(image, 'skills')):
            return Observation(Screen.BATTLE)

        files = self._read(image, 'files')
        percent = self._read(image, 'percent')
        load_percent = self._read(image, 'load_percent')
        # Persist only parsed public numbers, never arbitrary OCR/path text.
        counts = []
        percentages = []
        loading_label = False
        for text, _ in files + load_percent + percent:
            loading_label |= any(word in text for word in ('文件', '加载进度', '加载资源', '资源加载'))
            counts.extend(re.findall(r'(?<!\d)(\d+)\s*[/／]\s*(\d+)(?!\d)', text))
            percentages.extend(re.findall(r'(?<![\d.])((?:100|\d{1,2})(?:\.\d+)?)%', text))
            counts.extend((n, '') for n in re.findall(r'(\d+)(?:个文件|个资源)', text))
        if loading_label and (counts or percentages):
            fingerprint = 'battle:files=' + ','.join('/'.join(c) for c in counts)
            fingerprint += ';percent=' + ','.join(percentages)
            fingerprint += f';bar={self._bar(image, "battle_bar")}'
            return Observation(Screen.LOADING, loading_progress=fingerprint)

        return Observation(Screen.UNKNOWN)
