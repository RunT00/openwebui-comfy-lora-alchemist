# Workflow Profile Generator

Instructions for AI coding assistants (Codex, Claude Code, Cursor, Cline, etc.) helping users configure, deploy, or maintain **OpenWebUI Comfy LoRA Alchemist**.

> **Language Rule**: Always respond in the same language the user uses (e.g., Simplified Chinese or English).

---

## 1. Repository Overview

This repository provides plugins, filters, presets, and a local LoRA indexer for **Open WebUI + ComfyUI**:

- `tools/comfyui_image_generator.py`: Main ComfyUI image generation tool for Open WebUI. Reads ComfyUI **API-format** workflow JSONs and routes prompts, seeds, dimensions, images, and LoRAs via `WORKFLOW_PROFILES`.
- `tools/inspect_image.py`: Vision-based self-inspection tool that checks generated images for defects and triggers at most one seed-locked retry.
- `tools/clear_comfyui_memory.py`: On-demand ComfyUI VRAM cleanup tool.
- `functions/context_compression_filter.py`: Dynamic context-window-aware history compression filter (`TRIGGER_RATIO`, `TARGET_RATIO`).
- `functions/auto_clean_comfyui_memory.py`: Periodic ComfyUI VRAM cleanup filter.
- `lora_organizer/`: Local metadata distiller that generates `.pairing_catalog.json` inside the LoRA root folder without moving files.
- `model_organizer/`: Local diffusion model indexer and base-model organizer (`SHA-256` + Civitai reverse lookup + semantic hash verification) for `ComfyUI/models/diffusion_models/`.
- `models/comfyui_image_assistant.json` & `models/comfyui_image_assistant_zh.json`: Open WebUI Model Presets (English / Simplified Chinese).
- `prompts/handoff_prompt.json` & `prompts/handoff_prompt_zh.json`: `/handoff` slash-command presets.

---

## 2. Primary Task: Generating `WORKFLOW_PROFILES` for Users

When a user asks for help configuring `WORKFLOW_PROFILES` (or provides one or more ComfyUI workflow `.json` files and asks you to generate their settings), follow this exact protocol.

### Step 1: Verify the Workflow JSON Format
Inspect the user's `.json` file before doing anything else:
- **Valid API Format**: Top-level keys are string node IDs (`"3"`, `"6"`, `"10"`), and each value is an object containing `"class_type"` and `"inputs"`.
- **Invalid UI Format**: Top-level keys include `"nodes"` (an array), `"links"`, `"groups"`, or `"version"`.
  - **Action if UI Format**: Stop immediately and tell the user this is a ComfyUI UI-format workflow, which cannot be executed by the API. Instruct them to export in API format:
    1. Open ComfyUI **Settings** (gear icon) and enable **Dev Mode** (and optionally set **Node ID badge mode** to **Show all**).
    2. Click on the workflow → **Export (API)** (or 工作流 → **导出 (API)** in the Chinese UI) and share the newly exported `.json` file.

### Step 2: Trace the Node Graph to Extract Exact Node IDs
Do **not** guess node IDs solely by `class_type` (workflows often have multiple `CLIPTextEncode` or `KSampler` nodes). Trace the connections (`["<node_id>", <output_slot>]`) inside `"inputs"`:

1. **Samplers (`ksampler_nodes`)**:
   - Locate sampler nodes (`KSampler`, `KSamplerAdvanced`, `SamplerCustom`, `SamplerCustomAdvanced`, etc.).
   - Assign clear stage keys (e.g., `"base"` for the primary sampler; `"hires"` or `"detailer"` if there is a second refinement sampler).
   - If the workflow has secondary detailer/upscale samplers whose steps/denoise should stay untouched, you may register only `"base"` (or register all samplers if synchronized seed locking is desired).
2. **Positive Prompt (`positive_node_id` & `positive_input_key`)**:
   - Start from the main sampler's `"positive"` input link and trace upstream through conditioning/guidance nodes (`FluxGuidance`, `ConditioningCombine`, `ControlNetApply`, etc.) until you reach the text-encoding or prompt string node.
   - Record that node's ID as `positive_node_id` (comma-separated if multiple positive prompt nodes exist).
   - Check that node's `"inputs"` keys to set `positive_input_key` accurately:
     - Standard `CLIPTextEncode` → `"text"`
     - `CLIPTextEncodeFlux` → `"clip_l"` or `"t5xxl"` (check which one holds the main prompt text)
     - Primitive / string nodes → `"string"`, `"value"`, or `"prompt"` (match the exact key in `"inputs"`).
3. **Negative Prompt (`negative_node_id` & `negative_input_key`, optional)**:
   - Check whether the workflow actually uses a negative prompt branch:
     - If the workflow is a **distilled / `CFG=1` workflow**, routes `"negative"` through `ConditioningZeroOut`, or has no dedicated negative text node, leave `"negative_node_id": ""` and `"negative_input_key": ""` (or omit both fields).
     - Otherwise, trace upstream from the main sampler's `"negative"` input link to the negative text-encoding or string node(s), record the node ID(s) as `negative_node_id` (comma-separated if multiple negative nodes must be updated together), and set `negative_input_key` to the matching `"inputs"` field (e.g., `"text"`).
4. **LoRA Loaders (`lora_node_map`)**:
   - Trace upstream from the main sampler's `"model"` input link (and/or `"clip"` link) to find `LoraLoader`, `LoraLoaderModelOnly`, or `Power Lora Loader (rgthree)` nodes.
   - If there is **one** LoRA loader chain, map `"*"` to that node ID.
   - If there are **multiple** LoRA loader nodes for different folders or base models (e.g., `wan2.2/high_noise/` vs `wan2.2/low_noise/`, or `Flux/` vs `Illustrious`), ask the user which subfolder or base model each loader belongs to, map them accordingly, and include `"*"` as a fallback.
5. **Latent Dimensions (`latent_node_id`, optional)**:
   - Trace upstream from the main sampler's `"latent_image"` input to find `EmptyLatentImage`, `EmptySD3LatentImage`, `EmptyHunyuanLatentVideo`, etc. Omit if this is purely an `img2img` workflow without an empty latent node.
6. **Reference / Input Image (`load_image_node_id`, optional)**:
   - For `img2img`, inpaint, or image-editing workflows, locate the `LoadImage` node ID. Omit for pure text-to-image workflows.
7. **Model / CLIP / VAE Loader Overrides (`load_model`, `load_clip`, `load_vae`, optional)**:
   - Only add these if the user explicitly wants `WORKFLOW_PROFILES` to override weight paths on `UNETLoader` / `CheckpointLoaderSimple`, `CLIPLoader` / `DualCLIPLoader`, or `VAELoader` nodes without modifying the exported workflow JSON.
   - Each entry accepts `{"node_id": "<id>", "model_path": "<relative_path_in_comfyui>"}` (plus optional `"input_key"` when the node does not use standard `unet_name`/`ckpt_name`/`clip_name`/`vae_name`, or `"paths": [...]` for `DualCLIPLoader`), or a list of objects for multiple loaders.
8. **Output Images (`output_node_whitelist`, optional)**:
   - Locate final `SaveImage` or `PreviewImage` node IDs. If there are intermediate debug previews that should not be sent to chat, list only the final output node ID(s) as a comma-separated string (e.g., `"9"` or `"9, 14"`).

### Step 3: Check Container Paths & Multi-Workflow Keys
- **Container vs. Host Paths**: Open WebUI normally runs inside Docker where host directories are mounted to `/workflows`, `/loras`, and `/outputs`.
  - Set `workflow_path` to the **container path** (e.g., `"/workflows/txt2img_api.json"`), **never** a Windows path like `"D:\\ComfyUI\\..."` unless the user explicitly states Open WebUI is installed natively without Docker.
- **Profile Keys**:
  - Name the primary text-to-image workflow `"default"` (matching `DEFAULT_WORKFLOW = "default"`).
  - If the user provides additional workflows (e.g., reference image editing, upscaling, video), add them as sibling keys (e.g., `"img2img_ref"`, `"upscale"`) with a clear `"desc"` so the LLM knows when to select each workflow.

### Step 4: Strict Schema & Validation Rules
Before outputting the configuration, verify every single rule below:
- **All node IDs MUST be strings** (`"6"`, `"3"`, `"10"`), NEVER bare integers (`6`, `3`, `10`).
- **Strict valid JSON**: No `//` or `#` comments, no trailing commas, double quotes only.
- **`lora_node_map` routing priority** (for reference when explaining to users):
  1. Longest matching relative folder prefix under `/loras` (e.g., `"wan2.2/high_noise/"`, `"Flux/"`).
  2. Indexed `base_model` name from `.pairing_catalog.json` (e.g., `"Illustrious"`, `"Flux.1 D"`).
  3. `"*"` wildcard catch-all.

#### Reference Schema Example
```json
{
  "default": {
    "desc": "Default text-to-image workflow",
    "workflow_path": "/workflows/txt2img_api.json",
    "positive_node_id": "6",
    "positive_input_key": "text",
    "negative_node_id": "7",
    "negative_input_key": "text",
    "latent_node_id": "5",
    "output_node_whitelist": "9",
    "ksampler_nodes": {
      "base": {
        "node_id": "3",
        "desc": "Main KSampler"
      }
    },
    "lora_node_map": {
      "*": {
        "node_id": "10",
        "desc": "Default LoRA loader"
      }
    }
  }
}

```

### Step 5: How to Present the Result to the User

1. Show a brief **Node Mapping Summary** so the user can see which node ID was picked for each role (positive prompt, sampler, LoRA loader, latent/load image, output).
2. Provide the **ready-to-paste pure JSON** and remind the user to:
* Open Open WebUI → **Workspace → Tools → `comfyui_image_generator.py` (gear icon / Valves)**.
* **Delete the existing `{}`** in `WORKFLOW_PROFILES` completely before pasting, then click **Save**.


3. If the user asks you to edit `tools/comfyui_image_generator.py` directly before importing, update `WORKFLOW_PROFILES` inside `Field(default=json.dumps(<DICT>, ensure_ascii=False), ...)` and preserve valid Python syntax.

---

## 3. Assisting with Other Valves & Docker Setup

When a user asks you to check their `docker-compose.yml` or plugin Valves:

* **Docker Networking**: Inside Docker, `localhost` refers to the Open WebUI container, not the host. ComfyUI and local LLM endpoints on the host must use `http://host.docker.internal:<port>` (with `extra_hosts: ["host.docker.internal:host-gateway"]` on Linux).
* **Required Volume Mounts**:
* `<host_loras>:/loras` (required for `.pairing_catalog.json` and LoRA metadata)
* `<host_workflows>:/workflows` (required for API-format workflow JSONs)
* `<host_outputs>:/outputs` (optional if workflows use `PreviewImage` or fetch via ComfyUI `/view` API)


* **Other Key Valves to Verify**:
* `inspect_image.py`: Requires `api_url` and a vision-capable `model_name`.
* `functions/context_compression_filter.py`: Uses `TRIGGER_RATIO` (`0.75`) and `TARGET_RATIO` (`0.45`). If the chat backend does not expose `num_ctx`, advise setting `CONTEXT_WINDOW_OVERRIDE` to the model's context length in tokens.
