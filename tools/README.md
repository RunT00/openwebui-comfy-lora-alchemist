[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Tools

This directory contains Open WebUI **Tool** plugins (`Tools` class) so the assistant can browse LoRAs, generate images via ComfyUI, inspect outputs, and clear VRAM on demand.

## Files

| File | Name & Version | Exposed Methods | Notes |
| --- | --- | --- | --- |
| [`clear_comfyui_memory.py`](./clear_comfyui_memory.py) | Clear ComfyUI Memory (`1.0.0`) | `clear_comfyui_memory` | Unloads idle ComfyUI models and frees GPU memory via `POST /free`. Requires `requests`, `pydantic`. |
| [`comfyui_image_generator.py`](./comfyui_image_generator.py) | ComfyUI Image Generator with LoRA Recipes (`2.12.3`) | `list_local_loras`, `get_lora_details`, `generate_image_with_loras`, `export_lora_recipe`, `read_lora_recipe`, `inspect_comfyui_image_workflow`, `edit_and_rerun_image_workflow` | Streams live WebSocket progress, validates LoRA routing before queuing, accepts `strength` aliases (`weight`, `strength_model`, `model_strength`, `lora_strength`) and JSON-string/dict inputs on `selected_loras` / `add_loras` (reporting ignored overrides on pinned `fixed_lora`), auto-chains single-slot `LoraLoader` / `LoraLoaderModelOnly` nodes when multiple LoRAs share a route (preventing silent overwrites), exposes `lora_selection_policy` (`LORA_SELECTION_MODE`) and configurable per-image timeout (`GENERATION_TIMEOUT_SEC`), supports disabling embedded/`fixed_lora` entries (`disable_loras` on `generate_image_with_loras` and `remove_loras` on `edit_and_rerun_image_workflow`), supports skipping auto-injected trigger words (`inject_triggers` / `skip_triggers`, and `verbatim=True` skips auto-injection), supports `.recipe.json` import/export, inspects & semantically edits/reruns original ComfyUI SaveImage PNG/WebP workflows (`prompt`, `add_loras` with auto trigger injection & node splicing, `remove_loras`, `seed`/`randomize_seed`, sampler/size/raw `overrides`), automatically refreshes frozen/placeholder date-time `SaveImage` `filename_prefix` paths before submission (`AUTO_REFRESH_SAVE_DATE` / `SAVE_DATE_TIMEZONE`), reads `.pairing_catalog.json` inside `LORA_DIR` when present (including optional `weight_range` for slider/range LoRAs), and optionally frees idle VRAM (`AUTO_FREE_MEMORY`). Requires `Pillow`, `pydantic`. |
| [`inspect_image.py`](./inspect_image.py) | Image Self-Inspector (`1.5.1`) | `inspect_image` | Performs backward limb-origin tracing & POV checks (returns `suspected_issues` and optional `aspect_ratio_suggestion`), strips `<think>` blocks, returns `SKIPPED` on parse failures, and enforces `Valves.max_retries`. Requires `requests`, `Pillow`, `pydantic`. |

## Valves Reference

Click the **gear icon (Settings / Valves)** next to an installed tool to configure it. Focus first on **`⚠️ Required`** and **`🔍 Check`** items.

| Tool | Setting | Default | Priority | Purpose |
| --- | --- | --- | --- | --- |
| **`comfyui_image_generator.py`** | `WORKFLOW_PROFILES` | INI template | **⚠️ Required** | Workflow profiles in `=== start ===` / `=== end ===` INI format (or legacy JSON starting with `{`). Auto-scans workflow JSON to emit a draft when required IDs are missing/invalid. |
|  | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL reachable from Open WebUI (replace port/host if customized; e.g. `http://127.0.0.1:8188` for native host installs). |
|  | `LORA_DIR` | `/loras` | **🔍 Check** | LoRA root directory visible to Open WebUI. |
|  | `OUTPUT_DIR` | `/outputs` | **🔍 Check** | ComfyUI output directory visible to Open WebUI. |
|  | `LOCAL_IMAGE_DIR` | empty | ⚪ Optional | Optional extra mounted folder(s) (comma-separated) for original ComfyUI images (`OUTPUT_DIR` is always searched too). |
|  | `WORKFLOW_DIR` | `/workflows` | **🔍 Check** | Workflow root directory; relative `workflow_path` entries resolve here (absolute paths also work). |
|  | `DEFAULT_WORKFLOW` | `default` | **🔍 Check** | Default workflow key (must exist in `WORKFLOW_PROFILES`). |
|  | `ENABLE_NSFW_LORAS` | `false` | **🔍 Check** | Include LoRAs marked NSFW in the index. |
|  | `SEED` | empty | ⚪ Optional | Blank or negative (e.g. `-1`) = random; `0` or positive = fixed seed. |
|  | `RESOLUTION` | empty | ⚪ Optional | Global `WxH` (e.g. `'832x1216'`; skips `MEGAPIXEL`/`ASPECT_RATIO` for unpinned nodes) or per-node pin (`'5:832x1216, 18:1024x1024'`). Aborts if no writable node matches. |
|  | `MEGAPIXEL` | empty | ⚪ Optional | Target megapixel budget (`1024x1024` = `1.0` MP, e.g. `'1.0'`, `'1.5'`). Skipped for unpinned nodes only when global `RESOLUTION` is set; aligns output to 16. |
|  | `ASPECT_RATIO` | empty | ⚪ Optional | Fixed `'W:H'` ratio (e.g. `'4:3'`, `'16:9'`; accepts fullwidth `'：'` or `'/'`). Uses `MEGAPIXEL` or defaults to `1.0 MP` when blank; skipped only by global `RESOLUTION`. |
|  | `AUTO_FREE_MEMORY` | `true` | ⚪ Optional | Call `POST /free` when a generation finishes and the queue is idle (`false` keeps models warm). |
|  | `AUTO_REFRESH_SAVE_DATE` | `true` | ⚪ Optional | Before queuing ComfyUI (normal generation and edit-and-rerun), expand `%date:...%` placeholders and refresh frozen date/time segments (e.g. `2026-12-21/013339`) in `SaveImage` `filename_prefix`. Skips explicit `overrides`. |
|  | `SAVE_DATE_TIMEZONE` | empty | ⚪ Optional | Optional timezone for `AUTO_REFRESH_SAVE_DATE` (e.g. `Asia/Shanghai`, `UTC+8`, `+08:00`). Blank uses container/system local time. |
|  | `LORA_SELECTION_MODE` | `auto` | ⚪ Optional | Exposed as `lora_selection_policy`: `auto` (normal prompts may auto-pair; `verbatim=True` skips extra `selected_loras`), `always` (may auto-pair even on verbatim prompts), or `explicit_only` (only attach `selected_loras` when explicitly requested). |
|  | `SUGGESTED_LORA_COUNT` | empty | ⚪ Optional | Soft target for total active LoRAs when auto-selecting (e.g. `0`, `0-2`, `3`, or `2-4`, counting `ACTIVE_IN_WORKFLOW` / `FIXED_IN_PROFILE`). Blank (toggle to `Default` in Open WebUI) or `-1` (negative) = no count guidance. Merged into `lora_selection_policy`; ignored in `explicit_only` mode. |
|  | `GENERATION_TIMEOUT_SEC` | `1200` | ⚪ Optional | Per-image ComfyUI wait timeout in seconds for normal generation and edit-and-rerun (min `30`; blank defaults to `1200`). |
|  | `LORA_CATALOG_PATH` | empty | ⚪ Optional | Explicit catalog path; leave blank to auto-detect `.pairing_catalog.json` inside `LORA_DIR`. |
|  | `PUBLIC_COMFYUI_URL` | `http://127.0.0.1:8188` | ⚪ Optional | Optional browser-reachable ComfyUI URL. |
|  | `RECIPE_EXPORT_DIR` | empty | ⚪ Optional | Optional directory to also save exported `.recipe.json` files. |
|  | `OPEN_WEBUI_UPLOADS_DIR` | `/app/backend/data/uploads` | ⚪ Optional | Open WebUI uploads fallback directory. |
|  | `GENERATED_IMAGE_CACHE_DIR` | `/app/backend/data/cache/image/generations` | ⚪ Optional | Open WebUI image generation cache directory. |
| **`inspect_image.py`** | `api_url` | `http://host.docker.internal:11434/v1/chat/completions` | **🔍 Check** | OpenAI-compatible vision endpoint. |
|  | `model_name` | empty | **🔍 Check** | Required vision model ID exposed by `api_url`. |
|  | `api_key` | `EMPTY` | ⚪ Optional | Endpoint API key (`EMPTY` for local servers). |
|  | `max_image_side` | `0` | ⚪ Optional | Max longest side in pixels (`0` = original image; positive values resize as lossless PNG). |
|  | `strictness` | `balanced` | ⚪ Optional | `lenient`, `balanced` (default), or `strict`. |
|  | `max_retries` | `1` | ⚪ Optional | Max automatic retries per user turn on `CRITICAL_FAIL` (`0` = inspect only). |
| **`clear_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL. |
|  | `UNLOAD_MODELS` | `true` | ⚪ Optional | Unload models held in GPU memory. |
|  | `FREE_MEMORY` | `true` | ⚪ Optional | Release cached GPU memory and fragments. |

Individual users can also set `UserValves.PREFERRED_WORKFLOW` in `comfyui_image_generator.py`.

## `WORKFLOW_PROFILES` Directives (`comfyui_image_generator.py`)

- **Prompt targets**: `positive_node_id_and_key` / `negative_node_id_and_key` recommend `<id>:<input_key>` (handles colons in subgraph IDs/keys); legacy `<id>.<input_key>` also works. `list_local_loras` and `read_lora_recipe` expose `negative_prompt_bound` so the assistant omits `negative_prompt` when no negative node is bound.
  - Example: `positive_node_id_and_key = 6:text, 12:4:prompt` (or legacy `negative_node_id_and_key = 7.text`).
- **LoRA routing**: `lora = <folder_or_base_model>:<node_id> | optional desc` (longest folder prefix wins, then indexed `base_model`, then `*`). Missing/unrouted LoRAs abort before queuing with `did_you_mean` and `same_folder_loras` hints.
  - Example: `lora = wan2.2/high_noise/:10 | Wan high-noise`, `lora = Illustrious:10 | Indexed base model`, or fallback `lora = *:10 | Default loader`.
- **Fixed LoRAs**: Repeatable `fixed_lora = <node_id>:<relative_path>[:<strength>] | optional desc` (or JSON `fixed_loras`). Blank strength (including trailing `:`) uses the catalog recommended weight or `0.75` and allows explicit LLM override; trigger words are auto-injected.
  - Example: `fixed_lora = 10:Flux/style.safetensors:0.8 | House style` or `fixed_lora = 10:Flux/detailer.safetensors:` (auto strength).
- **Sampler defaults**: `ksampler = <stage>:<node_id> (key=val, ...) | optional desc` (runtime `sampler_overrides` takes precedence).
  - Example: `ksampler = base:3 (steps=25, cfg=4.0, denoise=1.0, sampler_name=euler, scheduler=simple) | Main KSampler` (runtime override: `sampler_overrides={"base": {"steps": 30}}`).
- **Loader overrides**: `load_model`, `load_clip`, `load_vae` as `<node_id>:<relative_path>` (`|` separates DualCLIPLoader paths), validated against ComfyUI `/object_info`.
  - Example: `load_model = 12:ZImageBase/model.safetensors`, `load_clip = 11:clip_l.safetensors | t5xxl.safetensors`, `load_vae = 13:ae.safetensors`.
- **Boolean switches**: Repeatable `switch = <name>:<node_id>.<input_key>[=<true|false>] | optional desc`; exposed via `workflow_switches` and overridable via `switches=...`.
  - Example: `switch = sd_upscale:999.boolean=true | SD Upscale` (per-call override: `generate_image_with_loras(..., switches={"sd_upscale": false})`).
- **Embedded image workflow edit & rerun**: `inspect_comfyui_image_workflow` reads an original SaveImage PNG/WebP's API `prompt` graph (from `OUTPUT_DIR` / `LOCAL_IMAGE_DIR` by relative path, host path with `/output/` or `/outputs/`, filename/keyword, or `"latest"`; or from the latest uncompressed chat attachment when `image_path=""`). `edit_and_rerun_image_workflow` applies semantic edits (`prompt`, `negative_prompt`, `add_loras` with catalog weights + trigger injection + automatic LoRA node splicing when needed, `remove_loras`, `seed`/`randomize_seed`, `steps`/`cfg`/`sampler_name`/`scheduler`/`denoise`, `width`/`height`, and raw `overrides`) without generation Valves overriding the original image.
  - Example: `edit_and_rerun_image_workflow(image_path="latest", add_loras=[{"lora_name": "Flux/style.safetensors"}], randomize_seed=True)`.
- **Resolution policy (`resolution_policy`)**: Exposed in `list_local_loras` / `read_lora_recipe` and echoed on generation completion. When `mode='megapixel'` has unpinned nodes and omits `width`/`height`, the tool issues a one-shot `ACTION_REQUIRED` retry prompt before falling back to `fallback:832x1216` on an immediate repeat.
  - Example: `{"mode": "megapixel", "megapixel": 1.0, "base_pixels_per_mp": "1024x1024"}` → pass `width=896, height=1152` on `generate_image_with_loras` (rescaled to `~1.0 MP`, aligned to 16).

## Usage Tips

- Import via **Workspace → Tools → `+` (Create Tool)**, paste the full file, save, and configure **Settings / Valves**.
- Export ComfyUI workflows in **API format**, place them under `WORKFLOW_DIR` (default `/workflows`), and configure `WORKFLOW_PROFILES` (see [`docs/workflow_profile_generator.md`](../docs/workflow_profile_generator.md) or the root README).
- In Docker, `/loras`, `/workflows`, and `/outputs` are recommended defaults (adjust Valves if you mount elsewhere); use `http://host.docker.internal:<port>` to reach host services.

[← Back to root README](../README.md)
