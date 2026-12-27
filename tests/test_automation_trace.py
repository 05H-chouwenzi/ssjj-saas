import time
import unittest

from core.model import Action, Decision, Observation, Screen
from engine.runner import AdventureRunner
from engine.trace import ActionReceipt, action_confirmed, blocked_reason


class Sink:
    def __init__(self):
        self.messages = []
        self.states = []

    def log(self, value):
        self.messages.append(value)

    def report_state(self, state, message=''):
        self.states.append(state)

    def report_progress(self, **values):
        pass


def wait_until(predicate):
    until = time.monotonic() + 2
    while time.monotonic() < until:
        if predicate():
            return True
        time.sleep(.005)
    return False


class AutomationTraceTests(unittest.TestCase):
    def test_receipt_does_not_claim_game_acceptance(self):
        text = ActionReceipt('click', (10, 20)).summary()
        self.assertIn('已发送', text)
        self.assertIn('等待下一帧', text)
        self.assertNotIn('成功', text)

    def test_secret_exception_is_not_printed(self):
        self.assertNotIn('private-example', blocked_reason(NotImplementedError('private-example')))
        self.assertEqual(blocked_reason(NotImplementedError('房间条件已变化')), '房间条件已变化')

    def test_runtime_reports_sent_and_confirmed_separately(self):
        class Adapter:
            observation = Observation(Screen.CONFIRM, action_available=True)
            def observe(self):
                return self.observation
            def execute(self, decision, observation):
                self.observation = Observation(Screen.EXIT, action_available=False)
                return ActionReceipt('click', (10, 20))
        sink = Sink()
        runner = AdventureRunner(Adapter(), sink, interval=.01)
        self.addCleanup(runner.close)
        runner.start()
        self.assertTrue(wait_until(lambda: any('[确认]' in m for m in sink.messages)))
        self.assertTrue(any('[识别]' in m for m in sink.messages))
        self.assertTrue(any('[执行 #' in m for m in sink.messages))
        self.assertTrue(any('[已发送 #' in m for m in sink.messages))

    def test_runtime_reports_skip_without_false_receipt(self):
        class Adapter:
            diagnostic_code = 'focus_failed'
            last_diagnostic = 'private-example;map_unknown'
            def observe(self):
                return Observation(Screen.CONFIRM, action_available=True)
            def execute(self, decision, observation):
                raise NotImplementedError('private-example')
        sink = Sink()
        runner = AdventureRunner(Adapter(), sink, interval=.01)
        self.addCleanup(runner.close)
        runner.start()
        self.assertTrue(wait_until(lambda: any('[跳过 #' in m for m in sink.messages)))
        self.assertFalse(any('[已发送 #' in m for m in sink.messages))
        self.assertNotIn('private-example', str(sink.messages))

    def test_unknown_never_confirms_join_or_focus(self):
        unknown = Observation(Screen.UNKNOWN)
        for action in (Action.JOIN_ROOM, Action.RESTORE_FOCUS):
            self.assertFalse(action_confirmed(Decision(action, ''), unknown, unknown))


if __name__ == '__main__':
    unittest.main()
