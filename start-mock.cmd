@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if not defined PY (
  where python >nul 2>nul
  if errorlevel 1 (
    echo 未找到 Python，请使用便携包或安装 Python 3.8 以上版本
    pause
    exit /b 1
  )
  set "PY=python"
)
rem 首次运行：初始化数据库并创建管理员账号（数据保存在本目录 data 下）
if not exist "%~dp0data\ocr.db" (
  echo 首次运行，需要创建管理员账号。
  "%PY%" server\manage.py init
  if errorlevel 1 (
    echo 初始化失败，请检查上方提示
    pause
    exit /b 1
  )
)
"%PY%" server\app.py --mock --open
pause
