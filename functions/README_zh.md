[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI 函数（Functions）

本目录包含 Open WebUI **过滤器（Filter）**插件（含 `inlet` / `outlet` 钩子的 `Filter` 类），用于在长对话轮次中自动管理上下文长度并释放 ComfyUI 显存。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`auto_clean_comfyui_memory.py`](./auto_clean_comfyui_memory.py) | Periodic ComfyUI Memory Cleanup (`1.0.0`) | 每完成 N 轮对话自动向 ComfyUI 发送 `/free` 显存清理请求。 | 依赖 `requests`、`pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`COMFYUI_URL`、`CLEAN_EVERY_N_TURNS`（默认 `10`；设为 `0` 关闭）。 |
| [`context_compression_filter.py`](./context_compression_filter.py) | Context Compression Filter (`1.0.0`) | 折叠较早的冗长工具输出，并在估算 Token 达到阈值比例时自动总结更早的对话轮次。 | 依赖 `pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`ENABLE_TOOL_PRUNING`、`KEEP_RECENT_TOOL_TURNS`、`ENABLE_AUTO_SUMMARY`、`TRIGGER_RATIO`（`0.75`）、`TARGET_RATIO`（`0.45`）、`CONTEXT_WINDOW_OVERRIDE`、`SUMMARY_API_URL`、`SUMMARY_MODEL_NAME`。 |

## 使用提示

- 在 Open WebUI 中通过 **管理员面板 → 函数 → `+`（新建函数）** 导入，粘贴完整代码并保存。
- 保存后记得**打开右侧启用开关**，再点击**齿轮图标（设置 / Valves）**核对 `COMFYUI_URL` 或 `SUMMARY_API_URL`（Open WebUI 运行在 Docker 中时请使用 `http://host.docker.internal:...`）。
- 如果你的对话后端未暴露 `num_ctx`，请在 `context_compression_filter.py` 的 `CONTEXT_WINDOW_OVERRIDE` 中填入模型的上下文 Token 上限。

[← 返回根目录 README](../README_zh.md)
