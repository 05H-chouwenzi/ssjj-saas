import os
from pathlib import Path
import unittest

import numpy as np
from PIL import Image, ImageDraw

from engine.controller import AdventureController
from core.model import Action, Screen
from vision.stage import REGIONS, StageObserver


class RegionOCR:
    """Injected OCR keyed by public field dimensions, no model or assets."""
    def __init__(self, fields=None, score=.99, bad_box=False):
        self.fields = fields or {}
        self.score = score
        self.bad_box = bad_box
        self.calls = []
        self.saw_private_marker = False

    def __call__(self, image):
        height, width = image.shape[:2]
        self.calls.append((width, height))
        self.saw_private_marker |= bool(np.any(np.all(image == (231, 17, 213), axis=2)))
        name = next(k for k, b in REGIONS.items()
                    if (2 * (b[2] - b[0]), 2 * (b[3] - b[1])) == (width, height))
        values = self.fields.get(name, [])
        if isinstance(values, str):
            values = [values]
        box = None if self.bad_box else [[width*.2, height*.2], [width*.8, height*.2],
                                        [width*.8, height*.8], [width*.2, height*.8]]
        return [[box, value, self.score] for value in values], None


ENTRY = {'unity': '由于Unity战斗引擎未安装或出现异常',
         'download': '立即下载', 'return': '返回游戏大厅'}


class StageObserverTests(unittest.TestCase):
    def image(self, size=(2560, 1440)):
        return Image.new('RGB', size)

    def test_entry_coordinates_all_supported_sizes_and_offsets(self):
        for size in ((2560, 1440), (2000, 1125), (2560, 1368)):
            with self.subTest(size=size):
                observer = StageObserver(RegionOCR(ENTRY))
                obs = observer.analyze(self.image(size), (-80, 25, *size))
                self.assertEqual(obs.screen, Screen.ENTRY_TRANSITION)
                self.assertTrue(obs.action_available)
                x0, y0, x1, y1 = StageObserver._box(self.image(size), 'return')
                self.assertEqual(observer.last_action_position,
                                 (-80 + round((x0 + x1) / 2),
                                  25 + round((y0 + y1) / 2)))

    def test_download_is_never_returned_as_action(self):
        fields = dict(ENTRY, **{'return': '立即下载'})
        observer = StageObserver(RegionOCR(fields))
        self.assertEqual(observer.analyze(self.image(), (0, 0, 2560, 1440)).screen,
                         Screen.UNKNOWN)
        self.assertIsNone(observer.last_action_position)

    def test_entry_needs_all_three_public_fields(self):
        for missing in ENTRY:
            fields = dict(ENTRY)
            del fields[missing]
            self.assertEqual(StageObserver(RegionOCR(fields)).analyze(self.image()).screen,
                             Screen.UNKNOWN)

    def test_missing_or_invalid_rect_disables_action(self):
        for rect in (None, (0, 0, 2000, 1125), (0, 0, 2560), (0., 0, 2560, 1440)):
            observer = StageObserver(RegionOCR(ENTRY))
            obs = observer.analyze(self.image(), rect)
            self.assertEqual(obs.screen, Screen.ENTRY_TRANSITION)
            self.assertFalse(obs.action_available)
            self.assertIsNone(observer.last_action_position)

    def test_action_coordinates_cleared_each_frame_even_invalid_input(self):
        ocr = RegionOCR(ENTRY)
        observer = StageObserver(ocr)
        observer.analyze(self.image(), (0, 0, 2560, 1440))
        self.assertIsNotNone(observer.last_action_position)
        ocr.fields = {}
        self.assertEqual(observer.analyze(self.image()).screen, Screen.UNKNOWN)
        self.assertIsNone(observer.last_action_position)
        observer.last_action_position = (1, 2)
        observer.analyze(None)
        self.assertIsNone(observer.last_action_position)

    def test_glory_masks_task_and_exit(self):
        fields = {'glory': '本局获得荣耀', 'confirm': '确定',
                  'task': '任务完成', 'exit': '退出'}
        observer = StageObserver(RegionOCR(fields))
        obs = observer.analyze(self.image(), (10, 20, 2560, 1440))
        self.assertEqual(obs.screen, Screen.CONFIRM)
        self.assertTrue(obs.action_available)
        self.assertEqual(observer.last_action_position, (1050, 622))

    def test_glory_without_confirm_still_blocks_underlying_exit(self):
        observer = StageObserver(RegionOCR({'glory': '本局获得荣耀',
                                            'task': '任务完成', 'exit': '退出'}))
        obs = observer.analyze(self.image(), (0, 0, 2560, 1440))
        self.assertEqual(obs.screen, Screen.CONFIRM)
        self.assertFalse(obs.action_available)

    def test_task_and_exact_exit_only(self):
        for text, available in [('退出', True), ('退出队伍', False), ('', False)]:
            observer = StageObserver(RegionOCR({'task': '任务完成', 'exit': text}))
            obs = observer.analyze(self.image(), (0, 0, 2560, 1440))
            self.assertEqual(obs.screen, Screen.EXIT)
            self.assertEqual(obs.action_available, available)
        self.assertEqual(StageObserver(RegionOCR({'exit': '退出'})).analyze(self.image()).screen,
                         Screen.UNKNOWN)

    def test_ambiguous_or_malformed_button_box_disables_action(self):
        for ocr in (RegionOCR(ENTRY, bad_box=True),
                    RegionOCR(dict(ENTRY, **{'return': ['返回游戏大厅', '返回游戏大厅']}))):
            observer = StageObserver(ocr)
            obs = observer.analyze(self.image(), (0, 0, 2560, 1440))
            self.assertEqual(obs.screen, Screen.ENTRY_TRANSITION)
            self.assertFalse(obs.action_available)

    def test_loading_zero_files_percent_and_bar_have_stable_fingerprint(self):
        observer = StageObserver(RegionOCR({'files': '文件个数0/73加载进度0%',
                                            'percent': '资源0%'}))
        first = observer.analyze(self.image())
        self.assertEqual(first.screen, Screen.LOADING)
        self.assertIsNotNone(first.loading_progress)
        self.assertEqual(first.loading_progress, observer.analyze(self.image()).loading_progress)
        controller = AdventureController(loading_timeout=2)
        controller.resume()
        self.assertEqual(controller.observe(first, 0).action, Action.WAIT)
        self.assertEqual(controller.observe(first, 3).action, Action.RESTART_CLIENT)
        observer.recognizer.fields['files'] = '文件个数1/73加载进度0%'
        self.assertNotEqual(first.loading_progress, observer.analyze(self.image()).loading_progress)
        observer.recognizer.fields['percent'] = '资源1%'
        before = observer.analyze(self.image())
        observer.recognizer.fields['percent'] = '资源2%'
        self.assertNotEqual(before.loading_progress, observer.analyze(self.image()).loading_progress)

    def test_lobby_bar_zero_and_changes(self):
        observer = StageObserver(RegionOCR({'lobby_loading': '正在加载资源...'}))
        image = self.image()
        first = observer.analyze(image)
        self.assertEqual(first.screen, Screen.LOADING)
        self.assertEqual(first.loading_progress, 'lobby:bar=0')
        ImageDraw.Draw(image).rectangle((740, 478, 1040, 500), fill=(220, 130, 30))
        self.assertNotEqual(first.loading_progress, observer.analyze(image).loading_progress)
        self.assertIsNone(observer.last_action_position)

    def test_battle_needs_score_monsters_minimap_and_skills(self):
        image = self.image()
        draw = ImageDraw.Draw(image)
        for name in ('minimap', 'skills'):
            x0, y0, x1, y1 = REGIONS[name]
            for y in range(y0, y1, 4):
                draw.rectangle((x0, y, x1, min(y + 1, y1)), fill=(40, 190, 240))
        fields = {'score': '当前分数', 'monsters': '剩余怪物'}
        observer = StageObserver(RegionOCR(fields))
        obs = observer.analyze(image, (0, 0, 2560, 1440))
        self.assertEqual(obs.screen, Screen.BATTLE)
        self.assertFalse(obs.action_available)
        self.assertIsNone(observer.last_action_position)
        self.assertEqual(observer.analyze(self.image()).screen, Screen.UNKNOWN)
        observer.recognizer.fields = {'score': '当前分数'}
        self.assertEqual(observer.analyze(image).screen, Screen.UNKNOWN)

    def test_no_ocr_of_full_frame_or_private_regions(self):
        image = self.image()
        # Account/chat test markers lie well outside the public OCR fields.
        ImageDraw.Draw(image).rectangle((0, 350, 300, 1000), fill=(213, 17, 231))
        ocr = RegionOCR()
        observer = StageObserver(ocr)
        self.assertEqual(observer.analyze(image).screen, Screen.UNKNOWN)
        self.assertFalse(ocr.saw_private_marker)
        self.assertTrue(all(w * h < 2560 * 1440 // 8 for w, h in ocr.calls))
        self.assertEqual(set(vars(observer)), {'recognizer', 'min_score', 'last_action_position',
                                               'last_diagnostic'})

    def test_low_confidence_and_ocr_errors_are_unknown(self):
        for score in (.89, float('nan'), float('inf')):
            self.assertEqual(StageObserver(RegionOCR(ENTRY, score=score)).analyze(self.image()).screen,
                             Screen.UNKNOWN)
        def broken(image):
            raise RuntimeError('private OCR failure')
        self.assertEqual(StageObserver(broken).analyze(self.image()).screen, Screen.UNKNOWN)

    def test_uncertain_glory_blocks_exit(self):
        class UncertainGloryOCR(RegionOCR):
            def __call__(self, image):
                rows, timing = super().__call__(image)
                for row in rows:
                    if row[1] == '本局获得荣耀':
                        row[2] = .8
                return rows, timing
        ocr = UncertainGloryOCR({'glory': '本局获得荣耀', 'task': '任务完成', 'exit': '退出'})
        observer = StageObserver(ocr)
        obs = observer.analyze(self.image(), (0, 0, 2560, 1440))
        self.assertEqual(obs.screen, Screen.UNKNOWN)
        self.assertEqual(obs.detail, 'modal_uncertain')
        self.assertEqual(observer.last_diagnostic, 'stage_modal_uncertain')
        self.assertIsNone(observer.last_action_position)

    def test_diagnostics_distinguish_errors_low_confidence_and_reset(self):
        def broken(image):
            raise RuntimeError('PRIVATE_EXCEPTION_SENTINEL')
        observer = StageObserver(broken)
        self.assertEqual(observer.analyze(self.image()).screen, Screen.UNKNOWN)
        self.assertEqual(observer.last_diagnostic, 'stage_ocr_error')
        observer.recognizer = RegionOCR(ENTRY, score=.89)
        self.assertEqual(observer.analyze(self.image()).screen, Screen.UNKNOWN)
        self.assertEqual(observer.last_diagnostic, 'stage_low_confidence')
        observer.recognizer = RegionOCR()
        observer.analyze(self.image())
        self.assertEqual(observer.last_diagnostic, 'stage_unknown')
        observer.analyze(Image.new('RGB', (800, 600)))
        self.assertEqual(observer.last_diagnostic, 'stage_unsupported_geometry')
        observer.analyze(None)
        self.assertEqual(observer.last_diagnostic, 'stage_invalid_image')
        self.assertIsNone(observer.last_action_position)

    def test_styled_task_requires_two_exact_titles_and_strict_exit(self):
        class StyledOCR(RegionOCR):
            disagree = False
            def __call__(self, image):
                height, width = image.shape[:2]
                for name, scale in (('task', 4), ('task_inner', 3)):
                    b = REGIONS[name]
                    if (width, height) == ((b[2]-b[0])*scale, (b[3]-b[1])*scale):
                        text = '狂务完成' if self.disagree and name == 'task_inner' else '任务完成'
                        return [[None, text, .86]], None
                return super().__call__(image)
        ocr = StyledOCR({'exit': '退出'})
        observer = StageObserver(ocr)
        self.assertTrue(observer.analyze(self.image(), (0, 0, 2560, 1440)).action_available)
        ocr.disagree = True
        self.assertEqual(observer.analyze(self.image()).screen, Screen.UNKNOWN)
        self.assertIsNone(observer.last_action_position)

    def test_decimal_progress_and_orange_bar_change_fingerprint(self):
        ocr = RegionOCR({'files': '文件个数0/73加载进度0%', 'percent': '资源1.1%'})
        observer = StageObserver(ocr)
        image = self.image()
        first = observer.analyze(image).loading_progress
        ocr.fields['percent'] = '资源1.2%'
        second = observer.analyze(image).loading_progress
        self.assertNotEqual(first, second)
        box = REGIONS['battle_bar']
        ImageDraw.Draw(image).rectangle((box[0], box[1], (box[0]+box[2])//2, box[3]),
                                       fill=(230, 140, 30))
        self.assertNotEqual(second, observer.analyze(image).loading_progress)

    def test_invalid_geometry_never_calls_ocr(self):
        ocr = RegionOCR(ENTRY)
        observer = StageObserver(ocr)
        for image in (None, 'filename.png', Image.new('RGB', (800, 600))):
            self.assertEqual(observer.analyze(image).screen, Screen.UNKNOWN)
        self.assertEqual(ocr.calls, [])


@unittest.skipUnless(os.environ.get('SSJJ_STAGE_REAL_OCR') == '1',
                     'opt-in local cache validation; no fixtures are copied')
class StageObserverLocalCacheTests(unittest.TestCase):
    def test_confirmed_public_screens_at_supported_sizes(self):
        root = (Path.home() / '.zcode' / 'cli' / 'image-cache'
                / 'sess_a7bc7cbc-3364-452c-b875-5eee680d4c5d')
        cases = (
            ('a27f2db69c0cc41454996c5b20b098cf', Screen.ENTRY_TRANSITION),
            ('07e8e0c78582d0386d40e4d8a06af4ef', Screen.LOADING),
            ('3f04195d1f0250bdcad91c7d33335607', Screen.CONFIRM),
            ('c3c246d574a72f30459a5bb381498885', Screen.EXIT),
            ('a9edef261f096c257f1e074f786ac536', Screen.BATTLE),
            ('d241e98dfbc904f60b5ec39294f2f2e0', Screen.LOADING),
        )
        if not all((root / f'image-{key}.png').is_file() for key, _ in cases):
            self.skipTest('original local image-cache samples unavailable')
        observer = StageObserver()
        for key, expected in cases:
            with Image.open(root / f'image-{key}.png') as source:
                for size in (source.size, (2000, 1125), (2560, 1368)):
                    with self.subTest(screen=expected.value, size=size):
                        image = source if source.size == size else source.resize(
                            size, Image.Resampling.LANCZOS)
                        obs = observer.analyze(image, (20, 30, *size))
                        self.assertEqual(obs.screen, expected)
                        actionable = expected in {Screen.ENTRY_TRANSITION, Screen.CONFIRM, Screen.EXIT}
                        self.assertEqual(obs.action_available, actionable)
                        self.assertEqual(observer.last_action_position is not None, actionable)
                        if expected == Screen.LOADING:
                            self.assertIsNotNone(obs.loading_progress)


if __name__ == '__main__':
    unittest.main()
