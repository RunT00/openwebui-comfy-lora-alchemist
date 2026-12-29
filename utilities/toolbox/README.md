[English](./README.md) | [Chinese](./README_zh.md)

# Alchemist Toolbox

Unified desktop GUI (`pywebview` + lightweight HTML/CSS/JS) combining all three utilities in one `--onedir` app with live **Chinese / English** switching and **Dark / Light** themes:

- **LoRA Organizer**: build/update index with live progress bar, inspect mirror sync status (`.pairing_catalog.json` / `.categories.json`), browse the live `LoRA Folder` directory tree (preserves expanded folders across refreshes; click distribution chips to filter while preserving folder structure; click any file to inspect metadata/triggers, force re-index, or reveal in Explorer; select files/folders via checkboxes for targeted forced re-indexing, also available via CLI `--only`), preview moves, apply with confirmation, undo, safe stop with resume support, and a unified top-right **Refresh** button that refreshes KPI status, folder tree, and rollback preview together.
- **Model Organizer**: index diffusion models with live progress bar (SHA-256, Civitai, semantic hash, optional LLM fallback), verify integrity (fast edge check or full SHA-256), browse the live `Model Folder` directory tree (preserves expanded folders across refreshes; chip filtering, detail modal, checkbox multi-select, and targeted forced re-indexing, also available via CLI `--only`), preview & organize by base model, undo, and a unified top-right **Refresh** button.
- **Workflow Profile Wizard**: drag & drop or browse an exported ComfyUI API workflow JSON (intercepted cleanly inside the app without opening an external editor), **or paste existing `WORKFLOW_PROFILES` Valve text (single or multi-profile)** with lossless round-trip preservation of advanced/comment lines; manage multiple profile tabs (new/duplicate/delete), pick nodes with color role badges, pin latent WxH, override KSampler parameters, auto-scan LoRA routes from `LORA_DIR`, live-preview **Current / All Profiles**, and copy or save.
- **Settings**: shared config (`config/shared_config.local.json`) with per-field unsaved-change indicators and revert, LLM connection tester (with model picker), Civitai API key management, shared custom base model manager (`config/base_models.local.json`) with clickable built-in base model tags to edit names/aliases and add aliases (with duplicate checks and reset-to-default stored as local overrides), and portable **Export / Import Config** backup JSON (optional API key exclusion; nothing is written to `AppData`). Closing the window warns if a background task is still running.

## Download (Recommended for Windows Users)

Download `alchemist-toolbox-windows-x64.zip` from the latest [GitHub Releases](https://github.com/RunT00/openwebui-comfy-lora-alchemist/releases), extract the entire `alchemist_toolbox/` folder (keep `_internal/` next to `alchemist_toolbox.exe`), and double-click `alchemist_toolbox.exe`. Legacy `.bat` scripts in the sibling utility folders remain available as a zero-dependency CLI fallback.

## Dual-Mode Path Behavior

- **Repo mode** (launched inside this repository): automatically reuses the existing `config/` and `utilities/*/workspace/` directories so existing catalogs, custom base models, and rollback logs are preserved.
- **Standalone mode** (copied elsewhere): automatically creates `config/` and `workspace/` next to `alchemist_toolbox.exe`.

On first run, missing values in `shared_config.local.json` are automatically imported from legacy `workspace/user_config.bat` files if present.

## Run From Source

```powershell
python -m pip install -r utilities\toolbox\requirements.txt
python -B utilities\toolbox\src\app.py
```

## Build `--onedir` Executable (Windows)

Double-click `utilities\toolbox\build_toolbox.bat`, or run:

```powershell
cd utilities\toolbox
python -m PyInstaller --clean --noconfirm alchemist_toolbox.spec
```

Output directory:

```
utilities\toolbox\dist\alchemist_toolbox\alchemist_toolbox.exe
```

Keep the entire `alchemist_toolbox\` folder together (it contains `_internal\` alongside the `.exe`). Compiled `build/` and `dist/` outputs are gitignored and should not be committed.

## Automated Build (GitHub Actions)

`.github/workflows/build_toolbox.yml` builds a clean Windows `--onedir` archive (`alchemist-toolbox-windows-x64.zip`) on `windows-latest`:

- **Manual run (artifact only)**: Open the repository **Actions** tab → **Build Alchemist Toolbox (Windows)** → **Run workflow**, leave `release_tag` blank, and download the artifact when finished.
- **Manual run (attach to Release)**: Run the workflow manually and enter an existing tag in `release_tag` (e.g., `v1.5.0`) — or select that tag in the **Use workflow from** dropdown — to build from that tag and attach the zip and `.sha256` checksum to its GitHub Release. Pushing tags no longer triggers the workflow automatically.

[← Back to root README](../../README.md)
