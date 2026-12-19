[English](./README.md) | [简体中文](./README_zh.md)

# OpenWebUI Comfy LoRA Alchemist

**Chat2Comfy 对话炼丹师**：专为 **Open WebUI + ComfyUI** 打造的自由搭配 LoRA、自动注入触发词与长对话生图插件集。

本仓库包含：
- **ComfyUI 智能生图与 LoRA 搭配工具**（支持自动匹配 LoRA、注入触发词、导入/导出 `.recipe.json` 配方）
- **生成结果视觉自检工具**（自动检查手部/肢体崩坏，支持锁定种子局部重绘一次）
- **LoRA 本地索引器（`lora_organizer`）**（不破坏原有文件夹结构，自动提取模型摘要、触发词与推荐权重）
- **大模型底模整理与哈希校验器（`model_organizer`）**（计算 `SHA-256` 并反查 Civitai 元数据、核对语义 Hash 判断模型变更、生成 `.model_catalog.json`，并可选按 `Krea2/`、`MOSS_Image/`、`ZImageBase/` 等底模自动归类）
- **长对话上下文压缩过滤器 & 显存自动清理器**

> **免责声明**：本仓库不包含任何 ComfyUI 工作流文件或大模型/LoRA 权重。部分插件具备访问服务器本地目录与局域网接口的权限，安装前请自行审查代码。

---

## 目录结构

```text
.
├── tools/            # Open WebUI 工具插件（生图、视觉自检、手动清显存）
├── functions/        # Open WebUI 函数（上下文动态压缩、定期清显存）
├── models/           # 开箱即用的模型预设（导入后自动绑定好提示词与工具）
├── prompts/          # 快捷斜杠指令预设（如 /handoff 对话状态交接）
├── lora_organizer/   # 本地 LoRA 元数据蒸馏与索引构建工具（可选物理整理）
├── model_organizer/  # 本地扩散大模型 SHA-256/Civitai 索引与按底模整理工具
├── config/           # 共享默认配置目录（如 base_models.default.json）
├── docs/             # 进阶指南、参考文档与提示词示例
├── userscripts/      # 油猴/暴力猴浏览器辅助脚本
├── AGENTS.md         # AI 编程助手自动配置指南
├── requirements.txt  # Python 依赖列表
├── README.md
├── README_zh.md
└── LICENSE

```

子目录索引：[functions/README_zh.md](functions/README_zh.md) · [tools/README_zh.md](tools/README_zh.md) · [userscripts/README_zh.md](userscripts/README_zh.md)

---

## 环境要求

- **Open WebUI**：推荐 `>= 0.14.0`（插件头部声明为 `0.4.0`）。
- **ComfyUI**：保持运行且可被 Open WebUI 访问，并自行准备 API 格式工作流 JSON 与模型/LoRA 权重（Docker 网络配置见第一步）。
- **Python**：宿主机需 `>= 3.10` 以运行 `lora_organizer/` 与 `model_organizer/`（仅使用标准库）。
- **依赖包**：在 Open WebUI 的 Python 环境中安装 [`requirements.txt`](requirements.txt)（宿主机原生安装执行 `python -m pip install -r requirements.txt`，Docker 部署执行 `docker exec -it open-webui pip install requests Pillow pydantic`）。
- **LLM / 视觉接口**：需准备 OpenAI 兼容端点（如 Ollama），用于元数据索引、自动摘要与图像自检。
- **用户脚本（可选）**：Tampermonkey 或 Violentmonkey 浏览器扩展。

---

## 四步快速上手

### 第一步：在 Docker 中挂载目录（已有 Open WebUI 用户）

如果你已经用 Docker 部署好了 Open WebUI，**不需要重装**，只需在你原有的 `docker-compose.yml` 里补充以下 3 个目录映射。

> **注意**：**只改冒号 `:` 左边**（改成你电脑上的实际文件夹路径），**冒号右边的 `:/loras`、`:/outputs`、`:/workflows` 千万不要改**（插件默认按这三个容器内路径读取文件）。

```yaml
services:
  open-webui:
    # ... 保留你原有的配置 ...
    volumes:
      - open-webui:/app/backend/data
      - /你的/ComfyUI/models/loras:/loras     # 必填：让插件读取 LoRA 索引与触发词
      - /你的/ComfyUI/output:/outputs          # 建议：让插件直接读取 ComfyUI 生成的图片
      - /你的/ComfyUI/workflows:/workflows     # 必填：存放导出的 ComfyUI API 格式工作流 JSON
    extra_hosts:
      - "host.docker.internal:host-gateway"    # Linux Docker 访问宿主机 ComfyUI 必需（Windows/Mac 自带可不写）

```

**填写示例（以 Windows 电脑 ComfyUI 装在 `D:\ComfyUI` 为例，改好后长这样）：**

```yaml
    volumes:
      - open-webui:/app/backend/data
      - D:/ComfyUI/models/loras:/loras
      - D:/ComfyUI/output:/outputs
      - D:/ComfyUI/workflows:/workflows

```

*(提示：Windows 路径在 YAML 里建议写成正斜杠 `D:/ComfyUI/...`，可避免反斜杠 `\` 转义报错；若宿主机还没有 `workflows` 文件夹，提前新建一个即可。)*

* 如果 Open WebUI 部署在 Docker 且 Docker 和 ComfyUI 在同一台电脑上，容器内就统一填 `http://host.docker.internal:8188`。
* 如果直接源码部署在宿主机而非 Docker，则填 `http://127.0.0.1:8188`。

---

### 第二步：（强烈建议）构建本地 LoRA 索引

这一步让大模型看懂你本地有哪些 LoRA、该用什么触发词和权重，**全程不会移动或重命名你原有的任何 LoRA 文件**：

1. 进入 `lora_organizer/` 目录，双击运行 **`lora_organizer_zh.bat`**（英文系统可运行 `lora_organizer_en.bat`）。
2. 按提示填入宿主机的 LoRA 根目录路径（例如 `D:\ComfyUI\models\loras`）、本地大模型 API 地址（如 Ollama 的 `http://127.0.0.1:11434/v1`），以及可选的 `CIVITAI_API_KEY`（用于拉取 NSFW/受限模型的 Civitai 元数据，留空直接回车跳过，后续也可随时通过菜单 `[5]` 修改或清除）。
3. 选择 **`[1] 构建 / 更新 LoRA 搭配索引`**。
4. 完成后，程序会在你的 `loras` 根目录下自动生成隐藏索引文件 **`.pairing_catalog.json`**。由于第一步已经把该目录挂载到了容器的 `/loras`，Open WebUI 生图工具会自动读取它。

> **可选 — 使用 `model_organizer/` 整理 `diffusion_models/`**：进入 `model_organizer/` 运行 **`model_organizer_zh.bat`**（或 `model_organizer_en.bat`），可扫描 `ComfyUI/models/diffusion_models/`、计算完整 `SHA-256` 并反查 Civitai 信息、核对 `semantic_hash` 判断模型与元数据是否有变更、生成 `.model_catalog.json`，并可选按底模自动整理到 `Krea2/`、`MOSS_Image/`、`ZImageBase/` 等子目录。
>
> **动态自定义底模名称（两个整理器共用）**：默认枚举与规则位于 [`config/base_models.default.json`](config/base_models.default.json)。想**新增新底模名称**（无需手写正则），直接在任一 `.bat` 的**设置菜单 → `[6]` 新增自定义底模名称**即可（或在 gitignored 的 `config/base_models.local.json` 里写 `"custom_base_models": ["Flux.3", "Wan2.3"]`），别名、文件名正则与 LLM 提示词示例都会自动生成并同时在两个整理器生效。如需单个整理器独立覆盖，可放在各自 `workspace/base_models.json` 中（`canonical_examples` 默认追加去重，除非显式设 `"replace_canonical_examples": true`）。

---

### 第三步：将插件与预设导入 Open WebUI

如果有不确定的参数，请查阅[插件参数设置速查表](#插件参数设置速查表)。

推荐 Open WebUI **0.14.0 及以上版本**，按顺序导入以下文件：

| 要导入的文件 | 在 Open WebUI 里的操作路径 | 说明 |
| --- | --- | --- |
| **`tools/comfyui_image_generator.py`** | **工作空间 → 工具 → `+`（新建工具）** | 粘贴全部代码保存，然后点击右侧 **齿轮图标（设置 / Valves）** 配置工作流（见第四步）。 |
| **`tools/inspect_image.py`** | **工作空间 → 工具 → `+`（新建工具）** | 粘贴代码保存，在设置中填入支持看图的视觉模型接口（`http://.../v1/chat/completions`）。 |
| **`tools/clear_comfyui_memory.py`** | **工作空间 → 工具 → `+`（新建工具）** | 可选：供对话中手动释放 ComfyUI 显存。 |
| **`functions/context_compression_filter.py`** | **管理员面板 → 函数 → `+`（新建函数）** | 保存后记得**打开右侧启用开关**，并在设置中检查总结接口地址（`http://.../v1/chat/completions`）。过滤器会自动探测上下文窗口，并按可配置的百分比阈值触发压缩。 |
| **`functions/auto_clean_comfyui_memory.py`** | **管理员面板 → 函数 → `+`（新建函数）** | 可选：每隔 N 轮对话自动通知 ComfyUI 清理显存。 |
| **`models/comfyui_image_assistant_zh.json`** | **工作空间 → 模型 → 导入模型** | 导入后点开编辑页，在**基础模型**下拉框选中你本地的模型，核对已勾选的工具和函数后保存。（英文界面版：`models/comfyui_image_assistant.json`。） |
| **`prompts/handoff_prompt_zh.json`** | **工作空间 → 提示词 → 导入提示词** | 导入后在聊天框输入 `/handoff` 即可一键生成“生图状态交接单”。（英文版：`prompts/handoff_prompt.json`。） |

#### 插件参数设置速查表

点击已安装工具或函数右侧的 **齿轮图标（设置 / Valves）** 即可修改参数。上手时只需关注标有 **`⚠️ 必改`** 和 **`🔍 建议核对`** 的项目，其余保持默认即可。

| 所属插件 | 参数名 | 默认值 | 配置建议 | 作用说明 |
| --- | --- | --- | --- | --- |
| **`comfyui_image_generator.py`** | `WORKFLOW_PROFILES` | INI 填空模板 | **⚠️ 必改** | 工作流配置（默认极简 `key = value` INI 模板，也兼容 `{` 开头的旧版 JSON；按下方第四步填写）。 |
|  | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | Open WebUI 访问 ComfyUI 的地址。 |
|  | `LORA_DIR` | `/loras` | **🔍 建议核对** | 容器内挂载的 LoRA 根目录路径。 |
|  | `OUTPUT_DIR` | `/outputs` | **🔍 建议核对** | 容器内挂载的 ComfyUI 输出目录路径。 |
|  | `DEFAULT_WORKFLOW` | `default` | **🔍 建议核对** | 默认使用的工作流名称（须与 `WORKFLOW_PROFILES` 里的键一致）。 |
|  | `DEFAULT_RESOLUTION` | 空 | ⚪ 保持默认 | 可选默认分辨率：填写 `'832x1216'`（全局生效；对话中明确要求改比例/尺寸时允许模型临时覆盖），或按节点固定宽高 `'5:832x1216, 18:1024x1024'`。非空时跳过 `DEFAULT_MEGAPIXEL`；未找到可写分辨率节点时直接中止并报错。 |
|  | `DEFAULT_MEGAPIXEL` | 空 | ⚪ 保持默认 | 可选目标百万像素（按 `1024x1024` = `1.0` MP 计算，如 `'1.0'`、`'1.5'`）。当 `DEFAULT_RESOLUTION` 非空时自动跳过；留空分辨率时由模型自由选择画面比例并自动按 16 倍数等比缩放到目标像素量。 |
|  | `AUTO_FREE_MEMORY` | `true` | ⚪ 保持默认 | 生图批次完成且队列空闲时，自动调用 ComfyUI `POST /free` 卸载模型并释放显存/内存（设为 `false` 可保留热模型缓存）。 |
|  | `ENABLE_NSFW_LORAS` | `false` | **🔍 建议核对** | 是否允许检索索引中标记为 NSFW 的 LoRA。 |
|  | `LORA_CATALOG_PATH` | 空 | ⚪ 保持默认 | 留空会自动读取 `/loras/.pairing_catalog.json`。 |
|  | `PUBLIC_COMFYUI_URL` | `http://127.0.0.1:8188` | ⚪ 保持默认 | 浏览器直接访问 ComfyUI 的备用地址。 |
|  | `RECIPE_EXPORT_DIR` | 空 | ⚪ 保持默认 | 可选：同步保存导出配方的本地目录。 |
|  | `OPEN_WEBUI_UPLOADS_DIR` | `/app/backend/data/uploads` | ⚪ 保持默认 | 容器内 Open WebUI 上传文件缓存目录。 |
|  | `GENERATED_IMAGE_CACHE_DIR` | `/app/backend/data/cache/image/generations` | ⚪ 保持默认 | 容器内 Open WebUI 生成图片缓存目录。 |
| **`inspect_image.py`** | `api_url` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 建议核对** | 支持看图（Vision）的 OpenAI 兼容接口地址。 |
|  | `model_name` | 空 | **🔍 建议核对** | 视觉模型的名称 ID（必填，否则无法自检图片）。 |
|  | `api_key` | `EMPTY` | ⚪ 保持默认 | 接口密钥（本地模型留 `EMPTY` 即可）。 |
|  | `max_image_side` | `1280` | ⚪ 保持默认 | 送检图片的最大边长缩放限制（像素）。 |
| **`context_compression_filter.py`** | `priority` | `0` | ⚪ 保持默认 | 过滤器执行顺序，数值越小越先执行。 |
|  | `ENABLE_TOOL_PRUNING` | `true` | ⚪ 保持默认 | 折叠较早的冗长工具结果。 |
|  | `KEEP_RECENT_TOOL_TURNS` | `3` | ⚪ 保持默认 | 完整保留最近多少轮用户消息对应的工具结果。 |
|  | `ENABLE_AUTO_SUMMARY` | `true` | ⚪ 保持默认 | Token 估算达到上下文窗口比例阈值时总结更早的轮次。 |
|  | `TRIGGER_RATIO` | `0.75` | ⚪ 保持默认 | 达到探测到的上下文窗口的 75% 时开始压缩。 |
|  | `TARGET_RATIO` | `0.45` | ⚪ 保持默认 | 压缩后目标为不超过上下文窗口的 45%；最近轮次保留数仍会限制可压缩范围。 |
|  | `CONTEXT_WINDOW_OVERRIDE` | `0` | ⚪ 保持默认 | 自动探测不可用时，填写模型上下文上限 Token 数；`0` 表示自动探测。 |
|  | `FALLBACK_CONTEXT_WINDOW` | `65536` | ⚪ 保持默认 | 无法探测上下文窗口时使用的上限。 |
|  | `KEEP_RECENT_TURNS` | `4` | ⚪ 保持默认 | 摘要后保留的最近轮数。 |
|  | `SUMMARY_API_URL` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 建议核对** | 用于总结历史对话的 OpenAI 兼容接口地址。 |
|  | `SUMMARY_MODEL_NAME` | 空 | ⚪ 保持默认 | 总结模型 ID（留空则复用当前对话模型）。 |
|  | `SUMMARY_API_KEY` | 空 | ⚪ 保持默认 | 可选接口密钥。 |
|  | `SUMMARY_MAX_TOKENS` | `1500` | ⚪ 保持默认 | 单次摘要响应的最大长度。 |
|  | `DEBUG_LOG` | `false` | ⚪ 保持默认 | 在日志中记录 Token 估算和摘要断点。 |
| **`auto_clean_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | ComfyUI 服务地址。 |
|  | `CLEAN_EVERY_N_TURNS` | `10` | ⚪ 保持默认 | 每完成 N 轮对话自动请求 ComfyUI 释放显存（`0` 为关闭）。 |
| **`clear_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | ComfyUI 服务地址。 |
|  | `UNLOAD_MODELS` | `true` | ⚪ 保持默认 | 清理时是否卸载显存中当前加载的模型。 |
|  | `FREE_MEMORY` | `true` | ⚪ 保持默认 | 清理时是否释放缓存显存与显存碎片。 |

过滤器会依次检查当前请求和模型设置中的 `num_ctx`。如果 OpenAI 兼容聊天接口没有提供 `num_ctx`，请在 `CONTEXT_WINDOW_OVERRIDE` 中填写模型自己的上下文上限；未设置覆盖值且自动探测失败时才会使用回退值。（如需按用户指定默认工作流，也可在 `comfyui_image_generator.py` 的用户设置中填写 `PREFERRED_WORKFLOW`。）

---

### 第四步：填写 `WORKFLOW_PROFILES`（必须做）

> **AI 自动生成配置**：如果你不想自己找节点、改配置，只需把[下面第 1 步](#1-开启节点-id-显示并导出-api-格式工作流)导出的 API 格式工作流 `.json` 文件和本仓库的 **[`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md)** 一起丢给任意 AI 编程助手（如 Codex、Claude Code、Cursor），让它直接帮你生成 `WORKFLOW_PROFILES` 配置即可。
>
> **本地双击向导（推荐新手）**：也可以直接双击 [`workflow_profile_wizard/workflow_profile_wizard_zh.bat`](workflow_profile_wizard/workflow_profile_wizard_zh.bat)（英文版：[`workflow_profile_wizard_en.bat`](workflow_profile_wizard/workflow_profile_wizard_en.bat)），拖入导出的 API 工作流 `.json`（可选再拖入 `models/loras` 目录），向导会自动反推每个 LoRA 节点上游连接的底模并列出编号菜单供你点选（任意步骤输入 `b` 或 `back` 可回退到上一步，原填内容保留为默认值），生成后一键复制到剪贴板粘贴进 Valves 即可。
>
> **跨工具共享默认配置（`config/shared_config.local.json`）**：`lora_organizer`、`model_organizer` 与 `workflow_profile_wizard` 会自动共享 `LORA_DIR`、`MODEL_DIR`、`LLM_URL`、`LLM_MODEL`、`CIVITAI_API_KEY`（保存在被 `.gitignore` 忽略的 `config/shared_config.local.json`，模板见 [`config/shared_config.example.json`](config/shared_config.example.json)）。下次直接回车即可复用常用值；若输入的新值与常用值不同，会先提示 `[y/N]` 二次确认后再覆盖。

刚导入 `comfyui_image_generator.py` 时，设置里的 `WORKFLOW_PROFILES` 默认自带一份**挖空 INI 模板**（不需要写 JSON 引号或花括号），**至少填好 `workflow_path` 和 `positive_node_id_and_key` 才能生图**。同时 100% 向后兼容以 `{` 开头的旧版 JSON 格式。

#### 1. 开启节点 ID 显示并导出 API 格式工作流

1. 打开 ComfyUI 网页，点击左下角/右上角的 **齿轮图标（设置）**：
* **开启节点编号显示**：在设置顶部的搜索框输入 **`节点 ID`**（或依次进入 **`画面` → `节点` → `节点 ID 标签`**），将其设为 **`显示全部`**。此时画布上每个节点标题栏都会直接亮出 `#6`、`#3` 等编号，方便区分正向与负向提示词节点。
* **开启开发者模式**：在设置中搜索并开启 **`启用开发者模式选项`**（即开发者模式）。


2. 回到画布界面，右键点击顶部菜单栏的工作流 → **`导出 (API)`**（如果你使用的是旧版悬浮菜单，则是点击 **`保存 (API 格式)`**；注意不要点成普通的 `导出` 或 `保存`），导出一个 `.json` 文件（例如 `txt2img_api.json`）。
3. 把这个文件放进第一步挂载的 `/workflows` 文件夹里（容器内路径即为 `/workflows/txt2img_api.json`）。

#### 2. 对照画布上的 `#ID` 编号填表

直接看着 ComfyUI 画布节点标题栏上的 `#数字`（去掉 `#` 号，只填纯数字字符串），记录下面几个核心节点：

| 画布上的节点类型 | 填到配置里的哪个字段 | 说明 |
| --- | --- | --- |
| **正向提示词输入框**（连到采样器 `positive` 的 `CLIPTextEncode`） | `positive_node_id` | **必填**，注意看清连线，别填成负向提示词的 ID（如 `"6"`） |
| **负向提示词输入框**（连到采样器 `negative` 的 `CLIPTextEncode`） | `negative_node_id`、`negative_input_key` | 选填，多个节点用逗号分隔；蒸馏 / `CFG=1` / 无负向分支的工作流留空 `""` 或省略即可 |
| **LoRA 加载器**（`LoraLoader` 或 `Power Lora Loader (rgthree)`） | `lora_node_map` | **必填**，用于挂载大模型挑选的 LoRA（如 `"10"`） |
| **潜空间尺寸节点**（`EmptyLatentImage` / `EmptySD3LatentImage`） | `latent_node_id` | 选填，用于控制生成宽高（如 `5` 或 `5, 18`；也可按节点固定尺寸，如 `5:832x1216, 18:1024x1024`）。不填也会自动搜索；若配置了分辨率/megapixel Valve 但无匹配节点则会直接中止并报错 |
| **采样器**（`KSampler`） | `ksampler_nodes` | 选填，用于控制随机种子与采样步数（如 `"3"`） |
| **输出图像节点**（`SaveImage` 或 `PreviewImage`） | `output_node_whitelist` | 选填，指定回传哪几个节点的图片（如 `"9"`，多个用逗号隔开）；用 `PreviewImage` 不会在本地 `output` 目录残留文件 |
| **参考图加载节点**（`LoadImage`） | `load_image_node_id` | 仅图生图/参考图工作流需要（如 `"12"`） |
| **模型 / CLIP / VAE 加载节点**（`UNETLoader`、`CheckpointLoaderSimple`、`CLIPLoader`、`DualCLIPLoader`、`VAELoader`） | `load_model`、`load_clip`、`load_vae` | 选填，可在 `WORKFLOW_PROFILES` 中手动传入权重路径（如 `{"node_id": "12", "model_path": "ZImageBase/model.safetensors"}`），提交前会自动校验并给出清晰报错提示 |

#### 3. 按 INI 模板填空并填入 `WORKFLOW_PROFILES`

> **零 JSON 格式**：`WORKFLOW_PROFILES` 仅支持两种格式：用 `=== start ===` 和 `=== end ===` 包裹的 `key = value` 工作流块（支持 `#` 整行注释，选填项留空自动忽略），或以 `{` 开头的标准 JSON。若已填写 `workflow_path` 但漏填或填错节点 ID，工具会自动扫描该 API JSON 并返回可直接复制修改的 `=== start ===` / `=== end ===` 填空草稿。

**模板 A：单工作流极简版（新手推荐，直接填空）**

```ini
=== start ===
[default]

desc = 默认文生图工作流

workflow_path = /workflows/txt2img_api.json

# 格式：<id>.<input_key>（多个节点用逗号分隔），例如 '6.text' 或 '6.text, 7.prompt'。
positive_node_id_and_key = 6.text

# 选填，同样格式：<id>.<input_key>，例如 '7.text' 或 '7.text, 8.prompt'。
negative_node_id_and_key =

latent_node_id = 5

output_node_whitelist = 9

ksampler = base:3

# LoRA 格式：<文件夹或底模名>:<节点ID> | 可选说明
# 例如：'lora = Flux/:10 | Flux LoRA' 或 'lora = wan2.2/high_noise/:10 | Wan 高噪 LoRA'
# 建议明确填写 LoRA 文件夹或底模名，防止模型挑错底模文件夹；仅当整个 LORA_DIR 都是同一底模时才用 *:10。
lora = Flux/:10 | Flux LoRA 加载器
=== end ===
```

**模板 B：多工作流进阶版（文生图 + 参考图编辑 + 按文件夹路由 LoRA）**

```ini
=== start ===
[default]

desc = 标准文生图工作流

workflow_path = /workflows/txt2img_api.json

positive_node_id_and_key = 6.text

negative_node_id_and_key =

latent_node_id = 5

output_node_whitelist = 9

ksampler = base:3 | 主采样器

lora = wan2.2/high_noise/:10 | Wan 高噪 LoRA 加载器
lora = Flux/:22 | Flux LoRA 加载器

# 可选覆盖模型权重（无需双引号；格式：<节点ID>:<相对路径>；DualCLIPLoader 用 | 分隔多个路径）：
# 例如：'load_model = 12:ZImageBase/model.safetensors'、'load_clip = 11:clip_l.safetensors | t5xxl.safetensors'、'load_vae = 13:ae.safetensors'
# load_model = 12:ZImageBase/model.safetensors
# load_clip = 11:clip_l.safetensors | t5xxl.safetensors
# load_vae = 13:ae.safetensors
=== end ===

=== start ===
[img2img_ref]

desc = 参考图修改与垫图工作流（需要用户上传参考图）

workflow_path = /workflows/img2img_api.json

positive_node_id_and_key = 6.text

load_image_node_id = 12

output_node_whitelist = 9

ksampler = base:3 | 图生图采样器

lora = SDXL/:10 | SDXL LoRA 加载器
=== end ===
```

**配置项解释：**

* **`positive_node_id_and_key` / `negative_node_id_and_key`**：直接写 `<id>.<input_key>`（如 `6.text`），多个节点用逗号分隔（如 `6.text, 7.prompt`）；若只写数字 `6` 会默认使用 `.text`。旧版的 `positive_node_id` / `positive_input_key` / `negative_node_id` / `negative_input_key` 仍保持兼容。
* **`ksampler`**：支持 `base:3`、直接写数字 `3`（自动归为 `base`），或用逗号 / 重复多行配置多个阶段（如 `base:3 | 主采样, hires:15 | 高清放大`）。`"base"` 只是阶段外号，不是模型名。
* **`lora`（对应 `lora_node_map`）怎么填？** 每条**必须**写成 `<文件夹或底模名>:<节点ID>`（可选在后面加 `| 说明`）；直接写裸数字 `lora = 10` 会被拒绝，以防模型挑错底模文件夹：
  1. **写文件夹路径（最直观）**：填 `ComfyUI/models/loras/` 下的子文件夹路径（如 `Flux/:22`、`wan2.2/high_noise/:10`），子文件夹优先级高于父文件夹。
  2. **写底模名字（没整理文件夹时用）**：只要跑过 `lora_organizer` 建了索引，可直接填底模名（如 `Illustrious:10`、`Flux.1 D:22`）。
  3. **慎用 `*:10`**：只有当 `LORA_DIR` 下全部 LoRA 都属于同一底模或确实需要兜底时才写 `*`；不写 `*` 时，其他底模的 LoRA 会被代码直接拦截屏蔽，更不容易选错。
* **可选 `load_model` / `load_clip` / `load_vae` 手动权重路径控制**：格式为 `<节点ID>:<ComfyUI相对路径>`，**不需要加双引号**（也支持 `<节点ID>.<input_key>:<路径>`；若误加首尾 `"..."`/`'...'` 引号也会自动剥离）。`DualCLIPLoader` 可用 `|` 分隔多个路径（如 `11:clip_l.safetensors | t5xxl.safetensors`），多个加载节点用逗号或重复多行填写。执行前会自动对照 ComfyUI 节点列表校验节点 ID、字段名与权重路径，路径写错、带了多余前缀或被整理移动时都会返回明确修改建议。
* **兼容旧版 JSON 格式**：如果 `WORKFLOW_PROFILES` 以 `{` 开头，仍按原有纯 JSON 格式解析，老用户无需迁移。

#### 示例代码（不推荐）

> **提示**：建议直接在 Open WebUI Tool Valves（齿轮设置）中修改配置；不推荐直接改代码，因为随版本更新会被覆盖，且语法更容易出错。

使用**模板 B** 的最终 `WORKFLOW_PROFILES` 样式参考如下：

```python
WORKFLOW_PROFILES: str = Field(
    default=json.dumps(
        {
            "default": {
                "desc": "标准文生图工作流",
                "workflow_path": "/workflows/txt2img_api.json",
                "positive_node_id": "6",
                "positive_input_key": "text",
                "latent_node_id": "5",
                "output_node_whitelist": "9",
                "ksampler_nodes": {
                    "base": {
                        "node_id": "3",
                        "desc": "主采样器",
                    }
                },
                "lora_node_map": {
                    "wan2.2/high_noise/": {
                        "node_id": "10",
                        "desc": "Wan 高噪 LoRA 加载器",
                    },
                    "Flux/": {
                        "node_id": "22",
                        "desc": "Flux LoRA 加载器",
                    },
                    "*": {
                        "node_id": "10",
                        "desc": "兜底默认 LoRA 加载器",
                    },
                },
            },
            "img2img_ref": {
                "desc": "参考图修改与垫图工作流（需要用户上传参考图）",
                "workflow_path": "/workflows/img2img_api.json",
                "positive_node_id": "6",
                "positive_input_key": "text",
                "load_image_node_id": "12",
                "output_node_whitelist": "9",
                "ksampler_nodes": {
                    "base": {
                        "node_id": "3",
                        "desc": "图生图采样器",
                    }
                },
                "lora_node_map": {
                    "*": {
                        "node_id": "10",
                        "desc": "默认 LoRA 加载器",
                    }
                },
            },
        },
        ensure_ascii=False,
    ),
    description="JSON object mapping workflow names to paths and node IDs. lora_node_map supports relative folder prefixes (e.g. Flux/), indexed base_model names, and the * wildcard.",
)

```

---

## 许可证

基于 MIT 协议开源，详见 [LICENSE](LICENSE)。
