import threading
import time
import unittest

from core.model import Observation, Screen
from engine.runner import AdventureRunner


class Sink:
    def __init__(self):
        self.states = []
        self.messages = []
        self.progress = []

    def report_state(self, state, message=''):
        self.states.append((state, message))

    def report_progress(self, **values):
        self.progress.append(values)

    def log(self, message):
        self.messages.append(message)


class Adapter:
    def __init__(self):
        self.observation = Observation(Screen.CONFIRM, action_available=True)
        self.actions = []
        self.observations = 0

    def observe(self):
        self.observations += 1
        return self.observation

    def execute(self, decision, observation):
        self.actions.append(decision.action)


def until(predicate, timeout=1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class RuntimeTests(unittest.TestCase):
    def test_pause_and_resume_observe_again_without_repeated_clicks(self):
        adapter = Adapter()
        sink = Sink()
        runner = AdventureRunner(adapter, sink, interval=0.01)
        self.addCleanup(runner.close)
        runner.start()
        self.assertTrue(until(lambda: len(adapter.actions) == 1))
        self.assertTrue(until(lambda: adapter.observations >= 3))
        self.assertEqual(len(adapter.actions), 1)
        runner.pause()
        self.assertEqual(sink.states[-1][0], 'paused')
        adapter.observation = Observation(Screen.UNKNOWN)
        before = adapter.observations
        runner.start(resume=True)
        self.assertTrue(until(lambda: adapter.observations > before))
        self.assertTrue(until(lambda: sink.states[-1][0] == 'running'))
        self.assertEqual(len(adapter.actions), 1)

    def test_failure_stops_automation_without_logging_exception(self):
        class FailingAdapter(Adapter):
            def observe(self):
                raise ValueError('secret should not be displayed')
        sink = Sink()
        runner = AdventureRunner(FailingAdapter(), sink, interval=0.01)
        self.addCleanup(runner.close)
        runner.start()
        self.assertTrue(until(lambda: sink.states and sink.states[-1][0] == 'error'))
        self.assertNotIn('secret', str(sink.states))


if __name__ == '__main__':
    unittest.main()
