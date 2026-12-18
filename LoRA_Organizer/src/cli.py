"""
LoRA_Organizer - Local LoRA metadata indexer and organizer
Author: RunT00
Repository: https://github.com/RunT00/openwebui-comfy-lora-alchemist
License: MIT
"""

import argparse
import os
from pathlib import Path
from lora_indexer import build_pairing_catalog
from lora_organizer import organize_loras, undo_organize

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
DEFAULT_CATALOG = str(WORKSPACE_DIR / "pairing_catalog.json")


def report_indexing_result(lora_dir: str | Path, catalog_path: str | Path) -> None:
    lora_root = Path(lora_dir).resolve()
    catalog_file = Path(catalog_path)
    mirror_file = lora_root / ".pairing_catalog.json"
    categories_mirror_file = lora_root / ".categories.json"
    try:
        mirror_synced = (
            catalog_file.is_file()
            and mirror_file.is_file()
            and catalog_file.read_bytes() == mirror_file.read_bytes()
        )
    except OSError:
        mirror_synced = False

    try:
        categories_synced = categories_mirror_file.is_file()
    except OSError:
        categories_synced = False

    if mirror_synced:
        print(
            "[Open WebUI] The original LoRA files and folders were left unchanged. "
            f"The mirror index is synced at {mirror_file}. Mount this directory at /loras; "
            "you do not need to mount LoRA_Organizer/workspace."
        )
    else:
        print(
            "[Warning] The workspace index was built, but the mirror index could not be "
            f"confirmed at {mirror_file}. Check write access to the LoRA directory."
        )

    if categories_synced:
        print(f"[Open WebUI] Mirror categories synced at {categories_mirror_file}.")
    else:
        print(
            "[Warning] Mirror categories file could not be confirmed at "
            f"{categories_mirror_file}. Check write access to the LoRA directory."
        )


def main() -> None:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

    parser = argparse.ArgumentParser(description="Automatically distill LoRA metadata and organize files")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Subcommand 1: index.
    p_index = subparsers.add_parser("index", help="Scan LoRAs and build a compact index with a local model")
    p_index.add_argument("--dir", required=True, help="Path to the ComfyUI models/loras directory")
    p_index.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path for the output index")
    p_index.add_argument("--url", default=os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1"), help="Local LLM API URL")
    p_index.add_argument("--model", default=os.getenv("LLM_MODEL", "qwen4"), help="Local LLM model name")
    p_index.add_argument("--lang", default=os.getenv("TOOL_LANG", "zh"), choices=["zh", "en"], help="Summary language (zh/en)")
    p_index.add_argument("--force", action="store_true", help="Ignore cached fingerprints and force rebuild all LoRA entries and catalog")
    p_index.add_argument("--reclassify-other", action="store_true", help="Reclassify only entries in Concept_Other, flagged for manual review, or missing a valid category")

    # Subcommand 2: organize.
    p_org = subparsers.add_parser("organize", help="Create category folders from the index and move files")
    p_org.add_argument("--dir", required=True, help="Path to the ComfyUI models/loras directory")
    p_org.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path to the index file")
    p_org.add_argument("--no-base-folder", action="store_true", help="Skip base-model folders and organize directly by category")
    p_org.add_argument("--apply", action="store_true", help="Perform file moves; without this option, show a dry-run preview")

    # Subcommand 3: undo.
    p_undo = subparsers.add_parser("undo", help="Undo the most recent file moves using the rollback log")
    p_undo.add_argument("--dir", required=True, help="Path to the ComfyUI models/loras directory")
    p_undo.add_argument("--catalog", default=DEFAULT_CATALOG, help="Path to the index file")

    args = parser.parse_args()

    if args.command == "index":
        build_pairing_catalog(
            lora_dir=args.dir,
            catalog_path=args.catalog,
            llm_base_url=args.url,
            llm_model=args.model,
            lang=args.lang,
            force=args.force,
            reclassify_other=args.reclassify_other,
        )
        report_indexing_result(args.dir, args.catalog)
    elif args.command == "organize":
        organize_loras(
            lora_dir=args.dir,
            catalog_path=args.catalog,
            group_by_base_model=not args.no_base_folder,
            dry_run=not args.apply,
        )
    elif args.command == "undo":
        undo_organize(lora_dir=args.dir, catalog_path=args.catalog)


if __name__ == "__main__":
    main()
