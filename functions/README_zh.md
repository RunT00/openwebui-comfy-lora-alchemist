[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI 函数（Functions）

本目录包含 Open WebUI **过滤器（Filter）**插件（含 `inlet` / `outlet` 钩子的 `Filter` 类），用于在长对话轮次中自动管理上下文长度并释放 ComfyUI 显存。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`auto_clean_comfyui_memory.py`](./auto_clean_comfyui_memory.py) | Periodic ComfyUI Memory Cleanup (`1.0.0`) | 每完成 N 轮对话自动向 ComfyUI 发送 `/free` 显存清理请求。 | 依赖 `requests`、`pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`COMFYUI_URL`、`CLEAN_EVERY_N_TURNS`（默认 `10`；设为 `0` 关闭）。 |
| [`context_compression_filter.py`](./context_compression_filter.py) | Context Compression Filter (`1.1.0`) | 折叠较早的冗长工具输出，并在估算 Token 达到阈值比例时自动总结更早的对话轮次。 | 依赖 `pydantic`（Open WebUI `>= 0.4.0`）。主要 Valves：`ENABLE_TOOL_PRUNING`、`KEEP_RECENT_TOOL_TURNS`、`ENABLE_AUTO_SUMMARY`、`TRIGGER_RATIO`（`0.75`）、`TARGET_RATIO`（`0.45`）、`CONTEXT_WINDOW_OVERRIDE`、`SUMMARY_API_URL`、`SUMMARY_MODEL_NAME`、`SUMMARY_MAX_CHARS`（`20000`）。内存摘要缓存上限为 100 条，并使用 O(N) 后缀 Token 估算以降低内存峰值。 |

## 参数设置速查表（Valves）

点击已安装函数右侧的 **齿轮图标（设置 / Valves）** 即可修改参数。上手时只需先关注标有 **`🔍 建议核对`** 的项目，其余保持默认即可。

| 所属函数 | 参数名 | 默认值 | 配置建议 | 作用说明 |
| --- | --- | --- | --- | --- |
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
|  | `SUMMARY_MAX_CHARS` | `20000` | ⚪ 保持默认 | 单次发往摘要接口的对话文本字符上限（调低可减少本地后端 prefill 内存峰值）。 |
|  | `DEBUG_LOG` | `false` | ⚪ 保持默认 | 在日志中记录 Token 估算和摘要断点。 |
| **`auto_clean_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | ComfyUI 服务地址。 |
|  | `CLEAN_EVERY_N_TURNS` | `10` | ⚪ 保持默认 | 每完成 N 轮对话自动请求 ComfyUI 释放显存（`0` 为关闭）。 |

过滤器会依次检查当前请求和模型设置中的 `num_ctx`。如果 OpenAI 兼容聊天接口没有提供 `num_ctx`，请在 `CONTEXT_WINDOW_OVERRIDE` 中填写模型自己的上下文上限；未设置覆盖值且自动探测失败时才会使用回退值。

## 使用提示

- 在 Open WebUI 中通过 **管理员面板 → 函数 → `+`（新建函数）** 导入，粘贴完整代码并保存。
- 保存后记得**打开右侧启用开关**，再点击**齿轮图标（设置 / Valves）**核对 `COMFYUI_URL` 或 `SUMMARY_API_URL`（Open WebUI 运行在 Docker 中时请使用 `http://host.docker.internal:...`）。
- 如果你的对话后端未暴露 `num_ctx`，请在 `context_compression_filter.py` 的 `CONTEXT_WINDOW_OVERRIDE` 中填入模型的上下文 Token 上限。
- 如果本机内存偏紧（如本地 Ollama / Basalt / llama.cpp），建议将 `TRIGGER_RATIO` 下调至 `0.55`–`0.65`、按需调低 `SUMMARY_MAX_CHARS`、保持 `SUMMARY_MODEL_NAME` 留空以复用当前已加载模型，并将后端并发槽位设为 `1`（例如 `OLLAMA_NUM_PARALLEL=1`）。

[← 返回根目录 README](../README_zh.md)
