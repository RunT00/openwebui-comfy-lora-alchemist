@echo off
title ComfyUI WORKFLOW_PROFILES 可视化向导
cd /d "%~dp0"
set "PYTHONIOENCODING=gbk:replace"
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

echo [错误] 未在系统中检测到 Python 环境！
echo 请先安装 Python 3.10+，或将本工具文件夹放入 ComfyUI 目录下使用。
pause
exit /b 1

:run_wizard
"%PYTHON_EXE%" "src\wizard.py" --lang zh
echo.
pause
