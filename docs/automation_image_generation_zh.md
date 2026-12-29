[English](./automation_image_generation.md) | [简体中文](./automation_image_generation_zh.md)

### 使用 `Create with chat` 生成自动化任务

1. 点击左侧边栏的 **自动化（Automations）**，再点击 **通过对话创建（Create with chat）**。
2. 在输入框工具栏中勾选 **`ComfyUI Image Generator with LoRA Recipes`**（即 `comfyui_image_generator.py`）和 **`Image Self-Inspector`**（即 `inspect_image.py`，请确保已在插件设置中填好 `api_url` 和 `model_name`），并选择支持工具调用的模型。
3. 发送以下指令，按需替换时间规则、工作流名称、主题和质检标准：

> 创建一个定时自动化任务：
> * **触发计划**：每天凌晨 02:00 运行一次（可按需改为每小时或仅工作日），有效期设为 7 天后过期。
> * **执行流程（严格按顺序执行；首次生成后最多重试 1 次）**：
> 1. 每次任务运行开始时调用 `list_local_loras`（未指定工作流时传入 `workflow_name="default"`），并检查返回的 `mode`。若为 `indexed_catalog`，从 `other_available_loras` 中按 `base_model → category` 浏览候选项（类别可能带有 `NSFW/` 前缀）；每项已经包含 `lora_name`（真实物理相对路径）、`name`、`weight` 和 `summary`。根据 `summary` 选择 LoRA，通常无需再查详情；只有需要完整 `trigger_words` 来融入较长提示词时，才调用 `get_lora_details`。
> 2. 若为 `fallback_raw_list`，从 `other_available_directory_tree` 的原始文件夹结构中挑选候选项。生成前对每个选中的 LoRA 调用 `get_lora_details`，取得准确的 `lora_name`、`trigger_words` 和 `recommended_strength`。
> 3. 检查 `priority_workflow_loras`：把 `ACTIVE_IN_WORKFLOW` 项目的触发词纳入提示词，但不要把已启用的 LoRA 再次放入 `selected_loras`；只有确实需要启用时，才将匹配的 `DISABLED_PRESET_IN_WORKFLOW` 项目加入 `selected_loras`。生成时使用与 `list_local_loras` 相同的 `workflow_name`。
> 4. 编写详细的英文正向提示词，主题为：【填写基础提示词或主题】。`selected_loras` 中的每个 `lora_name` 都必须原样复制自 `list_local_loras` 或 `get_lora_details` 的返回值；这是 LoRA 的真实相对路径。严禁根据 `base_model`、`category`、`name` 或目录层级自行拼接路径。
> 5. 在 `indexed_catalog` 模式下，未指定 `strength` 时省略该字段，以使用索引推荐的权重；若需指定其他强度，可显式传入 `strength` 覆盖。在 `fallback_raw_list` 模式下，如果详情返回了 `recommended_strength`，将其作为该 LoRA 的 `strength` 传入；同样可按需显式覆盖。工具会根据可用元数据自动将选中 LoRA 缺失的 `trigger_words` 补入正向提示词。
> 6. 调用生图工具生成首张图片。若工具报告重复请求或达到生成上限，立即停止，不要重复相同调用。取得生成结果中的图片路径后，立即调用 `inspect_image` 并设置 `is_retry` 为 `false`。质检标准为：【填写具体标准，例如手部与肢体结构正常、光影自然、无意外裁切或明显伪影】。
> 7. 如果 `should_regenerate` 为 `false`，立即停止工具调用。如果为 `true`，读取 `prompt_suggestion`，仅针对指出的问题做一次精简修改；保持原 `seed`、`workflow_name`、LoRA 选择和各项强度不变。调用生图工具重试一次并设置 `allow_regenerate` 为 `true`；可再调用一次 `inspect_image` 并设置 `is_retry` 为 `true`，但不得生成第三张图片。
> 8. 质检通过或完成唯一一次重试后停止调用工具，输出最终图片路径、最终提示词和质检结果摘要。

4. 对话助手会生成 Automations 配置预览，包含触发周期、挂载工具、执行 Prompt 和过期时间。确认配置后保存并创建任务。

[← 返回根目录 README](../README_zh.md)