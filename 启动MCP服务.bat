@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="elevated" goto :run
rem Windows-MCP 必须与游戏客户端处于同等权限,否则 SetCursorPos 会被系统静默拒绝
rem (Windows 拒绝低权限进程在高权限窗口上移动鼠标,error=0)。
".venv\Scripts\python.exe" -c "import ctypes,sys; sys.exit(0 if ctypes.windll.shell32.IsUserAnAdmin() else 1)" 2>nul
if not errorlevel 1 goto :run
powershell.exe -NoProfile -Command "try { Start-Process -FilePath '%~f0' -ArgumentList 'elevated' -Verb RunAs -ErrorAction Stop } catch { Write-Host '需要管理员权限：请在弹出的用户账户控制提示中选择"是"。'; exit 1 }"
if errorlevel 1 pause
exit /b
:run
set "WMCP=%APPDATA%\uv\tools\windows-mcp\Scripts\windows-mcp.exe"
if not exist "%WMCP%" (
    echo 未找到 windows-mcp，请先执行: uv tool install windows-mcp
    pause
    exit /b 1
)
echo 正在以管理员权限启动 Windows-MCP（HTTP 模式，127.0.0.1:8000）...
start "" "%WMCP%" serve --transport streamable-http --host 127.0.0.1 --port 8000
rem 不加 pause：提权窗口会因此阻塞，服务虽已启动但窗口不返回，容易被误判为失败。
echo 已启动。ZCode 的 MCP 配置请指向 http://127.0.0.1:8000/mcp
timeout /t 3 >nul
exit /b 0
