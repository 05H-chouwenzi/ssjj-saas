import unittest

from engine.controller import AdventureController
from core.model import Action, Level, Observation, Screen


class EntryTransitionControllerTests(unittest.TestCase):
    def setUp(self):
        self.controller = AdventureController()
        self.controller.resume()
        self.entry = Observation(Screen.ENTRY_TRANSITION, action_available=True)

    def test_continuous_entry_returns_lobby_at_120_seconds_without_restart(self):
        for now, action in ((0, Action.WAIT), (119.999, Action.WAIT),
                            (120, Action.RETURN_LOBBY), (10000, Action.RETURN_LOBBY)):
            with self.subTest(now=now):
                self.assertEqual(self.controller.observe(self.entry, now).action, action)
        self.assertEqual(self.controller.target, Level(0, 1))
        self.assertEqual(self.controller.completed, set())

    def test_timeout_requires_confirmed_return_button(self):
        unavailable = Observation(Screen.ENTRY_TRANSITION)
        self.controller.observe(unavailable, 0)
        self.assertEqual(self.controller.observe(unavailable, 120).action, Action.WAIT)
        self.assertEqual(self.controller.observe(self.entry, 121).action, Action.RETURN_LOBBY)

    def test_every_exit_resets_continuous_entry_timer(self):
        for screen in Screen:
            if screen is Screen.ENTRY_TRANSITION:
                continue
            with self.subTest(screen=screen):
                self.controller.resume()
                self.controller.observe(self.entry, 0)
                self.controller.observe(Observation(screen), 119)
                self.assertEqual(self.controller.observe(self.entry, 120).action, Action.WAIT)
                self.assertEqual(self.controller.observe(self.entry, 239).action, Action.WAIT)
                self.assertEqual(self.controller.observe(self.entry, 240).action, Action.RETURN_LOBBY)

    def test_pause_and_resume_reset_timer(self):
        self.controller.observe(self.entry, 0)
        self.controller.pause()
        self.assertEqual(self.controller.observe(self.entry, 1000).action, Action.WAIT)
        self.controller.resume()
        self.assertEqual(self.controller.observe(self.entry, 1001).action, Action.WAIT)
        self.assertEqual(self.controller.observe(self.entry, 1120).action, Action.WAIT)
        self.assertEqual(self.controller.observe(self.entry, 1121).action, Action.RETURN_LOBBY)
        self.controller.resume()
        self.assertEqual(self.controller.observe(self.entry, 2000).action, Action.WAIT)

    def test_reuses_loading_timeout_setting(self):
        self.controller.loading_timeout = 10
        self.controller.observe(self.entry, 0)
        self.assertEqual(self.controller.observe(self.entry, 9).action, Action.WAIT)
        self.assertEqual(self.controller.observe(self.entry, 10).action, Action.RETURN_LOBBY)

    def test_loading_retains_progress_timeout_and_independent_timer(self):
        self.controller.observe(self.entry, 0)
        loading = Observation(Screen.LOADING, loading_progress='1')
        self.assertEqual(self.controller.observe(loading, 119).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading, 238).action, Action.WAIT)
        advanced = Observation(Screen.LOADING, loading_progress='2')
        self.assertEqual(self.controller.observe(advanced, 239).action, Action.WAIT)
        self.assertEqual(self.controller.observe(advanced, 358).action, Action.WAIT)
        self.assertEqual(self.controller.observe(advanced, 359).action, Action.RESTART_CLIENT)
        self.assertEqual(self.controller.observe(self.entry, 360).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading, 1000).action, Action.WAIT)
        self.assertEqual(self.controller.observe(Observation(Screen.LOADING), 2000).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading, 3000).action, Action.WAIT)

    def test_rooms_wait_but_a_level_without_room_is_set_aside(self):
        rooms = Observation(Screen.ROOMS, selected_level=self.controller.target,
                            expert_selected=True, attempts=10, rooms_at_end=True)
        for now in (0, 120):
            with self.subTest(now=now):
                self.controller.observe(self.entry, now)
                self.assertEqual(self.controller.observe(rooms, now).action, Action.WAIT)
        # After the room wait the level is put aside instead of blocking the run.
        self.controller.observe(self.entry, 121)
        self.assertEqual(self.controller.observe(rooms, 121 + 180).action, Action.CLOSE_ROOMS)
        self.assertEqual(self.controller.deferred, [Level(0, 1)])

    def test_battle_waits_without_timeout(self):
        for now in (0, 120, 10000, 1000000):
            with self.subTest(now=now):
                self.controller.observe(self.entry, now)
                self.assertEqual(self.controller.observe(Observation(Screen.BATTLE), now).action,
                                 Action.WAIT)


if __name__ == '__main__':
    unittest.main()
