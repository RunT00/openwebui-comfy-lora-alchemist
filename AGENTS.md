# Repository Coding Instructions

- Always respond in the same language the user uses (e.g., Simplified Chinese or English).
- After modifying Python files, run `python3 -m py_compile <file>` to verify syntax.
- Do not rename workflow JSON files or modify Docker / `compose.yaml` or unrelated features unless explicitly requested.
- Prefer `str` (default `""`) for optional blank Open WebUI Valves fields to avoid UI validation errors when cleared.
- Update both `README.md` and `README_ZH.md` for any user-facing feature or Valve change.
- Never commit personal ComfyUI workflow JSONs, API keys, host-specific paths, or `.pairing_catalog.json`.
- Keep tool and filter IDs aligned across `tools/*.py`, `functions/*.py`, `models/comfyui_image_assistant.json`, and `models/comfyui_image_assistant_zh.json`.
- Keep code comments in English unless Chinese must be hardcoded (e.g., Chinese filenames, specific Chinese keys, or user-facing UI/error text).

## On-Demand Tasks

- **Only when** the user explicitly asks to generate or convert `WORKFLOW_PROFILES` configuration from a ComfyUI API JSON (or troubleshoot user Docker/Valves setup with it), read `docs/workflow_profile_generator.md` and follow its protocol; do **not** load or apply that document during normal coding, config edits, or bug fixes.
