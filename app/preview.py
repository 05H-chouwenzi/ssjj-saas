"""Local progress-window preview; no screen capture or game input is enabled."""
from typing import Optional
from engine.runner import AdventureRunner
from app.guarded import GuardedAdapter
from ui.progress import ProgressGUI
from vision.settlement import VisualAdapter


def main():
    holder = {}
    gui = ProgressGUI(
        on_start=lambda resume: holder['runner'].start(resume),
        on_pause=lambda: holder['runner'].pause(),
    )
    gui.root.title('全地图任务进度 - 预览')
    gui.log('当前为预览模式：房间识别与游戏画面校准尚未完成，不会控制游戏。')
    runner = AdventureRunner(GuardedAdapter(VisualAdapter()), gui)
    holder['runner'] = runner
    try:
        gui.run()
    finally:
        runner.close()


if __name__ == '__main__':
    main()
