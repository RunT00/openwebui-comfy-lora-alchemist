@echo off
chcp 65001 >nul
title ComfyUI WORKFLOW_PROFILES Wizard
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8:replace"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHON_EXE="

where python >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_EXE=python"
    goto :run_wizard
)

for %%P in (
    "python_embeded\python.exe"
    "..\python_embeded\python.exe"
    "..\..\python_embeded\python.exe"
    "..\..\..\python_embeded\python.exe"
) do (
    if exist %%P (
        set "PYTHON_EXE=%%~fP"
        goto :run_wizard
    )
)

echo [Error] Python environment not found!
echo Please install Python 3.10+ or place this folder inside your ComfyUI directory.
pause
exit /b 1

:run_wizard
"%PYTHON_EXE%" "src\wizard.py" --lang en
echo.
pause
