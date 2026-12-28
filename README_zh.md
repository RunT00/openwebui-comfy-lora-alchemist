[English](./README.md) | [简体中文](./README_zh.md)

# OpenWebUI Comfy LoRA Alchemist

**Chat2Comfy 对话炼丹师**：专为 **Open WebUI + ComfyUI** 打造的自由搭配 LoRA、自动注入触发词与长对话生图插件集。

- **ComfyUI 智能生图与 LoRA 搭配（`tools/`）**：从蒸馏索引匹配 LoRA、自动注入触发词、WebSocket 实时推送进度，并支持导入/导出 `.recipe.json` 配方。
- **视觉自检（`tools/`）**：检查生成图的肢体/手部崩坏，支持按 `max_retries` 进行锁定种子的有限次重绘。
- **本地桌面工具箱与备用脚本（`utilities/`）**：推荐从 Releases 下载 **Alchemist Toolbox**（Windows 桌面端，三合一整合）：`lora_organizer` 生成 `.pairing_catalog.json`（**不移动或重命名现有 LoRA 文件**）、`model_organizer` 计算 SHA-256 / 反查 Civitai / 生成 `.model_catalog.json` 并可选归档 `diffusion_models/`、`workflow_profile_wizard` 可视化生成与编辑 `WORKFLOW_PROFILES`。原有 `.bat` 命令行入口保留作为零依赖备用方案。
- **上下文压缩、显存清理与视频转发（`functions/`、`tools/`）**：控制长对话体积，在空闲或达到轮次后自动释放 ComfyUI 显存，并可选将视频附件转为内联 `video_url` 发给兼容多模态后端。

> **免责声明**：本仓库不包含任何 ComfyUI 工作流文件或模型/LoRA 权重。部分插件具备访问服务器本地目录与局域网接口的权限，安装前请自行审查代码。

---

## 目录结构

```text
.
├── tools/            # Open WebUI 工具（生图、视觉自检、手动清显存）
├── functions/        # Open WebUI 过滤器（上下文压缩、定期清显存、视频 URL 转发）
├── models/           # 开箱即用的模型预设（英文 & 简体中文）
├── prompts/          # 快捷斜杠指令预设（/handoff、/handoff_zh）
├── userscripts/      # 可选 Tampermonkey / Violentmonkey 浏览器辅助脚本
├── utilities/        # 本地 Windows 工具（无需导入 Open WebUI）
│   ├── toolbox/                 # 三合一 pywebview 桌面集成工具箱
│   ├── lora_organizer/          # 本地 LoRA 索引器（可选物理整理）
│   ├── model_organizer/         # 大模型 SHA-256 / Civitai 索引与整理器
│   └── workflow_profile_wizard/ # 交互式 API 工作流 → WORKFLOW_PROFILES 向导
├── config/           # 共享默认配置（base_models.default.json、shared_config.example.json）
├── docs/             # 工作流配置生成指南与自动化任务示例
├── requirements.txt  # Open WebUI 插件 Python 依赖
└── LICENSE
```

子目录索引：[tools](tools/README_zh.md) · [functions](functions/README_zh.md) · [models](models/README_zh.md) · [prompts](prompts/README_zh.md) · [userscripts](userscripts/README_zh.md) · [toolbox](utilities/toolbox/README_zh.md)

---

## 环境要求

- **Open WebUI**：推荐 `>= 0.14.0`（插件头部声明为 `0.4.0`）。
- **ComfyUI**：保持运行且可被 Open WebUI 访问，并自行准备 API 格式工作流 JSON 与模型/LoRA 权重。
- **Python**：仅在从源码运行 `utilities/` 或使用备用 `.bat` 脚本时需要宿主机 Python `>= 3.10`（Windows 用户推荐直接下载 Releases 里的 **Alchemist Toolbox** exe）。
- **依赖包**：在 Open WebUI 的 Python 环境中安装 [`requirements.txt`](requirements.txt)（宿主机原生安装执行 `python -m pip install -r requirements.txt`；Docker 部署执行 `docker exec -it <容器名> pip install requests Pillow pydantic`，常见容器名为 `open-webui`）。
- **LLM / 视觉接口**：OpenAI 兼容端点（如 Ollama），用于元数据索引、自动摘要与图像自检。
- **用户脚本（可选）**：Tampermonkey 或 Violentmonkey 浏览器扩展。

---

## 四步快速上手

### 第一步：在 Docker 中挂载目录（Docker 部署用户）

在已有 `docker-compose.yml` 中合并以下 3 个目录映射（将冒号左侧替换为你电脑上的实际路径）：

```yaml
services:
  open-webui:
    # ... 保留你原有的配置 ...
    volumes:
      - open-webui:/app/backend/data
      - /你的/ComfyUI/models/loras:/loras     # 必填：读取 .pairing_catalog.json 与 LoRA 元数据
      - /你的/ComfyUI/output:/outputs          # 建议：直接读取 ComfyUI 输出图片
      - /你的/ComfyUI/workflows:/workflows     # 必填：存放导出的 API 格式工作流 JSON
    extra_hosts:
      - "host.docker.internal:host-gateway"    # Linux Docker 访问宿主机 ComfyUI 必需
```

> 保持容器内路径为 `/loras`、`/outputs`、`/workflows` 可直接使用默认 Valves 参数，无需额外修改。如果你挂载到了其他容器路径（或原生部署 Open WebUI），只需在 `comfyui_image_generator.py` 的 Valves 中同步修改 `LORA_DIR`、`OUTPUT_DIR` 和 `WORKFLOW_DIR` 即可。

- Windows YAML 建议使用正斜杠（如 `D:/ComfyUI/models/loras:/loras`），若宿主机没有 `workflows` 目录请提前新建。
- **ComfyUI 访问地址**：Docker 与 ComfyUI 同机时填 `http://host.docker.internal:<端口>`（默认端口为 `8188`，即 `http://host.docker.internal:8188`）；宿主机原生部署填 `http://127.0.0.1:<端口>`。若修改了 ComfyUI `--port` 或部署在其他机器，请替换为实际地址和端口。

---

### 第二步：（强烈建议）构建本地 LoRA 索引

- **推荐方式（Windows 桌面端 — Alchemist Toolbox）**：
  1. 前往 [GitHub Releases](https://github.com/RunT00/openwebui-comfy-lora-alchemist/releases) 下载最新版 `alchemist-toolbox-windows-x64.zip`，完整解压整个 `alchemist_toolbox/` 文件夹（保持 `_internal/` 与 `alchemist_toolbox.exe` 同目录）并双击运行。
  2. 打开 **全局设置**，填入宿主机 `LORA_DIR`（以及可选的 `MODEL_DIR`）、本地 OpenAI 兼容 LLM 接口（如 `http://127.0.0.1:11434/v1`）与可选 `CIVITAI_API_KEY`，点击 **保存配置**。
  3. 切到 **LoRA 整理助手**，点击 **生成 / 更新索引**，即可在 LoRA 根目录生成 `.pairing_catalog.json`，**全程不移动或重命名任何文件**。（需要校验/归档 `diffusion_models/` 时使用 **底模整理助手**。）
- **备用方式（零依赖 `.bat` 命令行脚本）**：如果偏好直接用宿主机 Python 或 ComfyUI `python_embeded` 运行，可继续使用 `utilities/lora_organizer/lora_organizer_zh.bat`（英文版：`lora_organizer_en.bat`）与 `utilities/model_organizer/model_organizer_zh.bat`（英文版：`model_organizer_en.bat`）。
- **共享默认配置与自定义底模**：桌面工具箱与 `.bat` 脚本通过被 `.gitignore` 忽略的 `config/shared_config.local.json` 自动共享 `LORA_DIR`、`MODEL_DIR`、`LLM_URL`、`LLM_MODEL`、`CIVITAI_API_KEY`（模板见 [`config/shared_config.example.json`](config/shared_config.example.json)）。底模默认规则位于 [`config/base_models.default.json`](config/base_models.default.json)；可在 **Toolbox → 全局设置** 或任一 `.bat` 整理器的**设置 → `[6]`** 中新增自定义底模名称（写入 `config/base_models.local.json`，两边共享生效）。

---

### 第三步：将插件与预设导入 Open WebUI

按下列顺序导入，各目录完整文件清单、版本号与 Valves 速查表见对应 README：

| 目录 | 在 Open WebUI 里的操作路径 | 参考文档 |
| --- | --- | --- |
| **`tools/`** | **工作空间 → 工具 → `+`（新建工具）** | 粘贴保存后点**齿轮图标（设置 / Valves）**——[`tools/README_zh.md`](tools/README_zh.md) |
| **`functions/`** | **管理员面板 → 函数 → `+`（新建函数）** | 保存后**打开启用开关**并核对 Valves——[`functions/README_zh.md`](functions/README_zh.md) |
| **`models/`** | **工作空间 → 模型 → 导入模型** | 选择本地**基础模型**、核对工具与函数后保存——[`models/README_zh.md`](models/README_zh.md) |
| **`prompts/`** | **工作空间 → 提示词 → 导入提示词** | 添加 `/handoff_zh` 等斜杠指令——[`prompts/README_zh.md`](prompts/README_zh.md) |

---

### 第四步：填写 `WORKFLOW_PROFILES`（必做）

推荐选择最省事的方式：
- **推荐 — Alchemist Toolbox 桌面端**：在 `alchemist_toolbox.exe`（从 [GitHub Releases](https://github.com/RunT00/openwebui-comfy-lora-alchemist/releases) 下载）中打开 **工作流向导**，直接拖入 API 工作流 `.json`（或粘贴已有的 `WORKFLOW_PROFILES` Valve 文本进行多配置档编辑），可视化勾选节点与参数后复制高亮结果粘贴进 Valves。
- **备用 — `.bat` 命令行向导**：运行 [`workflow_profile_wizard_zh.bat`](utilities/workflow_profile_wizard/workflow_profile_wizard_zh.bat)（[英文版](utilities/workflow_profile_wizard/workflow_profile_wizard_en.bat)）。
- **AI 自动生成**：将导出的 API 工作流 `.json` 和 [`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md) 一起交给 AI 编程助手自动生成配置。
- **手动填写**：参考下方说明。

#### 1. 开启节点 ID 显示并导出 API 工作流

1. 在 ComfyUI **设置**中，将 **节点 ID 标签**（`画面 → 节点`）设为 **`显示全部`**，并开启 **开发者模式**。
2. 右键工作流 → **`导出 (API)`**（旧版菜单为 `保存 (API 格式)`），存入已挂载的 `WORKFLOW_DIR`（默认 `/workflows`）。

#### 2. 核心字段（INI 格式）

对照画布节点标题栏上的 `#数字`（只填数字，不带 `#`）：

| 画布节点 | INI 字段 | 说明 |
| --- | --- | --- |
| 工作流 JSON 文件 | `workflow_path` | **必填**。可填相对于 `WORKFLOW_DIR` 的路径（如 `txt2img_api.json`），也兼容绝对路径（如 `/workflows/txt2img_api.json`）。 |
| **正向提示词**（连到 `positive`） | `positive_node_id_and_key` | **必填**。推荐 `<id>:<input_key>`（如 `6:text`），多个用逗号分隔；兼容旧版 `<id>.<input_key>`。 |
| **负向提示词**（连到 `negative`） | `negative_node_id_and_key` | 选填。格式同上；蒸馏 / `CFG=1` / 无负向分支工作流留空即可。 |
| **LoRA 加载器**（`LoraLoader` / `Power Lora Loader`） | `lora` | 选填（需要动态注入 `selected_loras` 时必填）。格式 `<文件夹或底模名>:<节点ID> \| 可选说明`（如 `Flux/:10 \| Flux LoRA`）。 |
| **潜空间尺寸**（`EmptyLatentImage` 等） | `latent_node_id` | 选填。`5` / `5, 18` 跟随 Valve 或模型选比例，或 `5:832x1216` 锁定单节点固定尺寸；留空自动检测。 |
| **采样器**（`KSampler`） | `ksampler` | 选填。`base:3`、裸数字 `3` 或多行；支持配置默认参数（如 `base:3 (steps=25, cfg=4.0)`）。 |
| **输出图像**（`SaveImage` / `PreviewImage`） | `output_node_whitelist` | 选填。仅回传指定节点 ID 的图片（逗号分隔，如 `9`）。 |
| **参考图加载**（`LoadImage`） | `load_image_node_id` | 仅图生图/参考图工作流需要（如 `12`）。 |
| **模型 / CLIP / VAE 加载器** | `load_model`、`load_clip`、`load_vae` | 选填权重路径覆盖（如 `12:ZImageBase/model.safetensors`、`11:clip_l.safetensors \| t5xxl.safetensors`、`13:ae.safetensors`）。 |

> 另支持可重复的 `fixed_lora`（始终加载的固定 LoRA）与 `switch`（布尔开关覆写），完整参数与语法见 [`tools/README_zh.md`](tools/README_zh.md)。

#### 3. 精简模板

填入 `comfyui_image_generator.py` → **设置 / Valves → `WORKFLOW_PROFILES`**（支持 `#` 整行注释，也向后兼容 `{` 开头的旧版 JSON）。若填了 `workflow_path` 但漏填/错填节点 ID，工具会自动扫描 JSON 并返回可直接修改的草稿。

```ini
=== start ===
[default]
desc = 默认文生图工作流
workflow_path = txt2img_api.json
positive_node_id_and_key = 6:text
negative_node_id_and_key =
latent_node_id = 5
output_node_whitelist = 9
ksampler = base:3 | 主采样器

# 格式：<文件夹或底模名>:<节点ID> | 可选说明（子目录优先，其次底模名，最后 '*'）
# 仅当 LORA_DIR 下全部 LoRA 都属于同一底模时才建议使用 *:10
lora = Flux/:10 | Flux LoRA 加载器
=== end ===

=== start ===
[img2img_ref]
desc = 参考图编辑工作流（需要上传参考图）
workflow_path = img2img_api.json
positive_node_id_and_key = 6:text
load_image_node_id = 12
output_node_whitelist = 9
ksampler = base:3 | 图生图采样器
lora = SDXL/:10 | SDXL LoRA 加载器
=== end ===
```

**LoRA 路由提示**：直接写裸数字 `lora = 10` 会被拒绝，以防跨底模混用。建议写 `LORA_DIR` 下的文件夹前缀（如 `Flux/:10`、`wan2.2/high_noise/:10`）或索引底模名（如 `Illustrious:10`）；仅在确需兜底时才写 `*:10`。

---

## 更多文档

- [`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md) — 供 AI 助手自动生成 `WORKFLOW_PROFILES` 的说明文档。
- [`docs/automation_image_generation_zh.md`](docs/automation_image_generation_zh.md) — Open WebUI 定时自动化生图任务提示词模板。

## 许可证

基于 MIT 协议开源，详见 [LICENSE](LICENSE)。
