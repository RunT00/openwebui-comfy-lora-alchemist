[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Model Presets

Exportable Open WebUI **Model** presets pre-wired with system prompts, tools (`image_self_inspector`, `comfyui_image_generator_with_lora_recipes`), and filters (`periodic_comfyui_memory_cleanup`, `context_compression_filter`).

## Files

| File | Name & Version | Language | Version Tag (`meta.tags`) |
| --- | --- | --- | --- |
| [`comfyui_image_assistant.json`](./comfyui_image_assistant.json) | ComfyUI Image Generation Assistant (`1.5.0`) | English | `v1.5.0` |
| [`comfyui_image_assistant_zh.json`](./comfyui_image_assistant_zh.json) | ComfyUI生图助手 (`1.5.0`) | Simplified Chinese | `v1.5.0` |

## Usage Tips

- Import via **Workspace → Models → Import Models**, pick your local **Base Model**, verify checked tools/filters, and save.
- Both presets share the same behavior: delegate retry limits to `inspect_image` `Valves.max_retries`, allow aspect-ratio adjustments on framing-crop retries (per `aspect_ratio_suggestion` and `resolution_policy`), follow `lora_selection_policy` (`auto` / `always` / `explicit_only`) and skip trigger-word auto-injection when `verbatim=True`, re-call `list_local_loras` if earlier catalog output is archived/missing, support inspecting and editing/rerunning original ComfyUI SaveImage workflows (`inspect_comfyui_image_workflow` / `edit_and_rerun_image_workflow`), allow disabling embedded or `fixed_lora` entries via `disable_loras` / `remove_loras`, and follow `Valves.SEED` and `resolution_policy` (`fixed_valve`, `megapixel_with_ratio`, `megapixel`, `aspect_ratio`, `default`).
- Keep filenames fixed; track changes via the `vX.Y.Z` tag in `meta.tags` and the table above.

[← Back to root README](../README.md)
