[English](./README.md) | [Chinese](./README_zh.md)

# OpenWebUI Comfy LoRA Alchemist

**Chat2Comfy**: Autonomous LoRA pairing, trigger-word injection, and local image generation suite for **Open WebUI + ComfyUI**.

The repository includes:
- **ComfyUI Image Generator & LoRA Pairing Tool**: Pairs LoRAs from a distilled index, auto-injects trigger words, and imports/exports `.recipe.json` files.
- **Visual Self-Inspection Tool**: Checks generated images for anatomy/limb defects and performs at most one seed-locked surgical retry.
- **Local LoRA Indexer (`lora_organizer`)**: Extracts summaries, trigger words, and recommended weights into a hidden `.pairing_catalog.json` **without moving or renaming your existing LoRA folders**.
- **Diffusion Model Organizer (`model_organizer`)**: Computes SHA-256 hashes, queries Civitai metadata, verifies semantic hashes to detect changes, builds `.model_catalog.json`, and optionally organizes `diffusion_models/` by base model (e.g., `Krea2/`, `MOSS_Image/`, `ZImageBase/`).
- **Context Compression Filter & VRAM Auto-Cleaner**: Keeps multi-turn image sessions fast and prevents out-of-memory crashes.

> **Disclaimer**: No ComfyUI workflows or model weights are included. Python tools and functions run with server permissions—review the source code before installing.

---

## Repository Structure

```text
.
├── tools/            # Open WebUI Python tools (image generator, inspector, VRAM cleaner)
├── functions/        # Open WebUI functions (context compression, VRAM auto-cleaner)
├── models/           # Ready-to-import Model Presets (English & Chinese UI)
├── prompts/          # Slash-command prompt presets (/handoff session summary)
├── lora_organizer/   # Local LoRA metadata indexer and optional folder organizer
├── model_organizer/  # Local diffusion model SHA-256/Civitai indexer and base-model organizer
├── config/           # Shared configuration defaults (e.g., base_models.default.json)
├── docs/             # Guides, reference docs, and prompt examples
├── userscripts/      # Tampermonkey / Violentmonkey browser helpers
├── AGENTS.md         # Instructions for AI coding assistants
├── requirements.txt  # External Python dependencies
├── README.md
├── README_zh.md
└── LICENSE

```

Directory indexes: [functions/README.md](functions/README.md) · [tools/README.md](tools/README.md) · [userscripts/README.md](userscripts/README.md)

---

## Prerequisites

- **Open WebUI**: `>= 0.14.0` recommended (plugin headers declare `0.4.0`).
- **ComfyUI**: Running and reachable from Open WebUI, with your own API-format workflow JSON and model/LoRA weights (see Step 1 for Docker networking).
- **Python**: `>= 3.10` on the host for `lora_organizer/` and `model_organizer/` (standard library only).
- **Dependencies**: Install [`requirements.txt`](requirements.txt) in Open WebUI's Python environment (`python -m pip install -r requirements.txt` for native installs, or `docker exec -it open-webui pip install requests Pillow pydantic` for Docker).
- **LLM / Vision API**: An OpenAI-compatible endpoint (e.g., Ollama) for metadata indexing, auto-summary, and image inspection.
- **Userscripts (optional)**: Tampermonkey or Violentmonkey browser extension.

---

## 4-Step Quickstart

### Step 1: Mount Directories in Docker (For Existing Open WebUI Users)

You do **not** need to reinstall Open WebUI. Simply merge these three volume mounts into your existing `docker-compose.yml`.

> **Important**: **Only replace the path to the left of the colon (`:`)** with your actual local folder path. **Do NOT change the right-hand side (`:/loras`, `:/outputs`, `:/workflows`)**—the plugins expect those exact container paths by default.

```yaml
services:
  open-webui:
    # ... Keep your existing configuration ...
    volumes:
      - open-webui:/app/backend/data
      - /path/to/ComfyUI/models/loras:/loras     # Required: exposes .pairing_catalog.json & LoRA metadata
      - /path/to/ComfyUI/output:/outputs          # Recommended: direct read access to ComfyUI outputs
      - /path/to/ComfyUI/workflows:/workflows     # Required: holds your ComfyUI API-format workflow JSONs
    extra_hosts:
      - "host.docker.internal:host-gateway"    # Required on Linux Docker to reach host ComfyUI

```

**Example (if ComfyUI is installed at `D:\ComfyUI` on Windows):**

```yaml
    volumes:
      - open-webui:/app/backend/data
      - D:/ComfyUI/models/loras:/loras
      - D:/ComfyUI/output:/outputs
      - D:/ComfyUI/workflows:/workflows

```

*(Tip: Use forward slashes `/` for Windows paths in YAML to avoid backslash escaping issues, and create the `workflows` folder on your host first if it does not exist yet.)*

* If Open WebUI runs in Docker on the same machine as ComfyUI does, use `http://host.docker.internal:8188`.
* If Open WebUI is installed natively on the host instead of Docker, use `http://127.0.0.1:8188`.

---

### Step 2: (Recommended) Build Your Local LoRA Index

Building an index lets the LLM browse clean summaries, trigger words, and recommended weights **without moving or renaming any files on disk**:

1. Open `lora_organizer/` and run **`lora_organizer_en.bat`** (or `lora_organizer_zh.bat` for Chinese).
2. Enter your host LoRA root folder (e.g., `D:\ComfyUI\models\loras`), your local OpenAI-compatible LLM endpoint (e.g., `http://127.0.0.1:11434/v1`), and optionally your `CIVITAI_API_KEY` (helps fetch NSFW/restricted metadata; press Enter to skip, or update anytime via menu `[5]`).
3. Choose **`[1] Build / Update LoRA Pairing Index`**.
4. The tool writes a hidden **`.pairing_catalog.json`** file in your `loras` root folder. Because that folder is mounted at `/loras`, the image tool detects it automatically.

> **Optional — Organize `diffusion_models/` with `model_organizer/`**: Open `model_organizer/` and run **`model_organizer_en.bat`** (or `model_organizer_zh.bat`) to scan `ComfyUI/models/diffusion_models/`, compute full `SHA-256` hashes, look up Civitai model metadata, verify `semantic_hash` to detect weight or metadata changes, generate `.model_catalog.json`, and optionally organize models into base-model folders (such as `Krea2/`, `MOSS_Image/`, `ZImageBase/`).
>
> **Customize Base Model Names (shared by both organizers)**: Defaults live in [`config/base_models.default.json`](config/base_models.default.json). To add a **new base model name** with zero regex, open **Settings → `[6]` Add Custom Base Model Name** in either `.bat` launcher (or add `"custom_base_models": ["Flux.3", "Wan2.3"]` in the gitignored `config/base_models.local.json`); separator aliases, filename regexes, and LLM prompt examples are generated automatically for both organizers. For per-organizer overrides, use `lora_organizer/workspace/base_models.json` or `model_organizer/workspace/base_models.json` (also gitignored; `canonical_examples` now appends unless `"replace_canonical_examples": true`).

---

### Step 3: Import Plugins & Presets into Open WebUI

If you are unsure about any parameter, check the [Plugin Settings Reference](#plugin-settings-reference).

Open WebUI **0.14.0 or later** is recommended. Import the files in this order:

| File to Import | Where to Go in Open WebUI | Notes |
| --- | --- | --- |
| **`tools/comfyui_image_generator.py`** | **Workspace → Tools → `+` (Create Tool)** | Paste the full file, save, then click the **gear icon (Settings / Valves)** to configure `WORKFLOW_PROFILES` (Step 4). |
| **`tools/inspect_image.py`** | **Workspace → Tools → `+` (Create Tool)** | Paste, save, and set your vision-capable endpoint in Settings (`http://.../v1/chat/completions`). |
| **`tools/clear_comfyui_memory.py`** | **Workspace → Tools → `+` (Create Tool)** | Optional: lets the model free ComfyUI VRAM on demand. |
| **`functions/context_compression_filter.py`** | **Admin Panel → Functions → `+` (Create Function)** | Save, **toggle the switch ON**, and verify `SUMMARY_API_URL` in Settings (`http://.../v1/chat/completions`). It detects the context window and triggers compression at a configurable percentage. |
| **`functions/auto_clean_comfyui_memory.py`** | **Admin Panel → Functions → `+` (Create Function)** | Optional: frees ComfyUI VRAM every N turns. |
| **`models/comfyui_image_assistant.json`** | **Workspace → Models → Import Models** | After importing, open the model editor, pick your local **Base Model** from the dropdown, verify the checked tools/functions, and save. (Chinese UI version: `models/comfyui_image_assistant_zh.json`.) |
| **`prompts/handoff_prompt.json`** | **Workspace → Prompts → Import Prompts** | Adds the `/handoff` slash command to summarize session state for a fresh chat. (Chinese version: `prompts/handoff_prompt_zh.json`.) |

#### Plugin Settings Reference

Click the **gear icon (Settings / Valves)** next to any installed tool or function to adjust its parameters. To get started quickly, focus only on entries marked **`⚠️ Required`** or **`🔍 Check`**. Everything else can stay at its default value.

| Plugin | Setting | Default | Priority | Purpose |
| --- | --- | --- | --- | --- |
| **`comfyui_image_generator.py`** | `WORKFLOW_PROFILES` | Fill-in-the-blank INI template | **⚠️ Required** | Workflow profiles in simple `key = value` INI format (or legacy JSON starting with `{`); see Step 4 below. |
|  | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI URL reachable from the Open WebUI container. |
|  | `LORA_DIR` | `/loras` | **🔍 Check** | Mounted LoRA root directory inside the container. |
|  | `OUTPUT_DIR` | `/outputs` | **🔍 Check** | Mounted ComfyUI output directory inside the container. |
|  | `DEFAULT_WORKFLOW` | `default` | **🔍 Check** | Default workflow key (must match a key in `WORKFLOW_PROFILES`). |
|  | `DEFAULT_RESOLUTION` | empty | ⚪ Optional | Optional default resolution: `'832x1216'` (global; chat requests can still override ratio/size) or per-node fixed sizes like `'5:832x1216, 18:1024x1024'`. Skips `DEFAULT_MEGAPIXEL` when non-empty and aborts if no matching writable resolution node exists. |
|  | `DEFAULT_MEGAPIXEL` | empty | ⚪ Optional | Optional target megapixel budget (`1024x1024` = `1.0` MP base, e.g., `'1.0'`, `'1.5'`). Automatically skipped when `DEFAULT_RESOLUTION` is set; rescales model-chosen aspect ratios to the target pixel count (aligned to 16). |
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
|  | `max_image_side` | `1280` | ⚪ Optional | Max pixel size of the longest side before sending to the vision model. |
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
|  | `DEBUG_LOG` | `false` | ⚪ Optional | Log token estimates and summary checkpoints. |
| **`auto_clean_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL. |
|  | `CLEAN_EVERY_N_TURNS` | `10` | ⚪ Optional | Completed turns between automatic VRAM cleanup requests (`0` disables). |
| **`clear_comfyui_memory.py`** | `COMFYUI_URL` | `http://host.docker.internal:8188` | **🔍 Check** | ComfyUI API base URL. |
|  | `UNLOAD_MODELS` | `true` | ⚪ Optional | Unload models currently held in GPU memory. |
|  | `FREE_MEMORY` | `true` | ⚪ Optional | Release cached GPU memory and memory fragments. |

The filter checks `num_ctx` in the active request and model settings. If your OpenAI-compatible chat endpoint does not expose `num_ctx`, enter your model's context limit in `CONTEXT_WINDOW_OVERRIDE`; the fallback is used when auto-detection is unavailable and no override is set. (If needed, individual users can also set `PREFERRED_WORKFLOW` in `comfyui_image_generator.py` User Settings.)

---

### Step 4: Configure `WORKFLOW_PROFILES` (Must-do)

> **Prefer AI Auto-Setup?** If you don't want to map node IDs manually, pass your API-format workflow `.json` (exported from [step 1 below](#1-show-node-ids-on-canvas--export-api-format-workflow)) along with **[`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md)** to any AI coding assistant (Codex, Claude Code, Cursor, etc.) and ask it to generate your `WORKFLOW_PROFILES` config for you.
>
> **Prefer a Local Double-Click Wizard?** Run [`workflow_profile_wizard/workflow_profile_wizard_en.bat`](workflow_profile_wizard/workflow_profile_wizard_en.bat) (Chinese: [`workflow_profile_wizard_zh.bat`](workflow_profile_wizard/workflow_profile_wizard_zh.bat)), drag in your API workflow `.json` (and optionally your `models/loras` folder), pick candidates from numbered menus (showing each LoRA node's upstream base model; type `b` or `back` at any step to return to the previous prompt with your prior value kept as default), and paste the generated `=== start ===` / `=== end ===` block straight into Valves.
>
> **Shared Local Defaults (`config/shared_config.local.json`)**: `lora_organizer`, `model_organizer`, and `workflow_profile_wizard` automatically share `LORA_DIR`, `MODEL_DIR`, `LLM_URL`, `LLM_MODEL`, and `CIVITAI_API_KEY` via the gitignored `config/shared_config.local.json` (template: [`config/shared_config.example.json`](config/shared_config.example.json)). Press Enter to reuse saved defaults; entering a different value prompts `[y/N]` confirmation before overwriting.

When you first import `comfyui_image_generator.py`, `WORKFLOW_PROFILES` in its Settings comes pre-filled with a **blank INI template** (no JSON braces or quotes needed). **Fill in at least `workflow_path` and `positive_node_id_and_key` before generating images.** Legacy JSON format starting with `{` is also still fully supported.

#### 1. Show Node IDs on Canvas & Export API-Format Workflow

1. Open ComfyUI and click the **Settings (gear icon)** in the bottom-left / top-right corner:
* **Display Node IDs**: Type **`Node ID`** into the Settings search bar (or go to **`LiteGraph` → `Node` → `Node ID badge mode`**) and set it to **`Show all`**. Every node title bar on the canvas will now display its `#ID` badge (e.g., `#6`, `#3`), making it easy to tell positive and negative prompt nodes apart.
* **Enable Dev Mode**: Turn on **`Dev Mode`** in Settings.


2. Back on the canvas, right click on the workflow then **`Export (API)`** to export a `.json` file (e.g., `txt2img_api.json`).
3. Place that file inside your mounted `/workflows` directory (so its path inside the container is `/workflows/txt2img_api.json`).

#### 2. Read the `#ID` Badges on Your Canvas

Look at the `#number` badges on your ComfyUI nodes (enter only the digits as strings, without `#`) and note these IDs:

| Node on ComfyUI Canvas | Target Field in Profile | Notes |
| --- | --- | --- |
| **Positive Prompt** (`CLIPTextEncode` wired to `positive`) | `positive_node_id` | **Required**; check the wire so you don't pick the negative prompt node (e.g., `"6"`). |
| **Negative Prompt** (`CLIPTextEncode` wired to `negative`) | `negative_node_id`, `negative_input_key` | Optional; supports comma-separated IDs. Leave `""` or omit for distilled / `CFG=1` / no-negative workflows. |
| **LoRA Loader** (`LoraLoader` or `Power Lora Loader (rgthree)`) | `lora_node_map` | **Required**; loads LoRAs selected by the model (e.g., `"10"`). |
| **Empty Latent** (`EmptyLatentImage` / `EmptySD3LatentImage`) | `latent_node_id` | Optional; controls output width/height (`5` or `5, 18`, or pin fixed sizes per node with `5:832x1216, 18:1024x1024`). Auto-detected if omitted; aborts with an error if resolution/megapixel Valves are set and no writable node matches. |
| **Sampler** (`KSampler`) | `ksampler_nodes` | Optional; enables seed locking and sampler overrides (e.g., `"3"`). |
| **Output Image** (`SaveImage` or `PreviewImage`) | `output_node_whitelist` | Optional; returns images only from the listed node IDs (e.g., `"9"`, comma-separated). Using `PreviewImage` avoids cluttering ComfyUI's `output` folder. |
| **Load Image** (`LoadImage`) | `load_image_node_id` | Required only for reference / `img2img` workflows (e.g., `"12"`). |
| **Model / CLIP / VAE Loaders** (`UNETLoader`, `CheckpointLoaderSimple`, `CLIPLoader`, `DualCLIPLoader`, `VAELoader`) | `load_model`, `load_clip`, `load_vae` | Optional; manually override model weight paths in `WORKFLOW_PROFILES` (`{"node_id": "12", "model_path": "ZImageBase/model.safetensors"}`) with pre-flight path validation and clear error diagnostics. |

#### 3. Fill in the INI Template in `WORKFLOW_PROFILES`

> **Zero-JSON format**: `WORKFLOW_PROFILES` accepts two formats only: either our `key = value` workflow blocks wrapped between `=== start ===` and `=== end ===` (supports `#` full-line comments; blank optional fields are ignored), or standard JSON starting with `{`. If `workflow_path` is set but required node IDs are missing or wrong, the tool automatically scans the workflow JSON and returns a ready-to-edit `=== start ===` / `=== end ===` draft.

**Template A: Minimal Single-Workflow Config (Recommended for Beginners)**

```ini
=== start ===
[default]

desc = Default text-to-image workflow

workflow_path = /workflows/txt2img_api.json

# Format: <id>.<input_key> (comma-separated for multiple nodes), e.g. '6.text' or '6.text, 7.prompt'.
positive_node_id_and_key = 6.text

# Optional; same format: <id>.<input_key>, e.g. '7.text' or '7.text, 8.prompt'.
negative_node_id_and_key =

latent_node_id = 5

output_node_whitelist = 9

ksampler = base:3

# LoRA format: <folder_or_base_model>:<node_id> | optional description
# e.g. 'lora = Flux/:10 | Flux LoRA' or 'lora = wan2.2/high_noise/:10 | Wan high-noise LoRA'
# Specify your LoRA folder or base model name so the model does not pick the wrong LoRA folder.
# Use '*:10' only if every LoRA in LORA_DIR shares the same base model.
lora = Flux/:10 | Flux LoRA loader
=== end ===
```

**Template B: Multi-Workflow Config (Text-to-Image + Reference Image + Multi-Folder LoRA Routing)**

```ini
=== start ===
[default]

desc = Standard text-to-image workflow

workflow_path = /workflows/txt2img_api.json

positive_node_id_and_key = 6.text

negative_node_id_and_key =

latent_node_id = 5

output_node_whitelist = 9

ksampler = base:3 | Main KSampler

lora = wan2.2/high_noise/:10 | Wan high-noise LoRA loader
lora = Flux/:22 | Flux LoRA loader

# Optional model weight overrides (no quotes needed; format: <node_id>:<relative_path>, or '|' for DualCLIPLoader):
# e.g. 'load_model = 12:ZImageBase/model.safetensors', 'load_clip = 11:clip_l.safetensors | t5xxl.safetensors', 'load_vae = 13:ae.safetensors'
# load_model = 12:ZImageBase/model.safetensors
# load_clip = 11:clip_l.safetensors | t5xxl.safetensors
# load_vae = 13:ae.safetensors
=== end ===

=== start ===
[img2img_ref]

desc = Reference image editing workflow (requires an uploaded image)

workflow_path = /workflows/img2img_api.json

positive_node_id_and_key = 6.text

load_image_node_id = 12

output_node_whitelist = 9

ksampler = base:3 | Img2Img KSampler

lora = SDXL/:10 | SDXL LoRA loader
=== end ===
```

**Plain-English Guide to Key Names:**

* **`positive_node_id_and_key` / `negative_node_id_and_key`**: Use `<id>.<input_key>` (e.g., `6.text`), or comma-separate multiple nodes (e.g., `6.text, 7.prompt`). Bare IDs like `6` default to `.text`. Legacy `positive_node_id` / `positive_input_key` / `negative_node_id` / `negative_input_key` keys also remain supported.
* **`ksampler`**: Accepts `base:3`, a bare node ID `3` (defaults to `base`), or multiple stages separated by commas or repeated lines (e.g., `base:3 | Main, hires:15 | HiRes`). `"base"` is just a stage label you pick—not a model name.
* **`lora` (mapped to `lora_node_map`)**: Each entry **must** include its routing key in `<folder_or_base_model>:<node_id>` format (optional `| description` after it). Bare node IDs like `lora = 10` are rejected to prevent routing LoRAs from the wrong base model folder:
  1. **Use folder paths (most intuitive)**: e.g., `Flux/:22` or `wan2.2/high_noise/:10` (relative to `ComfyUI/models/loras/`). Longer/more specific subfolders win over parent folders.
  2. **Use base model names (if you don't use folders)**: If you built the `lora_organizer` index, you can write the indexed base model name (e.g., `Illustrious:10` or `Flux.1 D:22`).
  3. **Use `*:10` only as an explicit fallback** (or when every LoRA in `LORA_DIR` shares one base model)—without `*`, LoRAs from other folders/base models are safely hidden and blocked from that workflow.
* **Optional `load_model`, `load_clip`, `load_vae` overrides**: Use `<node_id>:<relative_path>` without quotes (or `<node_id>.<input_key>:<relative_path>`; accidental outer `"..."`/`'...'` quotes on paths are stripped automatically). Separate multiple CLIPs with `|` (e.g., `11:clip_l.safetensors | t5xxl.safetensors`), and separate multiple loader nodes with commas or repeated lines. Before running, the tool validates node IDs, input keys, and live ComfyUI `/object_info` paths, returning exact correction hints if a path is malformed or moved.
* **Legacy JSON format**: If `WORKFLOW_PROFILES` starts with `{`, it is parsed as the original JSON object format with 100% backward compatibility.

#### Example Code (Not Recommended)

> **Note**: We recommend configuring this in Open WebUI Tool Valves (gear icon) instead; editing the Python source directly is not recommended because updates will overwrite your changes and syntax errors are much easier to introduce.

For reference, the final `WORKFLOW_PROFILES` using **Template B** is as follows:

```python
WORKFLOW_PROFILES: str = Field(
    default=json.dumps(
        {
            "default": {
                "desc": "Standard text-to-image workflow",
                "workflow_path": "/workflows/txt2img_api.json",
                "positive_node_id": "6",
                "positive_input_key": "text",
                "latent_node_id": "5",
                "output_node_whitelist": "9",
                "ksampler_nodes": {
                    "base": {
                        "node_id": "3",
                        "desc": "Main KSampler",
                    }
                },
                "lora_node_map": {
                    "wan2.2/high_noise/": {
                        "node_id": "10",
                        "desc": "Wan high-noise LoRA loader",
                    },
                    "Flux/": {
                        "node_id": "22",
                        "desc": "Flux LoRA loader",
                    },
                    "*": {
                        "node_id": "10",
                        "desc": "Fallback LoRA loader",
                    },
                },
            },
            "img2img_ref": {
                "desc": "Reference image editing workflow (requires an uploaded image)",
                "workflow_path": "/workflows/img2img_api.json",
                "positive_node_id": "6",
                "positive_input_key": "text",
                "load_image_node_id": "12",
                "output_node_whitelist": "9",
                "ksampler_nodes": {
                    "base": {
                        "node_id": "3",
                        "desc": "Img2Img KSampler",
                    }
                },
                "lora_node_map": {
                    "*": {
                        "node_id": "10",
                        "desc": "Default LoRA loader",
                    }
                },
            },
        },
        ensure_ascii=False,
    ),
    description="JSON object mapping workflow names to paths and node IDs. lora_node_map supports relative folder prefixes (e.g. Flux/), indexed base_model names, and the * wildcard.",
)

```

---

## License

Licensed under the MIT License. See [LICENSE](LICENSE).
