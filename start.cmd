@echo off
cd /d "%~dp0"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" server\app.py --open
) else (
  python server\app.py --open
)
pause
