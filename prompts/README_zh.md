[English](./README.md) | [简体中文](./README_zh.md)

# Open WebUI 提示词预设（Prompts）

本目录包含可直接导入 Open WebUI 的**提示词（斜杠指令）预设** JSON。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`handoff_prompt.json`](./handoff_prompt.json) | Handoff Summary (`1.0.0`) | 添加 `/handoff` 指令，将当前工作流、LoRA 路径/权重/触发词、提示词与视觉设定压缩成新对话交接单。 | 版本标签 `v1.0.0` 写在 JSON 的 `tags` 中。 |
| [`handoff_prompt_zh.json`](./handoff_prompt_zh.json) | 快捷交接指令 (`1.0.0`) | 添加中文版 `/handoff_zh` 快捷交接指令。 | 版本标签 `v1.0.0` 写在 JSON 的 `tags` 中。 |

## 使用提示

- 在 Open WebUI 中通过 **工作空间 → 提示词 → 导入提示词** 导入。
- 文件名保持固定以免断链；版本变更通过 JSON 内 `tags` 中的 `vX.Y.Z` 标签以及本表同步记录。

[← 返回根目录 README](../README_zh.md)
