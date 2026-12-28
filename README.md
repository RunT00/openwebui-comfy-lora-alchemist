[English](./README.md) | [Chinese](./README_zh.md)

# OpenWebUI Comfy LoRA Alchemist

**Chat2Comfy**: Autonomous LoRA pairing, trigger-word injection, and local image generation suite for **Open WebUI + ComfyUI**.

- **ComfyUI Image Generator & LoRA Pairing (`tools/`)**: Pairs LoRAs from a distilled index, auto-injects trigger words, streams live progress, and imports/exports `.recipe.json` files.
- **Visual Self-Inspector (`tools/`)**: Checks generated images for anatomy/limb defects and performs bounded seed-locked retries.
- **Local Desktop Toolbox & CLI Utilities (`utilities/`)**: **Alchemist Toolbox** (Windows GUI app from GitHub Releases) bundles all three utilities—`lora_organizer` (builds `.pairing_catalog.json` **without moving or renaming LoRA files**), `model_organizer` (SHA-256, Civitai lookup, `.model_catalog.json`, optional folder sorting), and `workflow_profile_wizard` (visual `WORKFLOW_PROFILES` editor & generator). Legacy `.bat` CLI scripts remain available as a zero-dependency fallback.
- **Context Compression, VRAM Cleanup & Video Bridge (`functions/`, `tools/`)**: Keeps multi-turn image sessions compact, frees idle ComfyUI VRAM, and optionally forwards attached videos as inline `video_url` blocks to compatible multimodal backends.

> **Disclaimer**: No ComfyUI workflows or model weights are included. Python tools and functions run with server permissions—review the source code before installing.

---

## Repository Structure

```text
.
├── tools/            # Open WebUI tools (image generator, inspector, VRAM cleaner)
├── functions/        # Open WebUI filters (context compression, periodic VRAM cleanup, video URL bridge)
├── models/           # Ready-to-import Model Presets (English & Chinese)
├── prompts/          # Slash-command prompt presets (/handoff, /handoff_zh)
├── userscripts/      # Optional Tampermonkey / Violentmonkey browser helpers
├── utilities/        # Local Windows utilities (not imported into Open WebUI)
│   ├── toolbox/                 # Unified pywebview GUI combining all three utilities
│   ├── lora_organizer/          # LoRA metadata indexer & optional folder organizer
│   ├── model_organizer/         # Diffusion model SHA-256 / Civitai indexer & organizer
│   └── workflow_profile_wizard/ # Interactive API workflow -> WORKFLOW_PROFILES wizard
├── config/           # Shared defaults (base_models.default.json, shared_config.example.json)
├── docs/             # Workflow profile generator & automation prompt guides
├── requirements.txt  # Python dependencies for Open WebUI plugins
└── LICENSE
```

Indexes: [tools](tools/README.md) · [functions](functions/README.md) · [models](models/README.md) · [prompts](prompts/README.md) · [userscripts](userscripts/README.md) · [toolbox](utilities/toolbox/README.md)

---

## Prerequisites

- **Open WebUI**: `>= 0.14.0` recommended (plugin headers declare `0.4.0`).
- **ComfyUI**: Running and reachable from Open WebUI, with your own API-format workflow JSON and model/LoRA weights.
- **Python**: `>= 3.10` on the host only if running `utilities/` from source or legacy `.bat` launchers (Windows users can download the packaged **Alchemist Toolbox** exe from Releases instead).
- **Dependencies**: Install [`requirements.txt`](requirements.txt) in Open WebUI's Python environment (`python -m pip install -r requirements.txt` for native installs, or `docker exec -it <container_name> pip install requests Pillow pydantic` for Docker—default container name is often `open-webui`).
- **LLM / Vision API**: An OpenAI-compatible endpoint (e.g., Ollama) for metadata indexing, auto-summary, and image inspection.
- **Userscripts (optional)**: Tampermonkey or Violentmonkey browser extension.

---

## 4-Step Quickstart

### Step 1: Mount Directories in Docker (Docker Deployments)

Merge these three volume mounts into your existing `docker-compose.yml` (replace only the host paths on the left with your real folders):

```yaml
services:
  open-webui:
    # ... Keep your existing configuration ...
    volumes:
      - open-webui:/app/backend/data
      - /path/to/ComfyUI/models/loras:/loras     # Required: .pairing_catalog.json & LoRA metadata
      - /path/to/ComfyUI/output:/outputs          # Recommended: direct access to ComfyUI outputs
      - /path/to/ComfyUI/workflows:/workflows     # Required: API-format workflow JSONs
    extra_hosts:
      - "host.docker.internal:host-gateway"       # Needed on Linux Docker to reach host ComfyUI
```

> Keeping the container paths at `/loras`, `/outputs`, and `/workflows` lets default Valves work out of the box. If you mount them at different container paths (or run Open WebUI natively), update `LORA_DIR`, `OUTPUT_DIR`, and `WORKFLOW_DIR` in `comfyui_image_generator.py` Valves to match.

- On Windows YAML, prefer forward slashes (e.g., `D:/ComfyUI/models/loras:/loras`) and create the host `workflows` folder first if needed.
- **ComfyUI URL**: From Docker on the same machine, use `http://host.docker.internal:<port>` (e.g., `http://host.docker.internal:8188`, ComfyUI's default port); for native host installs, use `http://127.0.0.1:<port>`. Replace the host/port if ComfyUI uses a custom `--port` or runs on another machine.

---

### Step 2: (Recommended) Build Your Local LoRA Index

- **Recommended (Windows GUI — Alchemist Toolbox)**:
  1. Download `alchemist-toolbox-windows-x64.zip` from the latest [GitHub Releases](https://github.com/RunT00/openwebui-comfy-lora-alchemist/releases), extract the entire `alchemist_toolbox/` folder (keep `_internal/` next to `alchemist_toolbox.exe`), and launch `alchemist_toolbox.exe`.
  2. Open **Settings**, configure your host `LORA_DIR` (and optional `MODEL_DIR`), local OpenAI-compatible LLM endpoint (e.g., `http://127.0.0.1:11434/v1`), and optional `CIVITAI_API_KEY`, then click **Save Config**.
  3. Switch to **LoRA Organizer** and click **Build / Update Index** to generate `.pairing_catalog.json` inside your LoRA root folder **without moving or renaming any files**. (Use **Model Organizer** to hash/verify/sort `diffusion_models/`.)
- **Fallback (Zero-Dependency `.bat` CLI)**: Run `utilities/lora_organizer/lora_organizer_en.bat` (or `lora_organizer_zh.bat`), or `utilities/model_organizer/model_organizer_en.bat` (or `model_organizer_zh.bat`) if you prefer running directly with host Python / ComfyUI `python_embeded`.
- **Shared defaults & custom base models**: Both the Toolbox and `.bat` scripts share `LORA_DIR`, `MODEL_DIR`, `LLM_URL`, `LLM_MODEL`, and `CIVITAI_API_KEY` via gitignored `config/shared_config.local.json` (template: [`config/shared_config.example.json`](config/shared_config.example.json)). Defaults for base model names live in [`config/base_models.default.json`](config/base_models.default.json); add custom names in **Toolbox → Settings** or via **Settings → `[6]`** in either `.bat` organizer (writes to gitignored `config/base_models.local.json`).

---

### Step 3: Import Plugins & Presets into Open WebUI

Import in the order below; check each directory README for file lists, versions, and full Valves tables:

| Directory | Where to Go in Open WebUI | Reference |
| --- | --- | --- |
| **`tools/`** | **Workspace → Tools → `+` (Create Tool)** | Paste, save, then open the **gear icon (Settings / Valves)** — [`tools/README.md`](tools/README.md) |
| **`functions/`** | **Admin Panel → Functions → `+` (Create Function)** | Save, **toggle ON**, and verify Valves — [`functions/README.md`](functions/README.md) |
| **`models/`** | **Workspace → Models → Import Models** | Pick your local **Base Model**, check tools/functions, and save — [`models/README.md`](models/README.md) |
| **`prompts/`** | **Workspace → Prompts → Import Prompts** | Adds slash-command presets (`/handoff`) — [`prompts/README.md`](prompts/README.md) |

---

### Step 4: Configure `WORKFLOW_PROFILES` (Required)

Choose the easiest setup path:
- **Recommended — Alchemist Toolbox GUI**: Open **Workflow Wizard** in `alchemist_toolbox.exe` (download from [GitHub Releases](https://github.com/RunT00/openwebui-comfy-lora-alchemist/releases)), drag & drop your API workflow `.json` (or paste existing `WORKFLOW_PROFILES` Valve text to edit multiple profiles), tweak nodes/parameters visually, and copy the highlighted `=== start ===` / `=== end ===` block into Valves.
- **Fallback — `.bat` CLI Wizard**: Run [`workflow_profile_wizard_en.bat`](utilities/workflow_profile_wizard/workflow_profile_wizard_en.bat) ([ZH](utilities/workflow_profile_wizard/workflow_profile_wizard_zh.bat)).
- **AI Auto-Setup**: Give your exported API workflow `.json` and [`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md) to an AI coding assistant to generate the profile for you.
- **Manual Setup**: Follow the steps below.

#### 1. Show Node IDs & Export API Workflow

1. In ComfyUI **Settings**, set **Node ID badge mode** (`LiteGraph → Node`) to **`Show all`**, and enable **`Dev Mode`**.
2. Right-click the canvas and choose **`Export (API)`**, then save the `.json` inside your mounted `WORKFLOW_DIR` (default `/workflows`).

#### 2. Key Fields (INI Format)

Read the `#ID` badges on your canvas (digits only, without `#`):

| ComfyUI Node | INI Key | Notes |
| --- | --- | --- |
| Workflow JSON file | `workflow_path` | **Required**. Relative path under `WORKFLOW_DIR` (e.g. `txt2img_api.json`) or full path (e.g. `/workflows/txt2img_api.json`). |
| **Positive Prompt** (`CLIPTextEncode` → `positive`) | `positive_node_id_and_key` | **Required**. Format `<id>:<input_key>` (e.g. `6:text`), comma-separated for multiple nodes. Legacy `<id>.<input_key>` also works. |
| **Negative Prompt** (`CLIPTextEncode` → `negative`) | `negative_node_id_and_key` | Optional. Same format; leave blank for distilled / `CFG=1` workflows. |
| **LoRA Loader** (`LoraLoader` / `Power Lora Loader`) | `lora` | Optional (required to inject dynamic `selected_loras`). Format `<folder_or_base_model>:<node_id> \| optional desc` (e.g. `Flux/:10 \| Flux LoRA`). |
| **Empty Latent** (`EmptyLatentImage` etc.) | `latent_node_id` | Optional. `5` / `5, 18` for Valve/LLM sizing, or `5:832x1216` to pin fixed per-node sizes. Auto-detected if omitted. |
| **Sampler** (`KSampler`) | `ksampler` | Optional. `base:3`, bare `3`, or multiple lines; supports default params (e.g. `base:3 (steps=25, cfg=4.0)`). |
| **Output Image** (`SaveImage` / `PreviewImage`) | `output_node_whitelist` | Optional. Comma-separated node IDs to return (e.g. `9`). |
| **Load Image** (`LoadImage`) | `load_image_node_id` | Needed only for reference / `img2img` workflows (e.g. `12`). |
| **Model / CLIP / VAE Loaders** | `load_model`, `load_clip`, `load_vae` | Optional weight path overrides (e.g. `12:ZImageBase/model.safetensors`, `11:clip_l.safetensors \| t5xxl.safetensors`, `13:ae.safetensors`). |

> Also supports repeatable `fixed_lora` (always-loaded LoRAs) and `switch` (boolean node overrides). See [`tools/README.md`](tools/README.md) for the full Valve & directive reference.

#### 3. Minimal Template

Paste inside `comfyui_image_generator.py` → **Valves → `WORKFLOW_PROFILES`** (supports `#` comments; legacy JSON starting with `{` is still supported). If `workflow_path` is set with missing/invalid node IDs, the tool auto-scans the JSON and returns an editable draft.

```ini
=== start ===
[default]
desc = Default text-to-image workflow
workflow_path = txt2img_api.json
positive_node_id_and_key = 6:text
negative_node_id_and_key =
latent_node_id = 5
output_node_whitelist = 9
ksampler = base:3 | Main KSampler

# Format: <folder_or_base_model>:<node_id> | optional desc (longest folder wins, then base_model, then '*')
# Use '*:<node_id>' only if every LoRA in LORA_DIR shares one base model.
lora = Flux/:10 | Flux LoRA loader
=== end ===

=== start ===
[img2img_ref]
desc = Reference image editing workflow (requires an uploaded image)
workflow_path = img2img_api.json
positive_node_id_and_key = 6:text
load_image_node_id = 12
output_node_whitelist = 9
ksampler = base:3 | Img2Img KSampler
lora = SDXL/:10 | SDXL LoRA loader
=== end ===
```

**LoRA routing tip**: Avoid bare `lora = 10` (rejected to prevent cross-base-model mistakes). Use a folder prefix under `LORA_DIR` (e.g., `Flux/:10`, `wan2.2/high_noise/:10`), an indexed `base_model` name (e.g., `Illustrious:10`), or explicit fallback `*:10`.

---

## More Guides

- [`docs/workflow_profile_generator.md`](docs/workflow_profile_generator.md) — Guide for AI-assisted `WORKFLOW_PROFILES` generation.
- [`docs/automation_image_generation.md`](docs/automation_image_generation.md) — Prompt template for scheduled Open WebUI image generation automations.

## License

Licensed under the MIT License. See [LICENSE](LICENSE).
