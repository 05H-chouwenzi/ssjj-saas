"""Decide what to do next from what the screen shows.

The rules live in core.model; this module only sequences them.  It never
looks at a screen, so every decision can be tested without a game.
"""
from typing import Optional
from dataclasses import dataclass, field

from core.model import (Action, CHAPTERS, CredentialsRequired, Decision,
                        Level, Observation, Room, Screen, choose_room)


@dataclass
class AdventureController:
    target: Optional[Level] = field(default_factory=lambda: Level(0, 1))
    completed: set = field(default_factory=set)
    paused: bool = True
    loading_timeout: float = 120.0
    # How long one level may wait for a usable room before it is put aside.
    room_wait_timeout: float = 180.0
    _loading_progress: Optional[str] = None
    _loading_since: Optional[float] = None
    # Entry transition has no progress fingerprint; require continuous presence.
    _entry_transition_since: Optional[float] = None
    _outside_navigation_steps: int = 0
    # Levels that found no usable room, retried once after the whole run.
    deferred: list = field(default_factory=list)
    # Levels that were already put aside once, so they are never queued twice.
    _deferred_once: set = field(default_factory=set)
    _room_wait_since: Optional[float] = None
    # The level whose room was joined, and whether the battle was seen.
    _playing: Optional[Level] = None
    _in_battle: bool = False
    # The level whose map node was already selected.
    _level_clicked: Optional[Level] = None

    def pause(self):
        self.paused = True
        self._reset_loading()
        self._entry_transition_since = None

    def resume(self):
        # The next step always uses a fresh observation.
        self.paused = False
        self._outside_navigation_steps = 0
        self._reset_loading()
        self._entry_transition_since = None
        self._room_wait_since = None

    def _reset_loading(self):
        self._loading_progress = None
        self._loading_since = None

    def _advance(self):
        """Move to the next level; after the last one, retry what was skipped."""
        following = self.target.next() if self.target is not None else None
        if following is not None:
            self.target = following
            self._room_wait_since = None
            self._level_clicked = None
            return True
        if self.deferred:
            self.target = self.deferred.pop(0)
            self._room_wait_since = None
            self._level_clicked = None
            return True
        self.target = None
        return False

    def _put_aside(self):
        """Give up on this level for now and come back to it after the others."""
        level = self.target
        if level is not None and level not in self._deferred_once:
            self._deferred_once.add(level)
            self.deferred.append(level)
        self._advance()

    def _finish_round(self):
        """The round for the level we joined has ended."""
        if self._playing is None:
            return
        self.completed.add(self._playing)
        self._playing = None
        self._in_battle = False
        self._advance()

    def observe(self, obs, now):
        if self.paused:
            return Decision(Action.WAIT, "已暂停")
        if self.target is None:
            return Decision(Action.COMPLETE, "全部关卡已完成")
        if obs.screen != Screen.ENTRY_TRANSITION:
            self._entry_transition_since = None
        if obs.screen != Screen.LOADING:
            self._reset_loading()
        if obs.screen == Screen.ENTRY_TRANSITION:
            if self._entry_transition_since is None:
                self._entry_transition_since = now
            if now - self._entry_transition_since >= self.loading_timeout:
                if obs.action_available:
                    return Decision(Action.RETURN_LOBBY, "进入对局过渡页连续超时，返回游戏大厅")
                return Decision(Action.WAIT, "进入对局过渡页连续超时，返回游戏大厅按钮尚未确认")
            return Decision(Action.WAIT, "等待进入对局加载或游戏")
        if obs.screen == Screen.LOADING:
            if obs.loading_progress is None:
                self._reset_loading()
                return Decision(Action.WAIT, "正在加载，进度无法确认")
            if self._loading_progress != obs.loading_progress or self._loading_since is None:
                self._loading_progress = obs.loading_progress
                self._loading_since = now
            if now - self._loading_since >= self.loading_timeout:
                return Decision(Action.RESTART_CLIENT, "加载进度连续两分钟没有变化")
            return Decision(Action.WAIT, "正在加载")
        if obs.screen == Screen.DISCONNECTED:
            return Decision(Action.RESTART_CLIENT, "检测到网络掉线")
        if obs.screen == Screen.FOCUS_REQUIRED:
            return Decision(Action.RESTORE_FOCUS, "检测到焦点提示，先恢复游戏焦点")
        if obs.screen == Screen.LOGIN:
            if obs.action_available:
                return Decision(Action.LOGIN, "检测到游戏登录表单")
            return Decision(Action.WAIT, obs.detail or "请先完成游戏登录")
        if obs.screen == Screen.BATTLE:
            self._in_battle = True
            return Decision(Action.WAIT, "等待本局结束")
        if obs.screen == Screen.UNKNOWN:
            return Decision(Action.WAIT, "画面无法确认，继续观察")
        if obs.screen in (Screen.MAP, Screen.ROOMS) and self._in_battle and self._playing is not None:
            # The round for the level we joined has ended; move on to the next.
            self._finish_round()
            if self.target is None:
                return Decision(Action.COMPLETE, "全部关卡已完成")
        simple = {
            Screen.CLOSED: (Action.START_CLIENT, "启动游戏"),
            Screen.LOGIN: (Action.LOGIN, "登录游戏"),
            Screen.SERVER: (Action.SELECT_SERVER, "选择联通四区"),
            Screen.ACTIVITY: (Action.CLOSE_ACTIVITY, "关闭活动窗口"),
            Screen.NAVIGATION: (Action.NAVIGATE, "进入冒险模式"),
            Screen.CONFIRM: (Action.CONFIRM, "确认结算"),
            Screen.EXIT: (Action.EXIT, "退出结算"),
        }
        if obs.screen in simple:
            action, reason = simple[obs.screen]
            if obs.screen != Screen.CLOSED and not obs.action_available:
                return Decision(Action.WAIT, reason + "：按钮尚未确认")
            return Decision(action, reason)
        if obs.screen == Screen.DIFFICULTY_MENU:
            if obs.selected_level != self.target or not obs.action_available:
                return Decision(Action.WAIT, "等待确认当前关卡和专家选项")
            return Decision(Action.CHOOSE_EXPERT, "选择专家类别")
        if obs.screen == Screen.MAP:
            if obs.outside_target_map:
                if not obs.action_available:
                    return Decision(Action.WAIT, "不在目标章节，上一页按钮无法确认")
                if self._outside_navigation_steps >= 8:
                    return Decision(Action.WAIT, "返回目标章节次数超限，等待人工确认")
                self._outside_navigation_steps += 1
                return Decision(Action.SELECT_PAGE, "从未执行章节向前返回目标章节", -1)
            self._outside_navigation_steps = 0
            if obs.chapter is None or obs.page not in (1, 2):
                return Decision(Action.WAIT, "章节或页码无法确认")
            current = (obs.chapter, obs.page)
            target = (self.target.chapter, self.target.page)
            if current != target:
                return Decision(Action.SELECT_PAGE, "前往目标章节和页面", 1 if current < target else -1)
            if obs.selected_level is not None and obs.selected_level != self.target:
                # The lit node proves another level is selected; pick ours again.
                self._level_clicked = None
                return Decision(Action.SELECT_LEVEL, "选择目标关卡", self.target)
            if self._level_clicked != self.target:
                self._level_clicked = self.target
                return Decision(Action.SELECT_LEVEL, "选择目标关卡", self.target)
            if obs.expert_selected is not True:
                if obs.expert_selected is False and obs.expert_control_available:
                    return Decision(Action.SELECT_EXPERT, "打开难度类别选择")
                return Decision(Action.WAIT, "难度类别或选择按钮无法确认")
            if type(obs.attempts) is not int or obs.attempts < 0:
                return Decision(Action.WAIT, "挑战次数无法确认")
            if obs.attempts == 0:
                self.completed.add(self.target)
                self._advance()
                if self.target is None:
                    return Decision(Action.COMPLETE, "全部关卡已完成")
                return Decision(Action.WAIT, "该关挑战次数为0，进入下一关")
            if not obs.action_available:
                return Decision(Action.WAIT, "房间列表按钮无法确认")
            return Decision(Action.OPEN_ROOMS, "打开房间列表")
        if obs.screen == Screen.ROOMS:
            if obs.detail == 'room_header_unknown':
                return Decision(Action.WAIT, "房间表头尚未确认，等待重新识别")
            # The open panel dims the counter, so it may not be readable here.
            # It was already confirmed on the map screen before the list was
            # opened, and a count of zero still has to skip the level.
            if type(obs.attempts) is int and obs.attempts == 0:
                if obs.action_available:
                    self.completed.add(self.target)
                    self._advance()
                    return Decision(Action.CLOSE_ROOMS, "挑战次数为0，关闭房间列表")
                return Decision(Action.WAIT, "挑战次数为0，等待确认关闭按钮")
            room = choose_room(obs.rooms, self.target)
            if room is not None:
                self._playing = self.target
                self._room_wait_since = None
                return Decision(Action.JOIN_ROOM, "进入符合条件且人数最多的房间", room.position)
            if obs.rooms_at_end is not True:
                return Decision(Action.SCROLL_ROOMS, "查看其他房间")
            # The whole list was seen and no room matched; wait, then move on.
            if self._room_wait_since is None:
                self._room_wait_since = now
            elif now - self._room_wait_since >= self.room_wait_timeout:
                level = self.target
                self._put_aside()
                reason = f"{level.chapter_name}{level.number:02d} 等待符合条件的房间超时，已跳过，稍后补做"
                if self.target is None:
                    return Decision(Action.COMPLETE, reason)
                return Decision(Action.CLOSE_ROOMS, reason)
            return Decision(Action.WAIT, "等待符合条件的房间")
        return Decision(Action.WAIT, "等待可识别的游戏画面")
