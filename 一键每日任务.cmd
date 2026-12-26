@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title OAS 一键每日任务 (badistricia)

set "_root=%~dp0"
set "_pyBin=%_root%toolkit"
set "_GitBin=%_root%toolkit\Git\mingw64\bin"
set "_adbBin=%_root%toolkit\Lib\site-packages\adbutils\binaries"
set "PATH=%_root%toolkit\alias;%_root%toolkit\command;%_pyBin%;%_pyBin%\Scripts;%_GitBin%;%_adbBin%;%PATH%"
set "_PY=%_root%toolkit\python.exe"

if not exist "%_PY%" (
    echo [错误] 缺少 Python 运行环境: %_PY%
    pause >nul
    exit /b 1
)

chcp 65001 >nul
"%_PY%" -X utf8 -B "%_root%daily_runner.py" %*
set "_RC=%errorlevel%"
chcp 936 >nul

echo.
if "%_RC%"=="0" (
    echo [完成] 每日批跑任务已全部完成并正常退出。
) else (
    echo [警告] 每日批跑任务结束，存在失败项（退出码 %_RC%），请查看 log\daily_runs 与 log\error。
)
exit /b %_RC%
