[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 工具（Tools）

本目录包含导入 Open WebUI 使用的**工具（Tool）**插件（`Tools` 类），供模型在对话中浏览 LoRA、调用 ComfyUI 生图、视觉自检生成结果以及按需释放显存。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`clear_comfyui_memory.py`](./clear_comfyui_memory.py) | Clear ComfyUI Memory (`1.0.0`) | 提供 `clear_comfyui_memory` 方法，通过 `/free` 接口卸载空闲 ComfyUI 模型并释放显存。 | 依赖 `requests`、`pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`COMFYUI_URL`、`UNLOAD_MODELS`、`FREE_MEMORY`。 |
| [`comfyui_image_generator.py`](./comfyui_image_generator.py) | ComfyUI Image Generator with LoRA Recipes (`1.7.0`) | 提供 `list_local_loras`、`get_lora_details`、`generate_image_with_loras`、`export_lora_recipe` 和 `read_lora_recipe`，支持 ComfyUI 生图与 `.recipe.json` 配方流转。 | 依赖 `Pillow`、`pydantic`（Open WebUI `>= 0.4.0`）。**必须配置 `WORKFLOW_PROFILES`**（Valves；默认自带 `=== start ===` / `=== end ===` 填空模板，同时兼容 `{` 开头的标准 JSON，漏填/错填节点时会自动扫描 API JSON 并吐出填空草稿）；通过 WebSocket 实时推送 ComfyUI 总进度与当前采样节点百分比（排队/加载无步数时自动回退显示等待秒数）；支持 `DEFAULT_RESOLUTION`（全局 `WxH` 或按节点 `id:WxH`，无匹配节点直接中止报错）与互斥的 `DEFAULT_MEGAPIXEL`（`1024x1024` 基准，`DEFAULT_RESOLUTION` 非空时跳过）；支持在配置中通过 `load_model`、`load_clip`、`load_vae` 手动覆盖模型权重路径并提供路径错误诊断；支持通过 `AUTO_FREE_MEMORY` 在队列空闲时自动 `POST /free` 释放显存；存在时自动读取 `/loras/.pairing_catalog.json`（由 `lora_organizer` 生成）；支持 `UserValves.PREFERRED_WORKFLOW`。 |
| [`inspect_image.py`](./inspect_image.py) | Image Self-Inspector (`1.0.0`) | 提供 `inspect_image` 方法，检查生成图是否存在严重肢体/道具缺陷，并允许最多一次锁定种子的重试。 | 依赖 `requests`、`Pillow`、`pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`api_url`、`model_name`（必填视觉模型 ID）、`api_key`、`max_image_side`（`1280`）。需配合 `comfyui_image_generator.py` 使用。 |

## 使用提示

- 在 Open WebUI 中通过 **工作空间 → 工具 → `+`（新建工具）** 导入，粘贴完整代码并保存，然后点击**齿轮图标（设置 / Valves）**配置参数。
- 生图前请先在 ComfyUI 导出 **API 格式**工作流，放入 `/workflows` 目录，并在 `comfyui_image_generator.py` 中填写 `WORKFLOW_PROFILES`（参见 [`docs/workflow_profile_generator.md`](../docs/workflow_profile_generator.md) 或根目录 README）。
- Docker 部署 Open WebUI 时，容器目录挂载需保持为 `/loras`、`/workflows` 与 `/outputs`，访问宿主机服务请使用 `http://host.docker.internal:<port>`。

[← 返回根目录 README](../README_zh.md)
