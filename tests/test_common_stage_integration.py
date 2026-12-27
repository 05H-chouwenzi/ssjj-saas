import unittest
from types import SimpleNamespace
from PIL import Image

from engine.controller import AdventureController
from core.model import Action, Observation, Screen
from vision.dispatcher import ScreenDispatcher
from app.game_adapter import LiveGameAdapter


class UnknownObserver:
    last_action_position = None

    def analyze(self, image, rect=None):
        return Observation(Screen.UNKNOWN)


class TransitionObserver:
    last_action_position = None

    def analyze(self, image, rect=None):
        self.last_action_position = (rect[0] + 1200, rect[1] + 650) if rect else None
        return Observation(Screen.ENTRY_TRANSITION,
                           action_available=self.last_action_position is not None)


class CommonStageIntegrationTests(unittest.TestCase):
    def test_transition_flows_through_default_dispatcher_to_guarded_click(self):
        image = Image.new('RGB', (2560, 1368))
        rect = (10, 20, 2560, 1368)
        dispatcher = ScreenDispatcher(map_observer=UnknownObserver(),
                                      stage_observer=TransitionObserver())
        window = SimpleNamespace(_hWnd=123)
        calls = []
        adapter = LiveGameAdapter(observer=dispatcher, locator=lambda: window,
                                  focuser=lambda w, pids=None: True, capture=lambda w, pids=None: (image, rect),
                                  point_check=lambda w, p, pids=None: True, click=calls.append)
        controller = AdventureController()
        controller.resume()
        first = adapter.observe()
        self.assertEqual(controller.observe(first, 0).action, Action.WAIT)
        decision = controller.observe(first, 120)
        self.assertEqual(decision.action, Action.RETURN_LOBBY)
        adapter.execute(decision, first)
        self.assertEqual(calls, [(1210, 670)])
        self.assertEqual(controller.target.number, 1)

    def _changing_adapter(self):
        class ChangingTransition(TransitionObserver):
            count = 0

            def analyze(self, image, rect=None):
                self.count += 1
                if self.count > 1:
                    self.last_action_position = None
                    return Observation(Screen.LOADING, loading_progress='battle:10%')
                return super().analyze(image, rect)
        image = Image.new('RGB', (2560, 1368))
        dispatcher = ScreenDispatcher(map_observer=UnknownObserver(),
                                      stage_observer=ChangingTransition())
        calls = []
        adapter = LiveGameAdapter(observer=dispatcher, locator=lambda: object(),
                                  focuser=lambda w, pids=None: True,
                                  capture=lambda w, pids=None: (image, (0, 0, 2560, 1368)),
                                  point_check=lambda w, p, pids=None: True, click=calls.append)
        return adapter, calls

    def test_transition_changes_before_return_prevents_click(self):
        adapter, calls = self._changing_adapter()
        controller = AdventureController()
        controller.resume()
        obs = adapter.observe()
        controller.observe(obs, 0)
        # The picture the decision was made from is no longer current, so it is
        # read again and the change is noticed.
        adapter._observed_at = 0.0
        with self.assertRaises(NotImplementedError):
            adapter.execute(controller.observe(obs, 120), obs)
        self.assertEqual(calls, [])

    def test_a_fresh_picture_is_not_read_again_before_the_click(self):
        # Reading a frame takes seconds, and the client closes a menu that
        # loses the foreground in the meantime, so a picture that is still
        # current is used again instead of taking a new one.
        adapter, calls = self._changing_adapter()
        controller = AdventureController()
        controller.resume()
        obs = adapter.observe()
        controller.observe(obs, 0)
        adapter.execute(controller.observe(obs, 120), obs)
        self.assertEqual(len(calls), 1)


if __name__ == '__main__':
    unittest.main()
