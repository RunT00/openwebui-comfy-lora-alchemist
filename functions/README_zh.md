[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 函数（Functions）

本目录包含 Open WebUI **过滤器（Filter）**插件（含 `inlet` / `outlet` 钩子的 `Filter` 类），用于在长对话中自动管理上下文长度、释放 ComfyUI 显存，以及将视频附件转发给支持多模态的后端。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`auto_clean_comfyui_memory.py`](./auto_clean_comfyui_memory.py) | Periodic ComfyUI Memory Cleanup (`1.0.0`) | 每完成 N 轮对话（跨会话全局计数）自动向 ComfyUI 发送 `POST /free` 显存清理请求。 | 依赖 `requests`、`pydantic`。`CLEAN_EVERY_N_TURNS = 0` 可关闭。 |
| [`context_compression_filter.py`](./context_compression_filter.py) | Context Compression Filter (`1.1.0`) | 折叠较早的冗长工具输出，并在估算 Token 达到 `TRIGGER_RATIO` 时总结更早轮次。 | 依赖 `pydantic`。内存摘要缓存上限 100 条，使用 O(N) 后缀 Token 估算。 |
| [`video_url_bridge_filter.py`](./video_url_bridge_filter.py) | Video URL Bridge Filter (`0.1.0`) | 将视频附件（`.mp4`、`.mov`、`.mkv`、`.webm`、`.avi`）转为内联 base64 `video_url` 块发送给兼容多模态后端（如 Basalt），并跳过 RAG 检索。 | 依赖 `pydantic`。base64 体积约膨胀 33%，仅适用于支持 `video_url` data URL 的后端。 |

## 参数设置速查表（Valves）

点击已安装函数右侧的 **齿轮图标（设置 / Valves）** 修改参数，先关注标有 **`🔍 建议核对`** 的项。

| 所属函数 | 参数名 | 默认值 | 配置建议 | 作用说明 |
| --- | --- | --- | --- | --- |
| **`context_compression_filter.py`** | `priority` | `0` | ⚪ 保持默认 | 过滤器执行顺序，数值越小越先执行。 |
|  | `ENABLE_TOOL_PRUNING` | `true` | ⚪ 保持默认 | 折叠较早的冗长工具结果。 |
|  | `KEEP_RECENT_TOOL_TURNS` | `3` | ⚪ 保持默认 | 完整保留最近多少轮用户消息对应的工具结果。 |
|  | `ENABLE_AUTO_SUMMARY` | `true` | ⚪ 保持默认 | 估算 Token 达到 `TRIGGER_RATIO` 时总结更早轮次。 |
|  | `TRIGGER_RATIO` | `0.75` | ⚪ 保持默认 | 达到上下文窗口的 75% 时开始压缩。 |
|  | `TARGET_RATIO` | `0.45` | ⚪ 保持默认 | 压缩后目标保留不超过 45%（受 `KEEP_RECENT_TURNS` 限制）。 |
|  | `CONTEXT_WINDOW_OVERRIDE` | `0` | ⚪ 保持默认 | 手动指定模型上下文 Token 上限（`0` = 自动探测 `num_ctx`）。 |
|  | `FALLBACK_CONTEXT_WINDOW` | `65536` | ⚪ 保持默认 | 自动探测失败时使用的回退上限。 |
|  | `KEEP_RECENT_TURNS` | `4` | ⚪ 保持默认 | 摘要后保留的最近完整轮数。 |
|  | `SUMMARY_API_URL` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 建议核对** | 摘要接口地址（宿主机原生部署请用 `127.0.0.1`）。 |
|  | `SUMMARY_MODEL_NAME` | 空 | ⚪ 保持默认 | 总结模型 ID（留空则复用当前对话模型）。 |
|  | `SUMMARY_API_KEY` | 空 | ⚪ 保持默认 | 可选接口密钥。 |
|  | `SUMMARY_MAX_TOKENS` | `1500` | ⚪ 保持默认 | 单次摘要响应的最大长度。 |
|  | `SUMMARY_MAX_CHARS` | `20000` | ⚪ 保持默认 | 单次发往摘要接口的字符上限（调低可降 prefill 内存峰值）。 |
|  | `DEBUG_LOG` | `false` | ⚪ 保持默认 | 记录 Token 估算和摘要断点日志。 |
| **`auto_clean_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 建议核对** | ComfyUI 服务地址（宿主机原生部署请用 `127.0.0.1`）。 |
|  | `CLEAN_EVERY_N_TURNS` | `10` | ⚪ 保持默认 | 每完成 N 轮对话自动释放显存（`0` 为关闭）。 |
| **`video_url_bridge_filter.py`** | `max_video_mb` | `30` | ⚪ 保持默认 | 转为内联 base64 `video_url` 的视频大小上限（MB）。 |
|  | `upload_dir` | `/app/backend/data/uploads` | **🔍 建议核对** | 允许读取的 Open WebUI 上传目录（自定义 `DATA_DIR` 或原生部署请修改）。 |
|  | `remove_from_files` | `true` | ⚪ 保持默认 | 转发后从 `body['files']` 移除视频，避免触发 RAG / 元数据查询。 |
|  | `debug_log` | `false` | ⚪ 保持默认 | 立即向容器 stdout 输出诊断日志。 |

## 使用提示

- 通过 **管理员面板 → 函数 → `+`（新建函数）** 导入完整代码并保存，**打开右侧启用开关**，再在 Valves 中核对 `COMFYUI_URL` / `SUMMARY_API_URL` / `upload_dir`。
- 过滤器会自动读取请求和模型设置中的 `num_ctx`；若后端未暴露 `num_ctx`，请在 `CONTEXT_WINDOW_OVERRIDE` 中填入模型实际 Token 上限。
- 使用 `video_url_bridge_filter.py` 时，视频会整段读入内存并进行 base64 编码（请求体约膨胀 33%），建议控制 `max_video_mb`，且仅在支持 `{"type": "video_url", "video_url": {"url": "data:video/...;base64,..."}}` 格式的多模态后端上启用。
- 本机内存偏紧（如本地 Ollama / llama.cpp）时，建议将 `TRIGGER_RATIO` 下调至 `0.55`–`0.65`、按需调低 `SUMMARY_MAX_CHARS`、保持 `SUMMARY_MODEL_NAME` 留空以复用当前已加载模型，并将并发槽位设为 `1`（例如 `OLLAMA_NUM_PARALLEL=1`）。

[← 返回根目录 README](../README_zh.md)
