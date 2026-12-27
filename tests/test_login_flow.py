import unittest
from PIL import Image

from desktop.credentials import Credential
from vision.login import Action, LoginFlow, State, TextHit


class Clock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


class LoginFlowTests(unittest.TestCase):
    def hits(self, *items):
        return tuple(TextHit(text, box, .99) for text, box in items)

    def test_navigation_requires_specific_labels(self):
        flow = LoginFlow(lambda image: self.hits(
            ('选择服务器', (5, 5, 80, 20)), ('联通四区', (100, 100, 180, 120))))
        observation = flow.observe(Image.new('RGB', (300, 200)))
        self.assertEqual(observation.state, State.SERVER)
        plan = flow.plan(observation)
        self.assertEqual(plan.action, Action.CLICK)
        self.assertEqual(plan.point, (140, 110))

    def test_login_requires_detected_fields_and_has_no_captcha_step(self):
        flow = LoginFlow(lambda image: self.hits(
            ('账号', (10, 10, 35, 24)), ('密码', (10, 45, 35, 59)),
            ('<username_field>', (45, 10, 180, 30)),
            ('<password_field>', (45, 45, 180, 65)), ('登录', (110, 80, 160, 100))))
        observation = flow.observe(Image.new('RGB', (220, 120)))
        self.assertEqual(observation.state, State.LOGIN)
        plan = flow.plan(observation)
        self.assertEqual(plan.action, Action.LOGIN)
        self.assertEqual(plan.username_point, (112, 20))
        self.assertNotIn('captcha', str(plan).lower())

    def test_event_requires_title_and_close(self):
        clock = Clock()
        flow = LoginFlow(lambda image: self.hits(
            ('秋季军费注入', (10, 10, 80, 30)), ('关闭活动', (170, 5, 190, 25))), clock=clock)
        observation = flow.observe(Image.new('RGB', (220, 120)))
        self.assertEqual(observation.state, State.EVENT)
        self.assertEqual(flow.plan(observation).point, (180, 15))

    def test_loading_timer_uses_only_unchanged_bar_region(self):
        clock = Clock()
        flow = LoginFlow(lambda image: self.hits(('正在加载资源', (50, 50, 120, 70))),
                         clock=clock, stall_seconds=120)
        frame = Image.new('RGB', (240, 160))
        first = flow.observe(frame)
        self.assertEqual(flow.plan(first).action, Action.WAIT)
        clock.value = 120
        stalled = flow.observe(frame)
        self.assertTrue(stalled.loading_stalled)
        self.assertEqual(flow.plan(stalled).action, Action.RESTART)

    def test_unknown_or_conflicting_screens_wait(self):
        flow = LoginFlow(lambda image: self.hits(
            ('冒险模式', (10, 10, 80, 30)), ('选择服务器', (10, 50, 80, 70)),
            ('联通四区', (100, 50, 180, 70))))
        observation = flow.observe(Image.new('RGB', (220, 120)))
        self.assertEqual(observation.state, State.UNKNOWN)
        self.assertEqual(flow.plan(observation).action, Action.WAIT)

    def test_login_callback_does_not_log_secret(self):
        flow = LoginFlow(lambda image: self.hits(
            ('账号', (10, 10, 35, 24)), ('密码', (10, 45, 35, 59)),
            ('<username_field>', (45, 10, 180, 30)),
            ('<password_field>', (45, 45, 180, 65)), ('登录', (110, 80, 160, 100))))
        plan = flow.plan(flow.observe(Image.new('RGB', (220, 120))))
        calls = []
        credential = Credential('private-user', 'private-pass')
        ok = flow.execute(plan, click=lambda *p: calls.append(('click', p)),
                          enter_login=lambda *args: calls.append(('login', args[:3])) or True,
                          credential_provider=lambda key: credential, credential_key='game',
                          restart=lambda path: False)
        self.assertTrue(ok)
        self.assertEqual(calls[0][0], 'login')
        self.assertNotIn('private-pass', repr(calls))


if __name__ == '__main__':
    unittest.main()
