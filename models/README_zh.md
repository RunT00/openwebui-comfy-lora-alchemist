[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 模型预设（Models）

可直接导入 Open WebUI 的**模型预设** JSON，已预配系统提示词、工具绑定（`image_self_inspector`、`comfyui_image_generator_with_lora_recipes`）和过滤器绑定（`periodic_comfyui_memory_cleanup`、`context_compression_filter`）。

## 文件索引

| 文件 | 名称与版本 | 界面语言 | 版本标签（`meta.tags`） |
| --- | --- | --- | --- |
| [`comfyui_image_assistant.json`](./comfyui_image_assistant.json) | ComfyUI Image Generation Assistant (`1.5.1`) | 英文 | `v1.5.1` |
| [`comfyui_image_assistant_zh.json`](./comfyui_image_assistant_zh.json) | ComfyUI生图助手 (`1.5.1`) | 简体中文 | `v1.5.1` |

## 使用提示

- 通过 **工作空间 → 模型 → 导入模型** 导入，在**基础模型**下拉框选中本地模型，核对已勾选的工具与过滤器后保存。
- 中英文预设行为一致：自检重试上限由 `inspect_image` 的 `Valves.max_retries` 控制；因画幅裁切导致肢体/主体未完整入镜时结合 `aspect_ratio_suggestion` 与 `resolution_policy` 调整宽高比例重试；遵循 `lora_selection_policy`（`auto` / `always` / `explicit_only`）且 `verbatim=True` 时跳过自动注入触发词；旧的 `list_local_loras` 输出被折叠/缺失时主动重查；支持基于原图内嵌工作流解析与语义修改重跑（`inspect_comfyui_image_workflow` / `edit_and_rerun_image_workflow`）；支持通过 `disable_loras` / `remove_loras` 禁用内嵌或 `fixed_lora`；并对齐 `Valves.SEED` 与 `resolution_policy`（`fixed_valve` / `megapixel_with_ratio` / `megapixel` / `aspect_ratio` / `default`）。
- 文件名保持固定；版本变更通过 JSON 内 `meta.tags` 中的 `vX.Y.Z` 标签以及本表同步记录。

[← 返回根目录 README](../README_zh.md)
