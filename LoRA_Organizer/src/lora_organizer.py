"""
LoRA_Organizer - Local LoRA metadata indexer and organizer
Author: RunT00
Repository: https://github.com/RunT00/openwebui-comfy-lora-alchemist
License: MIT
"""

import json
import re
import shutil
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
MODEL_EXTENSIONS = {".safetensors", ".ckpt", ".pt", ".bin", ".pth"}


def sanitize_folder_name(name: str, fallback: str = "Unknown") -> str:
    if not name or not name.strip():
        return fallback
    cleaned = re.sub(r'[<>:"/\\|?*\s]+', "_", name.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_.")
    return cleaned or fallback


def find_sidecar_files(sf_path: Path) -> list[Path]:
    if not sf_path.parent.exists():
        return []
    prefix = sf_path.stem + "."
    sidecars: list[Path] = []
    for item in sf_path.parent.iterdir():
        if not item.is_file() or item == sf_path:
            continue
        if item.suffix.lower() in MODEL_EXTENSIONS:
            continue
        if item.stem == sf_path.stem or item.name.startswith(prefix):
            sidecars.append(item)
    return sidecars


def cleanup_empty_dirs(root: Path) -> None:
    for dir_path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if dir_path.is_dir() and dir_path != root:
            try:
                if not any(dir_path.iterdir()):
                    dir_path.rmdir()
            except OSError:
                pass


def organize_loras(
    lora_dir: str | Path,
    catalog_path: str | Path = WORKSPACE_DIR / "pairing_catalog.json",
    manifest_path: str | Path = WORKSPACE_DIR / "move_manifest.json",
    group_by_base_model: bool = True,
    separate_nsfw: bool = True,
    dry_run: bool = True,
) -> list[dict[str, str]]:
    root = Path(lora_dir).resolve()
    cat_file = Path(catalog_path)
    mirror_file = root / ".pairing_catalog.json"
    catalog_source = cat_file if cat_file.is_file() else mirror_file
    if not catalog_source.is_file():
        raise FileNotFoundError(f"Index file not found: {cat_file}. Build the index first.")

    catalog: dict[str, Any] = json.loads(catalog_source.read_text(encoding="utf-8"))
    updated_catalog: dict[str, Any] = {}
    move_records: list[dict[str, str]] = []

    for old_rel_path, entry in catalog.items():
        src_sf = (root / old_rel_path).resolve()
        if not src_sf.exists():
            print(
                f"[Skip] Source file not found: {old_rel_path} "
                "(if moved or renamed manually, run menu [1] to refresh the index first; keeping catalog entry)."
            )
            updated_catalog[old_rel_path] = entry
            continue

        card = entry.get("card", {})
        base_folder = sanitize_folder_name(card.get("base_model", "Unknown"), "Unknown")
        cat_folder = sanitize_folder_name(card.get("category", "Concept_Other"), "Concept_Other")
        is_nsfw = bool(card.get("is_nsfw", False))

        parts: list[str] = []
        if group_by_base_model:
            parts.append(base_folder)
        if separate_nsfw and is_nsfw:
            parts.append("NSFW")
        parts.append(cat_folder)

        target_dir = root.joinpath(*parts)
        dst_sf = target_dir / src_sf.name

        if src_sf == dst_sf:
            updated_catalog[old_rel_path] = entry
            continue

        if dst_sf.exists():
            print(f"[Conflict] A file with the same name already exists; skipping: {dst_sf.relative_to(root).as_posix()}")
            updated_catalog[old_rel_path] = entry
            continue

        files_to_move = [src_sf] + find_sidecar_files(src_sf)
        new_rel_path = dst_sf.relative_to(root).as_posix()

        if dry_run:
            print(f"[Dry-Run] {old_rel_path}  -->  {new_rel_path} ({len(files_to_move) - 1} sidecar file(s))")
            updated_catalog[old_rel_path] = entry
            continue

        target_dir.mkdir(parents=True, exist_ok=True)
        for f in files_to_move:
            dst_file = target_dir / f.name
            if not dst_file.exists():
                shutil.move(str(f), str(dst_file))
                move_records.append({
                    "src": f.relative_to(root).as_posix(),
                    "dst": dst_file.relative_to(root).as_posix(),
                })

        new_entry = dict(entry)
        new_entry["rel_path"] = new_rel_path
        new_entry["mtime"] = dst_sf.stat().st_mtime
        updated_catalog[new_rel_path] = new_entry
        print(f"[Moved] {old_rel_path}  -->  {new_rel_path}")

    if not dry_run:
        cleanup_empty_dirs(root)
        payload = json.dumps(updated_catalog, ensure_ascii=False, indent=2)

        cat_file.parent.mkdir(parents=True, exist_ok=True)
        cat_file.write_text(payload, encoding="utf-8")
        try:
            mirror_file.write_text(payload, encoding="utf-8")
        except OSError as e:
            print(f"[Warning] Could not update the mirror index in the LoRA root {mirror_file}: {e}")
        else:
            print(f"[Open WebUI] Mirror index synced to {mirror_file}")

        if move_records:
            manifest_file = Path(manifest_path)
            manifest_file.parent.mkdir(parents=True, exist_ok=True)
            manifest_file.write_text(json.dumps(move_records, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"\nOrganization complete. Moved {len(move_records)} file(s); rollback log saved to {manifest_file}")
        else:
            print("\nNo files needed to be moved; existing rollback log left unchanged.")
    else:
        print("\nDry-run preview only; no files were changed. Set dry_run=False to apply the moves.")

    return move_records


def undo_organize(
    lora_dir: str | Path,
    manifest_path: str | Path = WORKSPACE_DIR / "move_manifest.json",
    catalog_path: str | Path = WORKSPACE_DIR / "pairing_catalog.json",
) -> None:
    root = Path(lora_dir).resolve()
    manifest_file = Path(manifest_path)
    if not manifest_file.exists():
        print("Rollback log not found; cannot undo the moves.")
        return

    records: list[dict[str, str]] = json.loads(manifest_file.read_text(encoding="utf-8"))
    restored_dst_to_src: dict[str, str] = {}
    already_at_src: list[str] = []
    skipped_conflicts: list[str] = []
    skipped_missing: list[str] = []

    for record in reversed(records):
        src_path = root / record["src"]
        dst_path = root / record["dst"]
        if dst_path.exists() and not src_path.exists():
            src_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst_path), str(src_path))
            restored_dst_to_src[record["dst"]] = record["src"]
        elif dst_path.exists() and src_path.exists():
            print(f"[Conflict] Original path already exists; skipping restore: {record['dst']} -> {record['src']}")
            skipped_conflicts.append(record["dst"])
        elif src_path.exists():
            print(f"[Info] Moved file not found, but original path already exists; skipping move: {record['src']}")
            already_at_src.append(record["src"])
        else:
            print(f"[Skip] Moved file not found; cannot restore: {record['dst']}")
            skipped_missing.append(record["dst"])

    cleanup_empty_dirs(root)

    # Restore both the workspace index and the mirror index in the LoRA root.
    cat_file = Path(catalog_path)
    mirror_file = root / ".pairing_catalog.json"
    catalog_source = cat_file if cat_file.is_file() else mirror_file
    if catalog_source.is_file():
        catalog = json.loads(catalog_source.read_text(encoding="utf-8"))
        restored_catalog: dict[str, Any] = {}
        for rel_path, entry in catalog.items():
            orig_path = restored_dst_to_src.get(rel_path, rel_path)
            entry["rel_path"] = orig_path
            restored_catalog[orig_path] = entry

        payload = json.dumps(restored_catalog, ensure_ascii=False, indent=2)
        cat_file.parent.mkdir(parents=True, exist_ok=True)
        cat_file.write_text(payload, encoding="utf-8")
        try:
            mirror_file.write_text(payload, encoding="utf-8")
        except OSError as e:
            print(f"[Warning] Could not update the mirror index in the LoRA root {mirror_file}: {e}")
        else:
            print(f"[Open WebUI] Mirror index synced to {mirror_file}")
    else:
        print("[Warning] No index found in the workspace or LoRA root; cannot sync the index file.")

    if skipped_conflicts or skipped_missing or already_at_src:
        print(
            f"\nUndo completed with notices: {len(restored_dst_to_src)} restored, "
            f"{len(already_at_src)} already at original path, "
            f"{len(skipped_conflicts)} conflict(s), {len(skipped_missing)} missing."
        )
        if skipped_conflicts or skipped_missing:
            print(f"Rollback log kept at {manifest_file}.")
        else:
            manifest_file.unlink(missing_ok=True)
    else:
        manifest_file.unlink(missing_ok=True)
        print("All LoRAs and sidecar files were restored to their original locations.")


if __name__ == "__main__":
    organize_loras(lora_dir="./models/loras", dry_run=True)