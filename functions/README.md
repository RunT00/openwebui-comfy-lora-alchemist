[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Functions

This directory contains Open WebUI **Filter** plugins (`Filter` class with `inlet` / `outlet` hooks) that manage long-session context size, ComfyUI GPU memory, and multimodal video attachment forwarding during chat turns.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`auto_clean_comfyui_memory.py`](./auto_clean_comfyui_memory.py) | Periodic ComfyUI Memory Cleanup (`1.0.0`) | Calls ComfyUI `POST /free` every N completed chat turns (global counter across chats). | Requires `requests`, `pydantic`. Set `CLEAN_EVERY_N_TURNS = 0` to disable. |
| [`context_compression_filter.py`](./context_compression_filter.py) | Context Compression Filter (`1.1.0`) | Folds verbose older tool outputs and summarizes earlier turns when estimated tokens reach `TRIGGER_RATIO`. | Requires `pydantic`. Caps in-memory checkpoint cache at 100 entries and uses O(N) suffix token counting. |
| [`video_url_bridge_filter.py`](./video_url_bridge_filter.py) | Video URL Bridge Filter (`0.1.0`) | Forwards attached video files (`.mp4`, `.mov`, `.mkv`, `.webm`, `.avi`) as inline base64 `video_url` blocks to compatible multimodal backends (e.g., Basalt) and skips RAG lookup. | Requires `pydantic`. Base64 expands payload by ~33%; only for backends supporting `video_url` data URLs. |

## Valves Reference

Click the **gear icon (Settings / Valves)** next to an installed function to adjust its parameters. Focus first on **`🔍 Check`** items.

| Function | Setting | Default | Priority | Purpose |
| --- | --- | --- | --- | --- |
| **`context_compression_filter.py`** | `priority` | `0` | ⚪ Optional | Filter execution order; lower values run first. |
|  | `ENABLE_TOOL_PRUNING` | `true` | ⚪ Optional | Fold verbose older tool results. |
|  | `KEEP_RECENT_TOOL_TURNS` | `3` | ⚪ Optional | Keep this many recent user turns of tool results intact. |
|  | `ENABLE_AUTO_SUMMARY` | `true` | ⚪ Optional | Summarize history when estimated context reaches `TRIGGER_RATIO`. |
|  | `TRIGGER_RATIO` | `0.75` | ⚪ Optional | Start compression at 75% of the detected context window. |
|  | `TARGET_RATIO` | `0.45` | ⚪ Optional | Target retaining no more than 45% after compression (bounded by `KEEP_RECENT_TURNS`). |
|  | `CONTEXT_WINDOW_OVERRIDE` | `0` | ⚪ Optional | Manual context limit in tokens (`0` = auto-detect from `num_ctx`). |
|  | `FALLBACK_CONTEXT_WINDOW` | `65536` | ⚪ Optional | Fallback context window used when auto-detection fails. |
|  | `KEEP_RECENT_TURNS` | `4` | ⚪ Optional | Number of recent complete turns kept after summarization. |
|  | `SUMMARY_API_URL` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 Check** | OpenAI-compatible summary endpoint (use `127.0.0.1` for native host installs). |
|  | `SUMMARY_MODEL_NAME` | empty | ⚪ Optional | Summary model ID (empty reuses the active chat model). |
|  | `SUMMARY_API_KEY` | empty | ⚪ Optional | Optional endpoint API key. |
|  | `SUMMARY_MAX_TOKENS` | `1500` | ⚪ Optional | Maximum summary response length. |
|  | `SUMMARY_MAX_CHARS` | `20000` | ⚪ Optional | Max transcript characters sent per pass (lower to reduce prefill memory spikes). |
|  | `DEBUG_LOG` | `false` | ⚪ Optional | Log token estimates and summary checkpoints. |
| **`auto_clean_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL (use `127.0.0.1` for native host installs). |
|  | `CLEAN_EVERY_N_TURNS` | `10` | ⚪ Optional | Completed turns between automatic VRAM cleanup requests (`0` disables). |
| **`video_url_bridge_filter.py`** | `max_video_mb` | `30` | ⚪ Optional | Max video file size (MB) to inline as a base64 `video_url` data URL. |
|  | `upload_dir` | `/app/backend/data/uploads` | **🔍 Check** | Allowed Open WebUI upload directory (update for custom `DATA_DIR` or native installs). |
|  | `remove_from_files` | `true` | ⚪ Optional | Remove forwarded videos from `body['files']` to skip RAG/metadata lookup. |
|  | `debug_log` | `false` | ⚪ Optional | Log diagnostic details immediately to container stdout. |

## Usage Tips

- Import via **Admin Panel → Functions → `+` (Create Function)**, paste the full file, save, **toggle the switch ON**, and verify `COMFYUI_URL` / `SUMMARY_API_URL` / `upload_dir` in Valves.
- The filter auto-detects `num_ctx` from request/model settings; if your OpenAI-compatible backend does not expose `num_ctx`, set `CONTEXT_WINDOW_OVERRIDE` to your model's token limit.
- For `video_url_bridge_filter.py`, videos are read into memory and base64-encoded (~33% larger payload), so keep `max_video_mb` conservative and enable it only on multimodal backends that accept OpenAI-style `{"type": "video_url", "video_url": {"url": "data:video/...;base64,..."}}` parts.
- On tight-RAM hosts (e.g. local Ollama / llama.cpp), lower `TRIGGER_RATIO` (e.g. `0.55`–`0.65`), reduce `SUMMARY_MAX_CHARS` if needed, leave `SUMMARY_MODEL_NAME` blank to reuse the loaded model, and keep concurrent server slots at `1` (e.g. `OLLAMA_NUM_PARALLEL=1`).

[← Back to root README](../README.md)
