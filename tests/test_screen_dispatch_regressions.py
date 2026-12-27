"""Offline dispatch regressions: synthetic frames and injected observers only."""
import unittest
from unittest.mock import patch

from PIL import Image

from core.model import Action, Level, Observation, Screen
from vision.dispatcher import ScreenDispatcher
from vision.stage import REGIONS, StageObserver


class FakeObserver:
    def __init__(self, screen=Screen.UNKNOWN, *, error=False):
        self.screen = screen
        self.error = error
        self.calls = 0
        self.last_action_position = (120, 140)
        self.recognizer = lambda image, **kwargs: ([], None)

    def analyze(self, image, rect=None, frame=None):
        self.calls += 1
        if self.error:
            raise RuntimeError('PRIVATE_EXCEPTION_SENTINEL')
        return Observation(self.screen, action_available=self.screen in (Screen.MAP, Screen.EXIT),
                           chapter=0, page=1, selected_level=Level(0, 1))

    def battle_state(self, image):
        return False


class GloryOCR:
    possible = True

    def __call__(self, image):
        box = REGIONS['glory']
        if self.possible and image.shape[:2] == (2 * (box[3] - box[1]), 2 * (box[2] - box[0])):
            return [[None, '本局获得荣耀', .8]], None
        return [], None


class DispatcherRegressionTests(unittest.TestCase):
    def dispatcher(self, map_observer=None, stage=None, visual=None):
        dispatcher = ScreenDispatcher(
            map_observer=map_observer if map_observer is not None else FakeObserver(),
            stage_observer=stage if stage is not None else FakeObserver(),
            visual_adapter=visual if visual is not None else FakeObserver())
        dispatcher._recognize_login = lambda *args: (Observation(Screen.UNKNOWN), None)
        return dispatcher

    def analyze(self, dispatcher, size=(2560, 1368), rect=True):
            return dispatcher.analyze(Image.new('RGB', size), (0, 0, *size) if rect else None)

    def test_1920_map_is_analyzed_and_action_kept(self):
        map_observer = FakeObserver(Screen.MAP)
        dispatcher = self.dispatcher(map_observer)
        obs = self.analyze(dispatcher, (1920, 1080))
        self.assertEqual(map_observer.calls, 1)
        self.assertEqual(obs.screen, Screen.MAP)
        self.assertEqual(dispatcher.position_for(Action.OPEN_ROOMS),
                         ((120, 140), 'vision.battle.MapObserver'))

    def test_stage_exception_preserves_map_and_reports_safe_reason(self):
        map_observer = FakeObserver(Screen.MAP)
        dispatcher = self.dispatcher(map_observer, FakeObserver(error=True))
        obs = self.analyze(dispatcher)
        self.assertEqual(obs.screen, Screen.MAP)
        self.assertTrue(obs.action_available)
        self.assertIn('stage_error', dispatcher.last_diagnostic)
        self.assertEqual(map_observer.last_diagnostic, 'map_recognized')
        self.assertNotIn('PRIVATE_EXCEPTION_SENTINEL', dispatcher.last_diagnostic)

    def test_stage_initialization_failure_preserves_map(self):
        dispatcher = self.dispatcher(FakeObserver(Screen.MAP))
        dispatcher.stage_observer = None
        with patch('vision.stage.StageObserver', side_effect=RuntimeError('PRIVATE_EXCEPTION_SENTINEL')):
            obs = self.analyze(dispatcher)
        self.assertEqual(obs.screen, Screen.MAP)
        self.assertIn('stage_error', dispatcher.last_diagnostic)

    def test_possible_glory_blocks_exit_fallback_at_both_sizes(self):
        for size in ((1920, 1080), (2560, 1368)):
            with self.subTest(size=size):
                visual = FakeObserver(Screen.EXIT)
                stage = FakeObserver()
                stage.analyze = lambda *args: Observation(Screen.UNKNOWN, detail='modal_uncertain')
                dispatcher = self.dispatcher(stage=stage, visual=visual)
                obs = self.analyze(dispatcher, size)
                self.assertEqual(obs.screen, Screen.UNKNOWN)
                self.assertEqual(obs.detail, 'modal_uncertain')
                self.assertFalse(obs.action_available)
                self.assertIsNone(dispatcher.position_for(Action.EXIT))
                self.assertEqual(visual.calls, 0)
                self.assertIn('modal_uncertain', dispatcher.last_diagnostic)

    def test_actual_stage_possible_glory_blocks_fallback_and_resets(self):
        ocr = GloryOCR()
        visual = FakeObserver(Screen.EXIT)
        stage = StageObserver(ocr)
        dispatcher = self.dispatcher(stage=stage, visual=visual)
        obs = self.analyze(dispatcher)
        self.assertEqual(obs.detail, 'modal_uncertain')
        self.assertEqual(stage.last_diagnostic, 'stage_modal_uncertain')
        self.assertEqual(visual.calls, 0)
        ocr.possible = False
        obs = self.analyze(dispatcher)
        self.assertEqual(obs.screen, Screen.EXIT)
        self.assertTrue(obs.action_available)
        self.assertNotIn('modal_uncertain', dispatcher.last_diagnostic)
        self.assertNotIn('modal_uncertain', stage.last_diagnostic)

    def test_unknown_reports_each_failed_observer_without_private_text(self):
        map_observer = FakeObserver(error=True)
        stage = FakeObserver(error=True)
        dispatcher = self.dispatcher(map_observer, stage)
        obs = self.analyze(dispatcher)
        self.assertEqual(obs.screen, Screen.UNKNOWN)
        self.assertIn('map_error', dispatcher.last_diagnostic)
        self.assertIn('stage_error', dispatcher.last_diagnostic)
        self.assertIn('dispatch_unknown', dispatcher.last_diagnostic)
        self.assertEqual(map_observer.last_diagnostic, 'map_error')
        self.assertEqual(stage.last_diagnostic, 'stage_error')
        self.assertNotIn('PRIVATE_EXCEPTION_SENTINEL', dispatcher.last_diagnostic)

    def test_1920_settlement_still_works_if_map_is_unknown(self):
        dispatcher = self.dispatcher(visual=FakeObserver(Screen.EXIT))
        obs = self.analyze(dispatcher, (1920, 1080))
        self.assertEqual(obs.screen, Screen.EXIT)
        self.assertTrue(obs.action_available)
        self.assertEqual(dispatcher.last_action_position, (120, 140))

    def test_scaled_settlement_without_rect_is_not_actionable(self):
        dispatcher = self.dispatcher(visual=FakeObserver(Screen.EXIT))
        obs = self.analyze(dispatcher, rect=False)
        self.assertEqual(obs.screen, Screen.EXIT)
        self.assertFalse(obs.action_available)
        self.assertIsNone(dispatcher.last_action_position)

    def test_modal_veto_also_blocks_previously_recognized_map(self):
        stage = FakeObserver()
        stage.analyze = lambda *args: Observation(Screen.UNKNOWN, detail='modal_uncertain')
        dispatcher = self.dispatcher(FakeObserver(Screen.MAP), stage)
        obs = self.analyze(dispatcher)
        self.assertEqual(obs.detail, 'modal_uncertain')
        self.assertIsNone(dispatcher.position_for(Action.OPEN_ROOMS))
        self.assertIsNone(dispatcher.last_action_position)

    def test_focus_overlay_keeps_priority_and_resets_stage_diagnostic(self):
        stage = FakeObserver(error=True)
        stage.last_diagnostic = 'stage_error'
        dispatcher = self.dispatcher(FakeObserver(Screen.FOCUS_REQUIRED), stage)
        self.assertEqual(self.analyze(dispatcher).screen, Screen.FOCUS_REQUIRED)
        self.assertEqual(stage.calls, 0)
        self.assertEqual(stage.last_diagnostic, 'stage_not_run')

    def test_diagnostics_ignore_arbitrary_injected_text(self):
        stage = FakeObserver()
        def analyze(*args):
            stage.last_diagnostic = 'PRIVATE_OCR_SENTINEL'
            return Observation(Screen.UNKNOWN, detail='PRIVATE_OCR_SENTINEL')
        stage.analyze = analyze
        dispatcher = self.dispatcher(stage=stage)
        self.analyze(dispatcher)
        self.assertIn('stage_unknown', dispatcher.last_diagnostic)
        self.assertNotIn('PRIVATE_OCR_SENTINEL', dispatcher.last_diagnostic)
        self.assertEqual(stage.last_diagnostic, 'stage_unknown')

    def test_stage_ocr_error_is_visible_without_losing_map(self):
        def broken(image):
            raise RuntimeError('PRIVATE_EXCEPTION_SENTINEL')
        stage = StageObserver(broken)
        dispatcher = self.dispatcher(FakeObserver(Screen.MAP), stage)
        self.assertEqual(self.analyze(dispatcher).screen, Screen.MAP)
        self.assertIn('stage_ocr_error', dispatcher.last_diagnostic)
        self.assertEqual(stage.last_diagnostic, 'stage_ocr_error')

    def test_invalid_observation_isolated_and_diagnosed(self):
        stage = FakeObserver()
        stage.analyze = lambda *args: None
        dispatcher = self.dispatcher(FakeObserver(Screen.MAP), stage)
        self.assertEqual(self.analyze(dispatcher).screen, Screen.MAP)
        self.assertIn('stage_error', dispatcher.last_diagnostic)

    def test_frame_source_diagnostics_do_not_expose_errors(self):
        dispatcher = self.dispatcher()
        dispatcher.observe()
        self.assertEqual(dispatcher.last_diagnostic, 'dispatch_no_frame_source')
        dispatcher.frame_source = lambda: None
        dispatcher.observe()
        self.assertEqual(dispatcher.last_diagnostic, 'dispatch_invalid_frame')
        def broken():
            raise RuntimeError('PRIVATE_EXCEPTION_SENTINEL')
        dispatcher.frame_source = broken
        dispatcher.observe()
        self.assertEqual(dispatcher.last_diagnostic, 'dispatch_frame_error')

    def test_diagnostics_and_coordinates_reset_on_invalid_frame(self):
        dispatcher = self.dispatcher(FakeObserver(Screen.MAP))
        self.analyze(dispatcher)
        obs = dispatcher.analyze(None)
        self.assertEqual(obs.screen, Screen.UNKNOWN)
        self.assertEqual(dispatcher.last_diagnostic, 'dispatch_invalid_image')
        self.assertIsNone(dispatcher.last_action_position)


if __name__ == '__main__':
    unittest.main()
