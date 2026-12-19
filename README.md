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
├── utilities/        # Local Windows .bat utilities (not imported into Open WebUI)
│   ├── lora_organizer/          # Local LoRA metadata indexer and optional folder organizer
│   ├── model_organizer/         # Local diffusion model SHA-256/Civitai indexer and organizer
│   └── workflow_profile_wizard/ # Interactive ComfyUI API workflow -> WORKFLOW_PROFILES wizard
├── config/           # Shared defaults (base_models.default.json, shared_config.example.json, src/shared_config.py)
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
- **Python**: `>= 3.10` on the host for `utilities/` (`lora_organizer`, `model_organizer`, `workflow_profile_wizard`; standard library only).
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

1. Open `utilities/lora_organizer/` and run **`lora_organizer_en.bat`** (or `lora_organizer_zh.bat` for Chinese).
2. Enter your host LoRA root folder (e.g., `D:\ComfyUI\models\loras`), your local OpenAI-compatible LLM endpoint (e.g., `http://127.0.0.1:11434/v1`), and optionally your `CIVITAI_API_KEY` (helps fetch NSFW/restricted metadata; press Enter to skip, or update anytime via menu `[5]`).
3. Choose **`[1] Build / Update LoRA Pairing Index`**.
4. The tool writes a hidden **`.pairing_catalog.json`** file in your `loras` root folder. Because that folder is mounted at `/loras`, the image tool detects it automatically.

> **Optional — Organize `diffusion_models/` with `model_organizer`**: Open `utilities/model_organizer/` and run **`model_organizer_en.bat`** (or `model_organizer_zh.bat`) to scan `ComfyUI/models/diffusion_models/`, compute full `SHA-256` hashes, look up Civitai model metadata, verify `semantic_hash` to detect weight or metadata changes, generate `.model_catalog.json`, and optionally organize models into base-model folders (such as `Krea2/`, `MOSS_Image/`, `ZImageBase/`).
>
> **Customize Base Model Names (shared by both organizers)**: Defaults live in [`config/base_models.default.json`](config/base_models.default.json). To add a **new base model name** with zero regex, open **Settings → `[6]` Add Custom Base Model Name** in either `.bat` launcher (or add `"custom_base_models": ["Flux.3", "Wan2.3"]` in the gitignored `config/base_models.local.json`); separator aliases, filename regexes, and LLM prompt examples are generated automatically for both organizers. For per-organizer overrides, use `utilities/lora_organizer/workspace/base_models.json` or `utilities/model_organizer/workspace/base_models.json` (also gitignored; `canonical_examples` now appends unless `"replace_canonical_examples": true`).

---

### Step 3: Import Plugins & Presets into Open WebUI

Open WebUI **0.14.0 or later** is recommended. Import in the order below; open each folder's README for the full file list, versions, and Valves settings reference:

| Directory | Where to Go in Open WebUI | Details & Valves Reference |
| --- | --- | --- |
| **`tools/`** | **Workspace → Tools → `+` (Create Tool)** | Paste each tool file, save, then click the **gear icon (Settings / Valves)** — see [`tools/README.md`](tools/README.md). |
| **`functions/`** | **Admin Panel → Functions → `+` (Create Function)** | Save, **toggle the switch ON**, and verify Valves — see [`functions/README.md`](functions/README.md). |
| **`models/`** | **Workspace → Models → Import Models** | After importing, pick your local **Base Model**, verify checked tools/functions, and save — see [`models/README.md`](models/README.md). |
| **`prompts/`** | **Workspace → Prompts → Import Prompts** | Adds slash-command presets such as `/handoff` — see [`prompts/README.md`](prompts/README.md). |

---

### Step 4: Configure `WORKFLOW_PROFILES` (Must-do)

> **Prefer AI Auto-Setup?** If you don't want to map node IDs manually, pass your API-format workflow `.json` (exported from [step 1 below](#1-show-node-ids-on-canvas--export-api-format-workflow)) along with **[`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md)** to any AI coding assistant (Codex, Claude Code, Cursor, etc.) and ask it to generate your `WORKFLOW_PROFILES` config for you.
>
> **Prefer a Local Double-Click Wizard?** Run [`utilities/workflow_profile_wizard/workflow_profile_wizard_en.bat`](utilities/workflow_profile_wizard/workflow_profile_wizard_en.bat) (Chinese: [`workflow_profile_wizard_zh.bat`](utilities/workflow_profile_wizard/workflow_profile_wizard_zh.bat)), drag in your API workflow `.json` (and optionally your `models/loras` folder), pick candidates from numbered menus (showing each LoRA node's upstream base model; type `b` or `back` at any step to return to the previous prompt with your prior value kept as default), and paste the generated `=== start ===` / `=== end ===` block straight into Valves.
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
