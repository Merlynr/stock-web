@echo off
cd /d "%~dp0"
python xiaoman.py
if errorlevel 1 pause
