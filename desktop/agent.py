"""Talk to the Windows-MCP server that gives this project a pair of hands.

The Python program in this repository drives the game itself through
`desktop/input.py`.  This module is the other way round: it lets an agent
(ZCode, or a diagnostic script) see the screen and click, by talking to a
Windows-MCP server over HTTP.

Two facts about this machine shape the whole design and are easy to get
wrong, so they are spelled out here rather than left to the caller:

* **The server must be elevated.**  The 4399 launcher starts the game client
  with more rights than an ordinary process, and Windows then refuses cursor
  movement from a lower-integrity process -- `SetCursorPos` returns False with
  a zero error code and the pointer does not move.  `启动MCP服务.bat` starts
  the server with the same elevation as the game.

* **Coordinates are physical.**  The game window is DPI-unaware (96 DPI) while
  the server runs per-monitor aware (144 DPI here), so Windows virtualises
  whatever the server passes to `SetCursorPos` by 96/144.  Logical coordinates
  therefore land two thirds of the way to the intended spot.  Everything this
  module exposes takes *logical* coordinates and converts them, because that
  is the space the rest of this project works in.

The module talks plain HTTP and JSON-RPC; it has no third-party dependency.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional


DEFAULT_URL = 'http://127.0.0.1:8000/mcp'
PROTOCOL_VERSION = '2024-11-05'

# The game's window is DPI-unaware while the server is per-monitor aware, so
# Windows scales coordinates by 96/144.  Ask the server what the real factor
# is instead of hard-coding 1.5.
_FALLBACK_SCALE = 1.5


class McpError(RuntimeError):
    """The server was reachable but refused or failed the call."""


class McpUnavailable(RuntimeError):
    """The server could not be reached at all."""


class WindowsMcp:
    """A small MCP client for the desktop tools this project needs."""

    def __init__(self, url: str = DEFAULT_URL, timeout: float = 60.0):
        self.url = url
        self.timeout = timeout
        self._session: Optional[str] = None
        self._next_id = 0
        self._scale: Optional[float] = None
        self._handshake_done = False

    # -- transport ---------------------------------------------------------

    def _post(self, body: dict) -> Optional[dict]:
        headers = {'Content-Type': 'application/json',
                   'Accept': 'application/json, text/event-stream'}
        if self._session:
            headers['Mcp-Session-Id'] = self._session
        request = urllib.request.Request(self.url, data=json.dumps(body).encode('utf-8'),
                                         headers=headers, method='POST')
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                session = response.headers.get('Mcp-Session-Id')
                if session:
                    self._session = session
                raw = response.read().decode('utf-8', 'replace')
        except urllib.error.URLError as error:
            raise McpUnavailable(
                'Windows-MCP 服务未响应（%s）。请先运行 启动MCP服务.bat，'
                '它需要管理员权限。' % error) from error
        if not raw.strip():
            return None
        # The server may answer as a Server-Sent-Events frame.
        for line in raw.splitlines():
            if line.startswith('data:'):
                return json.loads(line[5:].strip())
        return json.loads(raw)

    def _request(self, method: str, params: Optional[dict] = None) -> dict:
        self._next_id += 1
        reply = self._post({'jsonrpc': '2.0', 'id': self._next_id,
                             'method': method, 'params': params or {}})
        if reply is None:
            raise McpError('服务器没有返回内容（method=%s）' % method)
        if 'error' in reply:
            raise McpError('%s 失败: %s' % (method, reply['error']))
        return reply.get('result', {})

    def _notify(self, method: str, params: Optional[dict] = None) -> None:
        self._post({'jsonrpc': '2.0', 'method': method, 'params': params or {}})

    # -- session -----------------------------------------------------------

    def connect(self) -> 'WindowsMcp':
        """Open a session.  Safe to call more than once."""
        if self._handshake_done:
            return self
        self._request('initialize', {'protocolVersion': PROTOCOL_VERSION,
                                     'capabilities': {},
                                     'clientInfo': {'name': 'ssjj-saas',
                                                    'version': '1'}})
        self._notify('notifications/initialized')
        self._handshake_done = True
        return self

    def list_tools(self) -> list:
        return [tool.get('name') for tool in self._request('tools/list').get('tools', [])]

    def call_tool(self, name: str, arguments: Optional[dict] = None) -> str:
        """Call a tool and return its text, raising when the tool reports failure."""
        result = self._request('tools/call', {'name': name, 'arguments': arguments or {}})
        if result.get('isError'):
            raise McpError('%s 失败: %s' % (name, self._text_of(result)))
        return self._text_of(result)

    @staticmethod
    def _text_of(result: dict) -> str:
        parts = []
        for block in result.get('content', []):
            if block.get('type') == 'text':
                parts.append(block.get('text', ''))
        return '\n'.join(parts)

    # -- coordinate space --------------------------------------------------

    def scale(self) -> float:
        """The factor between physical pixels and this project's logical pixels."""
        if self._scale is None:
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.WinDLL('user32', use_last_error=True)
                user32.GetDpiForWindow.argtypes = [wintypes.HWND]
                user32.GetDpiForWindow.restype = wintypes.UINT
                hwnd = user32.GetDesktopWindow()
                dpi = user32.GetDpiForWindow(hwnd)
                self._scale = (dpi / 96.0) if dpi else _FALLBACK_SCALE
            except Exception:
                self._scale = _FALLBACK_SCALE
        return self._scale

    def to_physical(self, x: int, y: int) -> tuple:
        """Convert a logical point in this project into the server's physical pixels."""
        factor = self.scale()
        return int(round(x * factor)), int(round(y * factor))

    # -- desktop actions ---------------------------------------------------

    def move(self, x: int, y: int) -> str:
        """Move the pointer to a logical point."""
        px, py = self.to_physical(x, y)
        return self.call_tool('Move', {'loc': [px, py]})

    def click(self, x: int, y: int, button: str = 'left', clicks: int = 1) -> str:
        """Click a logical point."""
        px, py = self.to_physical(x, y)
        return self.call_tool('Click', {'loc': [px, py], 'button': button,
                                        'clicks': clicks})

    def type_text(self, text: str) -> str:
        return self.call_tool('Type', {'text': text})

    def shortcut(self, keys: str) -> str:
        return self.call_tool('Shortcut', {'shortcut': keys})

    def screenshot(self, path: Optional[str] = None) -> str:
        """Capture the screen; optionally also write it to ``path``."""
        arguments = {}
        if path:
            arguments['save_path'] = path
        return self.call_tool('Screenshot', arguments)


def connect(url: str = DEFAULT_URL, timeout: float = 60.0) -> WindowsMcp:
    """Open a session against a running Windows-MCP server."""
    return WindowsMcp(url=url, timeout=timeout).connect()
