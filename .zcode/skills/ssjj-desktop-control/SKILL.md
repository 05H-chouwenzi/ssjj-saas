---
name: ssjj-desktop-control
description: 让 ZCode 实际操控《生死狙击》客户端的方法。含 Windows-MCP 接入、提权要求、DPI 坐标换算与光标捕获陷阱。
metadata:
  type: project
---

ZCode 要动手操作游戏客户端时走这条路。**已在本机实测打通**（2026-12-27）。

## 现状：两条腿

- **ZCode 自带的 `computer-use` 插件是空壳**，别用。它的 `startInProcessComputerUseBroker` 直接抛
  `CuaHelperError("Computer Use is not available in this build.")`，且 `native/ax_native.node` 与
  打包版 `resources/tools/cua-helper/` 在本机都不存在。开了插件也起不来。
- **第三方 `CursorTouch/Windows-MCP`（13259 星，MIT）可用**，本项目用它。

## 接入步骤

**1. 安装**
```powershell
uv tool install windows-mcp
```
装在 `%APPDATA%\Roaming\uv\tools\windows-mcp`，与本仓库无关，不需要入库。

**2. 以管理员身份常驻**
用仓库根目录的 `启动MCP服务.bat`：它先自检权限，不够就 UAC 提权重启，然后
`windows-mcp serve --transport streamable-http --host 127.0.0.1 --port 8000`。

> 端点是 `http://127.0.0.1:8000/mcp`，**不带尾斜杠**（带斜杠返回 307）。
> MCP 协议握手用 `Content-Type: application/json` + `Accept: application/json, text/event-stream`，
> 响应可能是 SSE 帧（每行 `data:` 前缀）。

**3. 配置 ZCode**（写 `~/.zcode/cli/config.json`，不要写进仓库）
```json
{"mcp": {"servers": {"windows": {"type": "http", "url": "http://127.0.0.1:8000/mcp"}}}}
```

## 三个必踩的坑

**① 必须提权。** 游戏由 4399 启动器以更高权限拉起，低权限进程 `SetCursorPos` 被系统静默拒绝
（返回 False、error=0、鼠标不动）。所以 MCP 服务必须和游戏同级权限。

**② 坐标必须给物理像素。** 游戏窗口是 DPI-Unaware(96)，MCP 进程是 PerMonitor(144)，
Windows 会按 96/144 = 0.667 虚拟化坐标。给逻辑坐标会偏 1/3。
**问物理坐标（逻辑 × 1.5）才精确命中**：问 (1279,684) → 光标准确落在游戏逻辑中心 (853,456)。
可用 `DisplayInventory` 工具读 `scale` 字段确认当前缩放。

**③ 游戏会自己锁光标。** 游戏在前台时把光标捕获到渲染中心（实测锁在 (569,304)），
此时任何进程都移不动它；把焦点切到别的窗口即可正常移动。
这不是权限问题，别往权限方向查。

## 工具速查

`Click` `Move` `Type` `Shortcut` `Screenshot` `Snapshot` `App` `DisplayInventory`
（`Snapshot` 带 UI 树和元素标签，`Screenshot` 更快；元素操作优先于坐标）

## 与仓库现有工具的分工

仓库里的 Python 程序（`试运行全地图.bat`）负责**批量通关**：快、稳、可无人值守、有 215 个测试守着。
ZCode 经 MCP 适合做**一次性诊断与临时操作**（识别失效时自己看一眼、自己点两下）。

两条路线**不改同一份文件**——MCP 服务与配置都在仓库外，所以不需要为它们建副本或分支。

相关：[[ssjj-recalibration]]
