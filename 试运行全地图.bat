@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="elevated" goto :run
rem 游戏客户端以管理员权限运行，Windows 不允许普通权限的进程在它上面移动鼠标，
rem 因此这里先取得管理员权限。
".venv\Scripts\python.exe" -c "import ctypes,sys; sys.exit(0 if ctypes.windll.shell32.IsUserAnAdmin() else 1)" 2>nul
if not errorlevel 1 goto :run
powershell.exe -NoProfile -Command "try { Start-Process -FilePath '%~f0' -ArgumentList 'elevated' -Verb RunAs -ErrorAction Stop } catch { Write-Host '需要管理员权限：请在弹出的用户账户控制提示中选择“是”。'; exit 1 }"
if errorlevel 1 pause
exit /b
:run
if not exist ".venv\Scripts\pythonw.exe" (
    echo Python virtual environment not found. Run setup.bat first.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0adventure_live.py"
