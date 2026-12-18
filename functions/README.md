[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI Functions

This directory contains Open WebUI **Filter** plugins (`Filter` class with `inlet` / `outlet` hooks) that manage long-session context size and ComfyUI GPU memory automatically during chat turns.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`auto_clean_comfyui_memory.py`](./auto_clean_comfyui_memory.py) | Periodic ComfyUI Memory Cleanup (`1.0.0`) | Sends a `/free` cleanup request to ComfyUI every N completed chat turns. | Requires `requests`, `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `COMFYUI_URL`, `CLEAN_EVERY_N_TURNS` (default `10`; `0` disables). |
| [`context_compression_filter.py`](./context_compression_filter.py) | Context Compression Filter (`1.0.0`) | Folds older verbose tool outputs and summarizes earlier turns when estimated tokens reach a threshold ratio. | Requires `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `ENABLE_TOOL_PRUNING`, `KEEP_RECENT_TOOL_TURNS`, `ENABLE_AUTO_SUMMARY`, `TRIGGER_RATIO` (`0.75`), `TARGET_RATIO` (`0.45`), `CONTEXT_WINDOW_OVERRIDE`, `SUMMARY_API_URL`, `SUMMARY_MODEL_NAME`. |

## Usage Tips

- Import in Open WebUI via **Admin Panel → Functions → `+` (Create Function)**, paste the full file, and save.
- Toggle the function switch **ON** after saving, then click the **gear icon (Settings / Valves)** to verify `COMFYUI_URL` or `SUMMARY_API_URL` (use `http://host.docker.internal:...` when Open WebUI runs in Docker).
- If your chat backend does not expose `num_ctx`, set `CONTEXT_WINDOW_OVERRIDE` in `context_compression_filter.py` to your model's context length in tokens.

[← Back to root README](../README.md)
