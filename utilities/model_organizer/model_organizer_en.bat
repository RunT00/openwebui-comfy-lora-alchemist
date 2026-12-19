@echo off
chcp 65001 >nul
title Diffusion Model SHA-256 ^& Base-Model Organizer
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8:replace"
set "PYTHONDONTWRITEBYTECODE=1"
set "TOOL_LANG=en"

set "WORKSPACE_DIR=%~dp0workspace"
if not exist "%WORKSPACE_DIR%" mkdir "%WORKSPACE_DIR%"
set "CONFIG_FILE=%WORKSPACE_DIR%\user_config.bat"
set "SHARED_CFG_SCRIPT=%~dp0..\..\config\src\shared_config.py"
set "PYTHON_EXE="

where python >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_EXE=python"
    goto :check_config
)

for %%P in (
    "python_embeded\python.exe"
    "..\python_embeded\python.exe"
    "..\..\python_embeded\python.exe"
    "..\..\..\python_embeded\python.exe"
) do (
    if exist %%P (
        set "PYTHON_EXE=%%~fP"
        goto :check_config
    )
)

echo [Error] Python environment not found!
echo Please install Python 3.10+ or place this folder inside your ComfyUI directory.
pause
exit /b 1

:check_config
if exist "%CONFIG_FILE%" (
    call "%CONFIG_FILE%"
    if not defined CIVITAI_API_KEY call :load_shared_key
    if defined MODEL_DIR goto :main_menu
)
call :load_shared_defaults

:setup_wizard
call :load_shared_defaults
cls
echo ============================================================
echo   First-Time Setup (Saved to workspace\user_config.bat)
echo   Tip: Type 'b' or 'back' to return to the previous step.
echo ============================================================

:setup_step_dir
echo.
set "INPUT_DIR="
if defined MODEL_DIR (
    set /p "INPUT_DIR=Paste or drag your ComfyUI [diffusion_models] folder path (Enter to keep %MODEL_DIR%): "
) else (
    set /p "INPUT_DIR=Paste or drag your ComfyUI [diffusion_models] folder path and press Enter: "
)
if not defined INPUT_DIR if defined MODEL_DIR goto :setup_step_dir_check
if not defined INPUT_DIR goto :setup_step_dir

set "CLEAN_DIR=%INPUT_DIR:"=%"
if /i "%CLEAN_DIR%"=="b" goto :setup_step_dir_first
if /i "%CLEAN_DIR%"=="back" goto :setup_step_dir_first
set "MODEL_DIR=%CLEAN_DIR%"
if not defined MODEL_DIR goto :setup_step_dir
if "%MODEL_DIR:~-1%"=="\" if not "%MODEL_DIR:~-2%"==":\" set "MODEL_DIR=%MODEL_DIR:~0,-1%"
if not defined MODEL_DIR goto :setup_step_dir

:setup_step_dir_check
set "CHECK_DIR=%MODEL_DIR%"
if not "%CHECK_DIR:~-1%"=="\" set "CHECK_DIR=%CHECK_DIR%\"
if not exist "%CHECK_DIR%." (
    echo.
    echo [Error] Directory not found: "%MODEL_DIR%"
    set "MODEL_DIR="
    pause
    goto :setup_step_dir
)
goto :setup_step_url

:setup_step_dir_first
echo Already at the first step.
goto :setup_step_dir

:setup_step_url
echo.
set "INPUT_URL="
if defined LLM_URL (
    set /p "INPUT_URL=Local LLM API URL (Enter to keep %LLM_URL%, NONE to disable, 'b' to go back): "
) else (
    set /p "INPUT_URL=Local LLM API URL (Enter for http://127.0.0.1:11434/v1, NONE to disable, 'b' to go back): "
)
if defined INPUT_URL set "INPUT_URL=%INPUT_URL:"=%"
if /i "%INPUT_URL%"=="b" echo ^<- Returned to previous step. & goto :setup_step_dir
if /i "%INPUT_URL%"=="back" echo ^<- Returned to previous step. & goto :setup_step_dir
if /i "%INPUT_URL%"=="NONE" (
    set "LLM_URL="
    set "LLM_MODEL="
    goto :setup_step_civitai
)
if defined INPUT_URL set "LLM_URL=%INPUT_URL%"
if not defined LLM_URL set "LLM_URL=http://127.0.0.1:11434/v1"

:setup_step_model
if not defined LLM_URL goto :setup_step_civitai
echo.
set "INPUT_MODEL="
if defined LLM_MODEL (
    set /p "INPUT_MODEL=Local LLM Model Name (Enter to keep %LLM_MODEL%, 'b' to go back): "
) else (
    set /p "INPUT_MODEL=Local LLM Model Name (Enter for qwen4-35b-a3b, 'b' to go back): "
)
if defined INPUT_MODEL set "INPUT_MODEL=%INPUT_MODEL:"=%"
if /i "%INPUT_MODEL%"=="b" echo ^<- Returned to previous step. & goto :setup_step_url
if /i "%INPUT_MODEL%"=="back" echo ^<- Returned to previous step. & goto :setup_step_url
if defined INPUT_MODEL set "LLM_MODEL=%INPUT_MODEL%"
if not defined LLM_MODEL set "LLM_MODEL=qwen4-35b-a3b"

:setup_step_civitai
echo.
set "INPUT_CIVITAI_KEY="
if defined CIVITAI_API_KEY (
    set /p "INPUT_CIVITAI_KEY=Civitai API Key (Optional, Enter to keep, CLEAR to remove, 'b' to go back): "
) else (
    set /p "INPUT_CIVITAI_KEY=Civitai API Key (Optional, Enter to skip, 'b' to go back): "
)
if defined INPUT_CIVITAI_KEY set "INPUT_CIVITAI_KEY=%INPUT_CIVITAI_KEY:"=%"
if /i "%INPUT_CIVITAI_KEY%"=="b" goto :setup_back_from_civitai
if /i "%INPUT_CIVITAI_KEY%"=="back" goto :setup_back_from_civitai
if /i "%INPUT_CIVITAI_KEY%"=="CLEAR" (
    set "CIVITAI_API_KEY="
    set "CLEAR_CIVITAI=1"
) else if defined INPUT_CIVITAI_KEY (
    set "CIVITAI_API_KEY=%INPUT_CIVITAI_KEY%"
)

call :save_config
goto :main_menu

:setup_back_from_civitai
echo ^<- Returned to previous step.
if defined LLM_URL goto :setup_step_model
goto :setup_step_url

:settings_menu
set "CLI_MODEL_DIR=%MODEL_DIR%"
if "%CLI_MODEL_DIR:~-1%"=="\" set "CLI_MODEL_DIR=%CLI_MODEL_DIR%."
cls
echo ============================================================
echo   Settings (Saved to workspace\user_config.bat)
echo ============================================================
echo   [1] Diffusion Models Dir : %MODEL_DIR%
if defined LLM_URL (
    echo   [2] Local LLM API        : %LLM_URL%
    echo   [3] Local LLM Model      : %LLM_MODEL%
) else (
    echo   [2] Local LLM API        : Disabled ^(Civitai/header rules only^)
    echo   [3] Local LLM Model      : N/A
)
if defined CIVITAI_API_KEY (
    echo   [4] Civitai Key          : Configured
) else (
    echo   [4] Civitai Key          : Not set ^(optional^)
)
echo   [5] Re-run Full Setup Wizard
echo   [6] Add Custom Base Model Name ^(Shared with lora_organizer^)
echo   [0] Back to Main Menu
echo ============================================================
echo.
set "SET_CHOICE="
set /p "SET_CHOICE=Enter a number [0-6] and press Enter: "

if "%SET_CHOICE%"=="1" goto :edit_model_dir
if "%SET_CHOICE%"=="2" goto :edit_llm_url
if "%SET_CHOICE%"=="3" goto :edit_llm_model
if "%SET_CHOICE%"=="4" goto :edit_civitai_key
if "%SET_CHOICE%"=="5" goto :setup_wizard
if "%SET_CHOICE%"=="6" goto :add_base_model
if "%SET_CHOICE%"=="0" goto :main_menu
goto :settings_menu

:add_base_model
cls
echo ============================================================
echo   Add Custom Base Model Name ^(Shared: config/base_models.local.json^)
echo ============================================================
echo.
"%PYTHON_EXE%" src\cli.py add-base-model --lang en
echo.
pause
goto :settings_menu

:edit_model_dir
echo.
set "INPUT_DIR="
set /p "INPUT_DIR=New diffusion_models folder path (Press Enter to keep current): "
if not defined INPUT_DIR goto :settings_menu
set "CAND_DIR=%INPUT_DIR:"=%"
if not defined CAND_DIR goto :settings_menu
if "%CAND_DIR:~-1%"=="\" if not "%CAND_DIR:~-2%"==":\" set "CAND_DIR=%CAND_DIR:~0,-1%"
if not defined CAND_DIR goto :settings_menu
set "CHECK_DIR=%CAND_DIR%"
if not "%CHECK_DIR:~-1%"=="\" set "CHECK_DIR=%CHECK_DIR%\"
if not exist "%CHECK_DIR%." (
    echo.
    echo [Error] Directory not found: "%CAND_DIR%"
    pause
    goto :settings_menu
)
set "MODEL_DIR=%CAND_DIR%"
call :save_config
goto :settings_menu

:edit_llm_url
echo.
set "INPUT_URL="
set /p "INPUT_URL=New Local LLM API URL (Enter to keep current, or type NONE to disable): "
if defined INPUT_URL set "INPUT_URL=%INPUT_URL:"=%"
if not defined INPUT_URL goto :settings_menu
if /i "%INPUT_URL%"=="NONE" (
    set "LLM_URL="
) else (
    set "LLM_URL=%INPUT_URL%"
)
call :save_config
goto :settings_menu

:edit_llm_model
echo.
set "INPUT_MODEL="
set /p "INPUT_MODEL=New Local LLM Model Name (Press Enter to keep %LLM_MODEL%): "
if defined INPUT_MODEL set "INPUT_MODEL=%INPUT_MODEL:"=%"
if not defined INPUT_MODEL goto :settings_menu
set "LLM_MODEL=%INPUT_MODEL%"
call :save_config
goto :settings_menu

:edit_civitai_key
echo.
set "INPUT_CIVITAI_KEY="
if defined CIVITAI_API_KEY (
    set /p "INPUT_CIVITAI_KEY=Civitai API Key (Optional, Enter to keep current, or type CLEAR to remove): "
) else (
    set /p "INPUT_CIVITAI_KEY=Civitai API Key (Optional, Enter to skip): "
)
if defined INPUT_CIVITAI_KEY set "INPUT_CIVITAI_KEY=%INPUT_CIVITAI_KEY:"=%"
if not defined INPUT_CIVITAI_KEY goto :settings_menu
if /i "%INPUT_CIVITAI_KEY%"=="CLEAR" (
    set "CIVITAI_API_KEY="
    set "CLEAR_CIVITAI=1"
) else (
    set "CIVITAI_API_KEY=%INPUT_CIVITAI_KEY%"
)
call :save_config
goto :settings_menu

:main_menu
set "CLI_MODEL_DIR=%MODEL_DIR%"
if "%CLI_MODEL_DIR:~-1%"=="\" set "CLI_MODEL_DIR=%CLI_MODEL_DIR%."
cls
echo ============================================================
echo   Diffusion Model SHA-256 ^& Base-Model Organizer
echo ============================================================
echo   Model Directory : %MODEL_DIR%
if defined LLM_URL (
    echo   Local LLM API   : %LLM_URL% (%LLM_MODEL%)
) else (
    echo   Local LLM API   : Disabled ^(Civitai/header rules only^)
)
echo   Python Binary   : %PYTHON_EXE%
if defined CIVITAI_API_KEY (
    echo   Civitai Key     : Configured
) else (
    echo   Civitai Key     : Not set ^(optional^)
)
echo ------------------------------------------------------------
echo   [1] Build / Update Model Index (SHA-256 + Civitai + Semantic Hash)
echo   [2] Verify Model SHA-256 ^& Semantic Hash Integrity
echo   [3] [Optional] Preview Base-Model Folder Plan (Dry-Run Only)
echo   [4] [Optional] Apply Plan (Move Models into Base-Model Folders)
echo   [5] Undo Last Move (Restore Original Folder Structure)
echo   [6] Change Model Directory, LLM, or Civitai API Key Settings
echo   [0] Exit
echo ============================================================
echo.
set "CHOICE="
set /p "CHOICE=Enter a number [0-6] and press Enter: "

if "%CHOICE%"=="1" goto :step_index_only
if "%CHOICE%"=="2" goto :step_verify
if "%CHOICE%"=="3" goto :step_preview_organize
if "%CHOICE%"=="4" goto :step_apply_organize
if "%CHOICE%"=="5" goto :step_undo
if "%CHOICE%"=="6" goto :settings_menu
if "%CHOICE%"=="0" exit /b 0
goto :main_menu

:step_index_only
cls
echo Scanning diffusion_models, computing SHA-256, querying Civitai, and verifying semantic hashes...
echo (Index-only mode: NONE of your files or folders will be moved.)
echo.
if defined LLM_URL (
    "%PYTHON_EXE%" src\cli.py index --dir "%CLI_MODEL_DIR%" --url "%LLM_URL%" --model "%LLM_MODEL%" --lang %TOOL_LANG%
) else (
    "%PYTHON_EXE%" src\cli.py index --dir "%CLI_MODEL_DIR%" --no-llm --lang %TOOL_LANG%
)
if %errorlevel% neq 0 (
    echo.
    echo [Error] Indexing failed. Check the error message above.
    pause
    goto :main_menu
)
echo.
echo [Done] The original folder structure has been preserved.
echo Mirror catalog target: %MODEL_DIR%\.model_catalog.json
pause
goto :main_menu

:step_verify
cls
echo ============================================================
echo   Verify Local Model Integrity
echo ============================================================
echo   [1] Fast Verify (size + mtime + first/last 64KB + semantic hash) [Default]
echo   [2] Full SHA-256 Verify (reads entire multi-GB weight files)
echo   [0] Back to Main Menu
echo ============================================================
echo.
set "VERIFY_MODE="
set /p "VERIFY_MODE=Choose mode [0-2, Enter=1]: "
if "%VERIFY_MODE%"=="0" goto :main_menu
if "%VERIFY_MODE%"=="2" goto :step_verify_full
if not defined VERIFY_MODE goto :step_verify_fast
if "%VERIFY_MODE%"=="1" goto :step_verify_fast
goto :step_verify

:step_verify_fast
cls
echo Running fast verification (size + mtime + edge SHA-256 + semantic hash)...
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py verify --dir "%CLI_MODEL_DIR%" --fast
echo ------------------------------------------------------------
echo.
pause
goto :main_menu

:step_verify_full
cls
echo Verifying full on-disk SHA-256 and semantic hashes against the catalog...
echo (Note: this reads every full model weight file and may take a while.)
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py verify --dir "%CLI_MODEL_DIR%"
echo ------------------------------------------------------------
echo.
pause
goto :main_menu

:step_preview_organize
cls
echo Generating base-model folder preview (No files will be moved)...
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py organize --dir "%CLI_MODEL_DIR%"
echo ------------------------------------------------------------
echo.
echo Preview complete! To apply this folder layout on disk, return to menu and press [4].
pause
goto :main_menu

:step_apply_organize
cls
echo Generating base-model folder preview before moving files...
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py organize --dir "%CLI_MODEL_DIR%"
if %errorlevel% neq 0 (
    echo ------------------------------------------------------------
    echo.
    echo [Error] Could not generate preview. Build the index with [1] first.
    pause
    goto :main_menu
)
echo ------------------------------------------------------------
echo.
echo [Warning] This will physically move your diffusion models and sidecar files into base-model folders (e.g. Krea2/, MOSS_Image/, ZImageBase/).
echo (A rollback manifest will be saved so you can undo this anytime via option [5].)
echo.
set "CONFIRM="
set /p "CONFIRM=Type Y and press Enter to confirm (any other key to cancel): "
if /i not "%CONFIRM%"=="Y" goto :main_menu

echo.
"%PYTHON_EXE%" src\cli.py organize --dir "%CLI_MODEL_DIR%" --apply
echo.
pause
goto :main_menu

:step_undo
cls
echo Restoring files to their original locations using rollback manifest...
echo.
"%PYTHON_EXE%" src\cli.py undo --dir "%CLI_MODEL_DIR%"
echo.
pause
goto :main_menu

:save_config
(
    echo @echo off
    echo set "MODEL_DIR=%MODEL_DIR%"
    echo set "LLM_URL=%LLM_URL%"
    echo set "LLM_MODEL=%LLM_MODEL%"
    if defined CIVITAI_API_KEY echo set "CIVITAI_API_KEY=%CIVITAI_API_KEY%"
) > "%CONFIG_FILE%"
if exist "%SHARED_CFG_SCRIPT%" (
    if defined CLEAR_CIVITAI (
        "%PYTHON_EXE%" "%SHARED_CFG_SCRIPT%" sync --lang en --keys MODEL_DIR LLM_URL LLM_MODEL CIVITAI_API_KEY --allow-clear CIVITAI_API_KEY
        set "CLEAR_CIVITAI="
    ) else (
        "%PYTHON_EXE%" "%SHARED_CFG_SCRIPT%" sync --lang en --keys MODEL_DIR LLM_URL LLM_MODEL CIVITAI_API_KEY
    )
)
echo.
echo [Success] Configuration saved to %CONFIG_FILE%!
timeout /t 1 >nul
goto :eof

:load_shared_defaults
if not exist "%SHARED_CFG_SCRIPT%" goto :eof
for /f "usebackq tokens=1,* delims==" %%A in (`""%PYTHON_EXE%" "%SHARED_CFG_SCRIPT%" export"`) do (
    if not defined %%A set "%%A=%%B"
)
goto :eof

:load_shared_key
if not exist "%SHARED_CFG_SCRIPT%" goto :eof
for /f "usebackq tokens=1,* delims==" %%A in (`""%PYTHON_EXE%" "%SHARED_CFG_SCRIPT%" export --keys CIVITAI_API_KEY"`) do (
    if not defined %%A set "%%A=%%B"
)
goto :eof
