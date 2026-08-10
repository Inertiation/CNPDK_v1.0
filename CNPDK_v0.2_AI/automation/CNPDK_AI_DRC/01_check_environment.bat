@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 run.py check --config config.json
) else (
  python run.py check --config config.json
)
echo.
pause
