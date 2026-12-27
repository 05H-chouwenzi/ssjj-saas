"""Gate verified UI actions behind fresh observations and explicit enablement."""
from core.model import Action, Screen


class GuardedAdapter:
    """Wrap a visual observer without trusting old coordinates.

    Only settlement actions have an independently tested visual recognizer at
    present. Other actions remain unavailable until their recognition is tested.
    """

    def __init__(self, visual, click=None, point_is_game=None, allow_actions=False):
        self.visual = visual
        self.click = click
        self.point_is_game = point_is_game
        self.allow_actions = allow_actions

    def observe(self):
        return self.visual.observe()

    def execute(self, decision, previous):
        supported = {Action.CONFIRM: Screen.CONFIRM, Action.EXIT: Screen.EXIT}
        expected_screen = supported.get(decision.action)
        if expected_screen is None or not self.allow_actions:
            raise NotImplementedError("该操作尚未完成实机验证")
        if previous.screen is not expected_screen or not previous.action_available:
            raise NotImplementedError("未确认操作画面")
        if self.click is None or self.point_is_game is None:
            raise NotImplementedError("输入保护未配置")
        fresh = self.visual.observe()
        point = self.visual.last_action_position
        if fresh.screen is not expected_screen or not fresh.action_available or point is None:
            raise NotImplementedError("画面已变化")
        if not self.point_is_game(point):
            raise NotImplementedError("游戏窗口未在前台或按钮被遮挡")
        self.click(point)
