@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" server\app.py --mock --open
) else (
  where python >nul 2>nul
  if errorlevel 1 (
    echo 未找到 Python，请使用便携包或安装 Python 3.8 以上版本
    pause
    exit /b 1
  )
  python server\app.py --mock --open
)
pause
