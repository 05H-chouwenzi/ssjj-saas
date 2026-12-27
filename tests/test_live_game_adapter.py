import unittest
from PIL import Image
from core.model import Action, Decision, Level, Observation, Screen
from app.game_adapter import LiveGameAdapter


class Observer:
    def __init__(self, observations, point=(100, 200)):
        self.observations = iter(observations)
        self.last_action_position = point
        self.target_point = (110, 220)

    def analyze(self, image, rect):
        return next(self.observations)

    def locate_level(self, image, rect, target):
        return self.target_point


class LiveAdapterTests(unittest.TestCase):
    def make_adapter(self, observer, click, covered=False):
        return LiveGameAdapter(observer, locator=lambda: object(), focuser=lambda _, pids=None: True,
                               capture=lambda _, pids=None: (Image.new('RGB', (1, 1)), (0, 0, 2560, 1368)),
                               point_check=lambda _, point, pids=None: not covered, click=click)

    def test_close_rechecks_current_room_state(self):
        obs = Observation(Screen.ROOMS, chapter=0, page=1, selected_level=Level(0, 3),
                          expert_selected=True, attempts=0, action_available=True)
        calls=[]
        adapter=self.make_adapter(Observer([obs]), calls.append)
        adapter.execute(Decision(Action.CLOSE_ROOMS, '关闭'), obs)
        self.assertEqual(calls, [(100, 200)])

    def test_select_level_checks_page_and_click_location(self):
        obs = Observation(Screen.MAP, chapter=0, page=1, selected_level=Level(0, 3))
        calls=[]
        adapter=self.make_adapter(Observer([obs]), calls.append)
        adapter.execute(Decision(Action.SELECT_LEVEL, '选择', Level(0, 1)), obs)
        self.assertEqual(calls, [(110, 220)])

    def test_changed_or_covered_screen_never_clicks(self):
        old = Observation(Screen.ROOMS, chapter=0, page=1, selected_level=Level(0, 3),
                          expert_selected=True, attempts=0, action_available=True)
        changed = Observation(Screen.ROOMS, chapter=0, page=1, selected_level=Level(0, 3),
                              expert_selected=True, attempts=3, action_available=True)
        for fresh, covered in ((changed, False), (old, True)):
            calls=[]
            adapter=self.make_adapter(Observer([fresh]), calls.append, covered)
            with self.assertRaises(NotImplementedError):
                adapter.execute(Decision(Action.CLOSE_ROOMS, '关闭'), old)
            self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
