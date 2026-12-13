@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw win_monitor_widget.py
) else (
  python win_monitor_widget.py
)
