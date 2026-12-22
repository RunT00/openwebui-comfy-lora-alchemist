[English](./README.md) | [Chinese](./README_zh.md)

# Open WebUI Prompt Presets

This directory contains exportable Open WebUI **Prompt** slash-command presets.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`handoff_prompt.json`](./handoff_prompt.json) | Handoff Summary (`1.0.0`) | Adds the `/handoff` slash command to compress current workflow, LoRA paths/weights/triggers, prompt, and visual state for a fresh chat. | Version tag `v1.0.0` stored in `tags`. |
| [`handoff_prompt_zh.json`](./handoff_prompt_zh.json) | 快捷交接指令 (`1.0.0`) | Simplified Chinese version adding `/handoff_zh`. | Version tag `v1.0.0` stored in `tags`. |

## Usage Tips

- Import in Open WebUI via **Workspace → Prompts → Import Prompts**.
- Keep filenames fixed so links stay stable; track changes via the `vX.Y.Z` tag in each JSON's `tags` array and the table above.

[← Back to root README](../README.md)
