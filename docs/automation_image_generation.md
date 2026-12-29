[English](./automation_image_generation.md) | [Chinese](./automation_image_generation_zh.md)

### Creating an Automation Task via `Create with chat`

1. Open **Automations** in the left sidebar and click **Create with chat**.
2. In the chat input toolbar, enable both **`ComfyUI Image Generator with LoRA Recipes`** (`comfyui_image_generator.py`) and **`Image Self-Inspector`** (`inspect_image.py`, making sure `api_url` and `model_name` are already configured in its Plugin Settings), then select a tool-capable chat model.
3. Send the following prompt, replacing the schedule, workflow name, subject, and quality criteria as needed:

> Create a scheduled automation task:
> * **Trigger Schedule**: Run once daily at 02:00 AM (adjust to hourly or weekdays only as needed) and expire after 7 days.
> * **Execution Workflow (follow strictly in order; at most 1 retry after the initial generation)**:
> 1. At the start of each run, call `list_local_loras` (pass `workflow_name="default"` unless another workflow is specified) and check the returned `mode`. If `mode` is `indexed_catalog`, browse candidates in `other_available_loras` grouped by `base_model → category` (categories may have an `NSFW/` prefix); each entry already includes `lora_name` (the exact physical relative path), `name`, `weight`, and `summary`. Select LoRAs based on `summary`—calling `get_lora_details` is usually unnecessary unless you need the full `trigger_words` to weave into a longer prompt.
> 2. If `mode` is `fallback_raw_list`, pick candidates from the raw folder structure in `other_available_directory_tree`. Before generating, call `get_lora_details` for every selected LoRA to obtain its exact `lora_name`, `trigger_words`, and `recommended_strength`.
> 3. Inspect `priority_workflow_loras`: incorporate trigger words from `ACTIVE_IN_WORKFLOW` entries into the prompt, but do **not** add already-active LoRAs to `selected_loras`; only add matching `DISABLED_PRESET_IN_WORKFLOW` entries to `selected_loras` when they are genuinely needed. Use the exact same `workflow_name` passed to `list_local_loras` when generating.
> 4. Write a detailed English positive prompt on the theme: [Insert base prompt or theme]. Every `lora_name` in `selected_loras` must be copied verbatim from `list_local_loras` or `get_lora_details`—this is the LoRA's true relative path. Never construct paths manually from `base_model`, `category`, `name`, or folder levels.
> 5. In `indexed_catalog` mode, omit `strength` unless overriding it so the index-recommended weight is used automatically; pass an explicit `strength` only when a different weight is specifically required. In `fallback_raw_list` mode, pass `recommended_strength` as `strength` if returned by `get_lora_details` (still overridable when needed). The tool automatically appends any missing `trigger_words` from available metadata into the positive prompt.
> 6. Call the image generation tool to create the first image. If the tool reports a duplicate request or generation limit, stop immediately without repeating the call. Once the image is generated, immediately call `inspect_image` with `is_retry` set to `false` using the returned image path. Quality criteria: [Insert criteria, e.g., natural hands and anatomy, coherent lighting, no unintended cropping or obvious artifacts].
> 7. If `should_regenerate` is `false`, stop calling tools immediately. If `true`, read `prompt_suggestion` and make a minimal, targeted edit addressing only the reported issues while keeping the original `seed`, `workflow_name`, LoRA selections, and strengths unchanged. Call the image generation tool once more with `allow_regenerate` set to `true`; you may call `inspect_image` one final time with `is_retry` set to `true`, but never generate a third image.
> 8. Once inspection passes or the single retry finishes, stop calling tools and output the final image path, final prompt, and inspection summary.

4. The assistant will generate an Automation configuration preview showing the trigger schedule, attached tools, execution prompt, and expiration time. Review and save to activate the task.

[← Back to root README](../README.md)