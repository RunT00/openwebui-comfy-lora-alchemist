"""
model_organizer - Local diffusion model metadata indexer and organizer
Author: RunT00
Repository: https://github.com/RunT00/openwebui-comfy-lora-alchemist
License: MIT
"""

import json
import re
import shutil
import sys

sys.dont_write_bytecode = True

from pathlib import Path
from typing import Any

try:
    from model_indexer import (
        CATALOG_SCHEMA_VERSION,
        SUPPORTED_MODEL_EXTENSIONS,
        _build_entry_fingerprint_from_config,
        _compute_catalog_fingerprint,
        _write_text_atomic,
    )
except ImportError:
    from .model_indexer import (
        CATALOG_SCHEMA_VERSION,
        SUPPORTED_MODEL_EXTENSIONS,
        _build_entry_fingerprint_from_config,
        _compute_catalog_fingerprint,
        _write_text_atomic,
    )

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
MODEL_EXTENSIONS = set(SUPPORTED_MODEL_EXTENSIONS)


def sanitize_folder_name(name: str, fallback: str = "Unknown") -> str:
    if not name or not name.strip():
        return fallback
    cleaned = re.sub(r'[<>:"/\\|?*\s]+', "_", name.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_.")
    return cleaned or fallback


def find_sidecar_files(model_path: Path) -> list[Path]:
    if not model_path.parent.exists():
        return []
    prefix = model_path.stem + "."
    sidecars: list[Path] = []
    for item in model_path.parent.iterdir():
        if not item.is_file() or item == model_path:
            continue
        if item.suffix.lower() in MODEL_EXTENSIONS:
            continue
        if item.stem == model_path.stem or item.name.startswith(prefix):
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


def _load_state_snapshot(
    state_file: Path,
) -> tuple[dict[str, Any] | None, dict[str, dict[str, str]]]:
    """Load saved config_snapshot and entry_parts from model_catalog.state.json if available."""
    if not state_file.is_file():
        return None, {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return None, {}
    if not isinstance(data, dict):
        return None, {}

    raw_cfg = data.get("config_snapshot")
    required_keys = {"schema_version", "prompt_hash", "llm_config"}
    config_snapshot = (
        raw_cfg
        if isinstance(raw_cfg, dict) and required_keys.issubset(raw_cfg.keys())
        else None
    )
    raw_parts = data.get("entry_parts")
    entry_parts = (
        {str(k): v for k, v in raw_parts.items() if isinstance(v, dict)}
        if isinstance(raw_parts, dict)
        else {}
    )
    return config_snapshot, entry_parts


def _sync_catalog_and_state(
    root: Path,
    cat_file: Path,
    mirror_file: Path,
    catalog_data: dict[str, Any],
    moved_paths: dict[str, str],
) -> None:
    """Update moved entries' source_fingerprint, then write catalog, mirror, and state atomically."""
    state_file = cat_file.with_suffix(".state.json")
    config_snapshot, old_part_hashes = _load_state_snapshot(state_file)
    excluded_names = {
        "model_catalog.json",
        ".model_catalog.json",
        "model_catalog.state.json",
        "pairing_catalog.json",
        ".pairing_catalog.json",
        "move_manifest.json",
        cat_file.name,
        mirror_file.name,
        state_file.name,
    }
    excluded_paths = {
        cat_file.resolve(),
        mirror_file.resolve(),
        state_file.resolve(),
    }

    synced_catalog: dict[str, Any] = {}
    synced_part_hashes: dict[str, dict[str, str]] = {}

    for old_key, entry in catalog_data.items():
        if not isinstance(entry, dict):
            continue
        new_rel = moved_paths.get(old_key, old_key)
        new_entry = dict(entry)
        new_entry["rel_path"] = new_rel

        if old_key in moved_paths:
            target_file = root / new_rel
            if target_file.is_file():
                target_stat = target_file.stat()
                new_entry["mtime"] = target_stat.st_mtime
                if config_snapshot is not None:
                    new_fp, new_parts, new_edge = _build_entry_fingerprint_from_config(
                        model_path=target_file,
                        rel_path=new_rel,
                        stat=target_stat,
                        root=root,
                        config_snapshot=config_snapshot,
                        excluded_names=excluded_names,
                        excluded_paths=excluded_paths,
                    )
                    new_entry["edge_sha256"] = new_edge
                    new_entry["source_fingerprint"] = new_fp
                    synced_part_hashes[new_rel] = new_parts
                elif old_key in old_part_hashes:
                    synced_part_hashes[new_rel] = old_part_hashes[old_key]
        elif old_key in old_part_hashes:
            synced_part_hashes[new_rel] = old_part_hashes[old_key]

        synced_catalog[new_rel] = new_entry

    sorted_catalog = {k: synced_catalog[k] for k in sorted(synced_catalog)}
    payload = json.dumps(sorted_catalog, ensure_ascii=False, indent=2)

    _write_text_atomic(cat_file, payload)
    try:
        _write_text_atomic(mirror_file, payload)
    except OSError as e:
        print(f"[Warning] Could not update the mirror catalog in {mirror_file}: {e}")
    else:
        print(f"[Mirror] Model catalog synced to {mirror_file}")

    if state_file.is_file() or config_snapshot is not None:
        entry_pairs = [
            (k, str(v.get("source_fingerprint") or ""))
            for k, v in sorted_catalog.items()
        ]
        catalog_fp = _compute_catalog_fingerprint(entry_pairs)
        state_obj: dict[str, Any] = {
            "catalog_schema_version": CATALOG_SCHEMA_VERSION,
            "catalog_fingerprint": catalog_fp,
            "entries": [[k, fp] for k, fp in entry_pairs],
            "entry_parts": synced_part_hashes,
        }
        if config_snapshot is not None:
            state_obj["config_snapshot"] = config_snapshot
        _write_text_atomic(state_file, json.dumps(state_obj, ensure_ascii=False, indent=2))


def organize_models(
    model_dir: str | Path,
    catalog_path: str | Path = WORKSPACE_DIR / "model_catalog.json",
    manifest_path: str | Path = WORKSPACE_DIR / "move_manifest.json",
    skip_unknown: bool = False,
    dry_run: bool = True,
) -> list[dict[str, str]]:
    """Organize diffusion model files and sidecars into <base_model>/<filename> folders."""
    root = Path(model_dir).resolve()
    cat_file = Path(catalog_path)
    mirror_file = root / ".model_catalog.json"
    catalog_source = cat_file if cat_file.is_file() else mirror_file
    if not catalog_source.is_file():
        raise FileNotFoundError(f"Index file not found: {cat_file}. Build the index first.")

    catalog: dict[str, Any] = json.loads(catalog_source.read_text(encoding="utf-8"))
    updated_catalog: dict[str, Any] = {}
    moved_paths: dict[str, str] = {}
    move_records: list[dict[str, str]] = []

    for old_rel_path, entry in catalog.items():
        src_file = (root / old_rel_path).resolve()
        if not src_file.exists():
            print(
                f"[Skip] Source file not found: {old_rel_path} "
                "(if moved or renamed manually, run [1] to refresh the index first; keeping catalog entry)."
            )
            updated_catalog[old_rel_path] = entry
            continue

        card = entry.get("card", {})
        base_folder = sanitize_folder_name(card.get("base_model", "Unknown"), "Unknown")
        if skip_unknown and base_folder == "Unknown":
            print(f"[Skip Unknown] Keeping {old_rel_path} in place")
            updated_catalog[old_rel_path] = entry
            continue

        target_dir = root / base_folder
        dst_file_main = target_dir / src_file.name

        if src_file == dst_file_main:
            updated_catalog[old_rel_path] = entry
            continue

        if dst_file_main.exists():
            print(
                f"[Conflict] A file with the same name already exists; skipping: "
                f"{dst_file_main.relative_to(root).as_posix()}"
            )
            updated_catalog[old_rel_path] = entry
            continue

        files_to_move = [src_file] + find_sidecar_files(src_file)
        new_rel_path = dst_file_main.relative_to(root).as_posix()

        if dry_run:
            print(
                f"[Dry-Run] {old_rel_path}  -->  {new_rel_path} "
                f"({len(files_to_move) - 1} sidecar file(s))"
            )
            updated_catalog[old_rel_path] = entry
            continue

        target_dir.mkdir(parents=True, exist_ok=True)
        for f in files_to_move:
            dst_file = target_dir / f.name
            if not dst_file.exists():
                shutil.move(str(f), str(dst_file))
                move_records.append(
                    {
                        "src": f.relative_to(root).as_posix(),
                        "dst": dst_file.relative_to(root).as_posix(),
                    }
                )

        new_entry = dict(entry)
        new_entry["rel_path"] = new_rel_path
        new_entry["mtime"] = dst_file_main.stat().st_mtime
        updated_catalog[old_rel_path] = new_entry
        moved_paths[old_rel_path] = new_rel_path
        print(f"[Moved] {old_rel_path}  -->  {new_rel_path}")

    if not dry_run:
        cleanup_empty_dirs(root)
        _sync_catalog_and_state(
            root=root,
            cat_file=cat_file,
            mirror_file=mirror_file,
            catalog_data=updated_catalog,
            moved_paths=moved_paths,
        )

        if move_records:
            manifest_file = Path(manifest_path)
            manifest_file.parent.mkdir(parents=True, exist_ok=True)
            manifest_file.write_text(
                json.dumps(move_records, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(
                f"\nOrganization complete. Moved {len(move_records)} file(s); "
                f"rollback log saved to {manifest_file}"
            )
        else:
            print("\nNo files needed to be moved; existing rollback log left unchanged.")
    else:
        print("\nDry-run preview only; no files were changed. Set dry_run=False to apply the moves.")

    return move_records


def undo_organize(
    model_dir: str | Path,
    manifest_path: str | Path = WORKSPACE_DIR / "move_manifest.json",
    catalog_path: str | Path = WORKSPACE_DIR / "model_catalog.json",
) -> None:
    """Restore the most recent file moves recorded in move_manifest.json and sync catalogs."""
    root = Path(model_dir).resolve()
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
            print(
                f"[Conflict] Original path already exists; skipping restore: "
                f"{record['dst']} -> {record['src']}"
            )
            skipped_conflicts.append(record["dst"])
        elif src_path.exists():
            print(
                f"[Info] Moved file not found, but original path already exists; skipping move: "
                f"{record['src']}"
            )
            already_at_src.append(record["src"])
        else:
            print(f"[Skip] Moved file not found; cannot restore: {record['dst']}")
            skipped_missing.append(record["dst"])

    cleanup_empty_dirs(root)

    cat_file = Path(catalog_path)
    mirror_file = root / ".model_catalog.json"
    catalog_source = cat_file if cat_file.is_file() else mirror_file
    if catalog_source.is_file():
        catalog = json.loads(catalog_source.read_text(encoding="utf-8"))
        _sync_catalog_and_state(
            root=root,
            cat_file=cat_file,
            mirror_file=mirror_file,
            catalog_data=catalog,
            moved_paths=restored_dst_to_src,
        )
    else:
        print("[Warning] No index found in workspace or model root; cannot sync the index file.")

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
        print("All diffusion models and sidecar files were restored to their original locations.")


if __name__ == "__main__":
    organize_models(model_dir="./models/diffusion_models", dry_run=True)
