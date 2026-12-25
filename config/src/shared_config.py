#!/usr/bin/env python3
"""
Shared local defaults for organizer .bat launchers and workflow_profile_wizard.
Stores common values in config/shared_config.local.json (gitignored):
  - LORA_DIR
  - MODEL_DIR
  - LLM_URL
  - LLM_MODEL
  - LLM_TIMEOUT_SEC
  - CIVITAI_API_KEY

Stdlib-only helper that safely handles UTF-8/GBK console I/O and avoids cmd.exe
escaping issues by reading values from environment variables during `sync`.
"""

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True

from pathlib import Path
from typing import Dict, Iterable, Optional

SUPPORTED_KEYS = (
    "LORA_DIR",
    "MODEL_DIR",
    "LLM_URL",
    "LLM_MODEL",
    "LLM_TIMEOUT_SEC",
    "CIVITAI_API_KEY",
)
PATH_KEYS = {"LORA_DIR", "MODEL_DIR"}
SECRET_KEYS = {"CIVITAI_API_KEY"}
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "shared_config.local.json"


def load_shared_config(path: Optional[Path] = None) -> Dict[str, str]:
    target = path or DEFAULT_CONFIG_PATH
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, str] = {}
    for k in SUPPORTED_KEYS:
        val = raw.get(k)
        if isinstance(val, str) and val.strip():
            out[k] = val.strip()
    return out


def save_shared_config(cfg: Dict[str, str], path: Optional[Path] = None) -> Path:
    target = path or DEFAULT_CONFIG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    ordered = {k: str(cfg.get(k) or "").strip() for k in SUPPORTED_KEYS}
    target.write_text(
        json.dumps(ordered, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def _normalize_for_compare(key: str, val: str) -> str:
    clean = str(val or "").strip()
    if key in PATH_KEYS:
        norm = clean.replace("/", "\\")
        while len(norm) > 3 and norm.endswith("\\"):
            norm = norm[:-1]
        return norm.lower()
    if key == "LLM_URL":
        return clean.rstrip("/")
    return clean


def _values_equal(key: str, old_val: str, new_val: str) -> bool:
    return _normalize_for_compare(key, old_val) == _normalize_for_compare(key, new_val)


def mask_value(key: str, val: str) -> str:
    clean = str(val or "").strip()
    if not clean:
        return "(empty)"
    if key in SECRET_KEYS:
        if len(clean) <= 8:
            return "****"
        return f"{clean[:4]}****{clean[-4:]}"
    return clean


def sync_shared_values(
    updates: Dict[str, str],
    lang: str = "en",
    allow_clear: Iterable[str] = (),
    path: Optional[Path] = None,
) -> Dict[str, str]:
    """
    Save new values into config/shared_config.local.json.
    - If a key is currently empty and the new value is non-empty, save directly.
    - If a key already has a different value, ask for explicit [y/N] confirmation
      before overwriting (masking secret values in the prompt).
    """
    is_zh = lang == "zh"
    clear_set = {k.strip().upper() for k in allow_clear if k and k.strip()}
    target = path or DEFAULT_CONFIG_PATH
    cfg = load_shared_config(target)
    changed = False

    for key in SUPPORTED_KEYS:
        if key not in updates:
            continue
        new_val = str(updates[key] or "").strip()
        old_val = cfg.get(key, "")

        if not new_val:
            if key in clear_set and old_val:
                if is_zh:
                    print(f"\n[确认] {key} 与常用值不一样：")
                    print(f"  常用值: {mask_value(key, old_val)}")
                    print("  新  值: (清除)")
                    ans = input("是否确认清除常用配置中的该值？[y/N]: ").strip().lower()
                else:
                    print(f"\n[Confirm] {key} differs from the saved shared default:")
                    print(f"  Saved : {mask_value(key, old_val)}")
                    print("  New   : (cleared)")
                    ans = input("Clear this value in shared config? [y/N]: ").strip().lower()
                if ans in ("y", "yes"):
                    cfg.pop(key, None)
                    changed = True
                else:
                    print("已保留常用配置中的旧值。" if is_zh else "Kept existing shared default.")
            continue

        if not old_val:
            cfg[key] = new_val
            changed = True
            continue

        if _values_equal(key, old_val, new_val):
            continue

        if is_zh:
            print(f"\n[确认] {key} 与常用值不一样：")
            print(f"  常用值: {mask_value(key, old_val)}")
            print(f"  新  值: {mask_value(key, new_val)}")
            ans = input("是否确认用新值覆盖常用配置？[y/N]: ").strip().lower()
        else:
            print(f"\n[Confirm] {key} differs from the saved shared default:")
            print(f"  Saved : {mask_value(key, old_val)}")
            print(f"  New   : {mask_value(key, new_val)}")
            ans = input("Overwrite the saved shared default with the new value? [y/N]: ").strip().lower()

        if ans in ("y", "yes"):
            cfg[key] = new_val
            changed = True
        else:
            print("已保留常用配置中的旧值。" if is_zh else "Kept existing shared default.")

    if changed:
        save_shared_config(cfg, target)
        if is_zh:
            print(f"[共享配置] 已更新: {target}")
        else:
            print(f"[Shared Config] Updated: {target}")
    return cfg


def main() -> int:
    parser = argparse.ArgumentParser(description="Shared local config helper")
    sub = parser.add_subparsers(dest="command", required=True)

    p_export = sub.add_parser("export", help="Print non-empty KEY=VALUE lines")
    p_export.add_argument("--keys", nargs="*", default=[], help="Optional subset of keys to export")
    p_export.add_argument("--path", default="", help="Optional override JSON path")

    p_sync = sub.add_parser("sync", help="Sync values from environment variables into shared config")
    p_sync.add_argument("--lang", choices=("en", "zh"), default="en")
    p_sync.add_argument("--keys", nargs="+", required=True)
    p_sync.add_argument("--allow-clear", nargs="*", default=[])
    p_sync.add_argument("--path", default="", help="Optional override JSON path")

    args = parser.parse_args()
    cfg_path = Path(args.path) if args.path else None

    if args.command == "export":
        cfg = load_shared_config(cfg_path)
        filter_keys = (
            {k.strip().upper() for k in args.keys if k and k.strip()}
            if args.keys
            else set(SUPPORTED_KEYS)
        )
        for k in SUPPORTED_KEYS:
            if k not in filter_keys:
                continue
            val = cfg.get(k, "")
            if val:
                print(f"{k}={val}")
        return 0

    if args.command == "sync":
        updates: Dict[str, str] = {}
        for k in args.keys:
            ku = k.strip().upper()
            if ku in SUPPORTED_KEYS:
                updates[ku] = os.environ.get(ku, "")
        sync_shared_values(
            updates,
            lang=args.lang,
            allow_clear=args.allow_clear,
            path=cfg_path,
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
