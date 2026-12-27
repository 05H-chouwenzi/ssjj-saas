"""Run the controller against the live game and print every step."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.game_adapter import LiveGameAdapter
from engine.runner import AdventureRunner


LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bot_live.log')


class ConsoleSink:
    def __init__(self):
        self.started = time.monotonic()
        self.handle = open(LOG, 'w', encoding='utf-8')

    def _say(self, text):
        print(text, flush=True)
        self.handle.write(text + chr(10))
        self.handle.flush()

    def report_progress(self, **values):
        self._say(f'[进度] {values}')

    def report_state(self, state, message=''):
        self._say(f'[状态] {state} {message}')

    def log(self, message):
        self._say(message)


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 120.0
    sink = ConsoleSink()
    adapter = LiveGameAdapter()
    runner = AdventureRunner(adapter, sink, interval=1.0)
    runner.start()
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            time.sleep(0.5)
            if runner.controller.target is None:
                sink.log('[结束] 全部关卡已完成')
                break
    except KeyboardInterrupt:
        pass
    finally:
        runner.close()
    sink.log(f'[结束] 当前目标 {runner.controller.target}，'
             f'已完成 {len(runner.controller.completed)} 关')


if __name__ == '__main__':
    main()
