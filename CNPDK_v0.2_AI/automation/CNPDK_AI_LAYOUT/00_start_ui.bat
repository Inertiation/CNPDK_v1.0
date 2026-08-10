@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 ui_app.py
) else (
  python ui_app.py
)
if errorlevel 1 pause
