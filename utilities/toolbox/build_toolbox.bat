@echo off
setlocal
title Build Alchemist Toolbox (onedir)
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"

tasklist /FI "IMAGENAME eq alchemist_toolbox.exe" 2>nul | find /I "alchemist_toolbox.exe" >nul
if %errorlevel%==0 (
    echo [Warning] alchemist_toolbox.exe is currently running.
    echo Please close it first so dist\alchemist_toolbox\ can be updated cleanly.
    pause
    exit /b 1
)

set "PYTHON_EXE="
where python >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_EXE=python"
    goto :check_deps
)
echo [Error] Python 3.10+ not found in PATH.
pause
exit /b 1

:check_deps
"%PYTHON_EXE%" -B -c "import webview, PyInstaller" >nul 2>nul
if %errorlevel% neq 0 (
    echo [Info] Installing dependencies from requirements.txt...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [Error] Failed to install dependencies.
        pause
        exit /b 1
    )
)

echo [Info] Building dist\alchemist_toolbox\ (onedir mode)...
"%PYTHON_EXE%" -m PyInstaller --clean --noconfirm alchemist_toolbox.spec
if %errorlevel% neq 0 (
    echo [Error] PyInstaller build failed.
    pause
    exit /b 1
)

echo.
echo [Done] Build complete:
echo   dist\alchemist_toolbox\alchemist_toolbox.exe
echo.
pause
