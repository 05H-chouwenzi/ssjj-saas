# -*- coding: utf-8 -*-
"""Report what the program currently sees in the game window.

This is a read-only diagnostic: it captures the game window once, prints the
recognized screen and the fields it read, and never clicks or sends input.
Run it after a game update to see what still has to be recalibrated.
"""
import sys

from PIL import Image

from engine.controller import AdventureController
from desktop.window import find_client_window
from vision.dispatcher import ScreenDispatcher


def capture(window):
    """One capture of the game window, without changing the focus."""
    import mss
    with mss.mss() as screen:
        shot = screen.grab({'left': int(window.left), 'top': int(window.top),
                             'width': int(window.width), 'height': int(window.height)})
    image = Image.frombytes('RGB', (shot.width, shot.height), shot.rgb)
    return image, (int(window.left), int(window.top), int(window.width), int(window.height))


def main():
    window = find_client_window()
    if window is None:
        print('没有找到游戏窗口。')
        return 1
    print(f'游戏窗口: {window.title!r} {window.width}x{window.height} '
          f'位于 ({window.left},{window.top})')
    image, rect = capture(window)
    dispatcher = ScreenDispatcher()
    observation = dispatcher.analyze(image, rect)
    print(f'画面: {observation.screen.value}')
    print(f'  章节={observation.chapter} 页={observation.page} '
          f'当前关卡={observation.selected_level}')
    print(f'  难度类别={observation.expert_selected} 挑战次数={observation.attempts} '
          f'可操作={observation.action_available}')
    print(f'  诊断: {dispatcher.last_diagnostic}')
    if observation.rooms:
        print('  房间列表:')
        for room in observation.rooms:
            print(f'    关卡={room.level} 难度={room.difficulty} 人数={room.players} '
                  f'锁={room.locked} 刚开始={room.just_started} 可加入={room.eligible()}')
    controller = AdventureController()
    controller.resume()
    decision = controller.observe(observation, 0.0)
    print(f'下一步: {decision.action.value} - {decision.reason}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
