@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title OAS 后端 badistricia

set "_root=%~dp0"
set "_pyBin=%_root%toolkit"
set "_GitBin=%_root%toolkit\Git\mingw64\bin"
set "_adbBin=%_root%toolkit\Lib\site-packages\adbutils\binaries"
set "PATH=%_root%toolkit\alias;%_root%toolkit\command;%_pyBin%;%_pyBin%\Scripts;%_GitBin%;%_adbBin%;%PATH%"
set "_PY=%_root%toolkit\python.exe"
set "_SERVER=%_root%server.py"
set "_GIT=%_GitBin%\git.exe"
if not exist "%_GIT%" set "_GIT=C:\Program Files\Git\cmd\git.exe"
set "_PORT=22289"

echo ============================================================
echo  OAS 后端 badistricia
echo  目录: %_root%
echo  地址: http://127.0.0.1:%_PORT%
echo ============================================================
echo.

if not exist "%_PY%" goto :err_python
if not exist "%_SERVER%" goto :err_server
if not exist "%_GIT%" goto :err_git

set "_RUNPID="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":22289" ^| findstr "LISTENING"') do if not defined _RUNPID set "_RUNPID=%%p"
if defined _RUNPID goto :already_running

echo [1/2] 拉取最新代码: origin/badistricia ...
echo.
set "GIT_TERMINAL_PROMPT=0"
"%_GIT%" pull --ff-only origin badistricia
if not errorlevel 1 goto :pull_done
goto :pull_failed

:pull_done
echo.

:start_backend
echo [2/2] 启动后端，详细日志写入 log 目录 ...
echo      保持本窗口打开；按 Ctrl+C 或关闭窗口即停止后端。
echo.
chcp 65001 >nul
"%_PY%" -X utf8 -B "%_SERVER%" --host 127.0.0.1 --port %_PORT%
set "_RC=%errorlevel%"
chcp 936 >nul
echo.
if "%_RC%"=="0" echo [结束] 后端已正常退出。
if "%_RC%"=="-1073741510" echo [结束] 已手动停止后端。
if "%_RC%"=="1" echo [错误] 后端启动失败，退出码 1。请查看 log 目录下最新的 *_server.txt。
if not "%_RC%"=="0" if not "%_RC%"=="1" if not "%_RC%"=="-1073741510" echo [错误] 后端已退出，退出码 %_RC%。常见原因: 端口 %_PORT% 被占用、被手动结束、配置有误。
goto :end

:already_running
echo [提示] 后端已经在运行，端口 %_PORT% 被 PID %_RUNPID% 占用，本次不重复启动。
echo.
echo        图形客户端: 双击桌面 “启动OASX”
echo        网页面板:   http://127.0.0.1:22300
echo.
echo        若要重启: 先结束 PID %_RUNPID% 或关闭它所在的窗口，再双击本快捷方式。
goto :end

:pull_failed
echo.
echo [警告] 上游和你的 fork 都没能更新，用当前代码继续启动。常见原因:
echo        - 你在本地改过代码，git 不会覆盖本地修改
echo        - 网络不通或 GitHub 无法访问
echo.
goto :start_backend

:err_python
echo [错误] 缺少 Python 运行环境: %_PY%
echo        请确认 toolkit 目录完整，或重新解压官方 easy-install 安装包。
goto :end

:err_server
echo [错误] 缺少后端入口: %_SERVER%
echo        请确认本目录是完整的 OAS 主脚本目录。
goto :end

:err_git
echo [错误] 缺少 git: %_GIT%
echo        请确认 toolkit\Git 目录完整。
goto :end

:end
echo.
echo 按任意键关闭本窗口。
pause >nul
exit /b
