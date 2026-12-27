"""Early desktop integration of the local adventure workflow."""
from typing import Optional
from engine.runner import AdventureRunner
from app.game_adapter import LiveGameAdapter
from ui.progress import ProgressGUI
from ui.hotkeys import GameHotkeys
from desktop.secondary_password import load_secondary_password, save_secondary_password


def main():
    holder = {}
    adapter = LiveGameAdapter()
    gui = ProgressGUI(
        on_start=lambda resume: holder['runner'].start(resume),
        on_pause=lambda: holder['runner'].pause(),
        on_credentials=adapter.set_game_credentials,
        load_credentials=adapter.load_game_credentials,
        on_secondary_save=save_secondary_password,
        load_secondary=load_secondary_password,
        prepare_start=adapter.prepare_start,
    )
    from desktop.input import input_diagnostics
    admin = input_diagnostics().get('is_admin')
    privilege = '管理员' if admin is True else '普通权限' if admin is False else '权限未确认'
    gui.root.title('全地图任务进度 - 开发测试版 [' + privilege + ']')
    gui.log('[权限] 本次实际运行权限=' + privilege + '；这是进程查询结果，不是启动文件名推断。')
    gui.log('本地自动化开发版：先手动登录游戏，再点开始；若检测到游戏登录界面，会在此窗口请求游戏账号。识别不确定时等待。')
    runner = AdventureRunner(adapter, gui, interval=1.0)
    holder['runner'] = runner
    hotkeys = GameHotkeys(gui.request_control)
    try:
        hotkeys.start()
        gui.log('快捷键已启用：切到游戏后按F8开始/恢复，F9暂停；无需点击工具窗口。')
    except Exception:
        gui.log('快捷键注册失败，可用界面的开始/暂停按钮。')
    try:
        gui.run()
    finally:
        hotkeys.stop()
        runner.close()


if __name__ == '__main__':
    main()
