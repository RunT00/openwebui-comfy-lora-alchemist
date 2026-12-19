[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Tools

This directory contains Open WebUI **Tool** plugins (`Tools` class) imported into Open WebUI so the assistant can browse LoRAs, generate images via ComfyUI, inspect outputs, and clear VRAM on demand.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`clear_comfyui_memory.py`](./clear_comfyui_memory.py) | Clear ComfyUI Memory (`1.0.0`) | Exposes `clear_comfyui_memory` to unload idle ComfyUI models and free GPU memory via `/free`. | Requires `requests`, `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `COMFYUI_URL`, `UNLOAD_MODELS`, `FREE_MEMORY`. |
| [`comfyui_image_generator.py`](./comfyui_image_generator.py) | ComfyUI Image Generator with LoRA Recipes (`1.7.1`) | Exposes `list_local_loras`, `get_lora_details`, `generate_image_with_loras`, `export_lora_recipe`, and `read_lora_recipe` for ComfyUI generation and `.recipe.json` workflows. | Requires `Pillow`, `pydantic` (Open WebUI `>= 0.4.0`). **Must configure `WORKFLOW_PROFILES`** (Valves; pre-filled with a `=== start ===` / `=== end ===` template, also supports standard JSON starting with `{`, and auto-scans API JSON to emit a draft profile when required node IDs are missing/invalid); streams live ComfyUI WebSocket progress (`total%` + active node `sampling%`, falling back to elapsed seconds when queued/loading); supports `DEFAULT_RESOLUTION` (global `WxH` or per-node `id:WxH`, aborts if no writable node matches) and mutually-exclusive `DEFAULT_MEGAPIXEL` (`1024x1024` base, skipped when `DEFAULT_RESOLUTION` is set); supports optional `load_model`, `load_clip`, and `load_vae` weight path overrides with pre-flight path diagnostics; optionally frees idle ComfyUI memory via `AUTO_FREE_MEMORY` (`POST /free`); reads `/loras/.pairing_catalog.json` (built by `lora_organizer`) when present; supports `UserValves.PREFERRED_WORKFLOW`. |
| [`inspect_image.py`](./inspect_image.py) | Image Self-Inspector (`1.0.0`) | Exposes `inspect_image` to review generated images for severe anatomy/prop defects and allow at most one seed-locked retry. | Requires `requests`, `Pillow`, `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `api_url`, `model_name` (required vision model ID), `api_key`, `max_image_side` (`1280`). Pairs with `comfyui_image_generator.py`. |

## Usage Tips

- Import in Open WebUI via **Workspace → Tools → `+` (Create Tool)**, paste the full file, save, and click the **gear icon (Settings / Valves)** to configure parameters.
- Before generating images, export your ComfyUI workflow in **API format**, place it under `/workflows`, and populate `WORKFLOW_PROFILES` in `comfyui_image_generator.py` (see [`docs/workflow_profile_generator.md`](../docs/workflow_profile_generator.md) or the root README).
- When running Open WebUI in Docker, keep the container volume mounts at `/loras`, `/workflows`, and `/outputs`, and use `http://host.docker.internal:<port>` for host services.

[← Back to root README](../README.md)
