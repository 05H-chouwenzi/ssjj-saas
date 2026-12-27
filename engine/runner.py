"""Thread-safe bridge between desktop controls and the adventure rules."""
import threading
import time

from typing import Optional
from engine.controller import AdventureController
from core.model import Action, CredentialsRequired, Screen
from desktop.input import InputRejected
from engine.trace import (ACTION_NAMES, DIAGNOSTICS, ActionReceipt,
                              action_confirmed, blocked_reason, observation_summary)


class AdventureRunner:
    def __init__(self, adapter, sink, interval=1.0, focus_failure_timeout=60.0, max_focus_attempts=8):
        self.adapter = adapter
        self.sink = sink
        self.interval = interval
        self.focus_failure_timeout = focus_failure_timeout
        self.max_focus_attempts = max_focus_attempts
        self._focus_failure_since = None
        self._focus_attempts = 0
        self.controller = AdventureController()
        self._lock = threading.RLock()
        self._enabled = threading.Event()
        self._closed = threading.Event()
        self._last_action = None
        self._last_action_at = 0.0
        self._last_reason = None
        self._needs_confirmation = False
        self._last_observation_summary = None
        self._last_observation_at = 0.0
        self._step = 0
        self._awaiting = None
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def start(self, resume=False):
        with self._lock:
            if self._closed.is_set():
                raise RuntimeError('控制器已关闭')
            self.controller.resume()
            self._last_action = None
            self._last_action_at = 0.0
            self._last_reason = None
            self._last_observation_summary = None
            self._awaiting = None
            self._focus_failure_since = None
            self._focus_attempts = 0
            self._needs_confirmation = True
            self.sink.log('[控制] ' + ('恢复任务：先重新识别当前画面' if resume else '开始任务：先查找游戏窗口'))
            if not self._check_privileges():
                # Without the rights to move the mouse no click can succeed,
                # so the run is not started at all.
                self.sink.report_state('paused', '[权限] 工具权限低于游戏，无法点击，已停止')
                return
            self._enabled.set()

    def pause(self):
        self._enabled.clear()
        with self._lock:
            self.controller.pause()
            self._last_action = None
            self._needs_confirmation = False
            self._awaiting = None
            self.sink.report_state('paused', '[控制] 已暂停，后续自动操作停止')

    def close(self):
        self.pause()
        self._closed.set()
        self._enabled.set()
        self._worker.join(timeout=5)

    def _check_privileges(self):
        """Say so when the game outranks this tool.

        Windows refuses to place the cursor over a window that runs with a
        higher integrity level, so every click would fail with a message that
        says nothing about the cause.
        """
        try:
            from desktop.privileges import owns_more_rights, window_process_id
            locator = getattr(self.adapter, 'locator', None)
            window = locator() if callable(locator) else None
            if window is None:
                return True
            if owns_more_rights(window_process_id(window)) is True:
                self.sink.log('[权限] 游戏以更高权限运行，Windows 会拒绝本工具移动鼠标。'
                              '请改用「管理员启动.bat」以管理员身份启动本工具。')
                return False
        except Exception:
            pass
        return True

    def _report_progress(self, observation):
        target = self.controller.target
        attempts = observation.attempts if observation.selected_level == target else None
        self.sink.report_progress(chapter=target.chapter_name if target else '全部完成',
                                  level=target.name if target else '全部完成',
                                  attempts=attempts if attempts is not None else '—',
                                  completed=len(self.controller.completed),
                                  deferred=len(self.controller.deferred))

    def _resume_after_credentials(self, provide, username, password):
        try:
            provide(username, password)
            self.start(resume=True)
        finally:
            del username, password

    def _trace_observation(self, observation, now, duration):
        summary = observation_summary(observation)
        code = getattr(self.adapter, 'diagnostic_code', None)
        diagnostic = DIAGNOSTICS.get(code)
        extra = getattr(self.adapter, 'last_diagnostic', None)
        # Dispatcher diagnostics are fixed, non-secret reason codes, never raw OCR.
        if isinstance(extra, str):
            diagnostic_steps = [DIAGNOSTICS[part] for part in extra.split(';') if part in DIAGNOSTICS]
            if diagnostic_steps:
                diagnostic = '；'.join(diagnostic_steps)
        if diagnostic:
            summary += ' | ' + diagnostic
        signature = (summary, getattr(self.adapter, 'frame_size', None))
        if signature != self._last_observation_summary or now - self._last_observation_at >= 10:
            self.sink.log('[识别] ' + summary + f' | 本轮耗时={duration:.1f}秒')
            size = getattr(self.adapter, 'frame_size', None)
            if isinstance(size, tuple) and len(size) == 2 and all(type(n) is int for n in size):
                self.sink.log(f'[窗口] 当前截图尺寸={size[0]}×{size[1]}')
            self._last_observation_summary = signature
            self._last_observation_at = now
        if self._awaiting is not None:
            decision, previous, sent_at, warned = self._awaiting
            if action_confirmed(decision, previous, observation):
                self.sink.log('[确认] ' + ACTION_NAMES[decision.action] + '：下一帧已观察到对应变化')
                self._awaiting = None
            elif not warned and now - sent_at >= 10:
                self.sink.log('[待确认] ' + ACTION_NAMES[decision.action] + '已发出，但尚未观察到预期画面变化')
                self._awaiting = (decision, previous, sent_at, True)

    def _focus_recovery_blocked(self, observation, now):
        code = getattr(self.adapter, 'diagnostic_code', None)
        if code in ('focus_failed', 'focus_backoff'):
            if self._focus_failure_since is None:
                self._focus_failure_since = now
            if now - self._focus_failure_since >= self.focus_failure_timeout:
                self._pause_for_focus('Windows持续拒绝把游戏置于前台')
                return True
        else:
            self._focus_failure_since = None
        if observation.screen not in (Screen.UNKNOWN, Screen.FOCUS_REQUIRED):
            self._focus_attempts = 0
        if self._focus_attempts >= self.max_focus_attempts and observation.screen in (
                Screen.UNKNOWN, Screen.FOCUS_REQUIRED):
            self._pause_for_focus('已发送两次恢复焦点输入，但未确认提示消失')
            return True
        return False

    def _pause_for_focus(self, reason):
        self._enabled.clear()
        self.controller.pause()
        self._last_action = None
        self._awaiting = None
        self.sink.report_state('paused', '[焦点阻塞] ' + reason + '，已停止自动点击。')
        self.sink.log('[需要处理] 将工具移出游戏按钮区域；切到游戏点击继续提示，确认消失后再恢复任务。')

    def _run(self):
        while not self._closed.is_set():
            if not self._enabled.wait(0.2):
                continue
            if self._closed.is_set():
                break
            try:
                began = time.monotonic()
                observation = self.adapter.observe()
                with self._lock:
                    if not self._enabled.is_set() or self._closed.is_set():
                        continue
                    now = time.monotonic()
                    if self._needs_confirmation:
                        self._needs_confirmation = False
                        self.sink.report_state('running', '[控制] 已开始观察；运行中不等于已完成游戏操作')
                    self._trace_observation(observation, now, now - began)
                    if self._focus_recovery_blocked(observation, now):
                        continue
                    decision = self.controller.observe(observation, now)
                    self._report_progress(observation)
                    if decision.reason != self._last_reason:
                        self.sink.log(('[等待] ' if decision.action is Action.WAIT else '[计划] ') + decision.reason)
                        self._last_reason = decision.reason
                    if decision.action is Action.COMPLETE:
                        self._enabled.clear()
                        self.controller.pause()
                        summary = (f'[完成] {decision.reason}；已完成 '
                                   f'{len(self.controller.completed)} 关，待补 '
                                   f'{len(self.controller.deferred)} 关')
                        self.sink.report_state('idle', summary)
                    elif decision.action is Action.WAIT:
                        self._last_action = None
                    else:
                        fingerprint = (observation, decision)
                        retryable = decision.action in {
                            Action.SELECT_PAGE, Action.SELECT_LEVEL, Action.SELECT_EXPERT,
                            Action.CHOOSE_EXPERT, Action.OPEN_ROOMS, Action.CLOSE_ROOMS,
                            Action.SCROLL_ROOMS, Action.SELECT_SERVER, Action.CLOSE_ACTIVITY,
                            Action.NAVIGATE, Action.RESTORE_FOCUS, Action.RETURN_LOBBY,
                        }
                        delay = 3.0 if decision.action is Action.SCROLL_ROOMS else 5.0
                        should_execute = (fingerprint != self._last_action or
                                          (retryable and now - self._last_action_at >= delay))
                        if should_execute:
                            self._step += 1
                            name = ACTION_NAMES.get(decision.action, '未确认动作')
                            self.sink.log(f'[执行 #{self._step}] {name}：点击前重新核实画面与目标')
                            try:
                                receipt = self.adapter.execute(decision, observation)
                            except NotImplementedError as error:
                                self.sink.log(f'[跳过 #{self._step}] ' + blocked_reason(error))
                            else:
                                if isinstance(receipt, ActionReceipt):
                                    self.sink.log(f'[已发送 #{self._step}] ' + receipt.summary())
                                    if decision.action is Action.RESTORE_FOCUS:
                                        self._focus_attempts += 1
                                    self._awaiting = (decision, observation, time.monotonic(), False)
                                else:
                                    self.sink.log(f'[返回 #{self._step}] 执行器已返回，未提供输入回执，不能确认操作成功')
                            self._last_action = fingerprint
                            self._last_action_at = time.monotonic()
            except InputRejected as error:
                with self._lock:
                    self._enabled.clear()
                    self.controller.pause()
                    self._last_action = None
                    self._awaiting = None
                    self.sink.report_state('paused', '[输入失败] ' + error.safe_message())
                    self.sink.log('[未发送] 未获得完整输入回执，不会把这次动作记作成功。')
            except CredentialsRequired:
                with self._lock:
                    self._enabled.clear()
                    self.controller.pause()
                    self._last_action = None
                    self.sink.report_state('paused', '[登录] 检测到游戏登录表单，尚未设置游戏账号')
                    request = getattr(self.sink, 'request_credentials', None)
                    provide = getattr(self.adapter, 'provide_game_credentials', None)
                    if request is not None and provide is not None:
                        request(lambda username, password: self._resume_after_credentials(provide, username, password))
                    else:
                        self.sink.log('[登录] 请手动登录后点击恢复')
            except Exception:
                with self._lock:
                    self._enabled.clear()
                    self.controller.pause()
                    self.sink.report_state('error', '[错误] 截图、识别或输入组件出错，已暂停；未输出可能含密码的异常原文')
            self._closed.wait(self.interval)
