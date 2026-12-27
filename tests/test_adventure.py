import unittest

from engine.controller import AdventureController
from core.model import Action, Level, Observation, Room, Screen, choose_room


LEVEL = Level(0, 1)


def room(difficulty=7, players=5, locked=False, started=True, position=(1, 1), level=LEVEL):
    return Room(difficulty, players, locked, started, position, level)


class RoomRulesTests(unittest.TestCase):
    def test_fullest_visible_eligible_room(self):
        rooms = [room(4, 3, position=(1, 1)),
                 room(7, 5, position=(2, 2)),
                 room(6, 4, position=(3, 3))]
        self.assertEqual(choose_room(rooms), rooms[1])

    def test_rejects_unknown_and_ineligible_fields(self):
        rooms = [room(None, 5), room(4, None), room(7, 5, locked=None),
                 room(6, 5, started=None), room(4, 2), room(7, 6), room(5, 5),
                 room(7, 5, position=None), room(4, 5, locked=True)]
        self.assertIsNone(choose_room(rooms))

    def test_room_without_a_known_level_is_never_used(self):
        rooms = [room(7, 5, level=None)]
        self.assertIsNone(choose_room(rooms))

    def test_only_rooms_of_the_wanted_level_are_chosen(self):
        rooms = [room(7, 5, level=Level(0, 2), position=(1, 1)),
                 room(4, 3, level=LEVEL, position=(2, 2))]
        self.assertEqual(choose_room(rooms, LEVEL), rooms[1])
        self.assertIsNone(choose_room(rooms, Level(0, 3)))

    def test_equal_counts_are_stable(self):
        rooms = [room(4, 5, position=(1, 1)), room(7, 5, position=(2, 2))]
        self.assertEqual(choose_room(rooms), rooms[0])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.controller = AdventureController()
        self.controller.resume()

    def map(self, level, attempts, expert=True):
        return Observation(Screen.MAP, chapter=level.chapter, page=level.page,
                           selected_level=level, expert_selected=expert,
                           expert_control_available=(expert is False), attempts=attempts)

    def test_level_node_is_selected_before_anything_else(self):
        level = self.controller.target
        self.assertEqual(self.controller.observe(self.map(level, 10, expert=False), 0).action,
                         Action.SELECT_LEVEL)
        self.assertEqual(self.controller.observe(self.map(level, 10, expert=False), 1).action,
                         Action.SELECT_EXPERT)

    def test_skips_zero_and_checks_expert_first(self):
        level = Level(0, 1)
        self.controller.observe(self.map(level, 0, False), 0)
        self.assertEqual(self.controller.observe(self.map(level, None), 1).action, Action.WAIT)
        self.assertEqual(self.controller.observe(self.map(level, 0), 2).action, Action.WAIT)
        self.assertEqual(self.controller.target, Level(0, 2))
        self.assertEqual(len(self.controller.completed), 1)
        self.assertEqual(self.controller.observe(self.map(level, 0), 3).action, Action.SELECT_LEVEL)
        self.assertEqual(len(self.controller.completed), 1)

    def test_page_and_chapter_transitions_and_completion(self):
        self.controller.target = Level(0, 10)
        self.controller.observe(self.map(self.controller.target, 0), 0)
        self.controller.observe(self.map(self.controller.target, 0), 1)
        self.assertEqual(self.controller.target, Level(1, 1))
        self.assertEqual(self.controller.observe(Observation(Screen.MAP, chapter=0, page=2), 1).target, 1)
        self.assertEqual(Level(5, 7).page, 1)
        self.assertEqual(Level(5, 8).page, 2)
        self.controller.target = Level(5, 12)
        self.controller.observe(self.map(self.controller.target, 0), 2)
        self.assertEqual(self.controller.observe(self.map(self.controller.target, 0), 3).action,
                         Action.COMPLETE)

    def test_positive_attempts_require_confirmed_room_button(self):
        level = self.controller.target
        self.controller.observe(self.map(level, 10), 0)
        obs = Observation(Screen.MAP, chapter=0, page=1, selected_level=level,
                          expert_selected=True, attempts=10, action_available=True)
        self.assertEqual(self.controller.observe(obs, 1).action, Action.OPEN_ROOMS)

    def test_room_scrolling_and_wait(self):
        level = self.controller.target
        rooms = Observation(Screen.ROOMS, selected_level=level, expert_selected=True,
                            attempts=100, rooms_at_end=False)
        self.assertEqual(self.controller.observe(rooms, 0).action, Action.SCROLL_ROOMS)
        end = Observation(Screen.ROOMS, selected_level=level, expert_selected=True,
                          attempts=100, rooms_at_end=True)
        self.assertEqual(self.controller.observe(end, 1).action, Action.WAIT)
        self.assertEqual(self.controller.observe(end, 2).action, Action.WAIT)

    def test_room_list_skips_a_level_without_attempts(self):
        level = self.controller.target
        usable = room(7, 5, position=(20, 30))
        # The open room list dims the counter, so it may be unreadable here;
        # the count was already confirmed before the list was opened.
        unknown = Observation(Screen.ROOMS, selected_level=level, expert_selected=True,
                              rooms=(usable,), rooms_at_end=True)
        zero = Observation(Screen.ROOMS, selected_level=level, expert_selected=True,
                           attempts=0, rooms=(usable,), action_available=True)
        self.assertEqual(self.controller.observe(unknown, 0).action, Action.JOIN_ROOM)
        self.assertEqual(self.controller.observe(zero, 1).action, Action.CLOSE_ROOMS)
        self.assertEqual(self.controller.target, Level(0, 2))

    def test_room_of_another_level_is_never_joined(self):
        level = self.controller.target
        other = room(7, 5, level=Level(0, 3), position=(20, 30))
        obs = Observation(Screen.ROOMS, selected_level=level, expert_selected=True,
                          attempts=100, rooms=(other,), rooms_at_end=True)
        self.assertEqual(self.controller.observe(obs, 0).action, Action.WAIT)

    def test_finished_round_moves_to_the_next_level(self):
        level = self.controller.target
        self.controller.observe(Observation(Screen.ROOMS, selected_level=level,
                                            expert_selected=True, attempts=100,
                                            rooms=(room(7, 5),), rooms_at_end=True), 0)
        self.controller.observe(Observation(Screen.BATTLE), 1)
        back = Observation(Screen.MAP, chapter=0, page=1, selected_level=level,
                           expert_selected=True, attempts=99)
        self.assertEqual(self.controller.observe(back, 2).action, Action.SELECT_LEVEL)
        self.assertEqual(self.controller.target, Level(0, 2))
        self.assertIn(level, self.controller.completed)

    def test_level_without_room_is_set_aside_and_retried_at_the_end(self):
        level = self.controller.target
        empty = Observation(Screen.ROOMS, selected_level=level, expert_selected=True,
                            attempts=100, rooms=(), rooms_at_end=True)
        self.assertEqual(self.controller.observe(empty, 0).action, Action.WAIT)
        self.assertEqual(self.controller.observe(empty, 179).action, Action.WAIT)
        self.assertEqual(self.controller.observe(empty, 180).action, Action.CLOSE_ROOMS)
        self.assertEqual(self.controller.target, Level(0, 2))
        self.assertEqual(self.controller.deferred, [level])

    def test_set_aside_level_is_retried_after_the_last_level(self):
        controller = AdventureController(target=Level(5, 12))
        controller.resume()
        controller.deferred.append(Level(0, 1))
        controller._put_aside()
        # The last level was put aside as well and is queued behind the rest.
        self.assertEqual(controller.target, Level(0, 1))
        self.assertEqual(controller.deferred, [Level(5, 12)])

    def test_a_level_is_only_set_aside_once(self):
        controller = AdventureController(target=Level(0, 1))
        controller.resume()
        controller._put_aside()
        self.assertEqual(controller.deferred, [Level(0, 1)])
        controller.target = Level(0, 1)
        controller._put_aside()
        self.assertEqual(controller.deferred, [Level(0, 1)])

    def test_timeout_only_applies_to_loading_and_resets_on_progress(self):
        loading = lambda value: Observation(Screen.LOADING, loading_progress=value)
        self.assertEqual(self.controller.observe(loading('1'), 0).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading('2'), 119).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading('2'), 238).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading('2'), 239).action, Action.RESTART_CLIENT)
        self.assertEqual(self.controller.observe(Observation(Screen.BATTLE), 900).action, Action.WAIT)
        self.assertEqual(self.controller.observe(loading('2'), 901).action, Action.WAIT)
        self.assertEqual(self.controller.observe(Observation(Screen.LOADING), 2000).action, Action.WAIT)

    def test_pause_requires_fresh_observation(self):
        level = self.controller.target
        self.controller.pause()
        self.assertEqual(self.controller.observe(self.map(level, 0), 1).action, Action.WAIT)
        self.assertEqual(self.controller.target, level)
        self.controller.resume()
        self.assertEqual(self.controller.observe(Observation(Screen.UNKNOWN), 2).action, Action.WAIT)
        self.assertEqual(self.controller.target, level)

    def test_buttons_require_positive_recognition(self):
        self.assertEqual(self.controller.observe(Observation(Screen.CONFIRM), 0).action, Action.WAIT)
        self.assertEqual(self.controller.observe(Observation(Screen.CONFIRM, action_available=True), 1).action, Action.CONFIRM)
        self.assertEqual(self.controller.observe(Observation(Screen.EXIT, action_available=True), 2).action, Action.EXIT)


if __name__ == '__main__':
    unittest.main()
