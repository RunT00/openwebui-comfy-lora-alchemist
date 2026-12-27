"""
model_organizer - Local diffusion model metadata indexer and organizer
Author: RunT00
Repository: https://github.com/RunT00/openwebui-comfy-lora-alchemist
License: MIT
"""

import argparse
import os
import sys

sys.dont_write_bytecode = True

from pathlib import Path

try:
    from model_indexer import (
        build_model_catalog,
        register_custom_base_model,
        verify_model_catalog,
    )
    from model_organizer import organize_models, undo_organize
except ImportError:
    from .model_indexer import (
        build_model_catalog,
        register_custom_base_model,
        verify_model_catalog,
    )
    from .model_organizer import organize_models, undo_organize

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
DEFAULT_CATALOG = str(WORKSPACE_DIR / "model_catalog.json")


def report_indexing_result(model_dir: str | Path, catalog_path: str | Path) -> None:
    model_root = Path(model_dir).resolve()
    catalog_file = Path(catalog_path)
    mirror_file = model_root / ".model_catalog.json"
    try:
        mirror_synced = (
            catalog_file.is_file()
            and mirror_file.is_file()
            and catalog_file.read_bytes() == mirror_file.read_bytes()
        )
    except OSError:
        mirror_synced = False

    if mirror_synced:
        print(
            "[Status] Original model files and folders were left unchanged. "
            f"Mirror catalog synced at {mirror_file}."
        )
    else:
        print(
            "[Warning] The workspace index was built, but the mirror catalog could not be "
            f"confirmed at {mirror_file}. Check write access to the model directory."
        )


def main() -> None:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

    parser = argparse.ArgumentParser(
        description="Automatically index diffusion models by SHA-256/Civitai/semantic hash and organize by base model"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Subcommand 1: index.
    p_index = subparsers.add_parser(
        "index",
        help="Scan diffusion models, compute SHA-256, query Civitai, and build model_catalog.json",
    )
    p_index.add_argument("--dir", required=True, help="Path to the ComfyUI models/diffusion_models directory")
    p_index.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path for the output catalog")
    p_index.add_argument(
        "--url",
        default=os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
        help="Local LLM API URL (falls back to deterministic metadata if unreachable)",
    )
    p_index.add_argument(
        "--model",
        default=os.getenv("LLM_MODEL", "qwen4"),
        help="Local LLM model name",
    )
    p_index.add_argument(
        "--lang",
        default=os.getenv("TOOL_LANG", "zh"),
        choices=["zh", "en"],
        help="Summary language (zh/en)",
    )
    p_index.add_argument(
        "--no-llm",
        action="store_true",
        help="Disable local LLM calls and rely on Civitai, headers, and filename rules only",
    )
    p_index.add_argument(
        "--force",
        action="store_true",
        help="Ignore cached fingerprints and force rebuild all model entries",
    )
    p_index.add_argument(
        "--verify-hashes",
        action="store_true",
        help="Recompute full SHA-256 and semantic hashes for all models to detect silent changes",
    )
    p_index.add_argument(
        "--refresh-civitai",
        action="store_true",
        help="Re-query Civitai by SHA-256 for entries missing Civitai metadata",
    )
    p_index.add_argument(
        "--only",
        action="append",
        default=None,
        metavar="REL_PATH",
        help="Force rebuild only the specified relative file path(s); can be repeated",
    )

    # Subcommand 2: organize.
    p_org = subparsers.add_parser(
        "organize",
        help="Create base-model folders (e.g. Krea2/, MOSS_Image/, ZImageBase/) and move models",
    )
    p_org.add_argument("--dir", required=True, help="Path to the ComfyUI models/diffusion_models directory")
    p_org.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path to the catalog file")
    p_org.add_argument(
        "--skip-unknown",
        action="store_true",
        help="Leave models with Unknown base_model in place instead of moving to Unknown/",
    )
    p_org.add_argument(
        "--apply",
        action="store_true",
        help="Perform file moves; without this option, show a dry-run preview",
    )

    # Subcommand 3: verify.
    p_verify = subparsers.add_parser(
        "verify",
        help="Verify SHA-256 and semantic hashes on disk against the catalog",
    )
    p_verify.add_argument("--dir", required=True, help="Path to the ComfyUI models/diffusion_models directory")
    p_verify.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path to the catalog file")
    p_verify.add_argument(
        "--fast",
        action="store_true",
        help="Fast check using size, mtime, edge SHA-256 (first/last 64KB), and semantic hash instead of full weights",
    )

    # Subcommand 4: undo.
    p_undo = subparsers.add_parser(
        "undo",
        help="Undo the most recent file moves using the rollback log",
    )
    p_undo.add_argument("--dir", required=True, help="Path to the ComfyUI models/diffusion_models directory")
    p_undo.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path to the catalog file")

    # Subcommand 5: add-base-model.
    p_add_bm = subparsers.add_parser(
        "add-base-model",
        help="Add a custom base model name to the shared config/base_models.local.json",
    )
    p_add_bm.add_argument("--name", default="", help="Canonical base model name (e.g. Flux.3)")
    p_add_bm.add_argument("--aliases", default="", help="Optional comma-separated extra aliases")
    p_add_bm.add_argument("--lang", choices=("zh", "en"), default="en", help="Prompt language")

    args = parser.parse_args()

    if args.command == "index":
        build_model_catalog(
            model_dir=args.dir,
            catalog_path=args.catalog,
            llm_base_url=args.url,
            llm_model=args.model,
            lang=args.lang,
            force=args.force,
            use_llm=not args.no_llm,
            verify_hashes=args.verify_hashes,
            refresh_civitai=args.refresh_civitai,
            target_rel_paths=args.only,
        )
        report_indexing_result(args.dir, args.catalog)
    elif args.command == "organize":
        organize_models(
            model_dir=args.dir,
            catalog_path=args.catalog,
            skip_unknown=args.skip_unknown,
            dry_run=not args.apply,
        )
    elif args.command == "verify":
        report = verify_model_catalog(
            model_dir=args.dir,
            catalog_path=args.catalog,
            fast=args.fast,
        )
        if report["sha256_changed"] or report["semantic_changed"] or report["missing_on_disk"]:
            sys.exit(2)
    elif args.command == "undo":
        undo_organize(model_dir=args.dir, catalog_path=args.catalog)
    elif args.command == "add-base-model":
        name = args.name.strip()
        raw_aliases = args.aliases.strip()
        if not name:
            is_zh = args.lang == "zh"
            if is_zh:
                print("提示：输入 'b' 或 'back' 可回退到上一步（原填内容保留为默认值）。")
            else:
                print("Tip: Type 'b' or 'back' to return to the previous step (keeping your previous input as default).")
            step = "name"
            prev_name = ""
            prev_aliases = raw_aliases
            while True:
                if step == "name":
                    prompt = (
                        f"请输入要新增的底模标准名称（如 Flux.3 / Wan2.3）[{prev_name}]: "
                        if is_zh and prev_name
                        else (
                            "请输入要新增的底模标准名称（如 Flux.3 / Wan2.3）: "
                            if is_zh
                            else (
                                f"Enter the new canonical base model name (e.g. Flux.3 / Wan2.3) [{prev_name}]: "
                                if prev_name
                                else "Enter the new canonical base model name (e.g. Flux.3 / Wan2.3): "
                            )
                        )
                    )
                    entered = input(prompt).strip()
                    if entered.lower() in ("b", "back"):
                        print("已经是第一步，无法继续回退。" if is_zh else "Already at the first step.")
                        continue
                    name = entered or prev_name
                    if not name:
                        print("已取消。" if is_zh else "Cancelled.")
                        return
                    prev_name = name
                    step = "aliases"
                else:
                    prompt = (
                        f"可选：输入额外简称/别名，逗号分隔 [{prev_aliases}]（回车保留，'b' 回退）: "
                        if is_zh and prev_aliases
                        else (
                            "可选：输入额外简称/别名，逗号分隔（回车跳过，'b' 回退）: "
                            if is_zh
                            else (
                                f"Optional: comma-separated extra aliases [{prev_aliases}] (Enter to keep, 'b' to go back): "
                                if prev_aliases
                                else "Optional: comma-separated extra aliases (Enter to skip, 'b' to go back): "
                            )
                        )
                    )
                    entered = input(prompt).strip()
                    if entered.lower() in ("b", "back"):
                        print("<- 已回退到上一步。" if is_zh else "<- Returned to previous step.")
                        step = "name"
                        continue
                    raw_aliases = entered if entered else prev_aliases
                    break
        extra = [a.strip() for a in raw_aliases.replace("，", ",").split(",") if a.strip()]
        target = register_custom_base_model(name, extra_aliases=extra)
        if args.lang == "zh":
            print(f"[完成] 已将底模 '{name}' 写入共享配置: {target}（lora_organizer 和 model_organizer 同时生效）")
        else:
            print(f"[Done] Added base model '{name}' to shared config: {target} (applies to both lora_organizer and model_organizer)")


if __name__ == "__main__":
    main()
