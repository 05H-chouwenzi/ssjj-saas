import unittest
from dataclasses import replace
from unittest.mock import Mock

from engine.controller import AdventureController
from core.model import Action, Level, Observation, Screen
from vision.dispatcher import ScreenDispatcher


class SelectLevelDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.target = Level(0, 1)
        self.image = object()
        self.rect = (100, 200, 2560, 1368)
        self.observer = Mock()
        self.observer.locate_level.return_value = (350, 450)
        self.dispatcher = ScreenDispatcher(map_observer=self.observer, visual_adapter=Mock())
        # Inject only a synthetic latest frame: no capture, OCR or input.
        self.dispatcher._frame = (self.image, self.rect)
        self.dispatcher._observation = Observation(Screen.MAP, chapter=0, page=1)

    def test_controller_select_level_resolves_on_default_dispatcher_path(self):
        controller = AdventureController()
        controller.resume()
        decision = controller.observe(self.dispatcher._observation, 0)
        self.assertEqual(decision.action, Action.SELECT_LEVEL)
        self.assertEqual(self.dispatcher.position_for(decision.action, decision.target),
                         ((350, 450), 'vision.battle.locate_level'))
        self.observer.locate_level.assert_called_once_with(self.image, self.rect, self.target, None)

    def test_rejects_invalid_or_out_of_bounds_points(self):
        for point in (None, (99, 450), (2660, 450), (350, 199), (350, 1568),
                      (350.0, 450), (True, 450), (350,), '350,450'):
            with self.subTest(point=point):
                self.observer.locate_level.return_value = point
                self.assertIsNone(self.dispatcher.position_for(Action.SELECT_LEVEL, self.target))

    def test_requires_target_on_recognized_current_map_page(self):
        for obs, target in (
            (Observation(Screen.ROOMS, chapter=0, page=1), self.target),
            (Observation(Screen.MAP), self.target),
            (Observation(Screen.MAP, chapter=1, page=1), self.target),
            (Observation(Screen.MAP, chapter=0, page=2), self.target),
            (replace(self.dispatcher._observation, outside_target_map=True), self.target),
            (self.dispatcher._observation, None),
            (self.dispatcher._observation, (0, 1)),
        ):
            with self.subTest(obs=obs, target=target):
                self.dispatcher._observation = obs
                self.assertIsNone(self.dispatcher.position_for(Action.SELECT_LEVEL, target))
        self.observer.locate_level.assert_not_called()

    def test_requires_latest_frame_and_map_observer(self):
        self.dispatcher.map_observer = None
        self.assertIsNone(self.dispatcher.position_for(Action.SELECT_LEVEL, self.target))
        self.dispatcher.map_observer = self.observer
        self.dispatcher._frame = None
        self.assertIsNone(self.dispatcher.position_for(Action.SELECT_LEVEL, self.target))
        self.observer.locate_level.assert_not_called()

    def test_invalid_rectangle_never_produces_position(self):
        for rect in (None, (), (100, 200, 0, 1368), (100, 200, 2560.0, 1368)):
            with self.subTest(rect=rect):
                self.dispatcher._frame = (self.image, rect)
                self.assertIsNone(self.dispatcher.position_for(Action.SELECT_LEVEL, self.target))

    def test_unknown_observation_cannot_reuse_map_point(self):
        self.assertIsNotNone(self.dispatcher.position_for(Action.SELECT_LEVEL, self.target))
        self.dispatcher._observation = Observation(Screen.UNKNOWN)
        self.assertIsNone(self.dispatcher.position_for(Action.SELECT_LEVEL, self.target))


if __name__ == '__main__':
    unittest.main()
