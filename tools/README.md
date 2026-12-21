[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Tools

This directory contains Open WebUI **Tool** plugins (`Tools` class) imported into Open WebUI so the assistant can browse LoRAs, generate images via ComfyUI, inspect outputs, and clear VRAM on demand.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`clear_comfyui_memory.py`](./clear_comfyui_memory.py) | Clear ComfyUI Memory (`1.0.0`) | Exposes `clear_comfyui_memory` to unload idle ComfyUI models and free GPU memory via `/free`. | Requires `requests`, `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `COMFYUI_URL`, `UNLOAD_MODELS`, `FREE_MEMORY`. |
| [`comfyui_image_generator.py`](./comfyui_image_generator.py) | ComfyUI Image Generator with LoRA Recipes (`2.6.1`) | Exposes `list_local_loras`, `get_lora_details`, `generate_image_with_loras`, `export_lora_recipe`, and `read_lora_recipe` for ComfyUI generation and `.recipe.json` workflows. | Requires `Pillow`, `pydantic` (Open WebUI `>= 0.4.0`). **Must configure `WORKFLOW_PROFILES`** (Valves; pre-filled with a `=== start ===` / `=== end ===` template, also supports standard JSON starting with `{`, and auto-scans API JSON to emit a draft profile when required node IDs are missing/invalid); streams live ComfyUI WebSocket progress (`total%` + active node `sampling%`, falling back to elapsed seconds when queued/loading); supports `SEED`, `RESOLUTION` (global `WxH` overrides `MEGAPIXEL`/`ASPECT_RATIO` for unpinned nodes; per-node `id:WxH` pins only the named node(s); aborts if no writable node matches), `MEGAPIXEL` (`1024x1024` base; skipped for unpinned nodes only when global `RESOLUTION` is set), and `ASPECT_RATIO` (`W:H`, active whenever no global `RESOLUTION` is set, defaulting to `1.0 MP` when `MEGAPIXEL` is blank); preserves workflow JSON latent sizes when all global Valves are blank; exposes `resolution_policy` near the top of `list_local_loras` and `read_lora_recipe` and echoes the live `resolution_policy` on `generate_image_with_loras` completion (with a one-shot `ACTION_REQUIRED` retry prompt before queuing if `mode='megapixel'` has unpinned targets and both `width`/`height` are omitted, falling back to `fallback:832x1216` on an immediate repeat so it never loops; tags `megapixel:<X>MP(llm)` vs `fallback:832x1216`); supports optional repeatable always-loaded LoRAs (`fixed_lora = <node_id>:<relative_path>[:<strength>] \| optional desc`, or JSON `fixed_loras`; blank strength—including trailing `:`—auto-uses catalog recommended weight / `0.75` and allows explicit LLM strength override via `selected_loras`; auto-injects trigger words and exposes `FIXED_IN_PROFILE` / `configured_fixed_loras` in `list_local_loras`); aborts before queuing ComfyUI when requested `selected_loras` or `fixed_lora` entries are missing (`did_you_mean` + `same_folder_loras` suggestions), unrouted, or lack workflow LoRA routes; supports optional default sampler parameters in `WORKFLOW_PROFILES` (`ksampler = base:3 (steps=25, cfg=4.0, denoise=1.0, sampler_name=euler, scheduler=simple) | desc`, or JSON `params`/direct fields on `ksampler_nodes` entries; runtime `sampler_overrides` takes precedence); supports optional `load_model`, `load_clip`, and `load_vae` weight path overrides with pre-flight path diagnostics; supports optional repeatable `switch = <name>:<node_id>.<input_key>[=<true|false>] \| optional desc` boolean switch nodes exposed via `list_local_loras` (`workflow_switches`) and overridable per call via `generate_image_with_loras(..., switches=...)`; optionally frees idle ComfyUI memory via `AUTO_FREE_MEMORY` (`POST /free`); reads `/loras/.pairing_catalog.json` (built by `lora_organizer`) when present; supports `UserValves.PREFERRED_WORKFLOW`. |
| [`inspect_image.py`](./inspect_image.py) | Image Self-Inspector (`1.5.0`) | Exposes `inspect_image` to run exhaustive backward limb-origin tracing and POV checks (checking cross-limb grafting `(c)` before disconnected frame edges `(b)` and returning `suspected_issues` alongside confirmed defects), plus optional `aspect_ratio_suggestion` when tight framing cuts off required limbs/body parts, allowing up to `Valves.max_retries` retries per turn. | Requires `requests`, `Pillow`, `pydantic` (Open WebUI `>= 0.4.0`). Key Valves: `api_url`, `model_name` (required vision model ID), `api_key`, `max_image_side` (`0` = original resolution), `strictness` (`balanced`), `max_retries` (`1`). Strips `<think>` blocks and returns `SKIPPED` instead of fake `PASS` on parse errors. Pairs with `comfyui_image_generator.py`. |

## Valves Reference

Click the **gear icon (Settings / Valves)** next to any installed tool to adjust its parameters. To get started quickly, focus only on entries marked **`⚠️ Required`** or **`🔍 Check`**. Everything else can stay at its default value.

| Tool | Setting | Default | Priority | Purpose |
| --- | --- | --- | --- | --- |
| **`comfyui_image_generator.py`** | `WORKFLOW_PROFILES` | Fill-in-the-blank INI template | **⚠️ Required** | Workflow profiles in simple `key = value` INI format (or legacy JSON starting with `{`); `positive_node_id_and_key` / `negative_node_id_and_key` support `<id>:<input_key>` (recommended; handles colons inside subgraph node IDs or input keys) and legacy `<id>.<input_key>`. See root README Step 4. |
|  | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI URL reachable from the Open WebUI container. |
|  | `LORA_DIR` | `/loras` | **🔍 Check** | Mounted LoRA root directory inside the container. |
|  | `OUTPUT_DIR` | `/outputs` | **🔍 Check** | Mounted ComfyUI output directory inside the container. |
|  | `WORKFLOW_DIR` | `/workflows` | **🔍 Check** | Mounted workflow root directory inside the container (relative `workflow_path` entries resolve here; absolute paths still work). |
|  | `DEFAULT_WORKFLOW` | `default` | **🔍 Check** | Default workflow key (must match a key in `WORKFLOW_PROFILES`). |
|  | `SEED` | empty | ⚪ Optional | Random when blank or negative (e.g. `-1`); fixed seed when `0` or positive. |
|  | `RESOLUTION` | empty | ⚪ Optional | Optional fixed resolution: `'832x1216'` (global; skips `MEGAPIXEL` and `ASPECT_RATIO` for unpinned nodes; chat requests can still override ratio/size) or per-node fixed sizes like `'5:832x1216, 18:1024x1024'` (pins only the named node(s) without disabling `MEGAPIXEL`/`ASPECT_RATIO` elsewhere). Aborts if no matching writable resolution node exists. |
|  | `MEGAPIXEL` | empty | ⚪ Optional | Optional target megapixel budget (`1024x1024` = `1.0` MP base, e.g., `'1.0'`, `'1.5'`). Skipped for unpinned nodes only when a global `RESOLUTION` is set; combined with `ASPECT_RATIO` when set, or lets the model pick both `width` and `height` freely and rescales them to the target MP (aligned to 16). |
|  | `ASPECT_RATIO` | empty | ⚪ Optional | Optional aspect ratio in `'W:H'` format (e.g., `'4:3'`, `'16:9'`, `'2.35:1'`; also accepts fullwidth `'：'` or `'/'`). Active whenever no global `RESOLUTION` is set; combines with `MEGAPIXEL` when set, or uses the default `1.0 MP` (`1024x1024` base) when `MEGAPIXEL` is blank. |
|  | `AUTO_FREE_MEMORY` | `true` | ⚪ Optional | Automatically call ComfyUI `POST /free` after a generation batch finishes when the queue is idle (`false` keeps models warm in VRAM/RAM). |
|  | `ENABLE_NSFW_LORAS` | `false` | **🔍 Check** | Whether to include LoRAs marked as NSFW in the index. |
|  | `LORA_CATALOG_PATH` | empty | ⚪ Optional | Leave empty to auto-detect `/loras/.pairing_catalog.json`. |
|  | `PUBLIC_COMFYUI_URL` | `http://127.0.0.1:8188` | ⚪ Optional | Optional browser-reachable ComfyUI URL. |
|  | `RECIPE_EXPORT_DIR` | empty | ⚪ Optional | Optional mounted folder to also save exported `.recipe.json` files. |
|  | `OPEN_WEBUI_UPLOADS_DIR` | `/app/backend/data/uploads` | ⚪ Optional | Open WebUI uploads fallback directory. |
|  | `GENERATED_IMAGE_CACHE_DIR` | `/app/backend/data/cache/image/generations` | ⚪ Optional | Open WebUI image generation cache directory. |
| **`inspect_image.py`** | `api_url` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 Check** | OpenAI-compatible vision endpoint for self-inspection. |
|  | `model_name` | empty | **🔍 Check** | Vision model ID exposed by that endpoint. |
|  | `api_key` | `EMPTY` | ⚪ Optional | Endpoint API key (`EMPTY` for local servers). |
|  | `max_image_side` | `0` | ⚪ Optional | Max pixel size of the longest side before sending to the vision model (`0` sends the original image untouched; positive values resize and encode as lossless PNG). |
|  | `strictness` | `balanced` | ⚪ Optional | Inspection sensitivity: `lenient` (preserve attractive images, reject only severe failures), `balanced` (default; catches visible limb distortion, melting, and blurred fusion), or `strict` (high sensitivity to hand/limb defects and local blur). |
|  | `max_retries` | `1` | ⚪ Optional | Maximum number of automatic regeneration retries allowed per user turn when inspection fails (`0` = inspect only without regenerating; `1` = default). |
| **`clear_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL. |
|  | `UNLOAD_MODELS` | `true` | ⚪ Optional | Unload models currently held in GPU memory. |
|  | `FREE_MEMORY` | `true` | ⚪ Optional | Release cached GPU memory and memory fragments. |

Individual users can also set `UserValves.PREFERRED_WORKFLOW` in `comfyui_image_generator.py` User Settings.

## Usage Tips

- Import in Open WebUI via **Workspace → Tools → `+` (Create Tool)**, paste the full file, save, and click the **gear icon (Settings / Valves)** to configure parameters.
- Before generating images, export your ComfyUI workflow in **API format**, place it under `/workflows`, and populate `WORKFLOW_PROFILES` in `comfyui_image_generator.py` (see [`docs/workflow_profile_generator.md`](../docs/workflow_profile_generator.md) or the root README).
- When running Open WebUI in Docker, keep the container volume mounts at `/loras`, `/workflows`, and `/outputs`, and use `http://host.docker.internal:<port>` for host services.

[← Back to root README](../README.md)
