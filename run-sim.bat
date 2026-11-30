@echo off
REM 在电脑上跑调音器（外观和官方 template_app 一样）
REM 用法：双击直接跑；没有麦克风会自动切到演示信号
setlocal EnableDelayedExpansion
cd /d "%~dp0"

REM ---------- 1. 找一个装了 pygame 的 Python ----------
REM 本机可能同时有多个 Python（系统装的、商店版、绿色版），
REM 双击时 `python` 指向哪个不确定，所以要逐个试。
set "PY="
set "PYVER="
for %%C in ("py -3.14" "py -3.13" "py -3.12" "py -3.11" "py -3" "python" "python3") do (
    if not defined PY (
        %%~C -c "import pygame" >nul 2>&1
        if not errorlevel 1 (
            set "PY=%%~C"
            for /f "usebackq delims=" %%V in (`%%~C -c "import sys,pygame;print(sys.version.split()[0]+' / pygame '+pygame.version.ver)"`) do set "PYVER=%%V"
        )
    )
)

if defined PY goto :deps

REM ---------- 2. 没有就自动装 ----------
echo.
echo   [!] 没找到装了 pygame 的 Python，尝试自动安装...
echo.
set "BASE="
for %%C in ("py -3.14" "py -3" "python" "python3") do (
    if not defined BASE (
        %%~C -c "import sys" >nul 2>&1
        if not errorlevel 1 set "BASE=%%~C"
    )
)
if not defined BASE (
    echo   没找到 Python。请先安装：https://www.python.org/downloads/
    echo   安装时务必勾选 "Add python.exe to PATH"。
    echo.
    pause
    exit /b 1
)

echo   用 %BASE% 安装 pygame-ce（pygame 社区版，import 名同样是 pygame）...
%BASE% -m pip install --only-binary=:all: pygame-ce
if errorlevel 1 (
    echo.
    echo   自动安装失败。请手动执行：
    echo       %BASE% -m pip install pygame-ce
    echo.
    pause
    exit /b 1
)
set "PY=%BASE%"

:deps
REM ---------- 3. 补齐这个 Python 的依赖 ----------
REM 换机器或换 Python 版本时最常见的就是这里缺：numpy 用于音高检测，
REM sounddevice 用于在电脑上出声（设备上用 aplay，不需要它）。
%PY% -c "import numpy" >nul 2>&1
if errorlevel 1 (
    echo   补装 numpy（音高检测要用）...
    %PY% -m pip install numpy
)
%PY% -c "import sounddevice" >nul 2>&1
if errorlevel 1 (
    echo   补装 sounddevice（参考音要用）...
    %PY% -m pip install sounddevice
)

:launch
echo   Python %PYVER%
echo   启动模拟器...（Ctrl+Q 退出，F12 截图）
echo   没有麦克风会自动用演示信号，指针照样会动
echo.
%PY% sim.py %*
if errorlevel 1 (
    echo.
    echo   [!] 启动失败，退出码 !errorlevel!
    echo       常见原因：缺 assets\fonts\Phosphor-Fill.ttf（图标会显示成方块）
    echo       想静音演示：run-sim.bat --demo
    echo.
    pause
)
