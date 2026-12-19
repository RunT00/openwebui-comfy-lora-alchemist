# Repository Instructions

- Always respond in the same language the user uses (e.g., Simplified Chinese or English).
- After modifying Python files, verify syntax with `python -m py_compile <file>` (or `python3 -m py_compile <file>` depending on the environment), then remove any newly created `__pycache__/` directory (since `py_compile` writes `.pyc` even when `-B` is set).
- Prevent runtime `__pycache__/` generation in local scripts/modules (`config/src/`, `lora_organizer/src/`, `model_organizer/src/`, `workflow_profile_wizard/src/`) by setting `sys.dont_write_bytecode = True` before local imports and keeping `set "PYTHONDONTWRITEBYTECODE=1"` in `.bat` launchers; prefer `python -B` when running local Python commands/tests. Do **not** mutate `sys.dont_write_bytecode` inside Open WebUI plugin files (`tools/*.py`, `functions/*.py`), because they run inside the host Open WebUI server process.
- Do not rename workflow JSON files or modify Docker / `compose.yaml` or unrelated features unless explicitly requested.
- Prefer `str` (default `""`) for optional blank Open WebUI Valves fields to avoid UI validation errors when cleared.
- Update both `README.md` and `README_zh.md` inside the relevant subdirectory (e.g., `tools/`, `functions/`, `models/`, `prompts/`) for any plugin/preset feature or Valve change; update the root `README.md` and `README_zh.md` only when top-level features or install steps change.
- Never commit secrets or local/private/generated files—including API keys, personal ComfyUI workflow JSONs, host-specific paths, `lora_organizer/workspace/`, `model_organizer/workspace/`, generated catalog/category JSONs (e.g., `.pairing_catalog.json`, `.model_catalog.json`, `.categories.json`), and temporary backups.
- Keep tool and function IDs aligned across `tools/*.py`, `functions/*.py`, and model configs in `models/*.json` that reference them.
- Keep code comments in English unless Chinese must be hardcoded (e.g., Chinese filenames, specific Chinese keys, or user-facing UI/error text).
- Preserve existing file encodings and line endings (e.g., CRLF for Windows `.bat` scripts).
- Use lowercase `snake_case` for directories, Python modules, `.bat` scripts, JSON configs, and docs (e.g., `lora_organizer/`, `model_organizer/`, `lora_organizer_zh.bat`), keeping uppercase only for standard repo/README base names (`README.md`, `README_zh.md`, `AGENTS.md`, `LICENSE`) and lowercase `kebab-case` for `.user.js` userscripts.
- When testing or refactoring `lora_organizer` / `model_organizer` / indexing logic, use temporary directories and mock data; do not modify real LoRA/model files, `lora_organizer/workspace/`, `model_organizer/workspace/`, or live catalog files unless explicitly asked.
- Keep `pairing_catalog.json` as a flat `{rel_path: {...}}` mapping mirrored byte-for-byte to `<LORA_DIR>/.pairing_catalog.json` unless a schema change is explicitly requested.
- When making functional changes to files under `tools/`, `functions/`, or `userscripts/`, bump each modified file's header version (e.g., `version:` in Python top docstrings, `// @version` in userscript metadata blocks) once per logical change/commit—using SemVer (`patch` for fixes/small tweaks, `minor` for new features/Valves, `major` for breaking changes). Skip version bumps for comment-only or formatting-only edits; if a modified file has no version header, mention it in your final report instead of inventing a new format.
- When making functional changes to JSON presets under `models/` or `prompts/`, keep filenames fixed (do not add version suffixes to filenames), bump each modified preset's SemVer `vX.Y.Z` tag in its tags array (`meta.tags` for `models/*.json`, top-level `tags` for `prompts/*.json`; once per logical change/commit, replacing any previous `v*` version tag), and update the version table in both `README.md` and `README_zh.md` inside that directory.

## Git Commit Rules (for AI Agents)

- After finishing a requested task and passing all relevant checks (`py_compile` and targeted tests), create a local `git commit` directly unless the user asks not to. Do not commit if checks fail.
- Stage **only** the files you intentionally modified for this task (`git add <file1> <file2> ...`). Avoid `git add .` or `git add -A` so unrelated WIP changes or local artifacts are not pulled in.
- Before committing, check `git status`, `git diff --cached --stat`, and review `git diff --cached` to confirm no disallowed files, secrets, or host-specific paths are staged.
- Use concise Conventional Commits (`feat`, `fix`, `refactor`, `docs`, `chore`), with one logical change per commit.
- Do **not** run `git push` unless the user explicitly asks you to push.
- In your final report, include the commit hash, `git show --stat --oneline HEAD`, and a brief reminder if changes to `tools/*.py`, `functions/*.py`, or `models/*.json` need to be manually re-synced into Open WebUI.
- In your final report, include the commit hash, `git show --stat --oneline HEAD`, any bumped version numbers, and a brief reminder if changes to `tools/*.py`, `functions/*.py`, `userscripts/`, or `models/*.json` need to be manually re-synced into Open WebUI or Tampermonkey.

## On-Demand Tasks

- **Only when** the user explicitly asks to generate or convert `WORKFLOW_PROFILES` configuration from a ComfyUI API JSON (or to troubleshoot Docker/Valves setup while generating that configuration), read `docs/workflow_profile_generator.md` and follow its protocol; do **not** load or apply that document during normal coding, config edits, or bug fixes.