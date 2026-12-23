"""
Dual-mode path resolver for Alchemist Toolbox (repo mode vs standalone frozen mode).
"""

import re
import sys

sys.dont_write_bytecode = True

from dataclasses import dataclass
from pathlib import Path
from typing import Dict


@dataclass(frozen=True)
class ToolboxPaths:
    mode: str  # "repo" or "standalone"
    app_dir: Path
    bundle_dir: Path
    web_dir: Path
    config_dir: Path
    shared_config_file: Path
    prefs_file: Path
    default_base_models_file: Path
    local_base_models_file: Path
    lora_workspace: Path
    model_workspace: Path
    wizard_workspace: Path
    lora_src_dir: Path
    model_src_dir: Path
    wizard_src_dir: Path
    config_src_dir: Path
    default_categories_file: Path

    @property
    def lora_catalog(self) -> Path:
        return self.lora_workspace / "pairing_catalog.json"

    @property
    def lora_categories(self) -> Path:
        return self.lora_workspace / "categories.json"

    @property
    def lora_manifest(self) -> Path:
        return self.lora_workspace / "move_manifest.json"

    @property
    def model_catalog(self) -> Path:
        return self.model_workspace / "model_catalog.json"

    @property
    def model_manifest(self) -> Path:
        return self.model_workspace / "move_manifest.json"


def _is_repo_root(candidate: Path) -> bool:
    return (
        (candidate / "utilities" / "lora_organizer" / "src" / "lora_indexer.py").is_file()
        and (candidate / "utilities" / "model_organizer" / "src" / "model_indexer.py").is_file()
        and (candidate / "config" / "base_models.default.json").is_file()
    )


def _find_repo_root(start: Path) -> Path | None:
    cur = start.resolve()
    for candidate in (cur, *cur.parents):
        if _is_repo_root(candidate):
            return candidate
        # Limit upward scan to avoid walking entire drive trees.
        if candidate == start.resolve().parents[min(3, len(start.resolve().parents) - 1)]:
            break
    return None


def resolve_paths() -> ToolboxPaths:
    is_frozen = bool(getattr(sys, "frozen", False))
    if is_frozen:
        app_dir = Path(sys.executable).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", app_dir)).resolve()
    else:
        app_dir = Path(__file__).resolve().parent.parent  # utilities/toolbox
        bundle_dir = Path(__file__).resolve().parent  # utilities/toolbox/src

    web_dir = (
        bundle_dir / "web"
        if (bundle_dir / "web" / "index.html").is_file()
        else Path(__file__).resolve().parent / "web"
    )

    repo_root = _find_repo_root(app_dir)
    if repo_root is not None:
        config_dir = repo_root / "config"
        lora_ws = repo_root / "utilities" / "lora_organizer" / "workspace"
        model_ws = repo_root / "utilities" / "model_organizer" / "workspace"
        wizard_ws = repo_root / "utilities" / "workflow_profile_wizard" / "workspace"
        default_bm = config_dir / "base_models.default.json"
        default_cats = (
            repo_root / "utilities" / "lora_organizer" / "src" / "categories.default.json"
        )
        mode = "repo"
    else:
        config_dir = app_dir / "config"
        lora_ws = app_dir / "workspace" / "lora_organizer"
        model_ws = app_dir / "workspace" / "model_organizer"
        wizard_ws = app_dir / "workspace" / "workflow_profile_wizard"
        bundled_bm = bundle_dir / "defaults" / "base_models.default.json"
        default_bm = bundled_bm if bundled_bm.is_file() else config_dir / "base_models.default.json"
        bundled_cats = bundle_dir / "defaults" / "categories.default.json"
        default_cats = bundled_cats if bundled_cats.is_file() else lora_ws / "categories.default.json"
        mode = "standalone"

    if repo_root is not None:
        lora_src = repo_root / "utilities" / "lora_organizer" / "src"
        model_src = repo_root / "utilities" / "model_organizer" / "src"
        wizard_src = repo_root / "utilities" / "workflow_profile_wizard" / "src"
        config_src = repo_root / "config" / "src"
    else:
        lora_src = bundle_dir
        model_src = bundle_dir
        wizard_src = bundle_dir
        config_src = bundle_dir

    return ToolboxPaths(
        mode=mode,
        app_dir=app_dir,
        bundle_dir=bundle_dir,
        web_dir=web_dir,
        config_dir=config_dir,
        shared_config_file=config_dir / "shared_config.local.json",
        prefs_file=config_dir / "toolbox_prefs.local.json",
        default_base_models_file=default_bm,
        local_base_models_file=config_dir / "base_models.local.json",
        lora_workspace=lora_ws,
        model_workspace=model_ws,
        wizard_workspace=wizard_ws,
        lora_src_dir=lora_src,
        model_src_dir=model_src,
        wizard_src_dir=wizard_src,
        config_src_dir=config_src,
        default_categories_file=default_cats,
    )


def ensure_module_paths(paths: ToolboxPaths) -> None:
    """Make core utility modules importable when running from source."""
    for p in (paths.lora_src_dir, paths.model_src_dir, paths.wizard_src_dir, paths.config_src_dir):
        ps = str(p)
        if p.is_dir() and ps not in sys.path:
            sys.path.insert(0, ps)


_BAT_SET_RE = re.compile(r'^\s*set\s+"?([A-Za-z_][A-Za-z0-9_]*)=(.*?)"?\s*$', re.IGNORECASE)


def parse_legacy_user_config_bat(bat_path: Path) -> Dict[str, str]:
    """Read KEY=VALUE pairs from legacy workspace/user_config.bat files."""
    if not bat_path.is_file():
        return {}
    out: Dict[str, str] = {}
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            text = bat_path.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return {}
    for line in text.splitlines():
        m = _BAT_SET_RE.match(line)
        if m:
            k = m.group(1).strip().upper()
            v = m.group(2).strip()
            if v:
                out[k] = v
    return out
