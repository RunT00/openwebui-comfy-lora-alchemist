"""
Python <-> JS Bridge API for Alchemist Toolbox (pywebview).
Wraps existing lora_organizer, model_organizer, workflow_profile_wizard, and shared_config
without breaking any standalone CLI or .bat behavior.
"""

import json
import os
import re
import sys

sys.dont_write_bytecode = True

import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

from paths import ToolboxPaths, ensure_module_paths, parse_legacy_user_config_bat, resolve_paths
from task_runner import TaskRunner

SUPPORTED_CONFIG_KEYS = (
    "LORA_DIR",
    "MODEL_DIR",
    "LLM_URL",
    "LLM_MODEL",
    "LLM_TIMEOUT_SEC",
    "CIVITAI_API_KEY",
)

TOOLBOX_VERSION = "1.6.0"
TOOLBOX_REPO_URL = "https://github.com/RunT00/openwebui-comfy-lora-alchemist"

DEFAULT_PREFS: Dict[str, Any] = {
    "ui_lang": "zh",
    "ui_theme": "dark",
    "last_tab": "lora",
    "lora_group_by_base": True,
    "lora_separate_nsfw": True,
    "model_skip_unknown": False,
    "model_use_llm": True,
    "verify_fast": True,
}


def _configure_core_modules(paths: ToolboxPaths) -> None:
    """Point core modules at resolved config/workspace paths (repo or standalone)."""
    ensure_module_paths(paths)
    import lora_indexer
    import lora_organizer
    import model_indexer
    import model_organizer

    paths.config_dir.mkdir(parents=True, exist_ok=True)
    paths.lora_workspace.mkdir(parents=True, exist_ok=True)
    paths.model_workspace.mkdir(parents=True, exist_ok=True)
    paths.wizard_workspace.mkdir(parents=True, exist_ok=True)

    lora_indexer.WORKSPACE_DIR = paths.lora_workspace
    lora_indexer.CONFIG_DIR = paths.config_dir
    lora_indexer.DEFAULT_BASE_MODELS_PATH = paths.default_base_models_file
    lora_indexer.LOCAL_BASE_MODELS_PATH = paths.local_base_models_file
    lora_indexer.USER_BASE_MODELS_PATH = paths.lora_workspace / "base_models.json"
    lora_indexer.reload_base_model_config(
        override_path=lora_indexer.USER_BASE_MODELS_PATH,
        local_path=lora_indexer.LOCAL_BASE_MODELS_PATH,
    )

    lora_organizer.WORKSPACE_DIR = paths.lora_workspace

    model_indexer.WORKSPACE_DIR = paths.model_workspace
    model_indexer.CONFIG_DIR = paths.config_dir
    model_indexer.DEFAULT_BASE_MODELS_PATH = paths.default_base_models_file
    model_indexer.LOCAL_BASE_MODELS_PATH = paths.local_base_models_file
    model_indexer.USER_BASE_MODELS_PATH = paths.model_workspace / "base_models.json"
    model_indexer.reload_base_model_config(
        override_path=model_indexer.USER_BASE_MODELS_PATH,
        local_path=model_indexer.LOCAL_BASE_MODELS_PATH,
    )

    model_organizer.WORKSPACE_DIR = paths.model_workspace


def _read_json_dict(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _format_mtime(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))
    except OSError:
        return ""


class ToolboxAPI:
    """Exposed to JavaScript via pywebview js_api."""

    def __init__(self) -> None:
        self._paths = resolve_paths()
        self._runner = TaskRunner()
        self._window: Any = None
        self._config_lock = threading.Lock()
        _configure_core_modules(self._paths)
        self._sync_env_civitai_key()

    def bind_window(self, window: Any) -> None:
        self._window = window

    # ------------------------------------------------------------------
    # Config & Preferences
    # ------------------------------------------------------------------
    def _load_config_raw(self) -> Dict[str, str]:
        import shared_config

        cfg = shared_config.load_shared_config(self._paths.shared_config_file)
        # First-run convenience: import missing values from legacy user_config.bat files.
        migrated = False
        for bat_file in (
            self._paths.lora_workspace / "user_config.bat",
            self._paths.model_workspace / "user_config.bat",
        ):
            legacy = parse_legacy_user_config_bat(bat_file)
            for k in SUPPORTED_CONFIG_KEYS:
                if not cfg.get(k) and legacy.get(k):
                    cfg[k] = legacy[k]
                    migrated = True
        if migrated and not self._paths.shared_config_file.is_file():
            shared_config.save_shared_config(cfg, self._paths.shared_config_file)
        return {k: str(cfg.get(k) or "").strip() for k in SUPPORTED_CONFIG_KEYS}

    def _sync_env_civitai_key(self) -> None:
        cfg = self._load_config_raw()
        key = cfg.get("CIVITAI_API_KEY", "")
        if key:
            os.environ["CIVITAI_API_KEY"] = key
        else:
            os.environ.pop("CIVITAI_API_KEY", None)

    def _load_prefs_raw(self) -> Dict[str, Any]:
        raw = _read_json_dict(self._paths.prefs_file)
        out = dict(DEFAULT_PREFS)
        for k, default_val in DEFAULT_PREFS.items():
            if k in raw and isinstance(raw[k], type(default_val)):
                out[k] = raw[k]
        return out

    def get_bootstrap(self) -> Dict[str, Any]:
        import lora_indexer
        import model_indexer

        cfg = self._load_config_raw()
        prefs = self._load_prefs_raw()
        return {
            "ok": True,
            "mode": self._paths.mode,
            "app_info": {
                "version": TOOLBOX_VERSION,
                "repo_url": TOOLBOX_REPO_URL,
                "lora_schema_version": str(getattr(lora_indexer, "CATALOG_SCHEMA_VERSION", "")),
                "model_schema_version": str(getattr(model_indexer, "CATALOG_SCHEMA_VERSION", "")),
            },
            "paths": {
                "app_dir": str(self._paths.app_dir),
                "config_dir": str(self._paths.config_dir),
                "shared_config": str(self._paths.shared_config_file),
                "lora_workspace": str(self._paths.lora_workspace),
                "model_workspace": str(self._paths.model_workspace),
                "wizard_workspace": str(self._paths.wizard_workspace),
            },
            "config": cfg,
            "prefs": prefs,
            "lora_status": self._build_lora_status(cfg.get("LORA_DIR", "")),
            "model_status": self._build_model_status(cfg.get("MODEL_DIR", "")),
            "base_models": self._build_base_models_info(),
            "tasks": self._runner.get_active_summary(),
        }

    def save_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        import shared_config

        with self._config_lock:
            cfg = self._load_config_raw()
            for k in SUPPORTED_CONFIG_KEYS:
                if k in updates:
                    cfg[k] = str(updates[k] or "").strip()
            shared_config.save_shared_config(cfg, self._paths.shared_config_file)
            key = cfg.get("CIVITAI_API_KEY", "")
            if key:
                os.environ["CIVITAI_API_KEY"] = key
            else:
                os.environ.pop("CIVITAI_API_KEY", None)
        return {
            "ok": True,
            "config": cfg,
            "lora_status": self._build_lora_status(cfg.get("LORA_DIR", "")),
            "model_status": self._build_model_status(cfg.get("MODEL_DIR", "")),
        }

    def save_prefs(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._config_lock:
            prefs = self._load_prefs_raw()
            for k, default_val in DEFAULT_PREFS.items():
                if k in updates and isinstance(updates[k], type(default_val)):
                    prefs[k] = updates[k]
            _write_json_atomic(self._paths.prefs_file, prefs)
        return {"ok": True, "prefs": prefs}

    def test_llm_connection(self, url: str) -> Dict[str, Any]:
        base = str(url or "").strip().rstrip("/")
        if not base:
            return {"ok": False, "error": "URL is empty"}
        endpoint = base + "/models" if base.endswith("/v1") else base + "/v1/models"
        req = urllib.request.Request(endpoint, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                models: List[str] = []
                try:
                    data = json.loads(body)
                    if isinstance(data, dict) and isinstance(data.get("data"), list):
                        for item in data["data"]:
                            if isinstance(item, dict) and item.get("id"):
                                models.append(str(item["id"]))
                except Exception:
                    pass
                return {"ok": True, "status": resp.status, "models": models[:20]}
        except urllib.error.HTTPError as e:
            return {"ok": True, "status": e.code, "models": []}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Native File / Folder Dialogs & OS helpers
    # ------------------------------------------------------------------
    def pick_folder(self, title: str = "Select folder", initial_dir: str = "") -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "path": ""}
        import webview

        start_dir = initial_dir if initial_dir and Path(initial_dir).is_dir() else ""
        try:
            result = self._window.create_file_dialog(
                webview.FOLDER_DIALOG,
                directory=start_dir,
            )
        except TypeError:
            result = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=start_dir)
        if result and len(result) > 0:
            return {"ok": True, "path": str(result[0])}
        return {"ok": False, "path": ""}

    def pick_json_file(self, initial_dir: str = "") -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "path": ""}
        import webview

        start_dir = initial_dir if initial_dir and Path(initial_dir).is_dir() else ""
        file_types = ("JSON Files (*.json)", "All Files (*.*)")
        try:
            result = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                directory=start_dir,
                allow_multiple=False,
                file_types=file_types,
            )
        except TypeError:
            result = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                directory=start_dir,
                allow_multiple=False,
                file_types=file_types,
            )
        if result and len(result) > 0:
            return {"ok": True, "path": str(result[0])}
        return {"ok": False, "path": ""}

    def open_in_explorer(self, path_str: str) -> Dict[str, Any]:
        target = Path(str(path_str or "").strip())
        if not target.exists():
            return {"ok": False, "error": "Path does not exist"}
        try:
            if sys.platform == "win32":
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", str(target)])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(target)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def reveal_in_explorer(self, path_str: str) -> Dict[str, Any]:
        target = Path(str(path_str or "").strip())
        if not target.exists():
            return {"ok": False, "error": "Path does not exist"}
        try:
            if sys.platform == "win32":
                import subprocess
                subprocess.Popen(["explorer", "/select,", str(target.resolve())])
                return {"ok": True}
            return self.open_in_explorer(str(target.parent if target.is_file() else target))
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def has_running_tasks(self) -> bool:
        return self._runner.has_running_tasks()

    def export_config_bundle(self, include_api_key: bool = False) -> Dict[str, Any]:
        """Export shared config, UI preferences, and custom base models to a portable JSON file."""
        if self._window is None:
            return {"ok": False, "cancelled": True}
        import webview

        file_types = ("JSON Files (*.json)", "All Files (*.*)")
        try:
            result = self._window.create_file_dialog(
                webview.SAVE_DIALOG,
                save_filename="alchemist_toolbox_config.json",
                file_types=file_types,
            )
        except TypeError:
            result = self._window.create_file_dialog(
                webview.FileDialog.SAVE,
                save_filename="alchemist_toolbox_config.json",
                file_types=file_types,
            )
        if not result:
            return {"ok": False, "cancelled": True}
        out_path = Path(result[0] if isinstance(result, (list, tuple)) else str(result))
        if not out_path.suffix:
            out_path = out_path.with_suffix(".json")

        cfg = self._load_config_raw()
        if not include_api_key:
            cfg.pop("CIVITAI_API_KEY", None)
        prefs = self._load_prefs_raw()
        bm_local = _read_json_dict(self._paths.local_base_models_file)
        custom_bm = bm_local.get("custom_base_models") if isinstance(bm_local.get("custom_base_models"), list) else []
        bm_overrides = {
            k: bm_local[k]
            for k in ("aliases", "disabled_aliases", "renamed_base_models")
            if k in bm_local
        }

        bundle = {
            "format": "alchemist_toolbox_config",
            "version": 1,
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
            "includes_api_key": bool(include_api_key and cfg.get("CIVITAI_API_KEY")),
            "config": cfg,
            "prefs": prefs,
            "custom_base_models": custom_bm,
            "base_model_overrides": bm_overrides,
        }
        try:
            _write_json_atomic(out_path, bundle)
            return {"ok": True, "path": str(out_path), "includes_api_key": bundle["includes_api_key"]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def import_config_bundle(self, file_path: str = "") -> Dict[str, Any]:
        """Import a portable config JSON bundle into local config files."""
        import shared_config
        import lora_indexer
        import model_indexer

        target_str = str(file_path or "").strip()
        if not target_str:
            picked = self.pick_json_file("")
            if not picked.get("ok") or not picked.get("path"):
                return {"ok": False, "cancelled": True}
            target_str = picked["path"]

        src = Path(target_str)
        if not src.is_file():
            return {"ok": False, "error": f"File not found: {src}"}
        try:
            raw = json.loads(src.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            return {"ok": False, "error": f"Invalid JSON: {exc}"}
        if not isinstance(raw, dict):
            return {"ok": False, "error": "Invalid config file format."}

        # Support both full bundle format and plain shared_config.local.json dict.
        raw_cfg = raw.get("config") if isinstance(raw.get("config"), dict) else (
            raw if any(k in raw for k in SUPPORTED_CONFIG_KEYS) else {}
        )
        raw_prefs = raw.get("prefs") if isinstance(raw.get("prefs"), dict) else {}
        raw_bm = raw.get("custom_base_models")
        raw_bm_overrides = raw.get("base_model_overrides")

        with self._config_lock:
            cfg = self._load_config_raw()
            for k in SUPPORTED_CONFIG_KEYS:
                if k in raw_cfg:
                    val = str(raw_cfg[k] or "").strip()
                    # Do not wipe an existing API key when importing a bundle exported without keys.
                    if k == "CIVITAI_API_KEY" and not val and not raw.get("includes_api_key", False):
                        continue
                    cfg[k] = val
            shared_config.save_shared_config(cfg, self._paths.shared_config_file)
            key = cfg.get("CIVITAI_API_KEY", "")
            if key:
                os.environ["CIVITAI_API_KEY"] = key
            else:
                os.environ.pop("CIVITAI_API_KEY", None)

            if raw_prefs:
                prefs = self._load_prefs_raw()
                for k, default_val in DEFAULT_PREFS.items():
                    if k in raw_prefs and isinstance(raw_prefs[k], type(default_val)):
                        prefs[k] = raw_prefs[k]
                _write_json_atomic(self._paths.prefs_file, prefs)
            else:
                prefs = self._load_prefs_raw()

            if isinstance(raw_bm, list) or isinstance(raw_bm_overrides, dict):
                bm_data = _read_json_dict(self._paths.local_base_models_file)
                if isinstance(raw_bm, list):
                    bm_data["custom_base_models"] = raw_bm
                if isinstance(raw_bm_overrides, dict):
                    for ov_key in ("aliases", "disabled_aliases", "renamed_base_models"):
                        if ov_key in raw_bm_overrides:
                            bm_data[ov_key] = raw_bm_overrides[ov_key]
                        else:
                            bm_data.pop(ov_key, None)
                _write_json_atomic(self._paths.local_base_models_file, bm_data)
                lora_indexer.reload_base_model_config(
                    override_path=self._paths.lora_workspace / "base_models.json",
                    local_path=self._paths.local_base_models_file,
                )
                model_indexer.reload_base_model_config(
                    override_path=self._paths.model_workspace / "base_models.json",
                    local_path=self._paths.local_base_models_file,
                )

        return {
            "ok": True,
            "path": str(src),
            "config": cfg,
            "prefs": prefs,
            "lora_status": self._build_lora_status(cfg.get("LORA_DIR", "")),
            "model_status": self._build_model_status(cfg.get("MODEL_DIR", "")),
            "base_models": self._build_base_models_info(),
        }

    def copy_to_clipboard(self, text: str) -> Dict[str, Any]:
        import wizard

        ok = wizard._copy_to_clipboard(str(text or ""))
        return {"ok": bool(ok)}

    # ------------------------------------------------------------------
    # Custom Base Models (shared across lora_organizer & model_organizer)
    # ------------------------------------------------------------------
    def _compute_builtin_state(
        self, defaults_raw: Dict[str, Any], local_raw: Dict[str, Any]
    ) -> Tuple[List[str], Dict[str, List[str]], Dict[str, Dict[str, Any]], Dict[str, str], Dict[str, Dict[str, str]]]:
        """Compute effective built-in base models after applying local overrides."""
        raw_def_aliases = defaults_raw.get("aliases") if isinstance(defaults_raw.get("aliases"), dict) else {}
        raw_local_aliases = local_raw.get("aliases") if isinstance(local_raw.get("aliases"), dict) else {}
        raw_disabled = local_raw.get("disabled_aliases") if isinstance(local_raw.get("disabled_aliases"), list) else []
        raw_renames = (
            local_raw.get("renamed_base_models")
            if isinstance(local_raw.get("renamed_base_models"), dict)
            else {}
        )

        disabled_set = {str(x).strip().lower() for x in raw_disabled if str(x).strip()}
        rename_map = {
            str(k).strip().lower(): str(v).strip()
            for k, v in raw_renames.items()
            if str(k).strip() and str(v).strip()
        }
        local_alias_by_low: Dict[str, Tuple[str, str]] = {}
        for lk, lv in raw_local_aliases.items():
            lks = str(lk).strip()
            lvs = str(lv).strip()
            if lks and lvs:
                local_alias_by_low[lks.lower()] = (lks, lvs)

        # Preserve original built-in canonical order from defaults.
        orig_canonicals: List[str] = []
        orig_by_low: Dict[str, str] = {}
        default_keys_by_orig: Dict[str, Dict[str, str]] = {}
        for ak, av in raw_def_aliases.items():
            aks = str(ak).strip()
            avs = str(av).strip()
            if not avs:
                continue
            okey = avs.lower()
            if okey not in orig_by_low:
                orig_by_low[okey] = avs
                orig_canonicals.append(avs)
                default_keys_by_orig[avs] = {}
            orig = orig_by_low[okey]
            if aks:
                default_keys_by_orig[orig].setdefault(aks.lower(), aks)

        builtins: List[str] = []
        builtin_aliases: Dict[str, List[str]] = {}
        builtin_meta: Dict[str, Dict[str, Any]] = {}
        effective_to_orig: Dict[str, str] = {}
        seen_by_eff: Dict[str, set] = {}

        for orig in orig_canonicals:
            eff_name = rename_map.get(orig.lower(), orig)
            builtins.append(eff_name)
            builtin_aliases[eff_name] = []
            seen_by_eff[eff_name] = set()
            effective_to_orig[eff_name.lower()] = orig
            has_override = orig.lower() in rename_map and rename_map[orig.lower()] != orig

            for dk_low, dk_raw in default_keys_by_orig[orig].items():
                if dk_low in disabled_set:
                    has_override = True
                    continue
                if dk_low in local_alias_by_low:
                    loc_raw_key, loc_target = local_alias_by_low[dk_low]
                    has_override = True
                    if loc_target.lower() != eff_name.lower():
                        # Reassigned to a different base model in local overrides.
                        continue
                    display_key = loc_raw_key
                else:
                    display_key = dk_raw
                if display_key.lower() not in seen_by_eff[eff_name]:
                    seen_by_eff[eff_name].add(display_key.lower())
                    builtin_aliases[eff_name].append(display_key)

            builtin_meta[eff_name] = {
                "orig_name": orig,
                "overridden": has_override,
            }

        # Attach local alias additions/overrides targeting each effective built-in name.
        for loc_low, (loc_raw_key, loc_target) in local_alias_by_low.items():
            orig = effective_to_orig.get(loc_target.lower())
            if not orig:
                continue
            eff_name = rename_map.get(orig.lower(), orig)
            if loc_low not in seen_by_eff[eff_name]:
                seen_by_eff[eff_name].add(loc_low)
                builtin_aliases[eff_name].append(loc_raw_key)
            builtin_meta[eff_name]["overridden"] = True

        return (
            sorted(builtins, key=str.lower),
            builtin_aliases,
            builtin_meta,
            effective_to_orig,
            default_keys_by_orig,
        )

    def _reload_indexers_base_models(self) -> None:
        import lora_indexer
        import model_indexer

        lora_indexer.reload_base_model_config(
            override_path=self._paths.lora_workspace / "base_models.json",
            local_path=self._paths.local_base_models_file,
        )
        model_indexer.reload_base_model_config(
            override_path=self._paths.model_workspace / "base_models.json",
            local_path=self._paths.local_base_models_file,
        )

    def _build_base_models_info(self) -> Dict[str, Any]:
        defaults_raw = _read_json_dict(self._paths.default_base_models_file)
        local_raw = _read_json_dict(self._paths.local_base_models_file)
        builtins, builtin_aliases, builtin_meta, _, _ = self._compute_builtin_state(
            defaults_raw, local_raw
        )
        custom_entries: List[Dict[str, Any]] = []
        raw_custom = local_raw.get("custom_base_models")
        if isinstance(raw_custom, list):
            for item in raw_custom:
                if isinstance(item, str) and item.strip():
                    custom_entries.append({"name": item.strip(), "aliases": []})
                elif isinstance(item, dict) and item.get("name"):
                    al = item.get("aliases") if isinstance(item.get("aliases"), list) else []
                    custom_entries.append(
                        {"name": str(item["name"]).strip(), "aliases": [str(a).strip() for a in al if str(a).strip()]}
                    )
        return {
            "builtin": builtins,
            "builtin_aliases": builtin_aliases,
            "builtin_meta": builtin_meta,
            "custom": custom_entries,
            "local_file": str(self._paths.local_base_models_file),
        }

    def save_builtin_base_model(
        self, old_name: str, new_name: str, aliases: List[str]
    ) -> Dict[str, Any]:
        """Persist edits to a built-in base model into base_models.local.json (leaves default JSON untouched)."""
        import lora_indexer

        old_clean = str(old_name or "").strip()
        new_clean = str(new_name or "").strip()
        if not new_clean:
            return {"ok": False, "error_code": "empty_name", "error": "Base model name cannot be empty."}

        if not isinstance(aliases, list):
            return {"ok": False, "error_code": "invalid_aliases", "error": "Aliases must be a list."}

        cleaned_aliases: List[str] = []
        seen_self: set = set()
        for raw_a in aliases:
            a = str(raw_a or "").strip()
            if not a:
                return {"ok": False, "error_code": "empty_alias", "error": "Alias cannot be empty."}
            alow = a.lower()
            if alow in seen_self:
                return {
                    "ok": False,
                    "error_code": "dup_alias_self",
                    "value": a,
                    "error": f"Duplicate alias in list: {a}",
                }
            seen_self.add(alow)
            cleaned_aliases.append(a)

        with self._config_lock:
            defaults_raw = _read_json_dict(self._paths.default_base_models_file)
            local_raw = _read_json_dict(self._paths.local_base_models_file)
            builtins, builtin_aliases, _, effective_to_orig, default_keys_by_orig = (
                self._compute_builtin_state(defaults_raw, local_raw)
            )
            orig = effective_to_orig.get(old_clean.lower())
            if not orig:
                return {
                    "ok": False,
                    "error_code": "not_found",
                    "error": f"Built-in base model not found: {old_clean}",
                }

            # Validate canonical name collision against other built-in and custom base models.
            for other in builtins:
                if effective_to_orig.get(other.lower()) == orig:
                    continue
                if new_clean.lower() == other.lower():
                    return {
                        "ok": False,
                        "error_code": "dup_name",
                        "value": new_clean,
                        "conflict_with": other,
                        "conflict_kind": "builtin",
                        "error": f"Base model name conflicts with built-in model: {other}",
                    }

            other_alias_owner: Dict[str, Tuple[str, str]] = {}
            for other in builtins:
                if effective_to_orig.get(other.lower()) == orig:
                    continue
                for oa in builtin_aliases.get(other, []):
                    other_alias_owner.setdefault(oa.lower(), (other, "builtin"))

            custom_parsed = lora_indexer._parse_custom_base_models(local_raw.get("custom_base_models"))
            for cname, caliases in custom_parsed:
                if new_clean.lower() == cname.lower():
                    return {
                        "ok": False,
                        "error_code": "dup_name",
                        "value": new_clean,
                        "conflict_with": cname,
                        "conflict_kind": "custom",
                        "error": f"Base model name conflicts with custom model: {cname}",
                    }
                derived = lora_indexer._derive_custom_base_model_aliases(cname, caliases)
                for dk in derived.keys():
                    other_alias_owner.setdefault(dk, (cname, "custom"))

            for a in cleaned_aliases:
                hit = other_alias_owner.get(a.lower())
                if hit:
                    owner_name, owner_kind = hit
                    return {
                        "ok": False,
                        "error_code": "dup_alias_other",
                        "value": a,
                        "conflict_with": owner_name,
                        "conflict_kind": owner_kind,
                        "error": f"Alias '{a}' is already used by {owner_name}.",
                    }

            # Build minimal diff in local_raw.
            raw_renames = (
                dict(local_raw["renamed_base_models"])
                if isinstance(local_raw.get("renamed_base_models"), dict)
                else {}
            )
            renames_out = {
                str(k).strip(): str(v).strip()
                for k, v in raw_renames.items()
                if str(k).strip() and str(v).strip() and str(k).strip().lower() != orig.lower()
            }
            if new_clean != orig:
                renames_out[orig] = new_clean
            if renames_out:
                local_raw["renamed_base_models"] = renames_out
            else:
                local_raw.pop("renamed_base_models", None)

            default_keys_for_orig = default_keys_by_orig.get(orig, {})
            existing_disabled = {
                str(x).strip().lower()
                for x in (local_raw.get("disabled_aliases") if isinstance(local_raw.get("disabled_aliases"), list) else [])
                if str(x).strip()
            }
            disabled_out = existing_disabled - set(default_keys_for_orig.keys())
            for dk_low in default_keys_for_orig.keys():
                if dk_low not in seen_self:
                    disabled_out.add(dk_low)
            if disabled_out:
                local_raw["disabled_aliases"] = sorted(disabled_out)
            else:
                local_raw.pop("disabled_aliases", None)

            raw_local_aliases = (
                dict(local_raw["aliases"]) if isinstance(local_raw.get("aliases"), dict) else {}
            )
            aliases_out: Dict[str, str] = {}
            target_lows = {old_clean.lower(), orig.lower(), new_clean.lower()}
            for lk, lv in raw_local_aliases.items():
                lks = str(lk).strip()
                lvs = str(lv).strip()
                if not lks or not lvs:
                    continue
                if lvs.lower() in target_lows or lks.lower() in seen_self:
                    continue
                aliases_out[lks] = lvs
            for a in cleaned_aliases:
                dk_raw = default_keys_for_orig.get(a.lower())
                if dk_raw is not None and a == dk_raw:
                    continue
                aliases_out[a] = new_clean
            if aliases_out:
                local_raw["aliases"] = aliases_out
            else:
                local_raw.pop("aliases", None)

            _write_json_atomic(self._paths.local_base_models_file, local_raw)
            self._reload_indexers_base_models()

        return {
            "ok": True,
            "saved_name": new_clean,
            "path": str(self._paths.local_base_models_file),
            "base_models": self._build_base_models_info(),
        }

    def reset_builtin_base_model(self, name: str) -> Dict[str, Any]:
        """Clear local overrides for a single built-in base model."""
        clean = str(name or "").strip()
        with self._config_lock:
            defaults_raw = _read_json_dict(self._paths.default_base_models_file)
            local_raw = _read_json_dict(self._paths.local_base_models_file)
            _, _, _, effective_to_orig, default_keys_by_orig = self._compute_builtin_state(
                defaults_raw, local_raw
            )
            orig = effective_to_orig.get(clean.lower())
            if not orig:
                return {"ok": False, "error": f"Built-in base model not found: {clean}"}

            if isinstance(local_raw.get("renamed_base_models"), dict):
                renames_out = {
                    str(k).strip(): str(v).strip()
                    for k, v in local_raw["renamed_base_models"].items()
                    if str(k).strip() and str(v).strip() and str(k).strip().lower() != orig.lower()
                }
                if renames_out:
                    local_raw["renamed_base_models"] = renames_out
                else:
                    local_raw.pop("renamed_base_models", None)

            default_keys_for_orig = default_keys_by_orig.get(orig, {})
            if isinstance(local_raw.get("disabled_aliases"), list):
                disabled_out = sorted(
                    {
                        str(x).strip().lower()
                        for x in local_raw["disabled_aliases"]
                        if str(x).strip() and str(x).strip().lower() not in default_keys_for_orig
                    }
                )
                if disabled_out:
                    local_raw["disabled_aliases"] = disabled_out
                else:
                    local_raw.pop("disabled_aliases", None)

            if isinstance(local_raw.get("aliases"), dict):
                target_lows = {clean.lower(), orig.lower()}
                aliases_out = {
                    str(lk).strip(): str(lv).strip()
                    for lk, lv in local_raw["aliases"].items()
                    if str(lk).strip()
                    and str(lv).strip()
                    and str(lv).strip().lower() not in target_lows
                    and str(lk).strip().lower() not in default_keys_for_orig
                }
                if aliases_out:
                    local_raw["aliases"] = aliases_out
                else:
                    local_raw.pop("aliases", None)

            _write_json_atomic(self._paths.local_base_models_file, local_raw)
            self._reload_indexers_base_models()

        return {
            "ok": True,
            "restored_name": orig,
            "base_models": self._build_base_models_info(),
        }

    def add_custom_base_model(self, name: str, aliases_csv: str = "") -> Dict[str, Any]:
        import lora_indexer
        import model_indexer

        clean_name = str(name or "").strip()
        if not clean_name:
            return {"ok": False, "error": "Base model name cannot be empty."}
        extra = [
            a.strip()
            for a in str(aliases_csv or "").replace("，", ",").split(",")
            if a.strip()
        ]
        target = lora_indexer.register_custom_base_model(
            clean_name,
            extra_aliases=extra,
            config_path=self._paths.local_base_models_file,
        )
        model_indexer.reload_base_model_config(
            override_path=self._paths.model_workspace / "base_models.json",
            local_path=target,
        )
        return {"ok": True, "path": str(target), "base_models": self._build_base_models_info()}

    def remove_custom_base_model(self, name: str) -> Dict[str, Any]:
        import lora_indexer
        import model_indexer

        target = self._paths.local_base_models_file
        if not target.is_file():
            return {"ok": False, "error": "Local config file not found."}
        data = _read_json_dict(target)
        raw_custom = data.get("custom_base_models")
        if not isinstance(raw_custom, list):
            return {"ok": False, "error": "No custom base models to remove."}
        needle = str(name or "").strip().lower()
        new_list = []
        for item in raw_custom:
            ename = item.strip() if isinstance(item, str) else str((item or {}).get("name") or "").strip()
            if ename.lower() != needle:
                new_list.append(item)
        data["custom_base_models"] = new_list
        _write_json_atomic(target, data)
        lora_indexer.reload_base_model_config(
            override_path=self._paths.lora_workspace / "base_models.json",
            local_path=target,
        )
        model_indexer.reload_base_model_config(
            override_path=self._paths.model_workspace / "base_models.json",
            local_path=target,
        )
        return {"ok": True, "base_models": self._build_base_models_info()}

    # ------------------------------------------------------------------
    # Status Helpers
    # ------------------------------------------------------------------
    def _build_lora_status(self, lora_dir_str: str) -> Dict[str, Any]:
        lora_dir = Path(lora_dir_str) if lora_dir_str else None
        dir_ok = bool(lora_dir and lora_dir.is_dir())
        cat_file = self._paths.lora_catalog
        cats_file = self._paths.lora_categories
        mirror_file = lora_dir / ".pairing_catalog.json" if dir_ok and lora_dir else None
        cats_mirror = lora_dir / ".categories.json" if dir_ok and lora_dir else None
        manifest_file = self._paths.lora_manifest

        cat_data = _read_json_dict(cat_file)
        mirror_synced = False
        if mirror_file and cat_file.is_file() and mirror_file.is_file():
            try:
                mirror_synced = cat_file.read_bytes() == mirror_file.read_bytes()
            except OSError:
                mirror_synced = False

        categories_synced = False
        if cats_mirror and cats_mirror.is_file():
            if cats_file.is_file():
                try:
                    categories_synced = cats_file.read_bytes() == cats_mirror.read_bytes()
                except OSError:
                    categories_synced = False
            else:
                categories_synced = True

        cat_counts: Dict[str, int] = {}
        base_counts: Dict[str, int] = {}
        for entry in cat_data.values():
            if not isinstance(entry, dict):
                continue
            card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
            c = str(card.get("category") or "Concept_Other")
            b = str(card.get("base_model") or "Unknown")
            cat_counts[c] = cat_counts.get(c, 0) + 1
            base_counts[b] = base_counts.get(b, 0) + 1

        return {
            "dir_ok": dir_ok,
            "catalog_exists": cat_file.is_file(),
            "catalog_count": len(cat_data),
            "catalog_updated": _format_mtime(cat_file),
            "mirror_synced": mirror_synced,
            "categories_synced": categories_synced,
            "has_manifest": manifest_file.is_file(),
            "category_counts": dict(sorted(cat_counts.items(), key=lambda x: (-x[1], x[0]))),
            "base_counts": dict(sorted(base_counts.items(), key=lambda x: (-x[1], x[0]))),
        }

    def _build_model_status(self, model_dir_str: str) -> Dict[str, Any]:
        model_dir = Path(model_dir_str) if model_dir_str else None
        dir_ok = bool(model_dir and model_dir.is_dir())
        cat_file = self._paths.model_catalog
        mirror_file = model_dir / ".model_catalog.json" if dir_ok and model_dir else None
        manifest_file = self._paths.model_manifest

        cat_data = _read_json_dict(cat_file)
        mirror_synced = False
        if mirror_file and cat_file.is_file() and mirror_file.is_file():
            try:
                mirror_synced = cat_file.read_bytes() == mirror_file.read_bytes()
            except OSError:
                mirror_synced = False

        base_counts: Dict[str, int] = {}
        for entry in cat_data.values():
            if not isinstance(entry, dict):
                continue
            card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
            b = str(card.get("base_model") or "Unknown")
            base_counts[b] = base_counts.get(b, 0) + 1

        return {
            "dir_ok": dir_ok,
            "catalog_exists": cat_file.is_file(),
            "catalog_count": len(cat_data),
            "catalog_updated": _format_mtime(cat_file),
            "mirror_synced": mirror_synced,
            "has_manifest": manifest_file.is_file(),
            "base_counts": dict(sorted(base_counts.items(), key=lambda x: (-x[1], x[0]))),
        }

    def refresh_statuses(self) -> Dict[str, Any]:
        cfg = self._load_config_raw()
        return {
            "ok": True,
            "lora_status": self._build_lora_status(cfg.get("LORA_DIR", "")),
            "model_status": self._build_model_status(cfg.get("MODEL_DIR", "")),
            "tasks": self._runner.get_active_summary(),
        }

    # ------------------------------------------------------------------
    # KPI Diagnostics & Mirror Sync Helpers
    # ------------------------------------------------------------------
    def _file_info(self, path: Path | None, is_categories: bool = False) -> Dict[str, Any]:
        if path is None or not path.is_file():
            return {
                "path": str(path) if path else "",
                "exists": False,
                "size": 0,
                "mtime": "",
                "count": 0,
            }
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        raw = _read_json_dict(path)
        if is_categories:
            cats = raw.get("categories") if isinstance(raw.get("categories"), dict) else {}
            count = len(cats)
        else:
            count = len(raw)
        return {
            "path": str(path),
            "exists": True,
            "size": size,
            "mtime": _format_mtime(path),
            "count": count,
        }

    def get_index_summary(self, kind: str) -> Dict[str, Any]:
        is_lora = str(kind or "").strip().lower() == "lora"
        cfg = self._load_config_raw()
        dir_str = cfg.get("LORA_DIR", "") if is_lora else cfg.get("MODEL_DIR", "")
        cat_file = self._paths.lora_catalog if is_lora else self._paths.model_catalog
        if is_lora:
            import lora_indexer
            exts = {e.lower() for e in lora_indexer.SUPPORTED_LORA_EXTENSIONS}
        else:
            import model_indexer
            exts = {e.lower() for e in model_indexer.SUPPORTED_MODEL_EXTENSIONS}

        cat_data = _read_json_dict(cat_file)
        cat_keys = {k.replace("\\", "/").strip("/") for k in cat_data.keys() if isinstance(k, str)}
        meta_sources: Dict[str, int] = {}
        for entry in cat_data.values():
            if not isinstance(entry, dict):
                continue
            src = str(entry.get("meta_source") or "unknown").strip() or "unknown"
            meta_sources[src] = meta_sources.get(src, 0) + 1

        root = Path(dir_str).resolve() if dir_str else None
        dir_ok = bool(root and root.is_dir())
        disk_rels: set[str] = set()
        disk_total_bytes = 0
        if dir_ok and root is not None:
            for p in root.rglob("*"):
                if not p.is_file() or p.suffix.lower() not in exts:
                    continue
                try:
                    rel_parts = p.relative_to(root).parts
                except ValueError:
                    continue
                if any(part.startswith(".") for part in rel_parts):
                    continue
                disk_rels.add(p.relative_to(root).as_posix())
                try:
                    disk_total_bytes += p.stat().st_size
                except OSError:
                    pass

        unindexed = sorted(disk_rels - cat_keys, key=str.lower)
        stale = sorted(cat_keys - disk_rels, key=str.lower) if dir_ok else []
        indexed_on_disk = len(disk_rels & cat_keys) if dir_ok else len(cat_keys)

        return {
            "ok": True,
            "kind": "lora" if is_lora else "model",
            "dir_ok": dir_ok,
            "root": str(root) if root else "",
            "catalog_path": str(cat_file),
            "catalog_exists": cat_file.is_file(),
            "catalog_updated": _format_mtime(cat_file),
            "catalog_size": cat_file.stat().st_size if cat_file.is_file() else 0,
            "catalog_count": len(cat_data),
            "disk_total": len(disk_rels),
            "disk_total_bytes": disk_total_bytes,
            "indexed_count": indexed_on_disk,
            "unindexed_count": len(unindexed),
            "stale_count": len(stale),
            "unindexed_sample": unindexed[:30],
            "stale_sample": stale[:30],
            "meta_source_counts": dict(sorted(meta_sources.items(), key=lambda x: (-x[1], x[0]))),
        }

    def get_mirror_status(self, kind: str, target: str = "catalog") -> Dict[str, Any]:
        is_lora = str(kind or "").strip().lower() == "lora"
        is_cats = is_lora and str(target or "catalog").strip().lower() == "categories"
        cfg = self._load_config_raw()
        dir_str = cfg.get("LORA_DIR", "") if is_lora else cfg.get("MODEL_DIR", "")
        root = Path(dir_str).resolve() if dir_str else None
        dir_ok = bool(root and root.is_dir())

        if is_cats:
            ws_file = self._paths.lora_categories
            mirror_file = (root / ".categories.json") if dir_ok and root else None
        elif is_lora:
            ws_file = self._paths.lora_catalog
            mirror_file = (root / ".pairing_catalog.json") if dir_ok and root else None
        else:
            ws_file = self._paths.model_catalog
            mirror_file = (root / ".model_catalog.json") if dir_ok and root else None

        ws_info = self._file_info(ws_file, is_categories=is_cats)
        m_info = self._file_info(mirror_file, is_categories=is_cats)

        synced = False
        if ws_info["exists"] and m_info["exists"] and mirror_file is not None:
            try:
                synced = ws_file.read_bytes() == mirror_file.read_bytes()
            except OSError:
                synced = False

        only_ws: List[str] = []
        only_mirror: List[str] = []
        changed: List[str] = []
        if ws_info["exists"] or m_info["exists"]:
            ws_raw = _read_json_dict(ws_file) if ws_info["exists"] else {}
            m_raw = _read_json_dict(mirror_file) if (m_info["exists"] and mirror_file is not None) else {}
            if is_cats:
                ws_map = ws_raw.get("categories") if isinstance(ws_raw.get("categories"), dict) else {}
                m_map = m_raw.get("categories") if isinstance(m_raw.get("categories"), dict) else {}
            else:
                ws_map = ws_raw
                m_map = m_raw
            ws_keys = set(ws_map.keys())
            m_keys = set(m_map.keys())
            only_ws = sorted(ws_keys - m_keys, key=str.lower)
            only_mirror = sorted(m_keys - ws_keys, key=str.lower)
            changed = sorted(k for k in (ws_keys & m_keys) if ws_map.get(k) != m_map.get(k))

        return {
            "ok": True,
            "kind": "lora" if is_lora else "model",
            "target": "categories" if is_cats else "catalog",
            "dir_ok": dir_ok,
            "synced": synced,
            "workspace": ws_info,
            "mirror": m_info,
            "diff": {
                "only_workspace": len(only_ws),
                "only_mirror": len(only_mirror),
                "changed": len(changed),
                "sample_only_workspace": only_ws[:15],
                "sample_only_mirror": only_mirror[:15],
                "sample_changed": changed[:15],
            },
        }

    def sync_mirror_file(self, kind: str, target: str = "catalog") -> Dict[str, Any]:
        is_lora = str(kind or "").strip().lower() == "lora"
        is_cats = is_lora and str(target or "catalog").strip().lower() == "categories"
        cfg = self._load_config_raw()
        dir_str = cfg.get("LORA_DIR", "") if is_lora else cfg.get("MODEL_DIR", "")
        if not dir_str or not Path(dir_str).is_dir():
            return {"ok": False, "error": "Target directory is not configured or does not exist."}
        root = Path(dir_str).resolve()

        if is_cats:
            ws_file = self._paths.lora_categories
            mirror_file = root / ".categories.json"
        elif is_lora:
            ws_file = self._paths.lora_catalog
            mirror_file = root / ".pairing_catalog.json"
        else:
            ws_file = self._paths.model_catalog
            mirror_file = root / ".model_catalog.json"

        if not ws_file.is_file():
            return {"ok": False, "error": f"Workspace file not found: {ws_file.name}"}

        try:
            raw_bytes = ws_file.read_bytes()
            tmp = mirror_file.with_name(f"{mirror_file.name}.{os.getpid()}.tmp")
            tmp.write_bytes(raw_bytes)
            os.replace(tmp, mirror_file)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        return {
            "ok": True,
            "path": str(mirror_file),
            "mirror_status": self.get_mirror_status(kind, target),
            "lora_status": self._build_lora_status(cfg.get("LORA_DIR", "")) if is_lora else None,
            "model_status": self._build_model_status(cfg.get("MODEL_DIR", "")) if not is_lora else None,
        }

    def get_categories_overview(self) -> Dict[str, Any]:
        cfg = self._load_config_raw()
        lora_dir_str = cfg.get("LORA_DIR", "")
        lora_dir = Path(lora_dir_str).resolve() if lora_dir_str else None
        cats_mirror = (lora_dir / ".categories.json") if (lora_dir and lora_dir.is_dir()) else None
        cats_file = self._paths.lora_categories
        source = cats_file if cats_file.is_file() else (cats_mirror if (cats_mirror and cats_mirror.is_file()) else None)
        raw_cats = _read_json_dict(source) if source else {}
        cats_map = raw_cats.get("categories") if isinstance(raw_cats.get("categories"), dict) else {}
        fallback_cat = str(raw_cats.get("fallback_category") or "")

        cat_data = _read_json_dict(self._paths.lora_catalog)
        counts: Dict[str, int] = {}
        for entry in cat_data.values():
            if not isinstance(entry, dict):
                continue
            card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
            c = str(card.get("category") or "Concept_Other")
            counts[c] = counts.get(c, 0) + 1

        items: List[Dict[str, Any]] = []
        for k, desc in cats_map.items():
            items.append(
                {
                    "key": str(k),
                    "description": str(desc or ""),
                    "count": counts.get(str(k), 0),
                    "is_fallback": str(k) == fallback_cat,
                }
            )
        return {
            "ok": True,
            "source_path": str(source) if source else "",
            "fallback_category": fallback_cat,
            "categories": items,
            "mirror_status": self.get_mirror_status("lora", "categories"),
        }

    def get_model_base_breakdown(self) -> Dict[str, Any]:
        cfg = self._load_config_raw()
        model_dir_str = cfg.get("MODEL_DIR", "")
        root = Path(model_dir_str).resolve() if model_dir_str else None
        dir_ok = bool(root and root.is_dir())
        cat_file = self._paths.model_catalog
        mirror_file = (root / ".model_catalog.json") if (dir_ok and root) else None
        source = cat_file if cat_file.is_file() else (mirror_file if (mirror_file and mirror_file.is_file()) else None)
        catalog = _read_json_dict(source) if source else {}

        buckets: Dict[str, Dict[str, int]] = {}
        total_count = 0
        total_bytes = 0
        for rel, entry in catalog.items():
            if not isinstance(entry, dict):
                continue
            card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
            base = str(card.get("base_model") or "Unknown")
            size = 0
            if dir_ok and root is not None:
                fp = root / str(rel).replace("\\", "/")
                if fp.is_file():
                    try:
                        size = fp.stat().st_size
                    except OSError:
                        size = 0
            b = buckets.setdefault(base, {"count": 0, "bytes": 0})
            b["count"] += 1
            b["bytes"] += size
            total_count += 1
            total_bytes += size

        items = [
            {
                "base_model": k,
                "count": v["count"],
                "bytes": v["bytes"],
                "pct": round((v["count"] / total_count) * 100, 1) if total_count else 0.0,
            }
            for k, v in buckets.items()
        ]
        items.sort(key=lambda x: (-x["count"], -x["bytes"], x["base_model"].lower()))
        return {
            "ok": True,
            "total_count": total_count,
            "total_bytes": total_bytes,
            "items": items,
        }

    # ------------------------------------------------------------------
    # Task Polling & Stop
    # ------------------------------------------------------------------
    def poll_task(self, task_id: str, cursor: int = 0) -> Dict[str, Any]:
        return self._runner.poll_task(task_id, cursor)

    def stop_task(self, task_id: str) -> Dict[str, Any]:
        return self._runner.stop_task(task_id)

    def _build_tree_payload(self, kind: str) -> Dict[str, Any]:
        is_lora = kind == "lora"
        cfg = self._load_config_raw()
        dir_str = cfg.get("LORA_DIR", "") if is_lora else cfg.get("MODEL_DIR", "")
        if not dir_str or not Path(dir_str).is_dir():
            return {"ok": False, "error": "Directory is not configured or does not exist."}

        root = Path(dir_str).resolve()
        if is_lora:
            import lora_indexer
            import lora_organizer
            exts = {e.lower() for e in lora_indexer.SUPPORTED_LORA_EXTENSIONS}
            sidecar_fn = lora_organizer.find_sidecar_files
            cat_file = self._paths.lora_catalog
            mirror_file = root / ".pairing_catalog.json"
        else:
            import model_indexer
            import model_organizer
            exts = {e.lower() for e in model_indexer.SUPPORTED_MODEL_EXTENSIONS}
            sidecar_fn = model_organizer.find_sidecar_files
            cat_file = self._paths.model_catalog
            mirror_file = root / ".model_catalog.json"

        source = cat_file if cat_file.is_file() else mirror_file
        catalog = _read_json_dict(source) if source.is_file() else {}

        stats = {
            "dirs": 0,
            "files": 0,
            "indexed": 0,
            "total_bytes": 0,
            "truncated": False,
        }
        max_files = 3000
        max_depth = 10

        def _walk(dir_path: Path, depth: int) -> List[Dict[str, Any]]:
            nodes: List[Dict[str, Any]] = []
            try:
                entries = sorted(
                    dir_path.iterdir(),
                    key=lambda p: (not p.is_dir(), p.name.lower()),
                )
            except OSError:
                return nodes

            for item in entries:
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    if depth >= max_depth:
                        continue
                    children = _walk(item, depth + 1)
                    file_count = sum(
                        c.get("file_count", 1) if c["type"] == "dir" else 1
                        for c in children
                    )
                    dir_size = sum(c.get("size", 0) for c in children)
                    # Include directory even if empty so users see the real disk layout.
                    stats["dirs"] += 1
                    nodes.append(
                        {
                            "name": item.name,
                            "rel_path": item.relative_to(root).as_posix(),
                            "type": "dir",
                            "size": dir_size,
                            "file_count": file_count,
                            "children": children,
                        }
                    )
                elif item.is_file() and item.suffix.lower() in exts:
                    if stats["files"] >= max_files:
                        stats["truncated"] = True
                        continue
                    rel = item.relative_to(root).as_posix()
                    try:
                        fsize = item.stat().st_size
                    except OSError:
                        fsize = 0
                    stats["files"] += 1
                    stats["total_bytes"] += fsize
                    entry = catalog.get(rel)
                    is_indexed = isinstance(entry, dict)
                    if is_indexed:
                        stats["indexed"] += 1
                    card = entry.get("card") if is_indexed and isinstance(entry.get("card"), dict) else {}
                    sidecar_list = sidecar_fn(item)
                    sidecar_names = sorted(p.name for p in sidecar_list)
                    nodes.append(
                        {
                            "name": item.name,
                            "rel_path": rel,
                            "type": "file",
                            "size": fsize,
                            "sidecars": len(sidecar_names),
                            "sidecar_files": sidecar_names,
                            "indexed": is_indexed,
                            "base_model": str(card.get("base_model") or "") if is_indexed else "",
                            "category": str(card.get("category") or "") if (is_lora and is_indexed) else "",
                            "is_nsfw": bool(card.get("is_nsfw", False)) if (is_lora and is_indexed) else False,
                        }
                    )
            return nodes

        children = _walk(root, 0)
        return {
            "ok": True,
            "root": str(root),
            "root_name": root.name or str(root),
            "children": children,
            "stats": stats,
        }

    def get_directory_tree(self, kind: str) -> Dict[str, Any]:
        norm = "lora" if str(kind or "").strip().lower() == "lora" else "model"
        return self._build_tree_payload(norm)

    def get_entry_detail(self, kind: str, rel_path: str) -> Dict[str, Any]:
        is_lora = str(kind or "").strip().lower() == "lora"
        cfg = self._load_config_raw()
        dir_str = cfg.get("LORA_DIR", "") if is_lora else cfg.get("MODEL_DIR", "")
        if not dir_str or not Path(dir_str).is_dir():
            return {"ok": False, "error": "Directory is not configured or does not exist."}
        root = Path(dir_str).resolve()
        rel_norm = str(rel_path or "").replace("\\", "/").strip("/")
        file_path = (root / rel_norm).resolve()
        if not file_path.is_file() or root not in file_path.parents:
            return {"ok": False, "error": "File not found."}

        if is_lora:
            import lora_organizer
            sidecar_fn = lora_organizer.find_sidecar_files
            cat_file = self._paths.lora_catalog
            mirror_file = root / ".pairing_catalog.json"
        else:
            import model_organizer
            sidecar_fn = model_organizer.find_sidecar_files
            cat_file = self._paths.model_catalog
            mirror_file = root / ".model_catalog.json"

        source = cat_file if cat_file.is_file() else mirror_file
        catalog = _read_json_dict(source) if source.is_file() else {}
        entry = catalog.get(rel_norm) if isinstance(catalog.get(rel_norm), dict) else None
        card = entry.get("card") if entry and isinstance(entry.get("card"), dict) else {}
        civitai = entry.get("civitai") if entry and isinstance(entry.get("civitai"), dict) else {}
        try:
            st = file_path.stat()
            size_bytes = st.st_size
            mtime_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
        except OSError:
            size_bytes = 0
            mtime_str = ""
        sidecars = sorted(p.name for p in sidecar_fn(file_path))

        raw_triggers = card.get("triggers") or card.get("trigger_words") or []
        if isinstance(raw_triggers, str):
            triggers = [t.strip() for t in raw_triggers.split(",") if t.strip()]
        elif isinstance(raw_triggers, list):
            triggers = [str(t).strip() for t in raw_triggers if str(t).strip()]
        else:
            triggers = []

        return {
            "ok": True,
            "kind": "lora" if is_lora else "model",
            "name": file_path.name,
            "rel_path": rel_norm,
            "abs_path": str(file_path),
            "size": size_bytes,
            "mtime": mtime_str,
            "sidecars": sidecars,
            "indexed": entry is not None,
            "meta_source": str(entry.get("meta_source") or "") if entry else "",
            "sha256": str(entry.get("sha256") or "") if entry else "",
            "semantic_hash": str(entry.get("semantic_hash") or "") if entry else "",
            "card": {
                "base_model": str(card.get("base_model") or ""),
                "category": str(card.get("category") or ""),
                "is_nsfw": bool(card.get("is_nsfw", False)),
                "summary": str(card.get("summary") or card.get("description") or card.get("purpose") or ""),
                "triggers": triggers,
                "recommended_weight": str(card.get("recommended_weight") or card.get("weight") or ""),
                "weight_range": str(card.get("weight_range") or "").strip(),
                "notes": str(card.get("notes") or card.get("usage_notes") or ""),
            },
            "civitai": {
                "model_name": str(civitai.get("model_name") or civitai.get("name") or ""),
                "version_name": str(civitai.get("version_name") or ""),
                "url": str(civitai.get("url") or civitai.get("model_url") or ""),
            },
        }

    # ------------------------------------------------------------------
    # Tool 1: LoRA Organizer
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_llm_timeout_sec(cfg: Dict[str, str], default: float = 90.0) -> float:
        raw = str(cfg.get("LLM_TIMEOUT_SEC") or "").strip()
        if not raw:
            return default
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return default
        if val != val or val in (float("inf"), float("-inf")):
            return default
        return max(10.0, val)

    @staticmethod
    def _clean_target_paths(opts: Dict[str, Any]) -> Tuple[List[str] | None, str]:
        if "target_paths" not in opts or opts["target_paths"] is None:
            return None, ""
        raw = opts["target_paths"]
        if not isinstance(raw, list):
            return None, "target_paths must be a list of relative file paths."
        cleaned: List[str] = []
        seen: set[str] = set()
        for item in raw:
            rel = str(item or "").strip().replace("\\", "/")
            while rel.startswith("./"):
                rel = rel[2:]
            rel = rel.strip("/")
            if rel and rel not in seen:
                seen.add(rel)
                cleaned.append(rel)
        if not cleaned:
            return None, "No target files selected."
        return cleaned, ""

    def run_lora_index(self, options: Dict[str, Any] | None = None) -> Dict[str, Any]:
        import lora_indexer

        opts = options or {}
        target_paths, target_err = self._clean_target_paths(opts)
        if target_err:
            return {"ok": False, "error": target_err}
        cfg = self._load_config_raw()
        lora_dir = cfg.get("LORA_DIR", "")
        if not lora_dir or not Path(lora_dir).is_dir():
            return {"ok": False, "error": "LoRA directory is not configured or does not exist."}
        llm_url = cfg.get("LLM_URL") or "http://127.0.0.1:11434/v1"
        llm_model = cfg.get("LLM_MODEL") or "qwen4"
        llm_timeout = self._resolve_llm_timeout_sec(cfg)
        lang = str(opts.get("lang") or self._load_prefs_raw().get("ui_lang") or "zh")
        force = False if target_paths is not None else bool(opts.get("force", False))
        reclassify_other = False if target_paths is not None else bool(opts.get("reclassify_other", False))

        def _job(stop_event: threading.Event, progress_cb: Any) -> Dict[str, Any]:
            self._sync_env_civitai_key()
            res = lora_indexer.build_pairing_catalog(
                lora_dir=lora_dir,
                catalog_path=self._paths.lora_catalog,
                llm_base_url=llm_url,
                llm_model=llm_model,
                categories_path=self._paths.lora_categories,
                lang=lang,
                force=force,
                reclassify_other=reclassify_other,
                target_rel_paths=target_paths,
                stop_event=stop_event,
                progress_cb=progress_cb,
                llm_timeout=llm_timeout,
            )
            return {
                "total": len(res),
                "lora_status": self._build_lora_status(lora_dir),
            }

        return self._runner.start_task("lora", "index", _job)

    def preview_lora_organize(
        self,
        group_by_base_model: bool = True,
        separate_nsfw: bool = True,
    ) -> Dict[str, Any]:
        import lora_organizer

        cfg = self._load_config_raw()
        lora_dir_str = cfg.get("LORA_DIR", "")
        if not lora_dir_str or not Path(lora_dir_str).is_dir():
            return {"ok": False, "error": "LoRA directory is not configured or does not exist."}
        root = Path(lora_dir_str).resolve()
        cat_file = self._paths.lora_catalog
        mirror_file = root / ".pairing_catalog.json"
        source = cat_file if cat_file.is_file() else mirror_file
        if not source.is_file():
            return {"ok": False, "error": "Index file not found. Run Index first."}

        catalog = _read_json_dict(source)
        items: List[Dict[str, Any]] = []
        stats = {"move": 0, "same": 0, "conflict": 0, "missing": 0}
        for old_rel, entry in sorted(catalog.items()):
            if not isinstance(entry, dict):
                continue
            src_sf = (root / old_rel).resolve()
            card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
            base_raw = str(card.get("base_model") or "Unknown")
            cat_raw = str(card.get("category") or "Concept_Other")
            is_nsfw = bool(card.get("is_nsfw", False))
            base_folder = lora_organizer.sanitize_folder_name(base_raw, "Unknown")
            cat_folder = lora_organizer.sanitize_folder_name(cat_raw, "Concept_Other")

            parts: List[str] = []
            if group_by_base_model:
                parts.append(base_folder)
            if separate_nsfw and is_nsfw:
                parts.append("NSFW")
            parts.append(cat_folder)
            target_dir = root.joinpath(*parts)
            dst_sf = target_dir / src_sf.name
            new_rel = dst_sf.relative_to(root).as_posix()

            if not src_sf.exists():
                status = "missing"
                sidecars = 0
            elif src_sf == dst_sf:
                status = "same"
                sidecars = len(lora_organizer.find_sidecar_files(src_sf))
            elif dst_sf.exists():
                status = "conflict"
                sidecars = len(lora_organizer.find_sidecar_files(src_sf))
            else:
                status = "move"
                sidecars = len(lora_organizer.find_sidecar_files(src_sf))
            stats[status] += 1
            items.append(
                {
                    "src": old_rel,
                    "dst": new_rel,
                    "base_model": base_raw,
                    "category": cat_raw,
                    "is_nsfw": is_nsfw,
                    "sidecars": sidecars,
                    "status": status,
                }
            )
        return {"ok": True, "items": items, "stats": stats}

    def run_lora_organize(
        self,
        group_by_base_model: bool = True,
        separate_nsfw: bool = True,
    ) -> Dict[str, Any]:
        import lora_organizer

        cfg = self._load_config_raw()
        lora_dir = cfg.get("LORA_DIR", "")
        if not lora_dir or not Path(lora_dir).is_dir():
            return {"ok": False, "error": "LoRA directory is not configured or does not exist."}

        def _job(_stop_event: threading.Event) -> Dict[str, Any]:
            records = lora_organizer.organize_loras(
                lora_dir=lora_dir,
                catalog_path=self._paths.lora_catalog,
                manifest_path=self._paths.lora_manifest,
                group_by_base_model=bool(group_by_base_model),
                separate_nsfw=bool(separate_nsfw),
                dry_run=False,
            )
            return {
                "moved": len(records),
                "lora_status": self._build_lora_status(lora_dir),
            }

        return self._runner.start_task("lora", "organize", _job)

    def preview_rollback(self, kind: str) -> Dict[str, Any]:
        """Read-only preview of undo_organize() showing post-rollback folder layout and file statuses."""
        is_lora = kind == "lora"
        cfg = self._load_config_raw()
        dir_str = cfg.get("LORA_DIR", "") if is_lora else cfg.get("MODEL_DIR", "")
        manifest_file = self._paths.lora_manifest if is_lora else self._paths.model_manifest
        dir_ok = bool(dir_str and Path(dir_str).is_dir())

        empty_stats = {
            "total": 0,
            "restore": 0,
            "already_at_src": 0,
            "conflict": 0,
            "missing": 0,
            "main_files": 0,
            "sidecar_files": 0,
        }
        if not manifest_file.is_file():
            return {
                "ok": True,
                "kind": kind,
                "dir_ok": dir_ok,
                "has_manifest": False,
                "manifest_path": str(manifest_file),
                "stats": empty_stats,
                "items": [],
                "tree": [],
            }

        try:
            raw_records = json.loads(manifest_file.read_text(encoding="utf-8"))
        except Exception as e:
            return {"ok": False, "error": f"Failed to read rollback log: {e}"}

        if not isinstance(raw_records, list) or not raw_records:
            return {
                "ok": True,
                "kind": kind,
                "dir_ok": dir_ok,
                "has_manifest": False,
                "manifest_path": str(manifest_file),
                "stats": empty_stats,
                "items": [],
                "tree": [],
            }

        if not dir_ok:
            return {
                "ok": False,
                "error": (
                    "LoRA directory is not configured or does not exist."
                    if is_lora
                    else "Model directory is not configured or does not exist."
                ),
            }

        root = Path(dir_str).resolve()
        model_exts = {".safetensors", ".ckpt", ".pt", ".bin", ".pth"}
        stats = dict(empty_stats)
        raw_items: List[Dict[str, Any]] = []

        for rec in reversed(raw_records):
            if not isinstance(rec, dict):
                continue
            src_rel = str(rec.get("src") or "").replace("\\", "/").strip()
            dst_rel = str(rec.get("dst") or "").replace("\\", "/").strip()
            if not src_rel or not dst_rel:
                continue
            src_path = root / src_rel
            dst_path = root / dst_rel
            dst_exists = dst_path.exists()
            src_exists = src_path.exists()
            if dst_exists and not src_exists:
                status = "restore"
            elif dst_exists and src_exists:
                status = "conflict"
            elif src_exists:
                status = "already_at_src"
            else:
                status = "missing"

            is_model = Path(src_rel).suffix.lower() in model_exts
            stats["total"] += 1
            stats[status] += 1
            if is_model:
                stats["main_files"] += 1
            else:
                stats["sidecar_files"] += 1

            raw_items.append(
                {
                    "src": src_rel,
                    "dst": dst_rel,
                    "status": status,
                    "is_model": is_model,
                    "sidecars": [],
                }
            )

        # Group sidecar records under their matching main model file in the restored folder.
        main_by_dir: Dict[str, List[Dict[str, Any]]] = {}
        grouped_items: List[Dict[str, Any]] = []
        sidecar_items: List[Dict[str, Any]] = []

        for it in raw_items:
            if it["is_model"]:
                parent_rel = Path(it["src"]).parent.as_posix()
                main_by_dir.setdefault(parent_rel, []).append(it)
                grouped_items.append(it)
            else:
                sidecar_items.append(it)

        for sc in sidecar_items:
            sc_p = Path(sc["src"])
            parent_rel = sc_p.parent.as_posix()
            matched_main = None
            for cand in main_by_dir.get(parent_rel, []):
                m_stem = Path(cand["src"]).stem
                if sc_p.stem == m_stem or sc_p.name.startswith(m_stem + "."):
                    matched_main = cand
                    break
            if matched_main is not None:
                matched_main["sidecars"].append(
                    {
                        "name": sc_p.name,
                        "src": sc["src"],
                        "dst": sc["dst"],
                        "status": sc["status"],
                    }
                )
            else:
                grouped_items.append(sc)

        grouped_items.sort(key=lambda x: x["src"].lower())

        # Build a nested directory tree representing the restored target layout.
        root_node: Dict[str, Any] = {"dirs": {}, "files": []}
        for it in grouped_items:
            parts = [p for p in Path(it["src"]).parts if p and p != "."]
            if not parts:
                continue
            cur = root_node
            for idx, seg in enumerate(parts[:-1]):
                rel_dir = "/".join(parts[: idx + 1])
                if seg not in cur["dirs"]:
                    cur["dirs"][seg] = {"name": seg, "rel_path": rel_dir, "dirs": {}, "files": []}
                cur = cur["dirs"][seg]
            cur["files"].append(it)

        def _finalize_tree(node: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int, int]:
            out: List[Dict[str, Any]] = []
            total_files = 0
            total_sidecars = 0
            for dname in sorted(node["dirs"], key=str.lower):
                dnode = node["dirs"][dname]
                children, fc, sc_c = _finalize_tree(dnode)
                total_files += fc
                total_sidecars += sc_c
                out.append(
                    {
                        "type": "dir",
                        "name": dnode["name"],
                        "rel_path": dnode["rel_path"],
                        "file_count": fc,
                        "sidecar_count": sc_c,
                        "children": children,
                    }
                )
            for fitem in sorted(node["files"], key=lambda x: Path(x["src"]).name.lower()):
                sc_count = len(fitem.get("sidecars") or [])
                total_files += 1
                total_sidecars += sc_count
                out.append(
                    {
                        "type": "file",
                        "name": Path(fitem["src"]).name,
                        "src": fitem["src"],
                        "dst": fitem["dst"],
                        "status": fitem["status"],
                        "is_model": fitem["is_model"],
                        "sidecar_count": sc_count,
                        "sidecars": fitem["sidecars"],
                    }
                )
            return out, total_files, total_sidecars

        tree_nodes, _, _ = _finalize_tree(root_node)

        return {
            "ok": True,
            "kind": kind,
            "dir_ok": dir_ok,
            "has_manifest": True,
            "manifest_path": str(manifest_file),
            "stats": stats,
            "items": grouped_items,
            "tree": tree_nodes,
        }

    def run_lora_undo(self) -> Dict[str, Any]:
        import lora_organizer

        cfg = self._load_config_raw()
        lora_dir = cfg.get("LORA_DIR", "")
        if not lora_dir or not Path(lora_dir).is_dir():
            return {"ok": False, "error": "LoRA directory is not configured or does not exist."}

        def _job(_stop_event: threading.Event) -> Dict[str, Any]:
            lora_organizer.undo_organize(
                lora_dir=lora_dir,
                catalog_path=self._paths.lora_catalog,
                manifest_path=self._paths.lora_manifest,
            )
            return {"lora_status": self._build_lora_status(lora_dir)}

        return self._runner.start_task("lora", "undo", _job)

    # ------------------------------------------------------------------
    # Tool 2: Model Organizer
    # ------------------------------------------------------------------
    def run_model_index(self, options: Dict[str, Any] | None = None) -> Dict[str, Any]:
        import model_indexer

        opts = options or {}
        target_paths, target_err = self._clean_target_paths(opts)
        if target_err:
            return {"ok": False, "error": target_err}
        cfg = self._load_config_raw()
        model_dir = cfg.get("MODEL_DIR", "")
        if not model_dir or not Path(model_dir).is_dir():
            return {"ok": False, "error": "Model directory is not configured or does not exist."}
        llm_url = cfg.get("LLM_URL") or "http://127.0.0.1:11434/v1"
        llm_model = cfg.get("LLM_MODEL") or "qwen4"
        llm_timeout = self._resolve_llm_timeout_sec(cfg)
        lang = str(opts.get("lang") or self._load_prefs_raw().get("ui_lang") or "zh")
        use_llm = bool(opts.get("use_llm", True)) and bool(cfg.get("LLM_URL", ""))
        force = False if target_paths is not None else bool(opts.get("force", False))
        verify_hashes = False if target_paths is not None else bool(opts.get("verify_hashes", False))
        refresh_civitai = bool(opts.get("refresh_civitai", False))

        def _job(stop_event: threading.Event, progress_cb: Any) -> Dict[str, Any]:
            self._sync_env_civitai_key()
            res = model_indexer.build_model_catalog(
                model_dir=model_dir,
                catalog_path=self._paths.model_catalog,
                llm_base_url=llm_url,
                llm_model=llm_model,
                lang=lang,
                force=force,
                use_llm=use_llm,
                verify_hashes=verify_hashes,
                refresh_civitai=refresh_civitai,
                target_rel_paths=target_paths,
                stop_event=stop_event,
                progress_cb=progress_cb,
                llm_timeout=llm_timeout,
            )
            return {
                "total": len(res),
                "model_status": self._build_model_status(model_dir),
            }

        return self._runner.start_task("model", "index", _job)

    def run_model_verify(self, fast: bool = True) -> Dict[str, Any]:
        import model_indexer

        cfg = self._load_config_raw()
        model_dir = cfg.get("MODEL_DIR", "")
        if not model_dir or not Path(model_dir).is_dir():
            return {"ok": False, "error": "Model directory is not configured or does not exist."}

        def _job(stop_event: threading.Event, progress_cb: Any) -> Dict[str, Any]:
            report = model_indexer.verify_model_catalog(
                model_dir=model_dir,
                catalog_path=self._paths.model_catalog,
                fast=bool(fast),
                stop_event=stop_event,
                progress_cb=progress_cb,
            )
            return {"report": report}

        return self._runner.start_task("model", "verify", _job)

    def preview_model_organize(self, skip_unknown: bool = False) -> Dict[str, Any]:
        import model_organizer

        cfg = self._load_config_raw()
        model_dir_str = cfg.get("MODEL_DIR", "")
        if not model_dir_str or not Path(model_dir_str).is_dir():
            return {"ok": False, "error": "Model directory is not configured or does not exist."}
        root = Path(model_dir_str).resolve()
        cat_file = self._paths.model_catalog
        mirror_file = root / ".model_catalog.json"
        source = cat_file if cat_file.is_file() else mirror_file
        if not source.is_file():
            return {"ok": False, "error": "Model catalog not found. Run Index first."}

        catalog = _read_json_dict(source)
        items: List[Dict[str, Any]] = []
        stats = {"move": 0, "same": 0, "conflict": 0, "missing": 0, "skipped": 0}
        for old_rel, entry in sorted(catalog.items()):
            if not isinstance(entry, dict):
                continue
            src_file = (root / old_rel).resolve()
            card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
            base_raw = str(card.get("base_model") or "Unknown")
            base_folder = model_organizer.sanitize_folder_name(base_raw, "Unknown")
            dst_file = root / base_folder / src_file.name
            new_rel = dst_file.relative_to(root).as_posix()

            if not src_file.exists():
                status = "missing"
                sidecars = 0
            elif skip_unknown and base_folder == "Unknown":
                status = "skipped"
                new_rel = old_rel
                sidecars = 0
            elif src_file == dst_file:
                status = "same"
                sidecars = len(model_organizer.find_sidecar_files(src_file))
            elif dst_file.exists():
                status = "conflict"
                sidecars = len(model_organizer.find_sidecar_files(src_file))
            else:
                status = "move"
                sidecars = len(model_organizer.find_sidecar_files(src_file))
            stats[status] += 1
            items.append(
                {
                    "src": old_rel,
                    "dst": new_rel,
                    "base_model": base_raw,
                    "sidecars": sidecars,
                    "status": status,
                }
            )
        return {"ok": True, "items": items, "stats": stats}

    def run_model_organize(self, skip_unknown: bool = False) -> Dict[str, Any]:
        import model_organizer

        cfg = self._load_config_raw()
        model_dir = cfg.get("MODEL_DIR", "")
        if not model_dir or not Path(model_dir).is_dir():
            return {"ok": False, "error": "Model directory is not configured or does not exist."}

        def _job(_stop_event: threading.Event) -> Dict[str, Any]:
            records = model_organizer.organize_models(
                model_dir=model_dir,
                catalog_path=self._paths.model_catalog,
                manifest_path=self._paths.model_manifest,
                skip_unknown=bool(skip_unknown),
                dry_run=False,
            )
            return {
                "moved": len(records),
                "model_status": self._build_model_status(model_dir),
            }

        return self._runner.start_task("model", "organize", _job)

    def run_model_undo(self) -> Dict[str, Any]:
        import model_organizer

        cfg = self._load_config_raw()
        model_dir = cfg.get("MODEL_DIR", "")
        if not model_dir or not Path(model_dir).is_dir():
            return {"ok": False, "error": "Model directory is not configured or does not exist."}

        def _job(_stop_event: threading.Event) -> Dict[str, Any]:
            model_organizer.undo_organize(
                model_dir=model_dir,
                catalog_path=self._paths.model_catalog,
                manifest_path=self._paths.model_manifest,
            )
            return {"model_status": self._build_model_status(model_dir)}

        return self._runner.start_task("model", "undo", _job)

    # ------------------------------------------------------------------
    # Tool 3: Workflow Profile Wizard
    # ------------------------------------------------------------------
    def _scan_workflow_data(self, data: Any, wf_path: Path | None, display_name: str) -> Dict[str, Any]:
        import wizard

        if isinstance(data, dict) and "nodes" in data and "links" in data:
            return {"ok": False, "code": "not_api", "error": "Canvas UI JSON detected instead of API JSON."}
        if not wizard.is_api_workflow(data):
            return {"ok": False, "code": "empty_wf", "error": "No valid ComfyUI API nodes found."}

        candidates = wizard.scan_workflow(data)
        # Enrich samplers and latents with JSON metadata for UI display & placeholders.
        if isinstance(data, dict):
            model_loader_keys = {
                "UNETLoader": ("unet_name", "model_name", "diffusion_model"),
                "UnetLoaderGGUF": ("unet_name", "model_name", "diffusion_model"),
                "CheckpointLoaderSimple": ("ckpt_name", "model_name"),
                "CheckpointLoader": ("ckpt_name", "model_name"),
                "ModelLoader": ("model_name", "ckpt_name", "unet_name"),
            }

            def _trace_models(start_nid: str) -> List[str]:
                found: List[str] = []
                seen_names: set[str] = set()
                start_node = data.get(start_nid)
                if not isinstance(start_node, dict):
                    return found
                start_inputs = start_node.get("inputs") if isinstance(start_node.get("inputs"), dict) else {}
                model_link = start_inputs.get("model")
                if not (isinstance(model_link, list) and len(model_link) >= 1):
                    return found
                queue: List[str] = [str(model_link[0])]
                visited: set[str] = set()
                while queue:
                    cur_id = queue.pop(0)
                    if cur_id in visited:
                        continue
                    visited.add(cur_id)
                    node = data.get(cur_id)
                    if not isinstance(node, dict):
                        continue
                    cls_type = str(node.get("class_type") or "").strip()
                    inp = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
                    if cls_type in model_loader_keys:
                        for mk in model_loader_keys[cls_type]:
                            val = inp.get(mk)
                            if isinstance(val, str) and val.strip():
                                norm = val.strip().replace("\\", "/")
                                if norm.lower() not in seen_names:
                                    seen_names.add(norm.lower())
                                    found.append(norm)
                                break
                        continue
                    # Follow all upstream links (handles LoRA, AuraFlow, NAG, If/Else, Switch, ModelMerge, etc.).
                    for v in inp.values():
                        if isinstance(v, list) and len(v) >= 1 and isinstance(v[0], (str, int)):
                            nxt = str(v[0])
                            if nxt in data and nxt not in visited:
                                queue.append(nxt)
                return found

            for s in candidates.get("samplers") or []:
                node = data.get(str(s.get("node_id")))
                inp = node.get("inputs") if isinstance(node, dict) and isinstance(node.get("inputs"), dict) else {}
                defaults: Dict[str, Any] = {}
                for pk in ("steps", "cfg", "denoise", "sampler_name", "scheduler"):
                    val = inp.get(pk)
                    if isinstance(val, (int, float, str)) and not isinstance(val, bool) and str(val).strip():
                        defaults[pk] = val
                s["defaults"] = defaults
                s["upstream_models"] = _trace_models(str(s.get("node_id")))
            for lt in candidates.get("latents") or []:
                node = data.get(str(lt.get("node_id")))
                inp = node.get("inputs") if isinstance(node, dict) and isinstance(node.get("inputs"), dict) else {}
                for lk in ("width", "height"):
                    val = inp.get(lk)
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        lt[lk] = int(val)
        stem = wf_path.stem if wf_path is not None else Path(display_name).stem
        profile_name = wizard.sanitize_profile_name(stem or "MyWorkflow")
        if wf_path is not None:
            container_path = wizard.infer_container_workflow_path(wf_path)
            path_str = str(wf_path)
        else:
            fname = Path(display_name).name or f"{profile_name}.json"
            container_path = f"/workflows/{fname}"
            path_str = fname
        return {
            "ok": True,
            "path": path_str,
            "profile_name": profile_name,
            "workflow_path": container_path,
            "candidates": candidates,
        }

    def scan_workflow_file(self, wf_path_str: str) -> Dict[str, Any]:
        import wizard

        raw = wizard.strip_wrapping_quotes(str(wf_path_str or ""))
        if not raw:
            return {"ok": False, "code": "empty", "error": "No file path provided."}
        wf_path = Path(raw)
        if not wf_path.is_file():
            return {"ok": False, "code": "missing", "error": f"File not found: {wf_path}"}
        try:
            data = json.loads(wf_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            return {"ok": False, "code": "bad_json", "error": str(exc)}
        return self._scan_workflow_data(data, wf_path, wf_path.name)

    def scan_workflow_content(self, filename: str, content: str) -> Dict[str, Any]:
        try:
            cleaned = str(content or "").lstrip("\ufeff")
            data = json.loads(cleaned)
        except Exception as exc:
            return {"ok": False, "code": "bad_json", "error": str(exc)}
        return self._scan_workflow_data(data, None, str(filename or "workflow.json"))

    def scan_lora_routes(self, lora_dir_str: str = "") -> Dict[str, Any]:
        import wizard

        target = str(lora_dir_str or "").strip() or self._load_config_raw().get("LORA_DIR", "")
        if not target:
            return {"ok": True, "dir": "", "folders": [], "base_models": []}
        lora_dir = Path(wizard.strip_wrapping_quotes(target))
        if not lora_dir.is_dir():
            return {"ok": False, "dir": str(lora_dir), "error": "LoRA directory not found.", "folders": [], "base_models": []}
        folders, base_models = wizard.scan_lora_directory(lora_dir)
        return {
            "ok": True,
            "dir": str(lora_dir),
            "folders": folders,
            "base_models": base_models,
        }

    def render_workflow_profile(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        import wizard

        name = wizard.sanitize_profile_name(str(payload.get("profile_name") or "MyWorkflow"))
        desc = str(payload.get("desc") or "").strip() or "Default text-to-image workflow"
        wf_path = str(payload.get("workflow_path") or "").strip()
        pos_entries = [str(x).strip() for x in (payload.get("positive_entries") or []) if str(x).strip()]
        neg_entries = [str(x).strip() for x in (payload.get("negative_entries") or []) if str(x).strip()]
        latent_id = str(payload.get("latent_id") or "").strip()
        output_ids = [str(x).strip() for x in (payload.get("output_ids") or []) if str(x).strip()]
        load_image_ids = [str(x).strip() for x in (payload.get("load_image_ids") or []) if str(x).strip()]
        allowed_sampler_keys = ("steps", "cfg", "denoise", "sampler_name", "scheduler")
        sampler_entries = []
        for s in payload.get("sampler_entries") or []:
            if not isinstance(s, dict):
                continue
            nid = str(s.get("node_id") or "").strip()
            if not nid:
                continue
            alias = str(s.get("alias") or "main").strip() or "main"
            sdesc = str(s.get("desc") or "").strip()
            raw_params = s.get("params") if isinstance(s.get("params"), dict) else {}
            kv_pairs = []
            for pk in allowed_sampler_keys:
                pv = str(raw_params.get(pk) or "").strip()
                if pv:
                    kv_pairs.append(f"{pk}={pv}")
            nid_with_params = f"{nid} ({', '.join(kv_pairs)})" if kv_pairs else nid
            sampler_entries.append((alias, nid_with_params, sdesc))
        lora_entries = [
            (str(l.get("route") or "").strip(), str(l.get("node_id") or "").strip(), str(l.get("desc") or "").strip())
            for l in (payload.get("lora_entries") or [])
            if isinstance(l, dict) and str(l.get("route") or "").strip() and str(l.get("node_id") or "").strip()
        ]
        include_loaders = bool(payload.get("include_loaders", False))
        block = wizard.build_profile_block(
            profile_name=name,
            desc=desc,
            workflow_path=wf_path,
            positive_entries=pos_entries,
            negative_entries=neg_entries,
            latent_id=latent_id,
            output_ids=output_ids,
            sampler_entries=sampler_entries,
            lora_entries=lora_entries,
            load_image_ids=load_image_ids,
            load_model=list(payload.get("load_model") or []),
            load_clip=list(payload.get("load_clip") or []),
            load_vae=list(payload.get("load_vae") or []),
            include_loaders=include_loaders,
        )
        extra_lines = [str(x).rstrip() for x in (payload.get("extra_lines") or []) if str(x).strip()]
        if extra_lines and block.endswith("=== end ==="):
            block = block[: -len("=== end ===")] + "\n".join(extra_lines) + "\n=== end ==="
        return {"ok": True, "profile_name": name, "block": block}

    def parse_workflow_profiles_text(self, raw_text: str) -> Dict[str, Any]:
        """Parse and validate one or more WORKFLOW_PROFILES INI blocks pasted from Open WebUI Valves."""
        text = str(raw_text or "")
        if not text.strip():
            return {"ok": False, "error": "Input text is empty.", "warnings": []}

        def _split_top_commas(s: str) -> List[str]:
            parts: List[str] = []
            buf: List[str] = []
            depth = 0
            for ch in s:
                if ch == "(":
                    depth += 1
                elif ch == ")" and depth > 0:
                    depth -= 1
                if ch == "," and depth == 0:
                    tok = "".join(buf).strip()
                    if tok:
                        parts.append(tok)
                    buf = []
                else:
                    buf.append(ch)
            tail = "".join(buf).strip()
            if tail:
                parts.append(tail)
            return parts

        def _new_profile(sec_name: str) -> Dict[str, Any]:
            return {
                "profile_name": sec_name,
                "desc": "",
                "workflow_path": "",
                "positive_entries": [],
                "negative_entries": [],
                "latent_entries": [],
                "output_ids": [],
                "load_image_ids": [],
                "samplers": [],
                "loras": [],
                "load_model": [],
                "load_clip": [],
                "load_vae": [],
                "include_loaders": False,
                "extra_lines": [],
            }

        simple_keys = {
            "desc", "description", "workflow_path", "workflow", "path",
            "positive_node_id_and_key", "positive_node_id", "positive_node", "positive",
            "positive_input_key", "positive_key",
            "negative_node_id_and_key", "negative_node_id", "negative_node", "negative",
            "negative_input_key", "negative_key",
            "latent_node_id", "latent_node", "latent",
            "load_image_node_id", "load_image_node", "load_image", "reference_node_id",
            "output_node_whitelist", "output_node_ids", "output_node_id", "output",
        }
        ksampler_keys = {"ksampler_nodes", "ksampler", "ksamplers", "sampler", "samplers"}
        lora_keys = {"lora_node_map", "lora", "loras", "lora_map"}
        fixed_lora_keys = {"fixed_lora", "fixed_loras", "pinned_lora", "pinned_loras"}
        loader_keys = {
            "load_model", "model_loader",
            "load_clip", "clip_loader",
            "load_vae", "vae_loader",
        }
        switch_keys = {"switch", "switches", "switch_nodes"}
        known_keys = simple_keys | ksampler_keys | lora_keys | fixed_lora_keys | loader_keys | switch_keys
        sampler_param_aliases = {
            "step": "steps",
            "steps": "steps",
            "cfg": "cfg",
            "cfg_scale": "cfg",
            "denoise": "denoise",
            "sampler": "sampler_name",
            "sampler_name": "sampler_name",
            "scheduler": "scheduler",
        }
        allowed_sampler_keys = ("steps", "cfg", "denoise", "sampler_name", "scheduler")

        profiles: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        seen_names: set[str] = set()
        current: Dict[str, Any] | None = None
        in_block = False
        block_start_line = 0
        block_has_section = False

        def _warn(line_no: int, level: str, message: str, snippet: str = "") -> None:
            warnings.append(
                {
                    "line": line_no,
                    "level": level,
                    "message": message,
                    "snippet": snippet[:120],
                }
            )

        def _flush() -> None:
            nonlocal current
            if current is not None:
                profiles.append(current)
                current = None

        for line_no, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line:
                continue

            if re.match(r"^===\s*start\s*===$", line, re.IGNORECASE):
                if in_block:
                    _warn(
                        line_no,
                        "error",
                        f"Nested '=== start ===' before closing previous block (opened on line {block_start_line}).",
                        line,
                    )
                _flush()
                in_block = True
                block_start_line = line_no
                block_has_section = False
                continue

            if re.match(r"^===\s*end\s*===$", line, re.IGNORECASE):
                if not in_block:
                    _warn(
                        line_no,
                        "error",
                        "Unexpected '=== end ===' without a matching '=== start ==='.",
                        line,
                    )
                elif not block_has_section:
                    _warn(
                        line_no,
                        "error",
                        f"Block opened at line {block_start_line} has no [profile_name] before '=== end ==='.",
                        line,
                    )
                _flush()
                in_block = False
                continue

            # Comments: Open WebUI only ignores '#' comments, NOT ';'.
            if line.startswith("#"):
                if current is not None:
                    check_line = line.lstrip("#").strip()
                    if "=" in check_line:
                        raw_k, raw_v = check_line.split("=", 1)
                        norm_k = raw_k.strip().lower().replace("-", "_")
                        val = raw_v.strip()
                        if norm_k in ("load_model", "load_clip", "load_vae") and val and ":" in val:
                            nid, _, spec = val.partition(":")
                            nid, spec = nid.strip(), spec.strip()
                            if norm_k == "load_model":
                                current["load_model"].append({"node_id": nid, "value": spec})
                            elif norm_k == "load_clip":
                                current["load_clip"].append({"node_id": nid, "values": [x.strip() for x in spec.split("|") if x.strip()]})
                            else:
                                current["load_vae"].append({"node_id": nid, "value": spec})
                            continue
                    current["extra_lines"].append(line)
                continue

            if line.startswith(";"):
                _warn(
                    line_no,
                    "warn",
                    "Comment starts with ';', but Open WebUI only ignores '#' comments (this line will fail in Valves).",
                    line,
                )
                if current is not None:
                    current["extra_lines"].append(line)
                continue

            if not in_block:
                _warn(
                    line_no,
                    "error",
                    "Line is outside a '=== start ===' / '=== end ===' block (rejected by Open WebUI).",
                    line,
                )
                if not line.startswith("["):
                    continue

            if line.startswith("["):
                sec_match = re.match(r"^\[([^\[\]{}:\"',]+)\]$", line)
                if not sec_match:
                    _warn(
                        line_no,
                        "error",
                        "Invalid section header (must be '[profile_name]' without brackets/quotes/colons/commas).",
                        line,
                    )
                    continue
                if in_block and block_has_section:
                    _warn(
                        line_no,
                        "error",
                        "Close the previous block with '=== end ===' and open a new '=== start ===' before starting another [profile_name].",
                        line,
                    )
                sec_name = sec_match.group(1).strip()
                if not sec_name:
                    _warn(line_no, "error", "Empty section name '[]'.", line)
                    continue
                if sec_name in seen_names:
                    _warn(
                        line_no,
                        "error",
                        f"Duplicate profile section [{sec_name}] (rejected by Open WebUI).",
                        line,
                    )
                seen_names.add(sec_name)
                _flush()
                current = _new_profile(sec_name)
                block_has_section = True
                continue

            if current is None:
                _warn(line_no, "error", "Line appears before any [profile_name] section header.", line)
                continue

            if "=" not in line:
                _warn(line_no, "error", "Not a valid 'key = value' line (missing '=').", line)
                current["extra_lines"].append(line)
                continue

            raw_k, raw_v = line.split("=", 1)
            norm_k = raw_k.strip().lower().replace("-", "_")
            val = raw_v.strip()
            if not norm_k:
                _warn(line_no, "error", "Empty field name before '='.", line)
                continue

            if norm_k not in known_keys:
                _warn(
                    line_no,
                    "error",
                    f"Unknown field '{raw_k.strip()}' (check spelling; rejected by Open WebUI).",
                    line,
                )
                current["extra_lines"].append(line)
                continue

            if norm_k in ("desc", "description"):
                current["desc"] = val
            elif norm_k in ("workflow_path", "workflow", "path"):
                if norm_k == "path":
                    _warn(
                        line_no,
                        "warn",
                        "Use 'workflow_path' instead of 'path' for full compatibility with Open WebUI.",
                        line,
                    )
                current["workflow_path"] = val.strip().strip('"').strip("'")
            elif norm_k in ("positive_node_id_and_key", "positive_node_id", "positive_node", "positive"):
                current["positive_entries"] = [x.strip() for x in val.split(",") if x.strip()]
            elif norm_k in ("negative_node_id_and_key", "negative_node_id", "negative_node", "negative"):
                current["negative_entries"] = [x.strip() for x in val.split(",") if x.strip()]
            elif norm_k in ("latent_node_id", "latent_node", "latent"):
                current["latent_entries"] = [x.strip() for x in val.split(",") if x.strip()]
            elif norm_k in ("output_node_whitelist", "output_node_ids", "output_node_id", "output"):
                current["output_ids"] = [x.strip() for x in val.split(",") if x.strip()]
            elif norm_k in ("load_image_node_id", "load_image_node", "load_image", "reference_node_id"):
                current["load_image_ids"] = [x.strip() for x in val.split(",") if x.strip()]
            elif norm_k in ksampler_keys:
                if not val:
                    continue
                for item in _split_top_commas(val):
                    main_part, _, sdesc = item.partition("|")
                    main_part = main_part.strip()
                    sdesc = sdesc.strip()
                    if main_part.count("(") != main_part.count(")"):
                        _warn(line_no, "error", f"Unbalanced parentheses in ksampler entry '{item}'.", line)
                    params: Dict[str, str] = {}
                    m_params = re.search(r"\(([^)]*)\)\s*$", main_part)
                    if m_params:
                        for pair in re.split(r"[,;]", m_params.group(1)):
                            tok = pair.strip()
                            if not tok:
                                continue
                            if "=" not in tok:
                                _warn(line_no, "error", f"Invalid ksampler param '{tok}' (expected key=value).", line)
                                continue
                            pk, _, pv = tok.partition("=")
                            pk_norm = pk.strip().lower()
                            pv_clean = pv.strip()
                            canon = sampler_param_aliases.get(pk_norm)
                            if not canon:
                                _warn(line_no, "error", f"Unknown ksampler param '{pk.strip()}'.", line)
                                continue
                            if not pv_clean:
                                _warn(line_no, "warn", f"Empty value for ksampler param '{pk.strip()}'.", line)
                                continue
                            if canon == "steps":
                                try:
                                    int(pv_clean)
                                except ValueError:
                                    _warn(line_no, "error", f"ksampler 'steps' must be an integer, got '{pv_clean}'.", line)
                            elif canon in ("cfg", "denoise"):
                                try:
                                    float(pv_clean)
                                except ValueError:
                                    _warn(line_no, "error", f"ksampler '{canon}' must be a number, got '{pv_clean}'.", line)
                            if canon in allowed_sampler_keys:
                                params[canon] = pv_clean
                        main_part = main_part[: m_params.start()].strip()
                    if ":" in main_part:
                        alias, _, nid = main_part.rpartition(":")
                        alias = alias.strip() or "main"
                        nid = nid.strip()
                    else:
                        alias = "main"
                        nid = main_part
                    if not nid:
                        _warn(line_no, "error", f"Missing node ID in ksampler entry '{item}'.", line)
                        continue
                    current["samplers"].append(
                        {
                            "alias": alias,
                            "node_id": nid,
                            "desc": sdesc,
                            "params": params,
                            "defaults": {},
                            "upstream_models": [],
                            "enabled": True,
                        }
                    )
            elif norm_k in lora_keys:
                if not val:
                    continue
                for chunk in val.split(","):
                    item = chunk.strip()
                    if not item:
                        continue
                    main_part, _, ldesc = item.partition("|")
                    main_part = main_part.strip()
                    ldesc = ldesc.strip()
                    if ":" not in main_part:
                        _warn(line_no, "error", f"Invalid lora entry '{item}' (expected '<route>:<node_id>').", line)
                        continue
                    route, _, nid = main_part.rpartition(":")
                    route = route.strip()
                    nid = nid.strip()
                    if not route or not nid:
                        _warn(line_no, "error", f"Invalid lora entry '{item}' (route and node_id are required).", line)
                        continue
                    current["loras"].append(
                        {
                            "route": route,
                            "node_id": nid,
                            "desc": ldesc,
                            "enabled": True,
                        }
                    )
            elif norm_k in loader_keys:
                current["include_loaders"] = True
                if val and ":" in val:
                    nid, _, spec = val.partition(":")
                    nid = nid.strip()
                    spec = spec.strip()
                    if norm_k in ("load_model", "model_loader"):
                        current["load_model"].append({"node_id": nid, "value": spec})
                    elif norm_k in ("load_clip", "clip_loader"):
                        current["load_clip"].append({"node_id": nid, "values": [x.strip() for x in spec.split("|") if x.strip()]})
                    else:
                        current["load_vae"].append({"node_id": nid, "value": spec})
                elif val:
                    _warn(line_no, "error", f"Invalid {norm_k} entry '{val}' (expected '<node_id>:<relative_path>').", line)
            else:
                # Valid advanced directives (fixed_lora, switch, positive_input_key, negative_input_key)
                current["extra_lines"].append(line)

        if in_block:
            _warn(
                block_start_line,
                "error",
                f"Block opened at line {block_start_line} is missing closing '=== end ==='.",
                "=== start ===",
            )

        _flush()
        if not profiles:
            stripped_all = text.strip()
            if stripped_all.startswith("{"):
                return {
                    "ok": False,
                    "error": "Legacy JSON format detected. The visual wizard only parses INI '=== start ===' / '=== end ===' blocks.",
                    "warnings": warnings,
                }
            return {
                "ok": False,
                "error": "No valid [profile_name] section found.",
                "warnings": warnings,
            }
        return {"ok": True, "profiles": profiles, "warnings": warnings}

    def save_workflow_profile(
        self,
        profile_name: str,
        block: str,
        append_timestamp: bool = True,
    ) -> Dict[str, Any]:
        import wizard

        safe_name = wizard.sanitize_profile_name(str(profile_name or "MyWorkflow"))
        self._paths.wizard_workspace.mkdir(parents=True, exist_ok=True)
        stem = f"{safe_name}_{time.strftime('%Y%m%d_%H%M%S')}" if append_timestamp else safe_name
        out_file = self._paths.wizard_workspace / f"{stem}.profile.txt"
        if append_timestamp and out_file.exists():
            idx = 2
            while True:
                cand = self._paths.wizard_workspace / f"{stem}_{idx}.profile.txt"
                if not cand.exists():
                    out_file = cand
                    break
                idx += 1
        out_file.write_text(str(block or "").rstrip() + "\n", encoding="utf-8")
        return {"ok": True, "path": str(out_file)}
