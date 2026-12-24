#!/usr/bin/env python3
"""
workflow_profile_wizard - Interactive ComfyUI API workflow to WORKFLOW_PROFILES wizard
Author: RunT00
Repository: https://github.com/RunT00/openwebui-comfy-lora-alchemist
License: MIT

Stdlib-only helper that scans an exported ComfyUI API workflow JSON, traces
upstream prompt and base-model links, optionally scans a local LoRA directory
(and .pairing_catalog.json), and writes a ready-to-paste
'=== start ===' / '=== end ===' block for Open WebUI Tool Valves.
"""

import argparse
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SKIP_DIR_NAMES = {".git", "__pycache__", "workspace", "node_modules", "recipes"}

SKIP_PROMPT_TRACE_CLASSES = {
    "CheckpointLoaderSimple",
    "CheckpointLoader",
    "UNETLoader",
    "UnetLoaderGGUF",
    "CLIPLoader",
    "DualCLIPLoader",
    "TripleCLIPLoader",
    "QuadrupleCLIPLoader",
    "VAELoader",
    "LoraLoader",
    "LoraLoaderModelOnly",
}

TEXT_EN = {
    "banner": "ComfyUI WORKFLOW_PROFILES Wizard (Zero-JSON Block Generator)",
    "back_tip": "Tip: Type 'b' or 'back' at any step to return to the previous prompt (keeping your previous input as default).",
    "at_first_step": "Already at the first step.",
    "going_back": "<- Returned to previous step.",
    "ask_wf_json": "Paste or drag your ComfyUI API workflow JSON path: ",
    "ask_wf_json_default": "Paste or drag your ComfyUI API workflow JSON path [{default}]: ",
    "err_file_missing": "[Error] File not found: {path}",
    "err_bad_json": "[Error] Failed to parse JSON: {err}",
    "err_not_api": (
        "[Error] This looks like a UI/canvas workflow JSON (contains 'nodes'/'links'), "
        "NOT an API-format workflow.\n"
        "In ComfyUI, turn on Dev Mode and use 'Export (API)' (right-click canvas -> Export (API))."
    ),
    "err_empty_wf": "[Error] Workflow JSON does not contain any valid ComfyUI API nodes.",
    "ask_profile_name": "Profile name [{default}]: ",
    "ask_desc": "Short description [{default}]: ",
    "default_desc": "Default text-to-image workflow",
    "ask_container_path": "Container workflow_path inside Open WebUI [{default}]: ",
    "hint_container_path": (
        "\n--- Open WebUI workflow_path ---\n"
        "  This is the path seen by Open WebUI (NOT your local Windows path).\n"
        "  - Docker default mount: /workflows/<filename.json> (or /workflows/<subfolder>/<filename.json>).\n"
        "  - Host (non-Docker) Open WebUI: enter the full path readable by Open WebUI.\n"
        "  - If the workflow is already inside /workflows, just press Enter; type 'b' to go back."
    ),
    "ask_lora_dir": "Local ComfyUI models/loras folder (optional; Enter to skip, or drag folder): ",
    "ask_lora_dir_default": "Local ComfyUI models/loras folder (Enter to keep [{default}], or drag folder): ",
    "warn_lora_dir_missing": "[Warning] LoRA folder not found, skipping directory scan: {path}",
    "info_lora_scan": "Found {folders} subfolder(s) and {bases} indexed base_model name(s).",
    "hdr_pos": "\n--- Positive Prompt Node(s) ---",
    "hdr_neg": "\n--- Negative Prompt Node(s) (optional) ---",
    "hdr_latent": "\n--- Empty Latent Node(s) (optional) ---",
    "hint_latent": "  (Comma-separated for multiple, e.g. '1, 2'; or pin fixed WxH per node like '516:832x1216, 801:1024x1024')",
    "hdr_output": "\n--- Output Image Node(s) ---",
    "hdr_sampler": "\n--- KSampler Node(s) ---",
    "hdr_lora": "\n--- LoRA Loader Node(s) ---",
    "hdr_load_image": "\n--- Reference LoadImage Node (optional; blank for txt2img) ---",
    "hdr_loaders": "\n--- Optional Model Weight Overrides (usually leave off) ---",
    "hint_loaders": (
        "  - N (default): Use whatever model / CLIP / VAE is already saved in your workflow JSON (remove the '#' comment on those lines later if you want to swap models).\n"
        "  - y: Write active load_model / load_clip / load_vae lines so Open WebUI overrides those weights from Valves."
    ),
    "none_detected": "  (None auto-detected)",
    "pick_multi_hint": "Enter number(s) separated by commas, '0' for none, or manual '<id>:<key>' [{default}]: ",
    "pick_single_hint": "Enter number, '0' for none, or manual node ID [{default}]: ",
    "pick_stage_alias": "  Stage alias for KSampler #{nid} ({cls}) [{default}]: ",
    "pick_stage_desc": "  Optional note for #{nid} (Enter to skip, 'b' back): ",
    "pick_stage_desc_default": "  Optional note for #{nid} (Enter to keep [{default}], 'b' back): ",
    "lora_node_info": "\n  LoRA Node #{nid} ({cls})",
    "lora_upstream": "    Upstream base model: {model}",
    "lora_existing": "    Existing lora_name folder: {folder}",
    "lora_opt_skip": "Skip this LoRA node",
    "lora_opt_wild": "Type '*' to match ALL LoRAs (only if every LoRA in LORA_DIR shares this base model)",
    "lora_opt_base_tag": " [base_model]",
    "lora_opt_folder_tag": " [folder]",
    "lora_opt_both_tag": " [folder + base_model]",
    "lora_opt_subfolder_tag": " [subfolder]",
    "lora_opt_current_tag": " [current folder]",
    "lora_opt_has_sub_tag": " [+]",
    "lora_opt_existing_tag": " [current in workflow]",
    "lora_opt_matched_tag": " [recommended: matches upstream]",
    "lora_cur_dir": "    Current folder: {path}",
    "lora_hint_enter_sub": "  [s <num>] Open next level for a folder marked [+]",
    "lora_hint_go_up": "  [u] Go up one folder level",
    "ask_lora_choice": "  Enter number(s) (comma-separated), 's <num>' open subfolder, 'u' up, manual prefix (e.g. Flux/), '*' all, or 0 skip [{default}]: ",
    "err_lora_no_sub": "  [Info] Item #{num} ({key}) has no subfolders to open.",
    "err_lora_need_sub_num": "  [Info] Specify which folder to open, e.g. 's 1'.",
    "err_lora_at_root": "  [Info] Already at the root LoRA folder.",
    "err_lora_bad_num": "  [Invalid] Number '{num}' is out of range (valid: 1-{max_num}, or 0 to skip).",
    "confirm_lora_wild": "  [Confirm] '*' routes ALL LoRAs to node #{nid}, even wrong base models. Are you sure? [y/N]: ",
    "confirm_lora_unknown": "  [Confirm] '{key}' was not found in scanned folders/base_models. Keep it anyway? [y/N]: ",
    "ask_lora_desc": "  Optional note (e.g. high-noise/low-noise; Enter to skip, 'b' back): ",
    "ask_lora_desc_default": "  Optional note (Enter to keep [{default}], 'b' back): ",
    "ask_include_loaders": "Enable model weight overrides in Valves? [{default}] ('b' to go back): ",
    "done_hdr": "\n================ Generated Profile Block ================",
    "done_ftr": "=========================================================",
    "ask_save_confirm": "Save this block to file? [Y/n] ('b' to go back and edit): ",
    "saved_to": "Saved to: {path}",
    "copied_ok": "Copied to clipboard! Paste it directly into Open WebUI -> Tools -> comfyui_image_generator -> Valves -> WORKFLOW_PROFILES.",
    "ask_copy": "Copy this block to clipboard? [Y/n]: ",
    "copy_skipped": "Clipboard copy skipped or unavailable on this system.",
    "ask_another": "\nGenerate another workflow profile? [y/N]: ",
}

TEXT_ZH = {
    "banner": "ComfyUI WORKFLOW_PROFILES 可视化向导（零 JSON 填空块生成器）",
    "back_tip": "提示：任意步骤输入 'b' 或 'back' 可回退到上一步（原填内容会保留为默认值）。",
    "at_first_step": "已经是第一步，无法继续回退。",
    "going_back": "<- 已回退到上一步。",
    "ask_wf_json": "请拖入或粘贴 ComfyUI 导出的 API 格式工作流 .json 路径: ",
    "ask_wf_json_default": "请拖入或粘贴 ComfyUI 导出的 API 格式工作流 .json 路径 [{default}]: ",
    "err_file_missing": "[错误] 找不到文件: {path}",
    "err_bad_json": "[错误] JSON 解析失败: {err}",
    "err_not_api": (
        "[错误] 这看起来是普通画布工作流 JSON（包含 'nodes'/'links'），不是 API 格式！\n"
        "请在 ComfyUI 设置中开启 Dev Mode，然后在画布右键选择 'Export (API)' 重新导出。"
    ),
    "err_empty_wf": "[错误] 该 JSON 中未检测到有效的 ComfyUI API 节点。",
    "ask_profile_name": "请输入配置档名称 [{default}]: ",
    "ask_desc": "请输入简短描述 [{default}]: ",
    "default_desc": "默认文生图工作流",
    "ask_container_path": "请输入 Open WebUI 容器内的 workflow_path [{default}]: ",
    "hint_container_path": (
        "\n--- Open WebUI 工作流路径（workflow_path）---\n"
        "  注意：这里填的是 Open WebUI 进程/容器内看到的路径，不是你的 Windows 本机路径。\n"
        "  - Docker 默认挂载（/workflows）：格式为 /workflows/文件名.json（子目录则写 /workflows/子目录/文件名.json）。\n"
        "  - 非 Docker 本机部署：填写 Open WebUI 实际能读取到的完整路径。\n"
        "  - 如果工作流已放在 /workflows 内，直接回车即可；输入 'b' 可回退。"
    ),
    "ask_lora_dir": "请输入本地 ComfyUI models/loras 文件夹路径（选填，直接回车跳过）: ",
    "ask_lora_dir_default": "请输入本地 ComfyUI models/loras 文件夹路径（回车保留 [{default}]，或拖入新目录）: ",
    "warn_lora_dir_missing": "[提示] 找不到该 LoRA 文件夹，已跳过目录扫描: {path}",
    "info_lora_scan": "已扫描到 {folders} 个子文件夹，{bases} 个索引 base_model 名称。",
    "hdr_pos": "\n--- 正向提示词节点 ---",
    "hdr_neg": "\n--- 负面提示词节点（选填） ---",
    "hdr_latent": "\n--- 空白潜空间 Latent 节点（选填，支持多选） ---",
    "hint_latent": "  （多个用逗号分隔，如 '1, 2'；也可按节点固定宽高，如 '516:832x1216, 801:1024x1024'）",
    "hdr_output": "\n--- 输出图像节点 ---",
    "hdr_sampler": "\n--- 采样器 KSampler 节点 ---",
    "hdr_lora": "\n--- LoRA 加载节点（防选错底模关键步骤） ---",
    "hdr_load_image": "\n--- 参考图 LoadImage 节点（文生图留空） ---",
    "hdr_loaders": "\n--- 可选模型权重路径覆盖（一般选 N 即可）---",
    "hint_loaders": (
        "  - 选 N（默认）：直接沿用你 ComfyUI 工作流 JSON 里已经选好的底模 / CLIP / VAE（如果以后想换底模就删掉配置行里的 '#' 注释）。\n"
        "  - 选 y：启用 load_model / load_clip / load_vae 覆盖项，以后每次生图都会强行用 Open WebUI 配置里的路径替换工作流模型。"
    ),
    "none_detected": "  （未自动检测到候选节点）",
    "pick_multi_hint": "输入编号（逗号分隔）、0 表示不选，或直接填 '<id>:<key>' [{default}]: ",
    "pick_single_hint": "输入编号、0 表示不选，或直接填节点 ID [{default}]: ",
    "pick_stage_alias": "  采样器 #{nid} ({cls}) 的阶段外号 [{default}]: ",
    "pick_stage_desc": "  #{nid} 的可选备注（直接回车跳过，'b' 回退）: ",
    "pick_stage_desc_default": "  #{nid} 的可选备注（回车保留 [{default}]，'b' 回退）: ",
    "lora_node_info": "\n  LoRA 节点 #{nid} ({cls})",
    "lora_upstream": "    上游连接的底模文件: {model}",
    "lora_existing": "    工作流里当前 LoRA 所在子目录: {folder}",
    "lora_opt_skip": "跳过此 LoRA 节点",
    "lora_opt_wild": "输入 '*' 表示匹配全部 LoRA（仅当 LORA_DIR 下所有 LoRA 都是同一底模时才用）",
    "lora_opt_base_tag": " [索引底模名]",
    "lora_opt_folder_tag": " [顶层目录]",
    "lora_opt_both_tag": " [目录 + 索引底模]",
    "lora_opt_subfolder_tag": " [子目录]",
    "lora_opt_current_tag": " [当前目录]",
    "lora_opt_has_sub_tag": " [含子目录]",
    "lora_opt_existing_tag": " [当前工作流目录]",
    "lora_opt_matched_tag": " [推荐：匹配上游底模]",
    "lora_cur_dir": "    当前目录: {path}",
    "lora_hint_enter_sub": "  [s 编号] 仅展开该目录的下一层（如 s 1，限带 [含子目录] 的项）",
    "lora_hint_go_up": "  [u] 返回上一层目录",
    "ask_lora_choice": "  输入编号（逗号分隔多选）、's 编号' 进下一层、'u' 回上一层、手填前缀（如 Flux/）、'*' 全部，或 0 跳过 [{default}]: ",
    "err_lora_no_sub": "  [提示] 编号 #{num}（{key}）下没有更深一层子目录。",
    "err_lora_need_sub_num": "  [提示] 请指定要展开的目录编号，例如 's 1'。",
    "err_lora_at_root": "  [提示] 已经在 LoRA 根目录，无法再往上返回。",
    "err_lora_bad_num": "  [无效编号] '{num}' 超出范围（可选 1-{max_num}，或 0 跳过）。",
    "confirm_lora_wild": "  [二次确认] '*' 会把所有底模的 LoRA 都路由到节点 #{nid}，确定继续？[y/N]: ",
    "confirm_lora_unknown": "  [二次确认] 未在扫描结果中找到 '{key}'（可能是拼写错误），确定使用？[y/N]: ",
    "ask_lora_desc": "  可选备注（例如 高噪/低噪；直接回车跳过，'b' 回退）: ",
    "ask_lora_desc_default": "  可选备注（回车保留 [{default}]，'b' 回退）: ",
    "ask_include_loaders": "是否启用模型权重路径覆盖？[{default}]（输入 'b' 回退）: ",
    "done_hdr": "\n================ 已生成配置块 ================",
    "done_ftr": "==============================================",
    "ask_save_confirm": "是否确认保存此配置块？[Y/n]（输入 'b' 可回退修改）: ",
    "saved_to": "已保存到: {path}",
    "copied_ok": "已复制到剪贴板！请直接粘贴进 Open WebUI -> 工具 -> comfyui_image_generator -> 设置 -> WORKFLOW_PROFILES。",
    "ask_copy": "是否复制到剪贴板？[Y/n]: ",
    "copy_skipped": "已跳过复制（或当前环境不支持剪贴板）。",
    "ask_another": "\n是否继续生成另一个工作流配置？[y/N]: ",
}


def strip_wrapping_quotes(val: str) -> str:
    text = str(val or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        return text[1:-1].strip()
    return text


def sanitize_profile_name(name: str) -> str:
    cleaned = re.sub(r"[\[\]{}:\"',]+", "_", name.strip()).strip()
    return cleaned or "default"


def infer_container_workflow_path(wf_path: Path) -> str:
    """
    Infer the Open WebUI container `workflow_path` (prefixed with '/workflows/')
    from a local workflow JSON path.
    - Prefer paths under ComfyUI's `.../user/<profile>/workflows/...` (preserving subfolders).
    - Otherwise check for a parent `.../workflows/...` folder.
    - Fall back to `/workflows/<filename>`.
    """
    try:
        parts = wf_path.resolve().parts
    except Exception:
        parts = wf_path.parts
    if len(parts) >= 2:
        dir_parts_lower = [p.lower() for p in parts[:-1]]
        # 1. Match last `user/<profile>/workflows` (standard ComfyUI user workflows layout).
        for idx in range(len(dir_parts_lower) - 1, 1, -1):
            if dir_parts_lower[idx] == "workflows" and dir_parts_lower[idx - 2] == "user":
                rel_posix = "/".join(parts[idx + 1 :])
                return f"/workflows/{rel_posix}"
        # 2. Match last `workflows` parent directory.
        for idx in range(len(dir_parts_lower) - 1, -1, -1):
            if dir_parts_lower[idx] == "workflows":
                rel_posix = "/".join(parts[idx + 1 :])
                return f"/workflows/{rel_posix}"
    return f"/workflows/{wf_path.name}"


def is_api_workflow(data: Any) -> bool:
    if not isinstance(data, dict) or not data:
        return False
    if isinstance(data.get("nodes"), list) and isinstance(data.get("links"), list):
        return False
    valid_nodes = sum(
        1
        for v in data.values()
        if isinstance(v, dict) and isinstance(v.get("class_type"), str) and isinstance(v.get("inputs"), dict)
    )
    return valid_nodes > 0


def _pick_prompt_input_key(inputs: Dict[str, Any]) -> str:
    for key in ("text", "prompt", "text_a", "string", "text_g", "text_l", "positive", "negative"):
        if key in inputs and isinstance(inputs[key], str):
            return key
    for key, val in inputs.items():
        if isinstance(val, str) and key not in ("lora_name", "unet_name", "ckpt_name", "vae_name", "image"):
            return key
    return "text"


def _trace_upstream_text_nodes(
    workflow: Dict[str, Any], start_ref: Any, max_depth: int = 6
) -> List[Tuple[str, str, str]]:
    results: List[Tuple[str, str, str]] = []
    visited = set()
    queue: List[Tuple[Any, int]] = [(start_ref, 0)]
    while queue:
        ref, depth = queue.pop(0)
        if depth > max_depth or not (isinstance(ref, list) and len(ref) >= 1):
            continue
        nid = str(ref[0]).strip()
        if not nid or nid in visited:
            continue
        visited.add(nid)
        node = workflow.get(nid)
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type") or "").strip()
        inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        if cls in SKIP_PROMPT_TRACE_CLASSES:
            continue
        cls_low = cls.lower()
        has_text = any(
            k in inputs and isinstance(inputs[k], str)
            for k in ("text", "prompt", "text_a", "text_b", "string", "text_g", "text_l")
        )
        if has_text or "textencode" in cls_low or "string" in cls_low:
            key = _pick_prompt_input_key(inputs)
            if key in inputs and isinstance(inputs[key], str):
                results.append((nid, cls, key))
                continue
        for v in inputs.values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)):
                queue.append((v, depth + 1))
    return results


def _trace_upstream_base_model(
    workflow: Dict[str, Any], start_node_id: str, max_depth: int = 8
) -> str:
    visited = set()
    queue: List[Tuple[str, int]] = [(str(start_node_id), 0)]
    model_keys = ("unet_name", "ckpt_name", "model_name", "diffusion_model")
    while queue:
        nid, depth = queue.pop(0)
        if depth > max_depth or nid in visited:
            continue
        visited.add(nid)
        node = workflow.get(nid)
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        if nid != str(start_node_id):
            for mk in model_keys:
                val = inputs.get(mk)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        for lk in ("model", "unet", "clip"):
            ref = inputs.get(lk)
            if isinstance(ref, list) and len(ref) >= 1:
                queue.append((str(ref[0]), depth + 1))
    return ""


def scan_workflow(workflow: Dict[str, Any]) -> Dict[str, Any]:
    samplers: List[Dict[str, str]] = []
    loras: List[Dict[str, str]] = []
    latents: List[Dict[str, str]] = []
    outputs: List[Dict[str, str]] = []
    load_images: List[Dict[str, str]] = []
    pos_candidates: List[Tuple[str, str, str]] = []
    neg_candidates: List[Tuple[str, str, str]] = []
    other_prompts: List[Tuple[str, str, str]] = []
    model_loaders: List[Dict[str, Any]] = []
    clip_loaders: List[Dict[str, Any]] = []
    vae_loaders: List[Dict[str, Any]] = []

    def _sort_key(nid: str) -> Tuple[int, Any]:
        return (0, int(nid)) if str(nid).isdigit() else (1, str(nid))

    for nid in sorted(workflow.keys(), key=_sort_key):
        node = workflow.get(nid)
        if not isinstance(node, dict):
            continue
        cls_type = str(node.get("class_type") or "").strip()
        cls_low = cls_type.lower()
        inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}

        if cls_type in ("KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced") or (
            ("steps" in inputs and ("cfg" in inputs or "denoise" in inputs)) or ("noise_seed" in inputs)
        ):
            samplers.append({"node_id": str(nid), "class_type": cls_type})
            if "positive" in inputs:
                pos_candidates.extend(_trace_upstream_text_nodes(workflow, inputs["positive"]))
            if "negative" in inputs:
                neg_candidates.extend(_trace_upstream_text_nodes(workflow, inputs["negative"]))

        if cls_type in ("LoraLoader", "LoraLoaderModelOnly", "Power Lora Loader (rgthree)") or (
            "lora_name" in inputs or "lora_1" in inputs
        ):
            raw_lora = inputs.get("lora_name")
            lora_folder = ""
            if isinstance(raw_lora, str) and raw_lora.strip():
                norm_l = raw_lora.replace("\\", "/").strip("/")
                if "/" in norm_l:
                    lora_folder = norm_l.rsplit("/", 1)[0] + "/"
            loras.append(
                {
                    "node_id": str(nid),
                    "class_type": cls_type,
                    "lora_folder": lora_folder,
                    "upstream_model": _trace_upstream_base_model(workflow, str(nid)),
                }
            )

        if (
            cls_type in (
                "EmptyLatentImage",
                "EmptySD3LatentImage",
                "FluxEmptyLatent",
                "EmptyFlux2LatentImage",
                "EmptyHunyuanLatentVideo",
                "EmptyMochiLatentVideo",
                "EmptyLTXVLatentVideo",
                "EmptyWanLatentVideo",
            )
            or ("empty" in cls_low and "latent" in cls_low)
        ) and ("width" in inputs and "height" in inputs):
            latents.append({"node_id": str(nid), "class_type": cls_type})

        if cls_type in (
            "SaveImage",
            "PreviewImage",
            "VHS_VideoCombine",
            "SaveAnimatedWEBP",
            "SaveAnimatedPNG",
            "SaveImageWebsocket",
        ):
            outputs.append({"node_id": str(nid), "class_type": cls_type})

        if cls_type in ("LoadImage", "LoadImageMask") or ("loadimage" in cls_low and "image" in inputs):
            load_images.append({"node_id": str(nid), "class_type": cls_type})

        if cls_type in ("UNETLoader", "UnetLoaderGGUF", "CheckpointLoaderSimple", "CheckpointLoader", "ModelLoader"):
            for mk in ("unet_name", "ckpt_name", "model_name", "diffusion_model"):
                if isinstance(inputs.get(mk), str) and inputs[mk].strip():
                    model_loaders.append(
                        {"node_id": str(nid), "class_type": cls_type, "value": inputs[mk].strip()}
                    )
                    break

        if cls_type in (
            "CLIPLoader",
            "DualCLIPLoader",
            "TripleCLIPLoader",
            "QuadrupleCLIPLoader",
            "CLIPLoaderGGUF",
            "DualCLIPLoaderGGUF",
        ):
            cvals = [
                inputs[ck].strip()
                for ck in ("clip_name", "clip_name1", "clip_name2", "clip_name3", "clip_name4")
                if isinstance(inputs.get(ck), str) and inputs[ck].strip()
            ]
            if cvals:
                clip_loaders.append({"node_id": str(nid), "class_type": cls_type, "values": cvals})

        if cls_type == "VAELoader" and isinstance(inputs.get("vae_name"), str) and inputs["vae_name"].strip():
            vae_loaders.append({"node_id": str(nid), "class_type": cls_type, "value": inputs["vae_name"].strip()})

        if "textencode" in cls_low or "primitivestring" in cls_low or cls_type in ("StringLiteral", "CR Text"):
            key = _pick_prompt_input_key(inputs)
            if key in inputs and isinstance(inputs[key], str):
                other_prompts.append((str(nid), cls_type, key))

    def _dedup(items: List[Tuple[str, str, str]]) -> List[Tuple[str, str, str]]:
        seen = set()
        out = []
        for it in items:
            if it[0] not in seen:
                seen.add(it[0])
                out.append(it)
        return out

    pos_dedup = _dedup(pos_candidates)
    neg_dedup = [it for it in _dedup(neg_candidates) if it[0] not in {p[0] for p in pos_dedup}]
    other_dedup = [it for it in _dedup(other_prompts) if it[0] not in {p[0] for p in pos_dedup + neg_dedup}]
    if not pos_dedup and other_dedup:
        pos_dedup = [other_dedup[0]]
        other_dedup = other_dedup[1:]

    return {
        "samplers": samplers,
        "loras": loras,
        "latents": latents,
        "outputs": outputs,
        "load_images": load_images,
        "positive": pos_dedup,
        "negative": neg_dedup,
        "other_prompts": other_dedup,
        "load_model": model_loaders,
        "load_clip": clip_loaders,
        "load_vae": vae_loaders,
    }


def scan_lora_directory(lora_dir: Path, max_depth: Optional[int] = None) -> Tuple[List[str], List[str]]:
    """Return (relative_subfolders_with_slash, indexed_base_model_names)."""
    folders: List[str] = []
    base_models = set()

    if not lora_dir.is_dir():
        return ([], [])

    for root, dirs, _files in os.walk(lora_dir):
        rel = Path(root).relative_to(lora_dir)
        depth = len(rel.parts)
        dirs[:] = sorted(
            d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIR_NAMES
        )
        if depth >= 1:
            folders.append(rel.as_posix().rstrip("/") + "/")
        if max_depth is not None and depth >= max_depth:
            dirs[:] = []

    for cat_name in (".pairing_catalog.json", "pairing_catalog.json"):
        cat_path = lora_dir / cat_name
        if cat_path.is_file():
            try:
                data = json.loads(cat_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for entry in data.values():
                        if not isinstance(entry, dict):
                            continue
                        card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
                        bm = str(card.get("base_model") or entry.get("base_model") or "").strip()
                        if bm and bm.lower() != "unknown":
                            base_models.add(bm)
            except Exception:
                pass
            break

    return (sorted(set(folders), key=str.lower), sorted(base_models, key=str.lower))


def build_profile_block(
    profile_name: str,
    desc: str,
    workflow_path: str,
    positive_entries: List[str],
    negative_entries: List[str],
    latent_id: str,
    output_ids: List[str],
    sampler_entries: List[Tuple[str, str, str]],
    lora_entries: List[Tuple[str, str, str]],
    load_image_ids: List[str],
    load_model: List[Dict[str, Any]],
    load_clip: List[Dict[str, Any]],
    load_vae: List[Dict[str, Any]],
    include_loaders: bool = False,
) -> str:
    """Render a clean === start === / === end === profile block."""
    lines: List[str] = [
        "=== start ===",
        f"[{profile_name}]",
        "",
        f"desc = {desc}",
        "",
        f"workflow_path = {workflow_path}",
        "",
        f"positive_node_id_and_key = {', '.join(positive_entries)}",
        "",
        f"negative_node_id_and_key = {', '.join(negative_entries)}",
        "",
        f"latent_node_id = {latent_id}",
        "",
        f"output_node_whitelist = {', '.join(output_ids)}",
        "",
    ]

    if sampler_entries:
        for alias, nid, sdesc in sampler_entries:
            suffix = f" | {sdesc}" if sdesc else ""
            lines.append(f"ksampler = {alias}:{nid}{suffix}")
    else:
        lines.append("ksampler =")
    lines.append("")

    if lora_entries:
        for route_key, nid, ldesc in lora_entries:
            suffix = f" | {ldesc}" if ldesc else ""
            lines.append(f"lora = {route_key}:{nid}{suffix}")
    else:
        lines.append("lora =")
    lines.append("")

    lines.append(f"load_image_node_id = {', '.join(load_image_ids)}")
    lines.append("")

    prefix = "" if include_loaders else "# "
    if load_model:
        for m in load_model:
            lines.append(f"{prefix}load_model = {m['node_id']}:{m['value']}")
    else:
        lines.append("# load_model =")
    if load_clip:
        for cl in load_clip:
            lines.append(f"{prefix}load_clip = {cl['node_id']}:{' | '.join(cl['values'])}")
    else:
        lines.append("# load_clip =")
    if load_vae:
        for v in load_vae:
            lines.append(f"{prefix}load_vae = {v['node_id']}:{v['value']}")
    else:
        lines.append("# load_vae =")

    lines.append("=== end ===")
    return "\n".join(lines)


def _win32_set_clipboard_text(text: str) -> bool:
    """Copy Unicode text directly via Win32 Clipboard API (no console window flash)."""
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    data = (str(text) + "\x00").encode("utf-16-le")
    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        import time
        time.sleep(0.02)
    if not opened:
        return False

    handle = None
    try:
        if not user32.EmptyClipboard():
            return False
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            return False
        handle = None  # Clipboard owns memory after SetClipboardData succeeds.
        return True
    finally:
        if handle:
            kernel32.GlobalFree(handle)
        user32.CloseClipboard()


def _copy_to_clipboard(text: str) -> bool:
    if sys.platform == "win32":
        try:
            if _win32_set_clipboard_text(text):
                return True
        except Exception:
            pass
        try:
            subprocess.run(
                ["clip"],
                input=text.encode("utf-16le"),
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return True
        except Exception:
            return False
    for cmd in (["pbcopy"], ["xclip", "-selection", "clipboard"]):
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), check=True)
            return True
        except Exception:
            continue
    return False


BACK_COMMANDS = {"b", "back"}


class _GoBack(Exception):
    """Raised when the user requests to return to the previous wizard prompt."""


def _ask(prompt: str, allow_back: bool = True) -> str:
    raw = input(prompt)
    if allow_back and raw.strip().lower() in BACK_COMMANDS:
        raise _GoBack()
    return raw


def _split_csv(raw: str) -> List[str]:
    """Split a comma-separated input string, accepting both English ',' and Chinese '，'."""
    return [tok.strip() for tok in str(raw or "").replace("，", ",").split(",") if tok.strip()]


def _prompt_multi_choice(
    prompt_candidates: List[Tuple[str, str, str]],
    msg: Dict[str, str],
    default_indices: List[int],
    prev_entries: Optional[List[str]] = None,
) -> List[str]:
    if not prompt_candidates:
        print(msg["none_detected"])
        default_str = ", ".join(prev_entries) if prev_entries else "0"
        raw = _ask(msg["pick_multi_hint"].format(default=default_str)).strip()
        if not raw:
            return list(prev_entries) if prev_entries is not None else []
        if raw == "0":
            return []
        return _split_csv(raw)

    for idx, (nid, cls, key) in enumerate(prompt_candidates, start=1):
        print(f"  [{idx}] #{nid} ({cls}.{key})")
    if prev_entries is not None:
        default_str = ", ".join(prev_entries) if prev_entries else "0"
    else:
        default_str = ",".join(str(i) for i in default_indices) if default_indices else "0"
    raw = _ask(msg["pick_multi_hint"].format(default=default_str)).strip()
    if not raw:
        if prev_entries is not None:
            return list(prev_entries)
        chosen = default_indices
        return [f"{prompt_candidates[i - 1][0]}.{prompt_candidates[i - 1][2]}" for i in chosen]
    if raw == "0":
        return []
    out: List[str] = []
    for tok in _split_csv(raw):
        if tok.isdigit() and 1 <= int(tok) <= len(prompt_candidates):
            nid, _, key = prompt_candidates[int(tok) - 1]
            out.append(f"{nid}:{key}")
        else:
            out.append(tok)
    return out


def _prompt_node_choice(
    items: List[Dict[str, str]],
    msg: Dict[str, str],
    multi: bool = False,
    default_first: bool = True,
    prev_ids: Optional[List[str]] = None,
) -> List[str]:
    if not items:
        print(msg["none_detected"])
        hint_key = "pick_multi_hint" if multi else "pick_single_hint"
        default_str = (", ".join(prev_ids) if prev_ids else "0") if prev_ids is not None else "0"
        raw = _ask(msg[hint_key].format(default=default_str)).strip()
        if not raw:
            return list(prev_ids) if prev_ids is not None else []
        if raw == "0":
            return []
        return _split_csv(raw) if multi else [raw]

    for idx, it in enumerate(items, start=1):
        print(f"  [{idx}] #{it['node_id']} ({it['class_type']})")
    if prev_ids is not None:
        default_str = ", ".join(prev_ids) if prev_ids else "0"
    else:
        default_str = "1" if default_first else "0"
    hint_key = "pick_multi_hint" if multi else "pick_single_hint"
    raw = _ask(msg[hint_key].format(default=default_str)).strip()
    if not raw:
        if prev_ids is not None:
            return list(prev_ids)
        return [items[0]["node_id"]] if default_first else []
    if raw == "0":
        return []
    if multi:
        out = []
        for tok in _split_csv(raw):
            if tok.isdigit() and 1 <= int(tok) <= len(items):
                out.append(items[int(tok) - 1]["node_id"])
            else:
                out.append(tok)
        return out
    if raw.isdigit() and 1 <= int(raw) <= len(items):
        return [items[int(raw) - 1]["node_id"]]
    return [raw]


def _norm_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _upstream_matches_route(upstream_model: str, route_key: str) -> bool:
    if not upstream_model or not route_key or route_key == "*":
        return False
    norm_route = _norm_token(route_key)
    if not norm_route or len(norm_route) < 2:
        return False
    up_norm_path = upstream_model.replace("\\", "/")
    up_folder = up_norm_path.rsplit("/", 1)[0] if "/" in up_norm_path else ""
    if up_folder:
        for seg in up_folder.split("/"):
            if _norm_token(seg) == norm_route:
                return True
    up_stem = Path(up_norm_path).stem
    return norm_route in _norm_token(up_stem)


def _pick_lora_routes(
    item: Dict[str, str],
    folders: List[str],
    base_models: List[str],
    msg: Dict[str, str],
    prev_entries: Optional[List[Tuple[str, str, str]]] = None,
    has_prev: bool = False,
) -> List[Tuple[str, str, str]]:
    def _norm_key(k: str) -> str:
        return str(k or "").replace("\\", "/").strip("/").lower()

    def _parent_dir(folder_key: str) -> str:
        cleaned = str(folder_key or "").replace("\\", "/").strip("/")
        if "/" not in cleaned:
            return ""
        return cleaned.rsplit("/", 1)[0] + "/"

    norm_folders = sorted(
        {str(f).replace("\\", "/").strip("/") + "/" for f in folders if str(f).strip("/")},
        key=str.lower,
    )
    folder_depth_map = {f: f.rstrip("/").count("/") for f in norm_folders}
    known_lower = {f.lower() for f in norm_folders} | {bm.lower() for bm in base_models}
    if item["lora_folder"]:
        known_lower.add(item["lora_folder"].lower())

    def _direct_children(parent: str) -> List[str]:
        if not parent:
            return [f for f in norm_folders if folder_depth_map[f] == 0]
        p_norm = parent.replace("\\", "/").strip("/") + "/"
        p_depth = p_norm.rstrip("/").count("/")
        p_low = p_norm.lower()
        return [
            f
            for f in norm_folders
            if folder_depth_map[f] == p_depth + 1 and f.lower().startswith(p_low)
        ]

    def _has_children(folder_key: str) -> bool:
        return bool(_direct_children(folder_key))

    prev_keys = [e[0] for e in (prev_entries or []) if e]
    prev_desc = prev_entries[0][2] if prev_entries else ""

    # Start inside the parent directory of the previously selected nested folder when stepping back.
    current_dir = ""
    if prev_keys:
        first_pk = prev_keys[0]
        if first_pk != "*" and "/" in first_pk.strip("/"):
            cand_parent = _parent_dir(first_pk)
            if cand_parent.lower() in {f.lower() for f in norm_folders}:
                current_dir = cand_parent

    base_models_norm = {_norm_key(bm) for bm in base_models}

    def _build_options() -> Tuple[List[Tuple[str, str, bool]], bool]:
        """Return ([(route_key, display_label, can_expand)], has_upstream_match)."""
        if current_dir:
            opts: List[Tuple[str, str, bool]] = [
                (current_dir, current_dir + msg["lora_opt_current_tag"], False)
            ]
            for child in _direct_children(current_dir):
                can_exp = _has_children(child)
                tag = msg["lora_opt_subfolder_tag"] + (msg["lora_opt_has_sub_tag"] if can_exp else "")
                opts.append((child, child + tag, can_exp))
            return opts, False

        raw_opts: List[Tuple[str, str, bool, bool]] = []
        seen: Dict[str, int] = {}
        if item["lora_folder"]:
            nk = _norm_key(item["lora_folder"])
            can_exp = _has_children(item["lora_folder"])
            tag = msg["lora_opt_existing_tag"] + (msg["lora_opt_has_sub_tag"] if can_exp else "")
            raw_opts.append((item["lora_folder"], item["lora_folder"] + tag, can_exp, True))
            seen[nk] = len(raw_opts) - 1
        for f in _direct_children(""):
            nk = _norm_key(f)
            if nk not in seen:
                is_match = _upstream_matches_route(item["upstream_model"], f)
                can_exp = _has_children(f)
                base_tag = (
                    msg["lora_opt_both_tag"] if nk in base_models_norm else msg["lora_opt_folder_tag"]
                )
                tag = (
                    base_tag
                    + (msg["lora_opt_matched_tag"] if is_match else "")
                    + (msg["lora_opt_has_sub_tag"] if can_exp else "")
                )
                raw_opts.append((f, f + tag, can_exp, is_match))
                seen[nk] = len(raw_opts) - 1
        for bm in base_models:
            nk = _norm_key(bm)
            if nk not in seen:
                is_match = _upstream_matches_route(item["upstream_model"], bm)
                tag = msg["lora_opt_base_tag"] + (msg["lora_opt_matched_tag"] if is_match else "")
                raw_opts.append((bm, bm + tag, False, is_match))
                seen[nk] = len(raw_opts) - 1

        matched_opts = [(k, lbl, exp) for k, lbl, exp, m in raw_opts if m]
        other_opts = [(k, lbl, exp) for k, lbl, exp, m in raw_opts if not m]
        return matched_opts + other_opts, bool(matched_opts)

    def _compute_default(options: List[Tuple[str, str, bool]], has_match: bool) -> str:
        if has_prev and not current_dir:
            if not prev_keys:
                return "0"
            mapped: List[str] = []
            for pk in prev_keys:
                if pk == "*":
                    mapped.append("*")
                else:
                    idx = next((i for i, (val, _lbl, _e) in enumerate(options, start=1) if val == pk), None)
                    mapped.append(str(idx) if idx is not None else pk)
            return ", ".join(mapped)
        if has_prev and current_dir:
            mapped = []
            for pk in prev_keys:
                idx = next((i for i, (val, _lbl, _e) in enumerate(options, start=1) if val == pk), None)
                if idx is not None:
                    mapped.append(str(idx))
            if mapped:
                return ", ".join(mapped)
            return "1"
        if current_dir:
            return "1"
        return "1" if (item["lora_folder"] or has_match) else "0"

    user_default_override: Optional[str] = None
    while True:
        options, has_match = _build_options()
        print(msg["lora_node_info"].format(nid=item["node_id"], cls=item["class_type"]))
        if item["upstream_model"]:
            print(msg["lora_upstream"].format(model=item["upstream_model"]))
        if item["lora_folder"]:
            print(msg["lora_existing"].format(folder=item["lora_folder"]))
        if current_dir:
            print(msg["lora_cur_dir"].format(path=current_dir))

        print(f"  [0] {msg['lora_opt_skip']}")
        for idx, (_val, label, _can_exp) in enumerate(options, start=1):
            print(f"  [{idx}] {label}")
        if any(exp for _v, _l, exp in options):
            print(msg["lora_hint_enter_sub"])
        if current_dir:
            print(msg["lora_hint_go_up"])
        print(f"  [*] {msg['lora_opt_wild']}")

        default_choice = (
            user_default_override
            if user_default_override is not None
            else _compute_default(options, has_match)
        )
        raw = _ask(msg["ask_lora_choice"].format(default=default_choice)).strip()
        if not raw:
            raw = default_choice

        low_raw = raw.lower()
        # Go up one directory level (distinct from 'b' which goes back to previous wizard step).
        if low_raw in ("u", "up"):
            if not current_dir:
                print(msg["err_lora_at_root"])
            else:
                current_dir = _parent_dir(current_dir)
                user_default_override = None
            continue

        # Expand ONLY the next single level of a folder: 's <num>' or 's<num>'.
        m_sub = re.fullmatch(r"s\s*(\d*)", low_raw)
        if m_sub:
            num_str = m_sub.group(1)
            if not num_str:
                expandable = [i for i, (_v, _l, exp) in enumerate(options, start=1) if exp]
                if len(expandable) == 1:
                    num = expandable[0]
                else:
                    print(msg["err_lora_need_sub_num"])
                    continue
            else:
                num = int(num_str)
            if 1 <= num <= len(options):
                target_key, _lbl, can_exp = options[num - 1]
                if can_exp:
                    current_dir = target_key
                    user_default_override = None
                else:
                    print(msg["err_lora_no_sub"].format(num=num, key=target_key))
            else:
                print(msg["err_lora_bad_num"].format(num=num, max_num=len(options)))
            continue

        if raw == "0":
            return []

        tokens = _split_csv(raw)
        if not tokens:
            continue

        chosen_keys: List[str] = []
        seen_keys = set()
        invalid = False
        for tok in tokens:
            if tok == "*":
                ans = _ask(msg["confirm_lora_wild"].format(nid=item["node_id"])).strip().lower()
                if ans not in ("y", "yes"):
                    invalid = True
                    break
                rkey = "*"
            elif tok.isdigit():
                num = int(tok)
                if 1 <= num <= len(options):
                    rkey = options[num - 1][0]
                else:
                    print(msg["err_lora_bad_num"].format(num=tok, max_num=len(options)))
                    invalid = True
                    break
            else:
                rkey = strip_wrapping_quotes(tok)
                if rkey.lower() not in known_lower:
                    ans = _ask(msg["confirm_lora_unknown"].format(key=rkey)).strip().lower()
                    if ans not in ("y", "yes"):
                        invalid = True
                        break
            if rkey.lower() not in seen_keys:
                seen_keys.add(rkey.lower())
                chosen_keys.append(rkey)

        if invalid or not chosen_keys:
            user_default_override = None
            continue

        try:
            desc_prompt = (
                msg["ask_lora_desc_default"].format(default=prev_desc)
                if prev_desc
                else msg["ask_lora_desc"]
            )
            ldesc = _ask(desc_prompt).strip()
        except _GoBack:
            print(msg["going_back"])
            user_default_override = raw
            continue
        if not ldesc and prev_desc:
            ldesc = prev_desc
        return [(rk, item["node_id"], ldesc) for rk in chosen_keys]


def _load_shared_cfg_module():
    """Load repo-level config/src/shared_config.py if available."""
    import importlib.util

    script_path = (
        Path(__file__).resolve().parent.parent.parent.parent
        / "config"
        / "src"
        / "shared_config.py"
    )
    if not script_path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("shared_config", script_path)
        if not spec or not spec.loader:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def _prompt_lora_dir(
    msg: Dict[str, str], prev_raw: str = "", lang: str = "en"
) -> Tuple[str, List[str], List[str]]:
    shared_mod = _load_shared_cfg_module()
    default_dir = prev_raw
    if not default_dir and shared_mod is not None:
        try:
            default_dir = shared_mod.load_shared_config().get("LORA_DIR", "")
        except Exception:
            default_dir = ""

    prompt_txt = (
        msg["ask_lora_dir_default"].format(default=default_dir)
        if default_dir
        else msg["ask_lora_dir"]
    )
    while True:
        try:
            raw = strip_wrapping_quotes(_ask(prompt_txt, allow_back=True))
        except _GoBack:
            print(msg["at_first_step"])
            continue
        if not raw and default_dir:
            raw = default_dir
        folders: List[str] = []
        base_models: List[str] = []
        if raw:
            ldir = Path(raw)
            if ldir.is_dir():
                if shared_mod is not None:
                    try:
                        shared_mod.sync_shared_values({"LORA_DIR": str(raw)}, lang=lang)
                    except Exception:
                        pass
                folders, base_models = scan_lora_directory(ldir)
                print(msg["info_lora_scan"].format(folders=len(folders), bases=len(base_models)))
            else:
                print(msg["warn_lora_dir_missing"].format(path=ldir))
        return (raw, folders, base_models)


def run_interactive(lang: str = "en") -> int:
    msg = TEXT_ZH if lang == "zh" else TEXT_EN
    workspace_dir = Path(__file__).resolve().parent.parent / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print(f"  {msg['banner']}")
    print("=" * 60)
    print(f"  {msg['back_tip']}")
    print()

    lora_dir_raw, folders, base_models = _prompt_lora_dir(msg, lang=lang)

    while True:
        # Per-workflow state so stepping back preserves previous inputs as defaults.
        wf_path: Optional[Path] = None
        c: Optional[Dict[str, Any]] = None
        state: Dict[str, Any] = {}
        sampler_slots: List[Optional[Tuple[str, str, str]]] = []
        lora_slots: List[Tuple[bool, List[Tuple[str, str, str]]]] = []

        steps = [
            "wf_json",
            "profile_name",
            "desc",
            "container_path",
            "positive",
            "negative",
            "latent",
            "output",
            "sampler",
            "lora",
            "load_image",
            "loaders",
            "confirm",
        ]
        step_idx = 0
        saved_block = ""

        while step_idx < len(steps):
            step = steps[step_idx]
            try:
                if step == "wf_json":
                    print()
                    prompt_txt = (
                        msg["ask_wf_json_default"].format(default=str(wf_path))
                        if wf_path is not None
                        else msg["ask_wf_json"]
                    )
                    try:
                        wf_raw = strip_wrapping_quotes(_ask(prompt_txt))
                    except _GoBack:
                        print(msg["going_back"])
                        lora_dir_raw, folders, base_models = _prompt_lora_dir(
                            msg, prev_raw=lora_dir_raw, lang=lang
                        )
                        continue
                    if not wf_raw:
                        if wf_path is not None and c is not None:
                            step_idx += 1
                        continue
                    cand_path = Path(wf_raw)
                    if not cand_path.is_file():
                        print(msg["err_file_missing"].format(path=cand_path))
                        continue
                    try:
                        wf_data = json.loads(cand_path.read_text(encoding="utf-8"))
                    except Exception as e:
                        print(msg["err_bad_json"].format(err=e))
                        continue
                    if (
                        isinstance(wf_data, dict)
                        and isinstance(wf_data.get("nodes"), list)
                        and isinstance(wf_data.get("links"), list)
                    ):
                        print(msg["err_not_api"])
                        continue
                    if not is_api_workflow(wf_data):
                        print(msg["err_empty_wf"])
                        continue
                    # Reset per-workflow answers only when switching to a different file.
                    if wf_path is None or cand_path.resolve() != wf_path.resolve():
                        state = {}
                        c = scan_workflow(wf_data)
                        sampler_slots = [None] * len(c["samplers"])
                        lora_slots = [(False, [])] * len(c["loras"])
                    wf_path = cand_path
                    step_idx += 1

                elif step == "profile_name":
                    assert wf_path is not None
                    stem_name = sanitize_profile_name(wf_path.stem or "default")
                    default_name = state.get("prof_name", stem_name)
                    raw = _ask(msg["ask_profile_name"].format(default=default_name)).strip()
                    state["prof_name"] = sanitize_profile_name(raw or default_name)
                    step_idx += 1

                elif step == "desc":
                    assert wf_path is not None
                    stem_desc = wf_path.stem.strip() or msg["default_desc"]
                    default_desc = state.get("desc", stem_desc)
                    raw = _ask(msg["ask_desc"].format(default=default_desc)).strip()
                    state["desc"] = raw or default_desc
                    step_idx += 1

                elif step == "container_path":
                    assert wf_path is not None
                    print(msg["hint_container_path"])
                    default_container = state.get(
                        "container_path", infer_container_workflow_path(wf_path)
                    )
                    raw = strip_wrapping_quotes(
                        _ask(msg["ask_container_path"].format(default=default_container))
                    )
                    state["container_path"] = raw or default_container
                    step_idx += 1

                elif step == "positive":
                    assert c is not None
                    print(msg["hdr_pos"])
                    all_prompts = c["positive"] + c["negative"] + c["other_prompts"]
                    pos_defaults = [1] if c["positive"] else []
                    state["pos_entries"] = _prompt_multi_choice(
                        all_prompts, msg, pos_defaults, prev_entries=state.get("pos_entries")
                    )
                    step_idx += 1

                elif step == "negative":
                    assert c is not None
                    print(msg["hdr_neg"])
                    neg_pool = c["negative"] + c["other_prompts"] + c["positive"]
                    neg_defaults = [1] if c["negative"] else []
                    state["neg_entries"] = _prompt_multi_choice(
                        neg_pool, msg, neg_defaults, prev_entries=state.get("neg_entries")
                    )
                    step_idx += 1

                elif step == "latent":
                    assert c is not None
                    print(msg["hdr_latent"])
                    print(msg["hint_latent"])
                    if "latent_id" in state:
                        prev_lat = _split_csv(state["latent_id"])
                    else:
                        prev_lat = None
                    lat_pick = _prompt_node_choice(
                        c["latents"],
                        msg,
                        multi=True,
                        default_first=bool(c["latents"]),
                        prev_ids=prev_lat,
                    )
                    state["latent_id"] = ", ".join(lat_pick)
                    step_idx += 1

                elif step == "output":
                    assert c is not None
                    print(msg["hdr_output"])
                    state["output_ids"] = _prompt_node_choice(
                        c["outputs"],
                        msg,
                        multi=True,
                        default_first=bool(c["outputs"]),
                        prev_ids=state.get("output_ids"),
                    )
                    step_idx += 1

                elif step == "sampler":
                    assert c is not None
                    print(msg["hdr_sampler"])
                    if not c["samplers"]:
                        print(msg["none_detected"])
                        step_idx += 1
                        continue
                    s_idx = 0
                    while s_idx < len(c["samplers"]):
                        sm = c["samplers"][s_idx]
                        prev_sm = sampler_slots[s_idx]
                        default_alias = (
                            prev_sm[0]
                            if prev_sm is not None
                            else ("base" if s_idx == 0 else f"stage{s_idx + 1}")
                        )
                        prev_sdesc = prev_sm[2] if prev_sm is not None else ""
                        try:
                            alias = (
                                _ask(
                                    msg["pick_stage_alias"].format(
                                        nid=sm["node_id"],
                                        cls=sm["class_type"],
                                        default=default_alias,
                                    )
                                ).strip()
                                or default_alias
                            )
                        except _GoBack:
                            if s_idx == 0:
                                raise
                            print(msg["going_back"])
                            s_idx -= 1
                            continue
                        try:
                            sdesc_prompt = (
                                msg["pick_stage_desc_default"].format(
                                    nid=sm["node_id"], default=prev_sdesc
                                )
                                if prev_sdesc
                                else msg["pick_stage_desc"].format(nid=sm["node_id"])
                            )
                            sdesc = _ask(sdesc_prompt).strip()
                        except _GoBack:
                            print(msg["going_back"])
                            continue
                        if not sdesc and prev_sdesc:
                            sdesc = prev_sdesc
                        sampler_slots[s_idx] = (alias, sm["node_id"], sdesc)
                        s_idx += 1
                    step_idx += 1

                elif step == "lora":
                    assert c is not None
                    print(msg["hdr_lora"])
                    if not c["loras"]:
                        print(msg["none_detected"])
                        step_idx += 1
                        continue
                    l_idx = 0
                    while l_idx < len(c["loras"]):
                        item = c["loras"][l_idx]
                        has_prev, prev_ents = lora_slots[l_idx]
                        try:
                            picked = _pick_lora_routes(
                                item,
                                folders,
                                base_models,
                                msg,
                                prev_entries=prev_ents,
                                has_prev=has_prev,
                            )
                        except _GoBack:
                            if l_idx == 0:
                                raise
                            print(msg["going_back"])
                            l_idx -= 1
                            continue
                        lora_slots[l_idx] = (True, picked)
                        l_idx += 1
                    step_idx += 1

                elif step == "load_image":
                    assert c is not None
                    print(msg["hdr_load_image"])
                    state["load_image_ids"] = _prompt_node_choice(
                        c["load_images"],
                        msg,
                        multi=True,
                        default_first=False,
                        prev_ids=state.get("load_image_ids"),
                    )
                    step_idx += 1

                elif step == "loaders":
                    assert c is not None
                    if not (c["load_model"] or c["load_clip"] or c["load_vae"]):
                        state["include_loaders"] = False
                        step_idx += 1
                        continue
                    print(msg["hdr_loaders"])
                    print(msg["hint_loaders"])
                    default_yn = "Y/n" if state.get("include_loaders") else "y/N"
                    ans = _ask(msg["ask_include_loaders"].format(default=default_yn)).strip().lower()
                    if not ans:
                        state["include_loaders"] = bool(state.get("include_loaders", False))
                    else:
                        state["include_loaders"] = ans in ("y", "yes")
                    step_idx += 1

                elif step == "confirm":
                    assert c is not None
                    sampler_entries = [x for x in sampler_slots if x is not None]
                    lora_entries = [
                        ent
                        for has_v, ents in lora_slots
                        if has_v
                        for ent in ents
                    ]
                    block = build_profile_block(
                        profile_name=state["prof_name"],
                        desc=state["desc"],
                        workflow_path=state["container_path"],
                        positive_entries=state.get("pos_entries", []),
                        negative_entries=state.get("neg_entries", []),
                        latent_id=state.get("latent_id", ""),
                        output_ids=state.get("output_ids", []),
                        sampler_entries=sampler_entries,
                        lora_entries=lora_entries,
                        load_image_ids=state.get("load_image_ids", []),
                        load_model=c["load_model"],
                        load_clip=c["load_clip"],
                        load_vae=c["load_vae"],
                        include_loaders=bool(state.get("include_loaders", False)),
                    )
                    print(msg["done_hdr"])
                    print(block)
                    print(msg["done_ftr"])
                    confirm = _ask(msg["ask_save_confirm"]).strip().lower()
                    if confirm in ("n", "no"):
                        # Skip saving, go directly to ask_another prompt.
                        saved_block = ""
                        step_idx += 1
                        continue
                    saved_block = block
                    step_idx += 1

            except _GoBack:
                print(msg["going_back"])
                step_idx = max(0, step_idx - 1)
                # When stepping back, skip auto-skipped optional sections cleanly.
                if c is not None:
                    while step_idx > 0:
                        prev_step = steps[step_idx]
                        if prev_step == "loaders" and not (c["load_model"] or c["load_clip"] or c["load_vae"]):
                            step_idx -= 1
                        elif prev_step == "lora" and not c["loras"]:
                            step_idx -= 1
                        elif prev_step == "sampler" and not c["samplers"]:
                            step_idx -= 1
                        else:
                            break

        if saved_block:
            out_file = workspace_dir / f"{state['prof_name']}.profile.txt"
            out_file.write_text(saved_block + "\n", encoding="utf-8")
            print(msg["saved_to"].format(path=out_file))

            copy_ans = input(msg["ask_copy"]).strip().lower()
            if copy_ans in ("", "y", "yes"):
                if _copy_to_clipboard(saved_block):
                    print(msg["copied_ok"])
                else:
                    print(msg["copy_skipped"])

        again = input(msg["ask_another"]).strip().lower()
        if again not in ("y", "yes"):
            break

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Interactive ComfyUI WORKFLOW_PROFILES wizard")
    parser.add_argument("--lang", choices=("en", "zh"), default="en", help="UI language")
    args = parser.parse_args()
    try:
        return run_interactive(lang=args.lang)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
