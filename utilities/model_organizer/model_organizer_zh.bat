@echo off
title Diffusion Model 智能索引与底模目录整理助手
cd /d "%~dp0"
set "PYTHONIOENCODING=gbk:replace"
set "PYTHONDONTWRITEBYTECODE=1"
set "TOOL_LANG=zh"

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

echo [错误] 未在系统中检测到 Python 环境！
echo 请先安装 Python 3.10+，或将本工具文件夹放入 ComfyUI 目录下使用。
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
echo   首次使用向导（配置会自动保存至 workspace\user_config.bat）
echo   提示：输入 'b' 或 'back' 可回退到上一步。
echo ============================================================

:setup_step_dir
echo.
set "INPUT_DIR="
if defined MODEL_DIR (
    set /p "INPUT_DIR=请粘贴或拖入你的 ComfyUI [diffusion_models] 文件夹路径 (直接回车保留 %MODEL_DIR%): "
) else (
    set /p "INPUT_DIR=请粘贴或拖入你的 ComfyUI [diffusion_models] 文件夹路径，然后按回车: "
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
    echo [错误] 找不到该文件夹: "%MODEL_DIR%"
    set "MODEL_DIR="
    pause
    goto :setup_step_dir
)
goto :setup_step_url

:setup_step_dir_first
echo 已经是第一步，无法继续回退。
goto :setup_step_dir

:setup_step_url
echo.
set "INPUT_URL="
if defined LLM_URL (
    set /p "INPUT_URL=请输入本地模型接口地址 (回车保留 %LLM_URL%，输入 NONE 禁用 LLM，输入 b 回退): "
) else (
    set /p "INPUT_URL=请输入本地模型接口地址 (回车默认 http://127.0.0.1:11434/v1，输入 NONE 禁用 LLM，输入 b 回退): "
)
if defined INPUT_URL set "INPUT_URL=%INPUT_URL:"=%"
if /i "%INPUT_URL%"=="b" echo ^<- 已回退到上一步。 & goto :setup_step_dir
if /i "%INPUT_URL%"=="back" echo ^<- 已回退到上一步。 & goto :setup_step_dir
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
    set /p "INPUT_MODEL=请输入本地模型名称 (回车保留 %LLM_MODEL%，输入 b 回退): "
) else (
    set /p "INPUT_MODEL=请输入本地模型名称 (回车默认 qwen4-35b-a3b，输入 b 回退): "
)
if defined INPUT_MODEL set "INPUT_MODEL=%INPUT_MODEL:"=%"
if /i "%INPUT_MODEL%"=="b" echo ^<- 已回退到上一步。 & goto :setup_step_url
if /i "%INPUT_MODEL%"=="back" echo ^<- 已回退到上一步。 & goto :setup_step_url
if defined INPUT_MODEL set "LLM_MODEL=%INPUT_MODEL%"
if not defined LLM_MODEL set "LLM_MODEL=qwen4-35b-a3b"

:setup_step_civitai
echo.
set "INPUT_CIVITAI_KEY="
if defined CIVITAI_API_KEY (
    set /p "INPUT_CIVITAI_KEY=请输入 Civitai API 密钥 (可选，回车保留，CLEAR 清除，输入 b 回退): "
) else (
    set /p "INPUT_CIVITAI_KEY=请输入 Civitai API 密钥 (可选，回车跳过，输入 b 回退): "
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
echo ^<- 已回退到上一步。
if defined LLM_URL goto :setup_step_model
goto :setup_step_url

:settings_menu
set "CLI_MODEL_DIR=%MODEL_DIR%"
if "%CLI_MODEL_DIR:~-1%"=="\" set "CLI_MODEL_DIR=%CLI_MODEL_DIR%."
cls
echo ============================================================
echo   修改配置（将保存至 workspace\user_config.bat）
echo ============================================================
echo   [1] 模型目录       : %MODEL_DIR%
if defined LLM_URL (
    echo   [2] 本地模型接口   : %LLM_URL%
    echo   [3] 本地模型名称   : %LLM_MODEL%
) else (
    echo   [2] 本地模型接口   : 已禁用 ^(仅使用 Civitai 与文件头/名称规则^)
    echo   [3] 本地模型名称   : 无
)
if defined CIVITAI_API_KEY (
    echo   [4] Civitai 密钥   : 已配置
) else (
    echo   [4] Civitai 密钥   : 未配置 ^(可选^)
)
echo   [5] 重新运行完整配置向导
echo   [6] 新增自定义底模名称 ^(与 lora_organizer 共用^)
echo   [0] 返回主菜单
echo ============================================================
echo.
set "SET_CHOICE="
set /p "SET_CHOICE=请输入要修改的项目编号 [0-6]: "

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
echo   新增自定义底模名称 ^(写入共享 config/base_models.local.json^)
echo ============================================================
echo.
"%PYTHON_EXE%" src\cli.py add-base-model --lang zh
echo.
pause
goto :settings_menu

:edit_model_dir
echo.
set "INPUT_DIR="
set /p "INPUT_DIR=请输入新的 diffusion_models 文件夹路径 (直接回车保留当前设置): "
if not defined INPUT_DIR goto :settings_menu
set "CAND_DIR=%INPUT_DIR:"=%"
if not defined CAND_DIR goto :settings_menu
if "%CAND_DIR:~-1%"=="\" if not "%CAND_DIR:~-2%"==":\" set "CAND_DIR=%CAND_DIR:~0,-1%"
if not defined CAND_DIR goto :settings_menu
set "CHECK_DIR=%CAND_DIR%"
if not "%CHECK_DIR:~-1%"=="\" set "CHECK_DIR=%CHECK_DIR%\"
if not exist "%CHECK_DIR%." (
    echo.
    echo [错误] 找不到该文件夹: "%CAND_DIR%"
    pause
    goto :settings_menu
)
set "MODEL_DIR=%CAND_DIR%"
call :save_config
goto :settings_menu

:edit_llm_url
echo.
set "INPUT_URL="
set /p "INPUT_URL=请输入新的本地模型接口地址 (直接回车保留当前设置，输入 NONE 禁用): "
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
set /p "INPUT_MODEL=请输入新的本地模型名称 (直接回车保留 %LLM_MODEL%): "
if defined INPUT_MODEL set "INPUT_MODEL=%INPUT_MODEL:"=%"
if not defined INPUT_MODEL goto :settings_menu
set "LLM_MODEL=%INPUT_MODEL%"
call :save_config
goto :settings_menu

:edit_civitai_key
echo.
set "INPUT_CIVITAI_KEY="
if defined CIVITAI_API_KEY (
    set /p "INPUT_CIVITAI_KEY=请输入 Civitai API 密钥 (可选，直接回车保留当前配置，输入 CLEAR 清除): "
) else (
    set /p "INPUT_CIVITAI_KEY=请输入 Civitai API 密钥 (可选，直接回车跳过): "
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
echo   Diffusion Model 智能索引与底模目录整理助手
echo ============================================================
echo   当前模型目录   : %MODEL_DIR%
if defined LLM_URL (
    echo   本地模型接口   : %LLM_URL% (%LLM_MODEL%)
) else (
    echo   本地模型接口   : 已禁用 ^(仅使用 Civitai 与文件头/名称规则^)
)
echo   Python 解释器  : %PYTHON_EXE%
if defined CIVITAI_API_KEY (
    echo   Civitai 密钥   : 已配置
) else (
    echo   Civitai 密钥   : 未配置 ^(可选^)
)
echo ------------------------------------------------------------
echo   [1] 生成 / 更新模型索引 (计算 SHA-256 + 反查 Civitai + 核对语义 Hash)
echo   [2] 校验本地模型完整性 (核对 SHA-256 与语义 Hash 是否变更)
echo   [3] [可选] 预览按底模分类目录方案 (仅查看规划，不移动文件)
echo   [4] [可选] 执行物理移动，按底模分类整理文件夹 (如 Krea2/ MOSS_Image/ ZImageBase/)
echo   [5] 一键撤销上一次文件移动 (还原目录结构)
echo   [6] 修改模型目录、本地模型或 Civitai 密钥配置
echo   [0] 退出
echo ============================================================
echo.
set "CHOICE="
set /p "CHOICE=请输入数字编号并按回车 [0-6]: "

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
echo 正在扫描 diffusion_models，计算 SHA-256、反查 Civitai 并核对语义 Hash...
echo （当前模式不会移动或修改你的任何模型文件，支持断点续跑）
echo.
if defined LLM_URL (
    "%PYTHON_EXE%" src\cli.py index --dir "%CLI_MODEL_DIR%" --url "%LLM_URL%" --model "%LLM_MODEL%" --lang %TOOL_LANG%
) else (
    "%PYTHON_EXE%" src\cli.py index --dir "%CLI_MODEL_DIR%" --no-llm --lang %TOOL_LANG%
)
if %errorlevel% neq 0 (
    echo.
    echo [异常] 索引过程出错，请检查上方报错信息。
    pause
    goto :main_menu
)
echo.
echo [完成] 原模型文件及目录结构均已保留。
echo 镜像索引目标：%MODEL_DIR%\.model_catalog.json
pause
goto :main_menu

:step_verify
cls
echo ============================================================
echo   校验本地模型完整性
echo ============================================================
echo   [1] 快速校验 (核对大小 + 修改时间 + 首尾64KB指纹 + 语义Hash) [默认]
echo   [2] 全量 SHA-256 校验 (会完整读取几十GB权重文件，耗时较长)
echo   [0] 返回主菜单
echo ============================================================
echo.
set "VERIFY_MODE="
set /p "VERIFY_MODE=请选择模式 [0-2，直接回车默认 1]: "
if "%VERIFY_MODE%"=="0" goto :main_menu
if "%VERIFY_MODE%"=="2" goto :step_verify_full
if not defined VERIFY_MODE goto :step_verify_fast
if "%VERIFY_MODE%"=="1" goto :step_verify_fast
goto :step_verify

:step_verify_fast
cls
echo 正在快速核对磁盘模型 (大小 + 修改时间 + 首尾64KB指纹 + 语义Hash)...
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py verify --dir "%CLI_MODEL_DIR%" --fast
echo ------------------------------------------------------------
echo.
pause
goto :main_menu

:step_verify_full
cls
echo 正在全量核对磁盘模型文件 SHA-256 与语义 Hash...
echo （提示：将完整读取所有权重文件，大容量机械盘耗时较长）
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py verify --dir "%CLI_MODEL_DIR%"
echo ------------------------------------------------------------
echo.
pause
goto :main_menu

:step_preview_organize
cls
echo 正在根据现有索引生成按底模分类的预览（不会改动任何实际文件）...
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py organize --dir "%CLI_MODEL_DIR%"
echo ------------------------------------------------------------
echo.
echo 预览完成！如果希望按上述结构整理硬盘上的文件，返回主菜单按 [4] 即可执行。
pause
goto :main_menu

:step_apply_organize
cls
echo 正在生成移动预览（以下模型将按底模移动到对应目录）...
echo ------------------------------------------------------------
"%PYTHON_EXE%" src\cli.py organize --dir "%CLI_MODEL_DIR%"
if %errorlevel% neq 0 (
    echo ------------------------------------------------------------
    echo.
    echo [异常] 无法生成移动预览，请先运行菜单 [1] 构建索引。
    pause
    goto :main_menu
)
echo ------------------------------------------------------------
echo.
echo [警告] 此操作将创建底模文件夹（如 Krea2/、MOSS_Image/、ZImageBase/），并物理移动模型及同名前缀配套文件。
echo （执行后会自动保存回滚日志，随时可通过菜单 [5] 一键还原）
echo.
set "CONFIRM="
set /p "CONFIRM=确认执行移动请输入 Y 并回车 (其他键取消): "
if /i not "%CONFIRM%"=="Y" goto :main_menu

echo.
"%PYTHON_EXE%" src\cli.py organize --dir "%CLI_MODEL_DIR%" --apply
echo.
pause
goto :main_menu

:step_undo
cls
echo 正在根据回滚日志还原上一次移动的所有文件...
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
        "%PYTHON_EXE%" "%SHARED_CFG_SCRIPT%" sync --lang zh --keys MODEL_DIR LLM_URL LLM_MODEL CIVITAI_API_KEY --allow-clear CIVITAI_API_KEY
        set "CLEAR_CIVITAI="
    ) else (
        "%PYTHON_EXE%" "%SHARED_CFG_SCRIPT%" sync --lang zh --keys MODEL_DIR LLM_URL LLM_MODEL CIVITAI_API_KEY
    )
)
echo.
echo [成功] 配置已保存至 %CONFIG_FILE%！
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
