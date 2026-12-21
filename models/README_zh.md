[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 模型预设（Models）

本目录包含可直接导入 Open WebUI 的**模型预设** JSON，已预配系统提示词、工具绑定（`image_self_inspector`、`comfyui_image_generator_with_lora_recipes`）和过滤器绑定（`periodic_comfyui_memory_cleanup`、`context_compression_filter`）。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`comfyui_image_assistant.json`](./comfyui_image_assistant.json) | ComfyUI Image Generation Assistant (`1.3.0`) | 英文界面版生图助手预设，覆盖 LoRA 搭配、ComfyUI 生图、配方导入导出与视觉自检。 | 版本标签 `v1.3.0` 写在 JSON 的 `meta.tags` 中；自检重试上限由 `inspect_image` 的 `Valves.max_retries` 统一控制，因画幅裁切导致肢体/主体未完整入镜时允许结合 `aspect_ratio_suggestion` 与 `resolution_policy` 调整宽高比例重试，当旧的 `list_local_loras` 输出被折叠/缺失时会主动重查，并对齐 `Valves.SEED` 以及 `list_local_loras` / `read_lora_recipe` 返回的 `resolution_policy`（`fixed_valve` / `megapixel_with_ratio` / `megapixel` / `aspect_ratio` / `default`）。 |
| [`comfyui_image_assistant_zh.json`](./comfyui_image_assistant_zh.json) | ComfyUI生图助手 (`1.3.0`) | 简体中文界面版生图助手预设，工具与过滤器绑定与英文版保持一致。 | 版本标签 `v1.3.0` 写在 JSON 的 `meta.tags` 中；自检重试上限由 `inspect_image` 的 `Valves.max_retries` 统一控制，因画幅裁切导致肢体/主体未完整入镜时允许结合 `aspect_ratio_suggestion` 与 `resolution_policy` 调整宽高比例重试，当旧的 `list_local_loras` 输出被折叠/缺失时会主动重查，并对齐 `Valves.SEED` 以及 `list_local_loras` / `read_lora_recipe` 返回的 `resolution_policy`（`fixed_valve` / `megapixel_with_ratio` / `megapixel` / `aspect_ratio` / `default`）。 |

## 使用提示

- 在 Open WebUI 中通过 **工作空间 → 模型 → 导入模型** 导入。
- 导入后打开模型编辑页，在**基础模型**下拉框选中你本地的模型，核对已勾选的工具与过滤器后保存。
- 文件名保持固定以免断链；版本变更通过 JSON 内 `meta.tags` 中的 `vX.Y.Z` 标签以及本表同步记录。
