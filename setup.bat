@echo off
chcp 65001 >nul
echo [1/3] Creating virtual environment...
python -m venv .venv
if errorlevel 1 (
  echo Failed to create venv. Make sure python is on PATH, or run: python -m venv .venv
  pause
  exit /b 1
)
echo [2/3] Installing dependencies...
call .venv\Scripts\activate
python -m pip install -U pip
pip install -r requirements.txt
echo [3/3] Done.
echo Run the bot with:  试运行全地图.bat   (会自动申请管理员权限)
echo Preview the UI:   预览任务界面.bat
echo Read-only check:  诊断实机画面.bat
pause
