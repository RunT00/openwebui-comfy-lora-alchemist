[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 工具（Tools）

本目录包含导入 Open WebUI 使用的**工具（Tool）**插件（`Tools` 类），供模型在对话中浏览 LoRA、调用 ComfyUI 生图、视觉自检生成结果以及按需释放显存。

## 文件索引

| 文件 | 名称与版本 | 暴露方法 | 关键备注 |
| --- | --- | --- | --- |
| [`clear_comfyui_memory.py`](./clear_comfyui_memory.py) | Clear ComfyUI Memory (`1.0.0`) | `clear_comfyui_memory` | 通过 `POST /free` 卸载空闲 ComfyUI 模型并释放显存。依赖 `requests`、`pydantic`。 |
| [`comfyui_image_generator.py`](./comfyui_image_generator.py) | ComfyUI Image Generator with LoRA Recipes (`2.12.3`) | `list_local_loras`、`get_lora_details`、`generate_image_with_loras`、`export_lora_recipe`、`read_lora_recipe`、`inspect_comfyui_image_workflow`、`edit_and_rerun_image_workflow` | 支持 WebSocket 实时进度、提交前校验 LoRA 路由、`selected_loras` / `add_loras` 兼容 `weight`/`strength_model`/`model_strength`/`lora_strength` 别名与单对象或 JSON 字符串入参（若命中已锁定权重的 `fixed_lora` 会明示忽略的请求权重）、多个 LoRA 命中同一普通单槽 `LoraLoader` / `LoraLoaderModelOnly` 时自动串联新节点（避免静默覆盖）、透出 `lora_selection_policy`（`LORA_SELECTION_MODE`）与可调单图超时阈值（`GENERATION_TIMEOUT_SEC`）、按需禁用工作流内嵌或 `fixed_lora`（`generate_image_with_loras` 的 `disable_loras` 与 `edit_and_rerun_image_workflow` 的 `remove_loras`）、支持控制触发词自动注入（`inject_triggers` / `skip_triggers`，且 `verbatim=True` 时不再强行注入触发词）、`.recipe.json` 配方导入导出、基于原图内嵌工作流的语义修改与重跑（增删 LoRA 自动注入触发词与拼接节点、改提示词/风格、换 seed、调采样与尺寸、底层 `overrides`）、提交前自动展开 `%date:...%` 并刷新被冻结的 `SaveImage` 日期/时间路径（`AUTO_REFRESH_SAVE_DATE` / `SAVE_DATE_TIMEZONE`）、自动读取 `LORA_DIR` 下的 `.pairing_catalog.json`（含 slider/区间类 LoRA 的可选 `weight_range` 字段）以及可选 `AUTO_FREE_MEMORY`。依赖 `Pillow`、`pydantic`。 |
| [`inspect_image.py`](./inspect_image.py) | Image Self-Inspector (`1.5.1`) | `inspect_image` | 执行反向肢体起止点追踪与 POV 核查（输出 `suspected_issues` 与可选 `aspect_ratio_suggestion`），自动剥离 `<think>`，解析失败返回 `SKIPPED`，按 `Valves.max_retries` 限制重试。依赖 `requests`、`Pillow`、`pydantic`。 |

## 参数设置速查表（Valves）

点击已安装工具右侧的 **齿轮图标（设置 / Valves）** 修改参数。上手只需先关注 **`⚠️ 必改`** 与 **`🔍 建议核对`** 项。

| 所属工具 | 参数名 | 默认值 | 配置建议 | 作用说明 |
| --- | --- | --- | --- | --- |
| **`comfyui_image_generator.py`** | `WORKFLOW_PROFILES` | INI 填空模板 | **⚠️ 必改** | `=== start ===` / `=== end ===` INI 工作流配置（兼容 `{` 开头的旧版 JSON）。漏填或错填节点时会自动扫描 JSON 并返回填空草稿。 |
|  | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | Open WebUI 访问 ComfyUI 的地址（若自定义了端口/主机请替换；宿主机原生部署如 `http://127.0.0.1:8188`）。 |
|  | `LORA_DIR` | `/loras` | **🔍 建议核对** | Open WebUI 可访问的 LoRA 根目录。 |
|  | `OUTPUT_DIR` | `/outputs` | **🔍 建议核对** | Open WebUI 可访问的 ComfyUI 输出目录。 |
|  | `LOCAL_IMAGE_DIR` | 空 | ⚪ 保持默认 | 可选：额外挂载的本地原图目录（逗号分隔），用于原图内嵌工作流查找与改参重跑（`OUTPUT_DIR` 始终包含在内）。 |
|  | `WORKFLOW_DIR` | `/workflows` | **🔍 建议核对** | 工作流根目录；`workflow_path` 可填相对于此目录的路径（也兼容绝对路径）。 |
|  | `DEFAULT_WORKFLOW` | `default` | **🔍 建议核对** | 默认工作流名称（须存在于 `WORKFLOW_PROFILES` 中）。 |
|  | `ENABLE_NSFW_LORAS` | `false` | **🔍 建议核对** | 是否允许检索索引中标记为 NSFW 的 LoRA。 |
|  | `SEED` | 空 | ⚪ 保持默认 | 留空或负数（如 `-1`）为随机种子；`0` 或正整数为固定种子。 |
|  | `RESOLUTION` | 空 | ⚪ 保持默认 | 全局 `WxH`（如 `'832x1216'`；跳过未固定节点的 `MEGAPIXEL`/`ASPECT_RATIO`）或按节点固定 `'5:832x1216, 18:1024x1024'`。无匹配可写节点时中止报错。 |
|  | `MEGAPIXEL` | 空 | ⚪ 保持默认 | 目标百万像素（按 `1024x1024` = `1.0` MP，如 `'1.0'`、`'1.5'`）。仅在设了全局 `RESOLUTION` 时跳过未固定节点；尺寸按 16 对齐。 |
|  | `ASPECT_RATIO` | 空 | ⚪ 保持默认 | 固定画面比例 `'W:H'`（如 `'4:3'`、`'16:9'`，兼容全角 `'：'` 或 `'/'`）。配合 `MEGAPIXEL` 或默认 `1.0 MP`；仅被全局 `RESOLUTION` 覆盖。 |
|  | `AUTO_FREE_MEMORY` | `true` | ⚪ 保持默认 | 批次结束且队列空闲时自动 `POST /free` 释放显存（`false` 保留热模型）。 |
|  | `AUTO_REFRESH_SAVE_DATE` | `true` | ⚪ 保持默认 | 提交前自动展开 `SaveImage` `filename_prefix` 中的 `%date:...%` 并刷新被冻结的日期/时间片段（如 `2026-12-21/013339`），覆盖普通生图与原图重跑，跳过显式 `overrides`。 |
|  | `SAVE_DATE_TIMEZONE` | 空 | ⚪ 保持默认 | 可选：`AUTO_REFRESH_SAVE_DATE` 使用的时区（如 `Asia/Shanghai`、`UTC+8`、`+08:00`）。留空走容器/系统本地时间。 |
|  | `LORA_SELECTION_MODE` | `auto` | ⚪ 保持默认 | 通过 `lora_selection_policy` 透出给模型：`auto`（常规可自动搭 LoRA，`verbatim=True` 透传时不主动加额外 `selected_loras`）、`always`（透传也允许自动搭）、`explicit_only`（仅用户明确要求时挂载）。 |
|  | `SUGGESTED_LORA_COUNT` | 空 | ⚪ 保持默认 | 自动挑选 LoRA 时的总激活数量软建议（如 `0`、`0-2`、`3` 或 `2-4`，含工作流内嵌与 `fixed_lora`；`0` 表示默认尽量不额外添加）。留空（Open WebUI 中切回 `Default`）或填 `-1`（任意负数）表示无数量建议。合并进 `lora_selection_policy`；`explicit_only` 模式下忽略。 |
|  | `GENERATION_TIMEOUT_SEC` | `1200` | ⚪ 保持默认 | 单张图等待 ComfyUI 完成的超时秒数，同时覆盖普通生图与原图重跑（最小 `30`，留空默认 `1200`）。 |
|  | `LORA_CATALOG_PATH` | 空 | ⚪ 保持默认 | 显式索引路径；留空则自动读取 `LORA_DIR` 下的 `.pairing_catalog.json`。 |
|  | `PUBLIC_COMFYUI_URL` | `http://127.0.0.1:8188` | ⚪ 保持默认 | 浏览器直接访问 ComfyUI 的可选备用地址。 |
|  | `RECIPE_EXPORT_DIR` | 空 | ⚪ 保持默认 | 同步保存导出 `.recipe.json` 配方的可选目录。 |
|  | `OPEN_WEBUI_UPLOADS_DIR` | `/app/backend/data/uploads` | ⚪ 保持默认 | Open WebUI 上传文件缓存目录。 |
|  | `GENERATED_IMAGE_CACHE_DIR` | `/app/backend/data/cache/image/generations` | ⚪ 保持默认 | Open WebUI 生成图片缓存目录。 |
| **`inspect_image.py`** | `api_url` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 建议核对** | 支持看图（Vision）的 OpenAI 兼容接口。 |
|  | `model_name` | 空 | **🔍 建议核对** | 必填视觉模型 ID。 |
|  | `api_key` | `EMPTY` | ⚪ 保持默认 | 接口密钥（本地服务留 `EMPTY`）。 |
|  | `max_image_side` | `0` | ⚪ 保持默认 | 送检图片最大边长像素（`0` 直送原图；正整数等比缩放并转无损 PNG）。 |
|  | `strictness` | `balanced` | ⚪ 保持默认 | 严格度：`lenient`、`balanced`（默认）或 `strict`。 |
|  | `max_retries` | `1` | ⚪ 保持默认 | 遇到 `CRITICAL_FAIL` 时每轮最多自动重试次数（`0` = 仅检查不重绘）。 |
| **`clear_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | ComfyUI 服务地址。 |
|  | `UNLOAD_MODELS` | `true` | ⚪ 保持默认 | 清理时是否卸载显存中的模型。 |
|  | `FREE_MEMORY` | `true` | ⚪ 保持默认 | 清理时是否释放缓存显存与碎片。 |

也可在 `comfyui_image_generator.py` 的用户设置（`UserValves`）中指定 `PREFERRED_WORKFLOW`。

## `WORKFLOW_PROFILES` 进阶指令（`comfyui_image_generator.py`）

- **提示词节点**：`positive_node_id_and_key` / `negative_node_id_and_key` 推荐 `<id>:<input_key>`（兼容子图节点 ID/字段名含冒号），仍支持旧版 `<id>.<input_key>`。`list_local_loras` 与 `read_lora_recipe` 会透出 `negative_prompt_bound`，未绑定负面提示词节点时提示模型省略 `negative_prompt`。
  - 示例：`positive_node_id_and_key = 6:text, 12:4:prompt`（或旧版 `negative_node_id_and_key = 7.text`）。
- **LoRA 路由**：`lora = <文件夹或底模名>:<节点ID> | 可选说明`（子目录优先，其次底模名，最后 `*`）。遇到不存在、未路由或无路由配置时会在提交前直接中止，并返回 `did_you_mean` 与 `same_folder_loras` 提示。
  - 示例：`lora = wan2.2/high_noise/:10 | Wan 高噪`、`lora = Illustrious:10 | 按索引底模名`，或兜底 `lora = *:10 | 默认加载器`。
- **固定 LoRA**：可重复写 `fixed_lora = <node_id>:<relative_path>[:<strength>] | 可选说明`（或 JSON `fixed_loras`）。`strength` 留空（含结尾 `:`）时自动取索引推荐权重或 `0.75`，支持模型显式覆盖并自动注入触发词。
  - 示例：`fixed_lora = 10:Flux/style.safetensors:0.8 | 常驻画风` 或 `fixed_lora = 10:Flux/detailer.safetensors:`（自动权重）。
- **采样器默认参数**：`ksampler = <阶段名>:<节点ID> (key=val, ...) | 可选说明`（运行时 `sampler_overrides` 优先）。
  - 示例：`ksampler = base:3 (steps=25, cfg=4.0, denoise=1.0, sampler_name=euler, scheduler=simple) | 主采样器`（运行时覆盖：`sampler_overrides={"base": {"steps": 30}}`）。
- **权重路径覆写**：`load_model`、`load_clip`、`load_vae` 使用 `<node_id>:<relative_path>`（`DualCLIPLoader` 用 `|` 分隔多个路径），提交前会对照 ComfyUI `/object_info` 校验。
  - 示例：`load_model = 12:ZImageBase/model.safetensors`、`load_clip = 11:clip_l.safetensors | t5xxl.safetensors`、`load_vae = 13:ae.safetensors`。
- **布尔开关**：可重复写 `switch = <name>:<node_id>.<input_key>[=<true|false>] | 可选说明`，通过 `workflow_switches` 暴露给模型并可用 `switches=...` 按次覆盖。
  - 示例：`switch = sd_upscale:999.boolean=true | SD 放大`（按次覆盖：`generate_image_with_loras(..., switches={"sd_upscale": false})`）。
- **原图内嵌工作流修改与重跑**：`inspect_comfyui_image_workflow` 读取 SaveImage 原图 PNG/WebP 内的 API `prompt` 图谱（支持 `OUTPUT_DIR` / `LOCAL_IMAGE_DIR` 相对路径、含 `/output/` 或 `/outputs/` 的宿主机路径、文件名/关键词与 `"latest"`；`image_path` 留空时自动回退读取最新未压缩聊天附件）。`edit_and_rerun_image_workflow` 支持语义化修改（`prompt`/`negative_prompt`、`add_loras` 自动取推荐权重+注入触发词+缺失时自动拼接 LoRA 节点、`remove_loras`、`seed`/`randomize_seed`、`steps`/`cfg`/`sampler_name`/`scheduler`/`denoise`、`width`/`height` 与底层 `overrides`），生成类 Valve 不会覆盖原图设置。
  - 示例：`edit_and_rerun_image_workflow(image_path="latest", add_loras=[{"lora_name": "Flux/style.safetensors"}], randomize_seed=True)`。
- **分辨率策略（`resolution_policy`）**：在 `list_local_loras` / `read_lora_recipe` 中透出并在生图完成时实时回显；当 `mode='megapixel'` 且存在未固定节点但模型漏传 `width`/`height` 时，先返回一次 `ACTION_REQUIRED` 提醒重调，若紧接着仍省略则回退 `fallback:832x1216`。
  - 示例：`{"mode": "megapixel", "megapixel": 1.0, "base_pixels_per_mp": "1024x1024"}` → 调用 `generate_image_with_loras` 时传 `width=896, height=1152`（自动按 `~1.0 MP` 等比缩放并按 16 对齐）。

## 使用提示

- 在 Open WebUI 通过 **工作空间 → 工具 → `+`（新建工具）** 导入完整代码并保存，然后点击**齿轮图标（设置 / Valves）**配置。
- 将 ComfyUI **API 格式**工作流放入 `WORKFLOW_DIR`（默认 `/workflows`），并填写 `WORKFLOW_PROFILES`（详见 [`docs/workflow_profile_generator.md`](../docs/workflow_profile_generator.md) 或根目录 README）。
- Docker 部署时默认推荐挂载 `/loras`、`/workflows`、`/outputs`（挂载到其他路径时同步改对应 Valve 即可）；访问宿主机服务请用 `http://host.docker.internal:<port>`。

[← 返回根目录 README](../README_zh.md)
