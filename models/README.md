[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Model Presets

This directory contains exportable Open WebUI **Model** presets pre-configured with system prompts, tool bindings (`image_self_inspector`, `comfyui_image_generator_with_lora_recipes`), and filter bindings (`periodic_comfyui_memory_cleanup`, `context_compression_filter`).

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`comfyui_image_assistant.json`](./comfyui_image_assistant.json) | ComfyUI Image Generation Assistant (`1.3.0`) | English assistant preset for LoRA pairing, ComfyUI generation, recipe import/export, and visual self-inspection. | Version tag `v1.3.0` stored in `meta.tags`; delegates retry cap to `inspect_image`'s `Valves.max_retries`, allows aspect-ratio adjustment on retry when framing cuts off required limbs/body parts (per `aspect_ratio_suggestion` and `resolution_policy`), re-calls `list_local_loras` whenever earlier catalog output is archived/missing, and aligns with `Valves.SEED` and `resolution_policy` (`fixed_valve`, `megapixel_with_ratio`, `megapixel`, `aspect_ratio`, `default`) from both `list_local_loras` and `read_lora_recipe`. |
| [`comfyui_image_assistant_zh.json`](./comfyui_image_assistant_zh.json) | ComfyUI生图助手 (`1.3.0`) | Simplified Chinese assistant preset matching the same workflow, tool, and filter bindings. | Version tag `v1.3.0` stored in `meta.tags`; delegates retry cap to `inspect_image`'s `Valves.max_retries`, allows aspect-ratio adjustment on retry when framing cuts off required limbs/body parts (per `aspect_ratio_suggestion` and `resolution_policy`), re-calls `list_local_loras` whenever earlier catalog output is archived/missing, and aligns with `Valves.SEED` and `resolution_policy` (`fixed_valve`, `megapixel_with_ratio`, `megapixel`, `aspect_ratio`, `default`) from both `list_local_loras` and `read_lora_recipe`. |

## Usage Tips

- Import in Open WebUI via **Workspace → Models → Import Models**.
- After importing, open the model editor, select your local **Base Model**, verify the checked tools and filters, and save.
- Keep filenames fixed so links stay stable; track changes via the `vX.Y.Z` tag in each JSON's `meta.tags` array and the table above.
