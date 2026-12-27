# -*- coding: utf-8 -*-
"""本地进度窗口：只传递控制请求和显示状态，不执行游戏操作。

接入方式（Tk 窗口须在主线程创建和运行）::

    gui = ProgressGUI(on_start=controller.start, on_pause=controller.pause)
    # 将 gui 交给控制器，随后在主线程调用 gui.run()。

回调在单个后台线程串行调用：on_start(resume: bool) 和 on_pause()。
回调应尽快提交请求并返回；控制器在开始或恢复时必须重新识别当前游戏
状态，在确认后调用 report_state('running')；在安全点真正暂停后调用
report_state('paused')。失败时先停止操作，再报告 'error'；结束报告
'idle'。请求期间按钮禁用，直到对应状态或 error/idle 到达。控制器必须
负责响应暂停、停止操作及处理窗口关闭后的生命周期。

控制器可在任意线程调用 report_progress、report_state 和 log；它们只
向队列发送消息，Tk 更新均在主线程进行。GUI 不接受密码输入，不将
日志写入文件。调用方不得将密码、令牌等敏感信息传入任何显示字段或日志。
独立运行时仅展示未连接状态，不会启动控制器或执行任何游戏操作。
"""

import queue
import re
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, scrolledtext, ttk

from ui.login_dialog import GameLoginDialog


# The size the interface was designed at; every font and padding is derived
# from the ratio between the window and this size.
_BASE_WIDTH = 620
_BASE_HEIGHT = 450
# How long the window has to be still before the interface is rebuilt.
_SCALE_SETTLE_MS = 120


class ProgressGUI:
    """状态展示与控制器之间的线程安全桥接。"""

    _STATE_LABELS = {
        "idle": "空闲",
        "running": "运行中",
        "paused": "已暂停",
        "error": "错误",
    }
    _FIELDS = ("chapter", "level", "attempts", "completed", "deferred")
    _SECRET = re.compile(
        r"(?i)(password|passwd|pwd|token|密码|口令)(\s*[:=：]\s*)([^\s,，;；]+)"
    )

    def __init__(self, on_start=None, on_pause=None, on_credentials=None, load_credentials=None,
                 on_secondary_save=None, load_secondary=None, prepare_start=None):
        if (on_start is None) != (on_pause is None):
            raise ValueError("on_start 和 on_pause 必须同时提供")
        if on_start is not None and (not callable(on_start) or not callable(on_pause)):
            raise TypeError("控制回调必须可调用")
        self._connected = on_start is not None
        self._on_start = on_start
        self._on_pause = on_pause
        if prepare_start is not None and not callable(prepare_start):
            raise TypeError('开始前焦点交接回调必须可调用')
        self._prepare_start = prepare_start
        if on_credentials is not None and not callable(on_credentials):
            raise TypeError('游戏账号回调必须可调用')
        self._on_credentials = on_credentials
        if load_credentials is not None and not callable(load_credentials):
            raise TypeError('游戏账号读取回调必须可调用')
        self._load_credentials = load_credentials
        for callback in (on_secondary_save, load_secondary):
            if callback is not None and not callable(callback):
                raise TypeError('二级密码回调必须可调用')
        self._on_secondary_save = on_secondary_save
        self._load_secondary = load_secondary
        self._events = queue.Queue()
        self._commands = queue.Queue()
        self._state = "idle"
        self._pending = None
        self._closed = False

        self.root = tk.Tk()
        self.root.title("任务进度")
        self.root.geometry("620x450")
        self.root.minsize(480, 340)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._style = ttk.Style(self.root)
        self._scale = 1.0
        self._applied_size = 0
        self._scale_job = None
        self._build_ui()
        self.root.bind("<Configure>", self._on_resize)
        if self._connected:
            threading.Thread(target=self._command_worker, daemon=True).start()
            self._append_log("控制器已连接，等待开始。")
        else:
            self._append_log("未连接控制器，当前仅供查看。")
        self._refresh_controls()
        self._pump_id = self.root.after(100, self._pump_events)

    def _build_ui(self):
        self._style.configure("App.TLabel", font=("Microsoft YaHei UI", 10))
        self._style.configure("AppTitle.TLabel", font=("Microsoft YaHei UI", 16, "bold"))
        self._style.configure("App.TButton", font=("Microsoft YaHei UI", 10))
        self._style.configure("App.TLabelframe", font=("Microsoft YaHei UI", 10))
        frame = ttk.Frame(self.root, padding=14, style="App.TFrame")
        frame.pack(fill="both", expand=True)
        button_options = {"style": "App.TButton", "width": 10}
        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="任务进度", style="AppTitle.TLabel").pack(side="left")
        self._status = tk.StringVar(value="空闲" if self._connected else "未连接控制器")
        ttk.Label(header, textvariable=self._status, style="App.TLabel").pack(side="right")
        self._topmost = tk.BooleanVar(master=self.root, value=True)
        self.root.attributes('-topmost', True)
        self._topmost_button = ttk.Button(
            header, text="已置顶", command=self._toggle_topmost, **button_options,
        )
        self._topmost_button.pack(side="left", padx=(12, 0))

        details = ttk.LabelFrame(frame, text="当前进度", padding=10, style="App.TLabelframe")
        details.pack(fill="x")
        self._values = {}
        for index, (key, label) in enumerate((
            ("chapter", "当前章节"), ("level", "关卡"),
            ("attempts", "挑战次数"), ("completed", "完成数量"),
            ("deferred", "待补关卡"),
        )):
            row, column = divmod(index, 2)
            cell = ttk.Frame(details)
            cell.grid(row=row, column=column, sticky="ew", padx=4, pady=5)
            ttk.Label(cell, text=label + "：", style="App.TLabel").pack(side="left")
            self._values[key] = tk.StringVar(value="—")
            ttk.Label(cell, textvariable=self._values[key], style="App.TLabel").pack(side="left")
        details.columnconfigure(0, weight=1)
        details.columnconfigure(1, weight=1)

        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=12)
        self._start_button = ttk.Button(controls, text="开始", command=self._start, **button_options)
        self._start_button.pack(side="left", padx=(0, 8))
        self._pause_button = ttk.Button(controls, text="暂停", command=self._pause, **button_options)
        self._pause_button.pack(side="left", padx=(0, 8))
        if self._on_credentials is not None:
            ttk.Button(controls, text='设置游戏登录', command=self._set_game_credentials,
                       style="App.TButton").pack(side='right')
        log_header = ttk.Frame(frame)
        log_header.pack(fill="x")
        ttk.Label(log_header, text="日志（仅本次窗口内显示；选中后 Ctrl+C 复制）",
                  style="App.TLabel").pack(side="left")
        self._clear_log_button = ttk.Button(log_header, text="清空日志", command=self._clear_log,
                                            style="App.TButton")
        self._clear_log_button.pack(side="right")
        self._footer = ttk.Frame(frame)
        self._footer.pack(side="bottom", fill="x", pady=(8, 0))
        self._hint_label = ttk.Label(
            self._footer, text="游戏内 F8 开始/恢复 · F9 暂停\n置顶窗口请勿遮挡游戏按钮",
            foreground="#666666", justify="left", wraplength=420, style="App.TLabel",
        )
        self._hint_label.pack(anchor="w")
        self._log_view = scrolledtext.ScrolledText(frame, height=10, wrap="word", state="disabled",
                                                  font=("Consolas", 9))
        self._log_view.pack(fill="both", expand=True, pady=(5, 0))

    def _on_resize(self, event=None):
        """Wait for the drag to settle before the interface is rebuilt.

        A drag reports every pixel, and rebuilding the styles each time makes
        the window stutter.  The work is therefore postponed until the size
        has been still for a moment.
        """
        if event is not None and event.widget is not self.root:
            return
        if self._scale_job is not None:
            try:
                self.root.after_cancel(self._scale_job)
            except Exception:
                pass
        self._scale_job = self.root.after(_SCALE_SETTLE_MS, self._apply_scale)

    def _apply_scale(self, event=None, width=None, height=None):
        """Scale the text and the padding with the window.

        Tk has no notion of a scaled widget, so every font and padding is
        derived from the window size and applied through the style sheet.
        """
        self._scale_job = None
        if event is not None and event.widget is not self.root:
            return
        if width is None:
            width = max(self.root.winfo_width(), 1)
        if height is None:
            height = max(self.root.winfo_height(), 1)
        scale = min(max(min(width / _BASE_WIDTH, height / _BASE_HEIGHT), 0.75), 2.0)
        size = max(int(round(10 * scale)), 8)
        if size == self._applied_size:
            # The text size did not change, so nothing has to be rebuilt.
            self._scale = scale
            return
        self._scale = scale
        self._applied_size = size
        title = max(int(round(16 * scale)), 11)
        self._style.configure("App.TLabel", font=("Microsoft YaHei UI", size))
        self._style.configure("AppTitle.TLabel", font=("Microsoft YaHei UI", title, "bold"))
        self._style.configure("App.TButton", font=("Microsoft YaHei UI", size),
                               padding=(max(int(4 * scale), 2), max(int(3 * scale), 1)))
        self._style.configure("App.TLabelframe", font=("Microsoft YaHei UI", size),
                               padding=max(int(8 * scale), 4))
        self._style.configure("App.TFrame", padding=max(int(14 * scale), 6))
        self._log_view.configure(font=("Consolas", max(int(round(9 * scale)), 7)))
        self._hint_label.configure(wraplength=max(int(420 * scale), 200))

    def run(self):
        """在创建窗口的主线程运行 Tk 事件循环。"""
        self.root.mainloop()

    def report_progress(self, *, chapter=None, level=None, attempts=None, completed=None,
                       deferred=None):
        """提交进度更新；None 表示保留原值。请勿传入敏感信息。"""
        values = dict(chapter=chapter, level=level, attempts=attempts, completed=completed,
                      deferred=deferred)
        self._events.put(("progress", {k: str(v) for k, v in values.items() if v is not None}))

    def report_state(self, state, message=""):
        """报告控制器已确认的 idle/running/paused/error 状态，可选说明不得含敏感信息。"""
        if state not in self._STATE_LABELS:
            raise ValueError("未知控制器状态")
        self._events.put(("state", (state, str(message))))

    def log(self, message):
        """提交一条仅在窗口中显示的日志；调用方不得传入密码或令牌。"""
        self._events.put(("log", str(message)))

    def _command_worker(self):
        while True:
            command = self._commands.get()
            if command is None:
                return
            name, resume = command
            try:
                if name == "start":
                    self._on_start(resume)
                else:
                    self._on_pause()
            except Exception:
                # 异常文本可能包含控制器凭据，故不显示或记录。
                self._events.put(("callback_error", name))

    def request_credentials(self, callback):
        """Prompt only after the game login screen has been detected."""
        if callable(callback):
            self._events.put(('request_game_credentials', callback))

    def _ask_game_credentials(self, callback):
        try:
            credential = self._load_credentials() if self._load_credentials else None
            load_secondary = getattr(self, '_load_secondary', None)
            secondary = load_secondary() if load_secondary else ''
        except Exception:
            messagebox.showerror('游戏登录', '无法读取已保存的登录信息，请稍后重试。', parent=self.root)
            return
        dialog = GameLoginDialog(self.root, callback, credential=credential,
                                 secondary_password=secondary,
                                 on_secondary_save=getattr(self, '_on_secondary_save', None))
        del credential, secondary
        if dialog.show():
            self._append_log('游戏登录设置已保存。')

    def _set_game_credentials(self):
        if self._on_credentials is None or self._state not in ('idle', 'paused', 'error'):
            return
        self._ask_game_credentials(self._on_credentials)

    def request_control(self, command):
        # Hotkey thread submits only a fixed command; Tk work stays on its thread.
        if command in ('start', 'pause'):
            self._events.put(('hotkey', command))

    def _start(self, from_hotkey=False):
        if not self._connected or self._pending or self._state not in ("idle", "paused", "error"):
            return
        resume = self._state == "paused"
        self._pending = "running"
        if resume:
            self._values["chapter"].set("—")
            self._values["level"].set("—")
        self._status.set("等待控制器重新识别状态…")
        self._append_log("已请求恢复，等待重新识别。" if resume else "已请求开始，等待识别状态。")
        self._refresh_controls()
        if from_hotkey:
            self._finish_start(resume, True)
        else:
            # Finish the tool's mouse-up/activation event before handing focus
            # to the game, or Tk/Windows can reactivate this window afterwards.
            self.root.after(150, lambda: self._finish_start(resume, False))

    def _finish_start(self, resume, from_hotkey):
        if self._closed or self._pending != 'running':
            return
        if from_hotkey:
            self._append_log('[控制] 收到F8：保持游戏前台，从当前画面开始观察。')
        elif self._prepare_start is not None:
            try:
                foreground = self._prepare_start()
                self._append_log('[焦点交接] 已请求游戏前台。' if foreground else
                                 '[焦点交接] 自动交接未成功；可切到游戏后按F8开始，不必回到工具窗口。')
            except Exception:
                self._append_log('[焦点交接] 请求失败；可切到游戏后按F8开始。')
        self._commands.put(("start", resume))

    def _pause(self):
        if not self._connected or self._pending not in (None, 'running'):
            return
        if self._pending != 'running' and self._state not in ('running', 'unknown'):
            return
        self._pending = "paused"
        self._status.set("等待控制器暂停…")
        self._append_log("已请求暂停，等待控制器确认。")
        self._refresh_controls()
        self._commands.put(("pause", False))

    def _refresh_controls(self):
        ready = self._connected and self._pending is None
        self._start_button.configure(
            text="恢复" if self._state == "paused" else "开始",
            state="normal" if ready and self._state in ("idle", "paused", "error") else "disabled",
        )
        self._pause_button.configure(state="normal" if ready and self._state in ("running", "unknown") else "disabled")

    def _toggle_topmost(self):
        # 只改变窗口层级，不激活窗口、不捕获游戏输入。
        topmost = not self._topmost.get()
        self.root.attributes('-topmost', topmost)
        self._topmost.set(topmost)
        self._topmost_button.configure(text="已置顶" if topmost else "窗口置顶")

    def _clear_log(self):
        self._log_view.configure(state="normal")
        self._log_view.delete("1.0", "end")
        self._log_view.configure(state="disabled")

    def _append_log(self, message):
        message = self._SECRET.sub(r"\1\2[已隐藏]", message)
        timestamp = datetime.now().strftime("%H:%M:%S")
        lines_to_add = message.rstrip().splitlines() or [""]
        self._log_view.configure(state="normal")
        self._log_view.insert("end", "".join(f"[{timestamp}] {line}\n" for line in lines_to_add))
        # 限制窗口内存占用；不在磁盘保存。
        lines = int(self._log_view.index("end-1c").split(".")[0])
        if lines > 501:
            self._log_view.delete("1.0", f"{lines - 500}.0")
        self._log_view.see("end")
        self._log_view.configure(state="disabled")

    def _pump_events(self):
        for _ in range(200):
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            if kind == 'hotkey':
                if payload == 'start':
                    self._start(from_hotkey=True)
                else:
                    self._pause()
            elif kind == 'request_game_credentials':
                self._pending = None
                self._state = 'paused'
                self._status.set('等待游戏账号输入')
                self._refresh_controls()
                self._ask_game_credentials(payload)
            elif kind == "progress":
                for key, value in payload.items():
                    self._values[key].set(value)
            elif kind == "log":
                self._append_log(payload)
            elif kind == "callback_error":
                self._pending = None
                # 回调可能在报错前已提交请求，不能假设控制器已停止。
                self._state = "unknown"
                self._status.set("控制器状态未知，请请求暂停")
                self._append_log("控制回调出错；请暂停并等待控制器确认。")
                self._refresh_controls()
            elif kind == "state":
                state, message = payload
                self._state = state
                if self._pending is None or state in (self._pending, "error", "idle"):
                    self._pending = None
                    self._status.set(self._STATE_LABELS[state])
                if message:
                    self._append_log(message)
                self._refresh_controls()
        if not self._closed:
            self._pump_id = self.root.after(100, self._pump_events)

    def _close(self):
        if self._connected and (self._pending or self._state in ("running", "unknown")):
            messagebox.showinfo("请先暂停", "请先暂停并等待控制器确认，再关闭窗口。", parent=self.root)
            return
        self._closed = True
        self.root.after_cancel(self._pump_id)
        if self._connected:
            self._commands.put(None)
        self.root.destroy()


if __name__ == "__main__":
    ProgressGUI().run()
