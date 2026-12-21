[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 工具（Tools）

本目录包含导入 Open WebUI 使用的**工具（Tool）**插件（`Tools` 类），供模型在对话中浏览 LoRA、调用 ComfyUI 生图、视觉自检生成结果以及按需释放显存。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`clear_comfyui_memory.py`](./clear_comfyui_memory.py) | Clear ComfyUI Memory (`1.0.0`) | 提供 `clear_comfyui_memory` 方法，通过 `/free` 接口卸载空闲 ComfyUI 模型并释放显存。 | 依赖 `requests`、`pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`COMFYUI_URL`、`UNLOAD_MODELS`、`FREE_MEMORY`。 |
| [`comfyui_image_generator.py`](./comfyui_image_generator.py) | ComfyUI Image Generator with LoRA Recipes (`2.6.1`) | 提供 `list_local_loras`、`get_lora_details`、`generate_image_with_loras`、`export_lora_recipe` 和 `read_lora_recipe`，支持 ComfyUI 生图与 `.recipe.json` 配方流转。 | 依赖 `Pillow`、`pydantic`（Open WebUI `>= 0.4.0`）。**必须配置 `WORKFLOW_PROFILES`**（Valves；默认自带 `=== start ===` / `=== end ===` 填空模板，同时兼容 `{` 开头的标准 JSON，漏填/错填节点时会自动扫描 API JSON 并吐出填空草稿）；通过 WebSocket 实时推送 ComfyUI 总进度与当前采样节点百分比（排队/加载无步数时自动回退显示等待秒数）；支持 `SEED`、`RESOLUTION`（全局 `WxH` 覆盖未固定节点的 `MEGAPIXEL`/`ASPECT_RATIO`；按节点 `id:WxH` 仅锁定指定节点，不屏蔽其他节点；无匹配节点直接中止报错）、`MEGAPIXEL`（`1024x1024` 基准；仅在存在全局 `RESOLUTION` 时跳过）、`ASPECT_RATIO`（`W:H` 格式，无全局 `RESOLUTION` 时即生效，`MEGAPIXEL` 留空时默认按 `1.0 MP` 计算）；所有全局尺寸 Valve 留空且未传宽高时保留工作流 JSON 原尺寸；`list_local_loras` 与 `read_lora_recipe` 均在返回 JSON 靠前位置透出 `resolution_policy`，且 `generate_image_with_loras` 完成消息也会实时回显当前 `resolution_policy`（当 `mode='megapixel'` 且存在未固定节点但未传宽高时，在提交 ComfyUI 前会返回一次 `ACTION_REQUIRED` 提醒模型补齐 `width`/`height` 重调，若紧接着再次省略则自动回退 `fallback:832x1216` 防止死循环；并在结果来源中区分 `megapixel:<X>MP(llm)` 与 `fallback:832x1216`）；支持在 `WORKFLOW_PROFILES` 中通过可重复的 `fixed_lora = <node_id>:<relative_path>[:<strength>] \| 可选说明`（或 JSON `fixed_loras`）配置始终加载的固定 LoRA（strength 留空或写结尾 `:` 时默认取索引推荐权重 / `0.75`，且允许模型在 `selected_loras` 中显式传入推荐强度覆盖；自动启用、自动注入触发词，并在 `list_local_loras` 中标为 `FIXED_IN_PROFILE` / `configured_fixed_loras`）；在提交 ComfyUI 前校验 `selected_loras` 与 `fixed_lora`，遇到不存在（返回 `did_you_mean` 近似建议与 `same_folder_loras` 同目录真实文件清单）、无匹配路由或工作流未配置 LoRA 路由时直接中止报错而不再静默跳过；支持在 `WORKFLOW_PROFILES` 中配置默认采样参数（INI 写法 `ksampler = base:3 (steps=25, cfg=4.0, denoise=1.0, sampler_name=euler, scheduler=simple) | desc`，或 JSON 中在 `ksampler_nodes` 阶段对象里写 `params` / 直接字段；对话调用时的 `sampler_overrides` 优先覆盖）；支持在配置中通过 `load_model`、`load_clip`、`load_vae` 手动覆盖模型权重路径并提供路径错误诊断；支持可重复配置的布尔开关 `switch = <name>:<node_id>.<input_key>[=<true\|false>] \| 可选说明`，会通过 `list_local_loras` 返回的 `workflow_switches` 暴露给模型，并支持在 `generate_image_with_loras(..., switches=...)` 中按次覆盖；支持通过 `AUTO_FREE_MEMORY` 在队列空闲时自动 `POST /free` 释放显存；存在时自动读取 `/loras/.pairing_catalog.json`（由 `lora_organizer` 生成）；支持 `UserValves.PREFERRED_WORKFLOW`。 |
| [`inspect_image.py`](./inspect_image.py) | Image Self-Inspector (`1.5.0`) | 提供 `inspect_image` 方法，执行全量不早停的反向肢体起止点追踪与机位 POV 核查（优先排查跨肢体嫁接 `(c)` 再判定画外悬空手 `(b)`，并额外输出 `suspected_issues` 存疑清单），并在因画幅裁切导致肢体/主体未完整入镜时返回可选的 `aspect_ratio_suggestion`，每轮最多允许按 `Valves.max_retries` 次重试。 | 依赖 `requests`、`Pillow`、`pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`api_url`、`model_name`（必填视觉模型 ID）、`api_key`、`max_image_side`（`0` = 直送原图）、`strictness`（`balanced`）、`max_retries`（`1`）。自动剥离 `<think>` 块，解析失败返回 `SKIPPED` 而非假 `PASS`。需配合 `comfyui_image_generator.py` 使用。 |

## 参数设置速查表（Valves）

点击已安装工具右侧的 **齿轮图标（设置 / Valves）** 即可修改参数。上手时只需关注标有 **`⚠️ 必改`** 和 **`🔍 建议核对`** 的项目，其余保持默认即可。

| 所属工具 | 参数名 | 默认值 | 配置建议 | 作用说明 |
| --- | --- | --- | --- | --- |
| **`comfyui_image_generator.py`** | `WORKFLOW_PROFILES` | INI 填空模板 | **⚠️ 必改** | 工作流配置（默认极简 `key = value` INI 模板，也兼容 `{` 开头的旧版 JSON；`positive_node_id_and_key` / `negative_node_id_and_key` 推荐 `<id>:<input_key>` 并兼容子图节点 ID/字段名含冒号以及旧版 `<id>.<input_key>`）。见根目录 README 第四步。 |
|  | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | Open WebUI 访问 ComfyUI 的地址。 |
|  | `LORA_DIR` | `/loras` | **🔍 建议核对** | 容器内挂载的 LoRA 根目录路径。 |
|  | `OUTPUT_DIR` | `/outputs` | **🔍 建议核对** | 容器内挂载的 ComfyUI 输出目录路径。 |
|  | `WORKFLOW_DIR` | `/workflows` | **🔍 建议核对** | 容器内挂载的工作流根目录路径（`workflow_path` 支持填相对于此目录的路径，同时也兼容绝对路径）。 |
|  | `DEFAULT_WORKFLOW` | `default` | **🔍 建议核对** | 默认使用的工作流名称（须与 `WORKFLOW_PROFILES` 里的键一致）。 |
|  | `SEED` | 空 | ⚪ 保持默认 | 留空或负数（如 `-1`）每次随机种子；`0` 或正整数为固定种子。 |
|  | `RESOLUTION` | 空 | ⚪ 保持默认 | 可选固定分辨率：填写 `'832x1216'`（全局生效；跳过未固定节点的 `MEGAPIXEL` 与 `ASPECT_RATIO`；对话中明确要求改比例/尺寸时允许模型临时覆盖），或按节点固定宽高 `'5:832x1216, 18:1024x1024'`（仅锁定指定节点，不屏蔽其他节点的 `MEGAPIXEL`/`ASPECT_RATIO`）。未找到可写分辨率节点时直接中止并报错。 |
|  | `MEGAPIXEL` | 空 | ⚪ 保持默认 | 可选目标百万像素（按 `1024x1024` = `1.0` MP 计算，如 `'1.0'`、`'1.5'`）。仅在存在全局 `RESOLUTION` 时对未固定节点跳过；搭配 `ASPECT_RATIO` 时按指定比例计算，否则允许模型成对传入 `width`/`height` 自由选比例并等比缩放到目标像素量（16 的倍数）。 |
|  | `ASPECT_RATIO` | 空 | ⚪ 保持默认 | 可选画面比例，格式 `'W:H'`（如 `'4:3'`、`'16:9'`、`'2.35:1'`，也兼容全角 `'：'` 或 `'/'`）。只要未设置全局 `RESOLUTION` 即生效；搭配 `MEGAPIXEL` 使用，若 `MEGAPIXEL` 留空则默认按 `1.0 MP`（`1024x1024` 基准）计算。 |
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
|  | `max_image_side` | `0` | ⚪ 保持默认 | 送检图片的最大边长缩放限制（像素）；设为 `0` 直接发送原图不缩放、不有损重编码，正整数时等比缩放并按无损 PNG 发送。 |
|  | `strictness` | `balanced` | ⚪ 保持默认 | 自检严格度：`lenient`（宽松保图，仅拦严重崩坏）、`balanced`（默认，拦截明显四肢扭曲、融化与融合模糊）、`strict`（严格，对局部手部/肢体瑕疵与模糊更敏感）。 |
|  | `max_retries` | `1` | ⚪ 保持默认 | 自检不通过时每轮最多允许自动重试的次数（`0` = 仅检查不重绘；默认 `1`）。 |
| **`clear_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | ComfyUI 服务地址。 |
|  | `UNLOAD_MODELS` | `true` | ⚪ 保持默认 | 清理时是否卸载显存中当前加载的模型。 |
|  | `FREE_MEMORY` | `true` | ⚪ 保持默认 | 清理时是否释放缓存显存与显存碎片。 |

如需按用户指定默认工作流，也可在 `comfyui_image_generator.py` 的用户设置（`UserValves`）中填写 `PREFERRED_WORKFLOW`。

## 使用提示

- 在 Open WebUI 中通过 **工作空间 → 工具 → `+`（新建工具）** 导入，粘贴完整代码并保存，然后点击**齿轮图标（设置 / Valves）**配置参数。
- 生图前请先在 ComfyUI 导出 **API 格式**工作流，放入 `/workflows` 目录，并在 `comfyui_image_generator.py` 中填写 `WORKFLOW_PROFILES`（参见 [`docs/workflow_profile_generator.md`](../docs/workflow_profile_generator.md) 或根目录 README）。
- Docker 部署 Open WebUI 时，容器目录挂载需保持为 `/loras`、`/workflows` 与 `/outputs`，访问宿主机服务请使用 `http://host.docker.internal:<port>`。

[← 返回根目录 README](../README_zh.md)
