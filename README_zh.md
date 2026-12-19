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
├── utilities/        # 本地双击运行的 .bat 实用工具（无需导入 Open WebUI）
│   ├── lora_organizer/          # 本地 LoRA 元数据蒸馏与索引构建工具（可选物理整理）
│   ├── model_organizer/         # 本地扩散大模型 SHA-256/Civitai 索引与按底模整理工具
│   └── workflow_profile_wizard/ # 交互式 ComfyUI API 工作流 → WORKFLOW_PROFILES 向导
├── config/           # 共享默认配置目录（base_models.default.json、shared_config.example.json、src/shared_config.py）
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
- **Python**：宿主机需 `>= 3.10` 以运行 `utilities/` 下的本地工具（仅使用标准库）。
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

1. 进入 `utilities/lora_organizer/` 目录，双击运行 **`lora_organizer_zh.bat`**（英文系统可运行 `lora_organizer_en.bat`）。
2. 按提示填入宿主机的 LoRA 根目录路径（例如 `D:\ComfyUI\models\loras`）、本地大模型 API 地址（如 Ollama 的 `http://127.0.0.1:11434/v1`），以及可选的 `CIVITAI_API_KEY`（用于拉取 NSFW/受限模型的 Civitai 元数据，留空直接回车跳过，后续也可随时通过菜单 `[5]` 修改或清除）。
3. 选择 **`[1] 构建 / 更新 LoRA 搭配索引`**。
4. 完成后，程序会在你的 `loras` 根目录下自动生成隐藏索引文件 **`.pairing_catalog.json`**。由于第一步已经把该目录挂载到了容器的 `/loras`，Open WebUI 生图工具会自动读取它。

> **可选 — 使用 `model_organizer` 整理 `diffusion_models/`**：进入 `utilities/model_organizer/` 运行 **`model_organizer_zh.bat`**（或 `model_organizer_en.bat`），可扫描 `ComfyUI/models/diffusion_models/`、计算完整 `SHA-256` 并反查 Civitai 信息、核对 `semantic_hash` 判断模型与元数据是否有变更、生成 `.model_catalog.json`，并可选按底模自动整理到 `Krea2/`、`MOSS_Image/`、`ZImageBase/` 等子目录。
>
> **动态自定义底模名称（两个整理器共用）**：默认枚举与规则位于 [`config/base_models.default.json`](config/base_models.default.json)。想**新增新底模名称**（无需手写正则），直接在任一 `.bat` 的**设置菜单 → `[6]` 新增自定义底模名称**即可（或在 gitignored 的 `config/base_models.local.json` 里写 `"custom_base_models": ["Flux.3", "Wan2.3"]`），别名、文件名正则与 LLM 提示词示例都会自动生成并同时在两个整理器生效。如需单个整理器独立覆盖，可放在各自 `utilities/*/workspace/base_models.json` 中（`canonical_examples` 默认追加去重，除非显式设 `"replace_canonical_examples": true`）。

---

### 第三步：将插件与预设导入 Open WebUI

推荐 Open WebUI **0.14.0 及以上版本**，按下列目录顺序导入；各目录下的完整文件清单、版本号与 Valves 参数速查表请点对应 README 查看：

| 目录 | 在 Open WebUI 里的操作路径 | 清单与参数速查 |
| --- | --- | --- |
| **`tools/`** | **工作空间 → 工具 → `+`（新建工具）** | 粘贴代码保存后点击 **齿轮图标（设置 / Valves）**——详见 [`tools/README_zh.md`](tools/README_zh.md)。 |
| **`functions/`** | **管理员面板 → 函数 → `+`（新建函数）** | 保存后记得**打开右侧启用开关**并核对 Valves——详见 [`functions/README_zh.md`](functions/README_zh.md)。 |
| **`models/`** | **工作空间 → 模型 → 导入模型** | 导入后选中本地**基础模型**、核对工具与函数后保存——详见 [`models/README_zh.md`](models/README_zh.md)。 |
| **`prompts/`** | **工作空间 → 提示词 → 导入提示词** | 添加 `/handoff_zh` 等斜杠指令预设——详见 [`prompts/README_zh.md`](prompts/README_zh.md)。 |

---

### 第四步：填写 `WORKFLOW_PROFILES`（必须做）

> **AI 自动生成配置**：如果你不想自己找节点、改配置，只需把[下面第 1 步](#1-开启节点-id-显示并导出-api-格式工作流)导出的 API 格式工作流 `.json` 文件和本仓库的 **[`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md)** 一起丢给任意 AI 编程助手（如 Codex、Claude Code、Cursor），让它直接帮你生成 `WORKFLOW_PROFILES` 配置即可。
>
> **本地双击向导（推荐新手）**：也可以直接双击 [`utilities/workflow_profile_wizard/workflow_profile_wizard_zh.bat`](utilities/workflow_profile_wizard/workflow_profile_wizard_zh.bat)（英文版：[`workflow_profile_wizard_en.bat`](utilities/workflow_profile_wizard/workflow_profile_wizard_en.bat)），拖入导出的 API 工作流 `.json`（可选再拖入 `models/loras` 目录），向导会自动反推每个 LoRA 节点上游连接的底模并列出编号菜单供你点选（任意步骤输入 `b` 或 `back` 可回退到上一步，原填内容保留为默认值），生成后一键复制到剪贴板粘贴进 Valves 即可。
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
