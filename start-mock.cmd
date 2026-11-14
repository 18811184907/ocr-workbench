@echo off
cd /d "%~dp0"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" server\app.py --mock --open
) else (
  python server\app.py --mock --open
)
pause
