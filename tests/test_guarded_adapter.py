import unittest

from core.model import Action, Decision, Observation, Screen
from app.guarded import GuardedAdapter


class Visual:
    def __init__(self, obs, position=(100, 200)):
        self.obs = obs
        self.last_action_position = position

    def observe(self):
        return self.obs


class GuardedAdapterTests(unittest.TestCase):
    def test_disabled_by_default(self):
        obs = Observation(Screen.CONFIRM, action_available=True)
        calls = []
        adapter = GuardedAdapter(Visual(obs), calls.append, lambda _: True)
        with self.assertRaises(NotImplementedError):
            adapter.execute(Decision(Action.CONFIRM, '确认'), obs)
        self.assertFalse(calls)

    def test_only_clicks_fresh_verified_uncovered_settlement(self):
        obs = Observation(Screen.CONFIRM, action_available=True)
        calls = []
        adapter = GuardedAdapter(Visual(obs), calls.append, lambda _: True, True)
        adapter.execute(Decision(Action.CONFIRM, '确认'), obs)
        self.assertEqual(calls, [(100, 200)])

    def test_changed_screen_or_occlusion_prevents_input(self):
        old = Observation(Screen.CONFIRM, action_available=True)
        for visual, point_check in ((Visual(Observation(Screen.UNKNOWN)), lambda _: True),
                                    (Visual(old), lambda _: False)):
            calls = []
            adapter = GuardedAdapter(visual, calls.append, point_check, True)
            with self.assertRaises(NotImplementedError):
                adapter.execute(Decision(Action.CONFIRM, '确认'), old)
            self.assertFalse(calls)

    def test_unimplemented_actions_cannot_execute(self):
        obs = Observation(Screen.CLOSED)
        calls = []
        adapter = GuardedAdapter(Visual(obs), calls.append, lambda _: True, True)
        with self.assertRaises(NotImplementedError):
            adapter.execute(Decision(Action.START_CLIENT, '启动'), obs)
        self.assertFalse(calls)


if __name__ == '__main__':
    unittest.main()
