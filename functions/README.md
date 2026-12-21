[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI Functions

This directory contains Open WebUI **Filter** plugins (`Filter` class with `inlet` / `outlet` hooks) that manage long-session context size and ComfyUI GPU memory automatically during chat turns.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`auto_clean_comfyui_memory.py`](./auto_clean_comfyui_memory.py) | Periodic ComfyUI Memory Cleanup (`1.0.0`) | Sends a `/free` cleanup request to ComfyUI every N completed chat turns. | Requires `requests`, `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `COMFYUI_URL`, `CLEAN_EVERY_N_TURNS` (default `10`; `0` disables). |
| [`context_compression_filter.py`](./context_compression_filter.py) | Context Compression Filter (`1.1.0`) | Folds older verbose tool outputs and summarizes earlier turns when estimated tokens reach a threshold ratio. | Requires `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `ENABLE_TOOL_PRUNING`, `KEEP_RECENT_TOOL_TURNS`, `ENABLE_AUTO_SUMMARY`, `TRIGGER_RATIO` (`0.75`), `TARGET_RATIO` (`0.45`), `CONTEXT_WINDOW_OVERRIDE`, `SUMMARY_API_URL`, `SUMMARY_MODEL_NAME`, `SUMMARY_MAX_CHARS` (`20000`). Caps the in-memory checkpoint cache at 100 entries and uses O(N) suffix token counting to avoid extra memory spikes. |

## Valves Reference

Click the **gear icon (Settings / Valves)** next to any installed function to adjust its parameters. Focus on entries marked **`🔍 Check`** first; everything else can stay at its default value.

| Function | Setting | Default | Priority | Purpose |
| --- | --- | --- | --- | --- |
| **`context_compression_filter.py`** | `priority` | `0` | ⚪ Optional | Filter execution order; lower values run first. |
|  | `ENABLE_TOOL_PRUNING` | `true` | ⚪ Optional | Fold verbose older tool results. |
|  | `KEEP_RECENT_TOOL_TURNS` | `3` | ⚪ Optional | Keep this many recent user turns of tool results intact. |
|  | `ENABLE_AUTO_SUMMARY` | `true` | ⚪ Optional | Summarize history when the estimated context reaches the configured ratio. |
|  | `TRIGGER_RATIO` | `0.75` | ⚪ Optional | Start compression at 75% of the detected context window. |
|  | `TARGET_RATIO` | `0.45` | ⚪ Optional | Aim to retain no more than 45% after compression, subject to the recent-turn minimum. |
|  | `CONTEXT_WINDOW_OVERRIDE` | `0` | ⚪ Optional | Enter your model's context limit in tokens if auto-detection is unavailable; `0` enables auto-detection. |
|  | `FALLBACK_CONTEXT_WINDOW` | `65536` | ⚪ Optional | Context-window size used when detection fails. |
|  | `KEEP_RECENT_TURNS` | `4` | ⚪ Optional | Number of recent turns kept after summarization. |
|  | `SUMMARY_API_URL` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 Check** | OpenAI-compatible endpoint used to summarize older chat turns. |
|  | `SUMMARY_MODEL_NAME` | empty | ⚪ Optional | Summary model ID (empty reuses the active chat model). |
|  | `SUMMARY_API_KEY` | empty | ⚪ Optional | Optional endpoint API key. |
|  | `SUMMARY_MAX_TOKENS` | `1500` | ⚪ Optional | Maximum summary response length. |
|  | `SUMMARY_MAX_CHARS` | `20000` | ⚪ Optional | Maximum transcript characters sent to the summary endpoint per pass (lower values reduce prefill memory spikes on local servers). |
|  | `DEBUG_LOG` | `false` | ⚪ Optional | Log token estimates and summary checkpoints. |
| **`auto_clean_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL. |
|  | `CLEAN_EVERY_N_TURNS` | `10` | ⚪ Optional | Completed turns between automatic VRAM cleanup requests (`0` disables). |

The filter checks `num_ctx` in the active request and model settings. If your OpenAI-compatible chat endpoint does not expose `num_ctx`, enter your model's context limit in `CONTEXT_WINDOW_OVERRIDE`; the fallback is used when auto-detection is unavailable and no override is set.

## Usage Tips

- Import in Open WebUI via **Admin Panel → Functions → `+` (Create Function)**, paste the full file, and save.
- Toggle the function switch **ON** after saving, then click the **gear icon (Settings / Valves)** to verify `COMFYUI_URL` or `SUMMARY_API_URL` (use `http://host.docker.internal:...` when Open WebUI runs in Docker).
- If your chat backend does not expose `num_ctx`, set `CONTEXT_WINDOW_OVERRIDE` in `context_compression_filter.py` to your model's context length in tokens.
- On tight-RAM hosts (e.g. local Ollama / Basalt / llama.cpp), lower `TRIGGER_RATIO` (e.g. `0.55`–`0.65`), reduce `SUMMARY_MAX_CHARS` if needed, keep `SUMMARY_MODEL_NAME` blank to reuse the loaded chat model, and keep concurrent server slots at `1` (e.g. `OLLAMA_NUM_PARALLEL=1`).

[← Back to root README](../README.md)
