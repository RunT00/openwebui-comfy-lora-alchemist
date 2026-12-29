[English](./README.md) | [简体中文](./README_zh.md)

# Alchemist Toolbox（桌面集成工具箱）

基于 `pywebview` + 轻量 HTML/CSS/JS 的统一桌面界面，将 `utilities/` 下的三个工具合并为一个 `--onedir` 应用，支持**中 / EN 实时切换**与**深 / 浅色主题**：

- **LoRA 整理助手**：生成/更新索引（带实时进度条）、查看镜像同步状态（`.pairing_catalog.json` / `.categories.json`）、浏览「LoRA 目录」树（刷新后保留文件夹展开状态；点击分布标签保持目录结构筛选；点击任意文件查看详情卡片/触发词、强制重新索引或定位到资源管理器；勾选文件或文件夹批量强制重新索引，CLI 亦支持 `--only`）、归类预览、确认执行移动、一键撤销、安全停止断点续跑；右上角统一「刷新」按钮会同时刷新 KPI 状态、目录树与回滚预览。
- **底模整理助手**：计算 SHA-256 / 语义 Hash（带实时进度条）、反查 Civitai、可选启用本地 LLM、快速/全量完整性校验、浏览「底模目录」树（刷新后保留文件夹展开状态；支持标签筛选、详情弹窗、勾选多选与定向强制重新索引，CLI 亦支持 `--only`）、按底模归档预览与执行、一键撤销，以及右上角统一「刷新」按钮。
- **工作流向导**：支持直接拖拽/浏览导入 ComfyUI `Export (API)` 工作流 JSON（应用内拦截解析），**也支持直接粘贴已有的 `WORKFLOW_PROFILES` Valve 文本（单档/多档）**并无损保留高级字段与注释行；支持多配置档标签切换（新建/复制/删除）、带彩色标签的节点编辑、Latent 固定宽高、KSampler 参数覆盖、自动扫描 `LORA_DIR` 路由、右侧切换「当前 / 全部」实时预览并一键复制全部或保存。
- **全局设置**：统一管理共享配置（`config/shared_config.local.json`，带字段级未保存标记与撤销更改）、LLM 接口测试与模型快速选择、Civitai Key、共享自定义底模库（`config/base_models.local.json`，支持点击内置底模标签弹窗编辑名称、修改/新增/删除别名及查重与恢复默认，改动仅写入本地覆盖文件），以及**导出 / 导入配置备份**（可选不含 API 密钥，零污染 `AppData`）；后台有任务运行时关闭窗口会弹出防误关确认。

## 下载使用（Windows 推荐）

前往 [GitHub Releases](https://github.com/RunT00/openwebui-comfy-lora-alchemist/releases) 下载最新版 `alchemist-toolbox-windows-x64.zip`，完整解压整个 `alchemist_toolbox/` 文件夹（保持 `_internal/` 与 `alchemist_toolbox.exe` 同目录），双击 `alchemist_toolbox.exe` 即可运行。相邻目录中的原有 `.bat` 脚本保留作为零依赖命令行备用方案。

## 双模式路径兼容

- **仓库模式**（在仓库目录内运行或打包后放在仓库里）：自动识别并复用现有的 `config/` 和 `utilities/*/workspace/`，无缝继承已有索引、自定义底模和回滚记录。
- **独立模式**（将打包目录单独复制到其他位置）：自动在 `alchemist_toolbox.exe` 同级创建 `config/` 和 `workspace/`。

首次启动时，若 `shared_config.local.json` 缺少某项配置，会自动从旧版 `workspace/user_config.bat` 中导入。

## 从源码运行

```powershell
python -m pip install -r utilities\toolbox\requirements.txt
python -B utilities\toolbox\src\app.py
```

## 打包 `--onedir` 版本（Windows）

双击运行 `utilities\toolbox\build_toolbox.bat`，或手动执行：

```powershell
cd utilities\toolbox
python -m PyInstaller --clean --noconfirm alchemist_toolbox.spec
```

输出路径：

```
utilities\toolbox\dist\alchemist_toolbox\alchemist_toolbox.exe
```

分发时请保留整个 `alchemist_toolbox\` 文件夹（`.exe` 与 `_internal\` 需放在同一目录）。`build/` 与 `dist/` 已加入 `.gitignore`，不会提交进仓库。

## GitHub Actions 云端自动打包

仓库已内置 `.github/workflows/build_toolbox.yml`，可在干净的 `windows-latest` 环境中自动构建 `--onedir` 压缩包（`alchemist-toolbox-windows-x64.zip`）：

- **手动触发（仅下载 Artifact）**：打开 GitHub 仓库的 **Actions** → **Build Alchemist Toolbox (Windows)** → **Run workflow**，`release_tag` 留空，构建完成后下载 Artifact。
- **手动触发（挂载到 Release）**：手动运行工作流并在 `release_tag` 中填入已有标签（如 `v1.5.0`），或在 **Use workflow from** 下拉框中切换到对应标签，即会基于该标签构建并将 `.zip` 与 `.sha256` 附到对应 GitHub Release 资产中（推送 tag 不再自动触发）。

[← 返回根目录 README](../../README_zh.md)
