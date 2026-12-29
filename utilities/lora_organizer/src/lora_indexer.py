"""
lora_organizer - Local LoRA metadata indexer and organizer
Author: RunT00
Repository: https://github.com/RunT00/openwebui-comfy-lora-alchemist
License: MIT
"""

import copy
import hashlib
import html
import json
import os
import re
import struct
import sys

sys.dont_write_bytecode = True

import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

CIVITAI_HASH_API = "https://civitai.com/api/v1/model-versions/by-hash/{}"
USER_AGENT = "LoRA-Pairing-Tool/0.4 (Read-Only Distiller)"
INDEXER_SCHEMA_VERSION = "3"
CATALOG_SCHEMA_VERSION = "3"
CATALOG_AGGREGATION_PROMPT = ""
SUPPORTED_LORA_EXTENSIONS = (".safetensors",)
SIDECAR_SUFFIXES = (".metadata.json", ".civitai.info", ".json", ".preview.png", ".png")
EDGE_HASH_BYTES = 64 * 1024
LLM_TEMPERATURE = 0.0
LLM_SEED = 42
LLM_TIMEOUT_SECONDS = 90
LLM_MAX_TOKENS = 1024
LLM_MAX_RETRIES = 1
LLM_RETRY_BACKOFF_SECONDS = 3.0
LLM_ERROR_COOLDOWN_SECONDS = 2.0
ROOT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT_DIR.parent.parent
SRC_DIR = ROOT_DIR / "src"
WORKSPACE_DIR = ROOT_DIR / "workspace"
CONFIG_DIR = REPO_ROOT / "config"
DEFAULT_BASE_MODELS_PATH = CONFIG_DIR / "base_models.default.json"
LOCAL_BASE_MODELS_PATH = CONFIG_DIR / "base_models.local.json"
USER_BASE_MODELS_PATH = WORKSPACE_DIR / "base_models.json"

# Built-in fallback configuration used when categories.json is unavailable.
DEFAULT_CATEGORIES_CONFIG: dict[str, Any] = {
    "fallback_category": "Concept_Other",
    "categories": {
        "Style": "Overall visual style, rendering medium, color grading filters, and artist aesthetics (unlike Detail_Enhancer, this alters global look; e.g., anime-to-realistic, film grain filter, ink/Niji style).",
        "Character": "Specific named people, celebrities, IP characters, or consistent face/identity traits (unlike Anatomy_Body or Clothing, this defines identity; e.g., anime character, actress likeness, Asian mix face).",
        "Anatomy_Body": "Body proportions, physique, facial/body parts, and anatomical or skin/genital details (unlike Pose_Action motion/interaction; e.g., breast shape, athletic physique, genital detail).",
        "Pose_Action": "Specific body poses, dynamic motion, interactions between subjects, and fluid/action effects (unlike Anatomy_Body static shape; e.g., POV hand interaction, dancing, explicit sexual actions).",
        "Camera_POV": "Camera angle, shot framing, viewpoint, and lens perspective (unlike Lighting_Scene environment; e.g., first-person eye-level POV, low-angle shot, close-up framing).",
        "Clothing": "Outfits, garments, lingerie, footwear, headwear, and wearable accessories (unlike Character identity; e.g., school uniform, latex bodysuit, armor, stockings).",
        "Lighting_Scene": "Lighting setup, atmosphere, shadows, indoor or outdoor environments, and backgrounds/props (unlike Style global rendering; e.g., rim light, neon street, cozy bedroom).",
        "Detail_Enhancer": "Image quality/sharpness/texture refinement and positive/negative attribute sliders without changing base style or subject (unlike Style; e.g., skin texture, detail slider, artifact reduction).",
        "Utility_Accel": "Step-distillation/acceleration, speed or motion boosters, NSFW/censorship unlockers, and multi-purpose all-in-one (AIO) packs (unlike single-focus Style/Pose; e.g., 8-step turbo, motion slider, NSFW unlocker, AIO pack).",
        "Concept_Other": "Strict last-resort fallback ONLY when metadata is severely missing or genuinely cannot map to any category above. NEVER choose this merely because a LoRA spans multiple categories or is slightly ambiguous.",
    },
}

def _derive_custom_base_model_aliases(
    name: str, extra_aliases: list[str] | None = None
) -> dict[str, str]:
    """Derive common separator-variant aliases from a custom base model name."""
    cleaned = name.strip()
    low = cleaned.lower()
    derived: dict[str, str] = {low: cleaned}
    compact = re.sub(r"[-_\s.]+", "", low)
    if compact:
        derived[compact] = cleaned
    for sep in ("_", "-", " "):
        variant = re.sub(r"[-_\s]+", sep, low)
        if variant:
            derived[variant] = cleaned
    for raw_a in extra_aliases or []:
        alias = str(raw_a).strip().lower()
        if alias:
            derived[alias] = cleaned
    return derived


def _parse_custom_base_models(raw_custom: Any) -> list[tuple[str, list[str]]]:
    entries: list[tuple[str, list[str]]] = []
    if isinstance(raw_custom, list):
        for item in raw_custom:
            if isinstance(item, str) and item.strip():
                entries.append((item.strip(), []))
            elif isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                raw_al = item.get("aliases")
                al_list = [str(a).strip() for a in raw_al if str(a).strip()] if isinstance(raw_al, list) else []
                if name:
                    entries.append((name, al_list))
    elif isinstance(raw_custom, dict):
        for k, v in raw_custom.items():
            name = str(k).strip()
            al_list = [str(a).strip() for a in v if str(a).strip()] if isinstance(v, list) else []
            if name:
                entries.append((name, al_list))
    return entries


def _append_unique(target: list[str], items: list[str]) -> None:
    seen = {x.lower() for x in target}
    for it in items:
        clean = str(it).strip()
        if clean and clean.lower() not in seen:
            target.append(clean)
            seen.add(clean.lower())


def load_base_model_config(
    default_path: str | Path = DEFAULT_BASE_MODELS_PATH,
    override_path: str | Path | None = USER_BASE_MODELS_PATH,
    local_path: str | Path | None = LOCAL_BASE_MODELS_PATH,
    scope: str = "lora",
) -> tuple[dict[str, str], set[str], list[str]]:
    """
    Load shared base model aliases, non-base folder exclusions, and canonical prompt
    examples from config/base_models.default.json, incrementally merging config/base_models.local.json
    (shared) and workspace/base_models.json (per-organizer).
    """
    aliases: dict[str, str] = {}
    excluded: set[str] = set()
    examples: list[str] = []

    def _merge_file(cfg_path: Path) -> None:
        if not cfg_path.is_file():
            return
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return
        raw_disabled = data.get("disabled_aliases")
        if isinstance(raw_disabled, list):
            for x in raw_disabled:
                dkey = str(x).strip().lower()
                if dkey:
                    aliases.pop(dkey, None)
        raw_renames = data.get("renamed_base_models")
        if isinstance(raw_renames, dict):
            rename_map = {
                str(k).strip().lower(): str(v).strip()
                for k, v in raw_renames.items()
                if str(k).strip() and str(v).strip()
            }
            if rename_map:
                for ak, av in list(aliases.items()):
                    if av.lower() in rename_map:
                        aliases[ak] = rename_map[av.lower()]
                for idx, ex in enumerate(examples):
                    if ex.lower() in rename_map:
                        examples[idx] = rename_map[ex.lower()]
                deduped_ex: list[str] = []
                _append_unique(deduped_ex, examples)
                examples[:] = deduped_ex
        raw_aliases = data.get("aliases")
        if isinstance(raw_aliases, dict):
            for k, v in raw_aliases.items():
                key = str(k).strip().lower()
                val = str(v).strip()
                if key and val:
                    aliases[key] = val
        raw_common = data.get("non_base_folders_common")
        if isinstance(raw_common, list):
            excluded.update(str(x).strip().lower() for x in raw_common if str(x).strip())
        scoped_key = f"non_base_folders_{scope}"
        raw_scoped = data.get(scoped_key)
        if isinstance(raw_scoped, list):
            excluded.update(str(x).strip().lower() for x in raw_scoped if str(x).strip())
        raw_extra_excl = data.get("non_base_folders")
        if isinstance(raw_extra_excl, list):
            excluded.update(str(x).strip().lower() for x in raw_extra_excl if str(x).strip())
        raw_examples = data.get("canonical_examples")
        if isinstance(raw_examples, list):
            cleaned_ex = [str(x).strip() for x in raw_examples if str(x).strip()]
            if data.get("replace_canonical_examples"):
                examples.clear()
            _append_unique(examples, cleaned_ex)

        for cname, caliases in _parse_custom_base_models(data.get("custom_base_models")):
            _append_unique(examples, [cname])
            aliases.update(_derive_custom_base_model_aliases(cname, caliases))

    def_file = Path(default_path)
    if def_file.is_file():
        _merge_file(def_file)
    else:
        print(f"[Warning] Shared base model config not found: {def_file}; using identity normalization.")

    for extra_path in (local_path, override_path):
        if extra_path:
            ov_file = Path(extra_path)
            if ov_file.is_file():
                try:
                    _merge_file(ov_file)
                except Exception as e:
                    print(f"[Warning] Failed to load base model overrides from {ov_file}: {e}")

    return aliases, excluded, examples


BASE_MODEL_ALIASES: dict[str, str]
NON_BASE_MODEL_FOLDERS: set[str]
BASE_MODEL_EXAMPLES: list[str]
BASE_MODEL_ALIASES, NON_BASE_MODEL_FOLDERS, BASE_MODEL_EXAMPLES = load_base_model_config(
    scope="lora"
)


def reload_base_model_config(
    override_path: str | Path | None = USER_BASE_MODELS_PATH,
    local_path: str | Path | None = LOCAL_BASE_MODELS_PATH,
) -> None:
    """Reload base model rules in-place (used when overriding config path dynamically)."""
    aliases, excluded, examples = load_base_model_config(
        override_path=override_path, local_path=local_path, scope="lora"
    )
    BASE_MODEL_ALIASES.clear()
    BASE_MODEL_ALIASES.update(aliases)
    NON_BASE_MODEL_FOLDERS.clear()
    NON_BASE_MODEL_FOLDERS.update(excluded)
    BASE_MODEL_EXAMPLES[:] = examples


def register_custom_base_model(
    name: str,
    extra_aliases: list[str] | None = None,
    config_path: str | Path = LOCAL_BASE_MODELS_PATH,
) -> Path:
    """Add or update a custom base model name in the shared local config JSON."""
    canonical = str(name or "").strip()
    if not canonical:
        raise ValueError("Base model name cannot be empty.")
    target = Path(config_path)
    data: dict[str, Any] = {}
    if target.is_file():
        loaded = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded

    existing = _parse_custom_base_models(data.get("custom_base_models"))
    cleaned_extra = [str(a).strip() for a in (extra_aliases or []) if str(a).strip()]
    updated_list: list[Any] = []
    matched = False
    for ename, ealiases in existing:
        if ename.lower() == canonical.lower():
            merged_al: list[str] = []
            _append_unique(merged_al, ealiases + cleaned_extra)
            updated_list.append({"name": canonical, "aliases": merged_al} if merged_al else canonical)
            matched = True
        else:
            updated_list.append({"name": ename, "aliases": ealiases} if ealiases else ename)
    if not matched:
        merged_al = []
        _append_unique(merged_al, cleaned_extra)
        updated_list.append({"name": canonical, "aliases": merged_al} if merged_al else canonical)

    data["custom_base_models"] = updated_list
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, target)
    reload_base_model_config(local_path=target)
    return target


def resolve_active_categories_file(
    config_path: str | Path = WORKSPACE_DIR / "categories.json",
    default_template_path: str | Path = SRC_DIR / "categories.default.json",
) -> Path | None:
    """Return the active categories JSON file (prefer user config, fall back to default template)."""
    cfg_file = Path(config_path)
    if cfg_file.is_file():
        return cfg_file
    template_file = Path(default_template_path)
    if template_file.is_file():
        return template_file
    return None


def _write_bytes_atomic(target_path: Path, data: bytes) -> None:
    """Write bytes atomically within the target directory using a .tmp file, flush, and os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f"{target_path.name}.{os.getpid()}.tmp")
    try:
        with tmp_path.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _write_text_atomic(target_path: Path, text: str) -> None:
    """Write UTF-8 text atomically (preserving OS line endings) using a .tmp file and os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f"{target_path.name}.{os.getpid()}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load_categories_config(
    config_path: str | Path = WORKSPACE_DIR / "categories.json",
    default_template_path: str | Path = SRC_DIR / "categories.default.json",
) -> tuple[dict[str, str], str]:
    """Load external categories, creating workspace/categories.json from the source defaults if needed."""
    cfg_file = Path(config_path)
    template_file = Path(default_template_path)
    cfg_file.parent.mkdir(parents=True, exist_ok=True)

    if not cfg_file.exists():
        try:
            if template_file.exists():
                cfg_file.write_bytes(template_file.read_bytes())
            else:
                cfg_file.write_text(
                    json.dumps(DEFAULT_CATEGORIES_CONFIG, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        except Exception:
            pass

    target_to_read = cfg_file if cfg_file.exists() else template_file
    if target_to_read.exists():
        try:
            data = json.loads(target_to_read.read_text(encoding="utf-8"))
            categories = data.get("categories")
            if isinstance(categories, dict) and categories:
                clean_cats = {str(k).strip(): str(v).strip() for k, v in categories.items() if str(k).strip()}
                fallback = str(data.get("fallback_category") or "").strip()
                if fallback not in clean_cats:
                    fallback = next(reversed(clean_cats))
                return clean_cats, fallback
        except Exception as e:
            print(f"[Warning] Could not read {target_to_read} ({e}); using built-in default categories.")

    return DEFAULT_CATEGORIES_CONFIG["categories"], DEFAULT_CATEGORIES_CONFIG["fallback_category"]


def parse_bool(value: Any) -> bool:
    """Parse boolean values safely so the string 'false' is not treated as True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y"}
    return False


def normalize_base_model(
    llm_base: str,
    raw_base: str,
    top_folder_hint: str,
    file_stem: str,
    extra_excluded_folders: set[str] | None = None,
) -> str:
    hint_upper = top_folder_hint.strip().upper()
    stem_upper = file_stem.upper()

    if hint_upper == "ZIB":
        return "ZImageBase"
    if hint_upper == "ZIT":
        return "ZImageTurbo"

    excluded = set(NON_BASE_MODEL_FOLDERS)
    if extra_excluded_folders:
        excluded.update(k.lower() for k in extra_excluded_folders)

    # 1. Prefer base model values from the LLM and source metadata.
    for candidate in (llm_base, raw_base):
        if not candidate:
            continue
        cleaned = candidate.strip()
        cleaned_lower = cleaned.lower()
        if cleaned_lower in {"unknown", "other", "none", ""}:
            continue
        alias_hit = BASE_MODEL_ALIASES.get(cleaned_lower)
        if alias_hit:
            return alias_hit
        if re.search(r"z[-_\s]?image", cleaned_lower):
            if "ZIB" in stem_upper:
                return "ZImageBase"
            if "ZIT" in stem_upper:
                return "ZImageTurbo"
            hint_alias = BASE_MODEL_ALIASES.get(top_folder_hint.strip().lower())
            if hint_alias in {"ZImageBase", "ZImageTurbo"}:
                return hint_alias
        normalized = re.sub(r"[\s\-]+", "_", cleaned)
        return BASE_MODEL_ALIASES.get(normalized.lower(), normalized)

    # 2. Use the top-level folder as a fallback only when it is not a generic or category name.
    if top_folder_hint:
        cleaned_hint = top_folder_hint.strip()
        if cleaned_hint.lower() not in excluded and cleaned_hint.lower() not in {"unknown", "none", ""}:
            alias_hit = BASE_MODEL_ALIASES.get(cleaned_hint.lower())
            if alias_hit:
                return alias_hit
            normalized = re.sub(r"[\s\-]+", "_", cleaned_hint)
            return BASE_MODEL_ALIASES.get(normalized.lower(), normalized)

    return "Unknown"


def compute_sha256(file_path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
    sha256 = hashlib.sha256()
    with file_path.open("rb") as f:
        while chunk := f.read(chunk_size):
            sha256.update(chunk)
    return sha256.hexdigest().upper()


def compute_edge_sha256(file_path: Path, edge_bytes: int = EDGE_HASH_BYTES) -> str:
    """Compute SHA-256 of the first and last edge_bytes (or full file when <= 2 * edge_bytes)."""
    sha256 = hashlib.sha256()
    file_size = file_path.stat().st_size
    with file_path.open("rb") as f:
        if file_size <= edge_bytes * 2:
            while chunk := f.read(edge_bytes):
                sha256.update(chunk)
        else:
            sha256.update(f.read(edge_bytes))
            f.seek(-edge_bytes, os.SEEK_END)
            sha256.update(f.read(edge_bytes))
    return sha256.hexdigest().upper()


def clean_html(raw_html: str | None, max_len: int = 1000) -> str:
    if not raw_html:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw_html)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len] + ("..." if len(text) > max_len else "")


def _extract_range_bounds(text: str) -> tuple[float, float] | None:
    """Parse two numeric range bounds from strings like '0.6-1.0', '-2.0 to 2.0', or '-1.5~1.5'."""
    m = re.search(
        r"(-?\d+(?:\.\d+)?)\s*(?:to|~|–|—|至|到|-|,)\s*(-?\d+(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def _normalize_weight_range(raw: Any) -> str:
    """Return a trimmed range string if it expresses two distinct numeric bounds, else ''."""
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        try:
            lo, hi = float(raw[0]), float(raw[1])
            if lo != hi:
                return f"{lo:g} to {hi:g}"
        except (TypeError, ValueError):
            return ""
        return ""
    if isinstance(raw, dict):
        lo_v = raw.get("min")
        hi_v = raw.get("max")
        if lo_v is not None and hi_v is not None:
            try:
                lo, hi = float(lo_v), float(hi_v)
                if lo != hi:
                    return f"{lo:g} to {hi:g}"
            except (TypeError, ValueError):
                return ""
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    bounds = _extract_range_bounds(text)
    if bounds is not None and bounds[0] != bounds[1]:
        return text
    return ""


def _parse_single_weight(raw: Any) -> str:
    """Return a clean single numeric strength string if raw represents one number, else ''."""
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, (int, float)):
        return f"{float(raw):g}"
    text = str(raw).strip()
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return text
    return ""


def _resolve_card_weights(
    llm_weight: Any,
    llm_range: Any,
    hint_weight: Any,
    hint_range: Any,
    default: str = "0.8",
) -> tuple[str, str]:
    """Keep recommended_weight as a safe single value and weight_range as an optional range string."""
    norm_llm_w = _parse_single_weight(llm_weight)
    norm_hint_w = _parse_single_weight(hint_weight)
    norm_llm_range = _normalize_weight_range(llm_range)
    norm_hint_range = _normalize_weight_range(hint_range)
    rescued_range = ""

    if norm_llm_w:
        rec_weight = norm_llm_w
    elif norm_hint_w:
        rec_weight = norm_hint_w
        rescued_range = _normalize_weight_range(llm_weight)
    else:
        rescued_range = _normalize_weight_range(llm_weight)
        bounds = _extract_range_bounds(str(llm_weight or ""))
        if bounds is not None:
            avg = round((bounds[0] + bounds[1]) / 2.0, 2)
            # Never default a symmetric slider range (e.g. -2 to 2) to 0.0.
            rec_weight = default if avg == 0.0 and bounds[0] != bounds[1] else f"{avg:g}"
        else:
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", str(llm_weight or ""))]
            rec_weight = f"{nums[0]:g}" if nums else default

    weight_range = norm_llm_range or norm_hint_range or rescued_range
    return rec_weight, weight_range


def _extract_usage_tips_weights(raw_tips: Any) -> tuple[str, str]:
    """Extract (strength, strength_range) hints from ComfyUI LoRA Manager usage_tips."""
    tips_obj: Any = None
    if isinstance(raw_tips, str) and raw_tips.strip():
        try:
            tips_obj = json.loads(raw_tips)
        except Exception:
            return "", ""
    elif isinstance(raw_tips, dict):
        tips_obj = raw_tips
    if not isinstance(tips_obj, dict):
        return "", ""

    hint_weight = ""
    raw_strength = tips_obj.get("strength")
    if raw_strength is not None and str(raw_strength).strip():
        hint_weight = str(raw_strength).strip()
    hint_weight_range = _normalize_weight_range(tips_obj.get("strength_range"))
    return hint_weight, hint_weight_range


def _parse_lora_manager_metadata(lm_path: Path) -> dict[str, Any] | None:
    """Parse semantic metadata fields from a ComfyUI LoRA Manager .metadata.json file."""
    if not lm_path.exists():
        return None
    try:
        data = json.loads(lm_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        civitai = data.get("civitai") if isinstance(data.get("civitai"), dict) else {}
        model_info = civitai.get("model") if isinstance(civitai.get("model"), dict) else {}

        hint_weight, hint_weight_range = _extract_usage_tips_weights(data.get("usage_tips"))

        fallback_stem = (
            lm_path.name[: -len(".metadata.json")]
            if lm_path.name.endswith(".metadata.json")
            else lm_path.stem
        )
        return {
            "source": "lora_manager_readonly",
            "model_name": data.get("model_name") or model_info.get("name") or fallback_stem,
            "base_model": data.get("base_model") or civitai.get("baseModel") or "Unknown",
            "trained_words": civitai.get("trainedWords", []),
            "tags": data.get("tags") or model_info.get("tags", []),
            "hint_weight": hint_weight,
            "hint_weight_range": hint_weight_range,
            "notes": data.get("notes", ""),
            "nsfw": (
                parse_bool(data.get("nsfw"))
                or parse_bool(civitai.get("is_nsfw"))
                or parse_bool(civitai.get("nsfw"))
                or parse_bool(model_info.get("nsfw"))
            ),
            "description": clean_html(data.get("modelDescription") or civitai.get("description")),
        }
    except Exception:
        return None


def read_existing_sidecar(sf_path: Path) -> dict[str, Any] | None:
    lm_meta = _parse_lora_manager_metadata(sf_path.with_suffix(".metadata.json"))
    if lm_meta is not None:
        return lm_meta

    for ext in (".civitai.info", ".json"):
        info_path = sf_path.with_suffix(ext)
        if info_path.exists():
            try:
                data = json.loads(info_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and ("trainedWords" in data or "baseModel" in data):
                    model_info = data.get("model") if isinstance(data.get("model"), dict) else {}
                    return {
                        "source": "civitai_info_readonly",
                        "model_name": model_info.get("name") or data.get("name") or sf_path.stem,
                        "base_model": data.get("baseModel", "Unknown"),
                        "trained_words": data.get("trainedWords", []),
                        "tags": model_info.get("tags", []),
                        "hint_weight": "",
                        "hint_weight_range": "",
                        "notes": "",
                        "nsfw": (
                            parse_bool(data.get("nsfw"))
                            or parse_bool(data.get("is_nsfw"))
                            or parse_bool(model_info.get("nsfw"))
                        ),
                        "description": clean_html(data.get("description")),
                    }
            except Exception:
                pass

    return None


def fetch_civitai_by_hash(sha256: str, api_key: str | None = None) -> dict[str, Any] | None:
    url = CIVITAI_HASH_API.format(sha256)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, headers=headers)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                model_info = data.get("model", {})
                return {
                    "source": "civitai_hash_api",
                    "model_name": model_info.get("name", ""),
                    "base_model": data.get("baseModel", "Unknown"),
                    "trained_words": data.get("trainedWords", []),
                    "tags": model_info.get("tags", []),
                    "hint_weight": "",
                    "hint_weight_range": "",
                    "notes": "",
                    "nsfw": (
                        parse_bool(data.get("nsfw"))
                        or parse_bool(data.get("is_nsfw"))
                        or parse_bool(model_info.get("nsfw"))
                    ),
                    "description": clean_html(data.get("description")),
                }
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429 and attempt == 0:
                time.sleep(3.0)
                continue
            if e.code in {401, 403, 451}:
                print(
                    f"  [Warning] Civitai API returned HTTP {e.code} for hash {sha256[:12]}... "
                    "(NSFW/restricted models may require CIVITAI_API_KEY or fetching .metadata.json via ComfyUI LoRA Manager)."
                )
            return None
        except Exception:
            return None
    return None


# Ignore generic leading tags that do not help classification, so distinctive tags rank first.
BOILERPLATE_TAGS = {
    "1girl", "1boy", "solo", "looking_at_viewer", "simple_background",
    "white_background", "highres", "absurdres", "masterpiece", "best_quality",
    "newest", "recent", "general", "sensitive", "questionable", "explicit",
}


def extract_png_prompt_text(sf_path: Path, max_len: int = 600) -> str:
    """Read text metadata (ComfyUI/WebUI prompts) from a matching PNG preview using only the standard library."""
    for candidate in (sf_path.with_suffix(".preview.png"), sf_path.with_suffix(".png")):
        if not candidate.exists():
            continue
        try:
            with candidate.open("rb") as f:
                if f.read(8) != b"\x89PNG\r\n\x1a\n":
                    continue
                chunks_text: list[str] = []
                while True:
                    header = f.read(8)
                    if len(header) < 8:
                        break
                    length, chunk_type = struct.unpack(">I4s", header)
                    if chunk_type == b"IEND" or length > 2 * 1024 * 1024:
                        break
                    if chunk_type == b"tEXt":
                        raw = f.read(length)
                        f.read(4)  # Skip CRC.
                        if b"\x00" in raw:
                            key, val = raw.split(b"\x00", 1)
                            if key.lower() in {b"parameters", b"prompt", b"comment", b"description"}:
                                chunks_text.append(val.decode("utf-8", errors="ignore"))
                    else:
                        f.seek(length + 4, 1)
                if chunks_text:
                    joined = re.sub(r"\s+", " ", " ".join(chunks_text)).strip()
                    return joined[:max_len]
        except Exception:
            pass
    return ""


def _is_unknown_value(value: Any) -> bool:
    return str(value or "").strip().lower() in {"", "unknown", "other", "none"}


def _clean_str_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def _has_meaningful_sidecar_meta(meta: dict[str, Any] | None, file_stem: str) -> bool:
    """Return True if a sidecar contains real semantic metadata beyond an empty skeleton."""
    if not isinstance(meta, dict):
        return False
    model_name = str(meta.get("model_name") or "").strip()
    if model_name and model_name.lower() != file_stem.strip().lower():
        return True
    if not _is_unknown_value(meta.get("base_model")):
        return True
    if _clean_str_list(meta.get("trained_words")):
        return True
    if _clean_str_list(meta.get("tags")):
        return True
    if str(meta.get("hint_weight") or "").strip():
        return True
    if str(meta.get("hint_weight_range") or "").strip():
        return True
    if str(meta.get("notes") or "").strip():
        return True
    if str(meta.get("description") or "").strip():
        return True
    if parse_bool(meta.get("nsfw")):
        return True
    return False


def _needs_header_backfill(meta: dict[str, Any], file_stem: str) -> bool:
    """Return True if any metadata field could still be filled from the safetensors header."""
    model_name = str(meta.get("model_name") or "").strip()
    if not model_name or model_name.lower() == file_stem.strip().lower():
        return True
    if _is_unknown_value(meta.get("base_model")):
        return True
    if not _clean_str_list(meta.get("trained_words")):
        return True
    if not _clean_str_list(meta.get("tags")):
        return True
    if not str(meta.get("hint_weight") or "").strip():
        return True
    if not str(meta.get("hint_weight_range") or "").strip():
        return True
    if not str(meta.get("notes") or "").strip():
        return True
    if not str(meta.get("description") or "").strip():
        return True
    return False


def _merge_missing_metadata(
    primary: dict[str, Any],
    fallback: dict[str, Any],
    file_stem: str,
) -> dict[str, Any]:
    """Backfill empty/default fields in primary metadata from fallback (e.g. safetensors header)."""
    merged = dict(primary)
    used_fallback = False

    primary_name = str(merged.get("model_name") or "").strip()
    fallback_name = str(fallback.get("model_name") or "").strip()
    if (
        (not primary_name or primary_name.lower() == file_stem.strip().lower())
        and fallback_name
        and fallback_name.lower() != file_stem.strip().lower()
    ):
        merged["model_name"] = fallback_name
        used_fallback = True

    fallback_base = str(fallback.get("base_model") or "").strip()
    if _is_unknown_value(merged.get("base_model")) and not _is_unknown_value(fallback_base):
        merged["base_model"] = fallback_base
        used_fallback = True

    for list_key in ("trained_words", "tags"):
        primary_list = _clean_str_list(merged.get(list_key))
        fallback_list = _clean_str_list(fallback.get(list_key))
        if not primary_list and fallback_list:
            merged[list_key] = fallback_list
            used_fallback = True

    for str_key in ("hint_weight", "hint_weight_range", "description", "notes"):
        primary_val = str(merged.get(str_key) or "").strip()
        fallback_val = str(fallback.get(str_key) or "").strip()
        if not primary_val and fallback_val:
            merged[str_key] = fallback_val
            used_fallback = True

    if not parse_bool(merged.get("nsfw")) and parse_bool(fallback.get("nsfw")):
        merged["nsfw"] = True
        used_fallback = True

    if used_fallback:
        p_src = str(primary.get("source") or "").strip()
        f_src = str(fallback.get("source") or "").strip()
        if f_src and f_src not in p_src:
            merged["source"] = f"{p_src}+{f_src}" if p_src else f_src

    return merged


_PLACEHOLDER_TRIGGERS = {"none", "n/a", "na", "null", "-"}


def _split_trigger_text(text: str) -> list[str]:
    """Split a trigger phrase string on common delimiters while preserving multi-word phrases."""
    raw = text.strip()
    if not raw:
        return []
    if raw.startswith("[") and raw.endswith("]"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
    parts = re.split(r"[,;，；\n]+", raw)
    return [p.strip() for p in parts if p.strip()]


def _clean_trigger_words(raw: Any, max_items: int | None = None) -> list[str]:
    """Clean, drop placeholders, deduplicate (case-insensitive), and optionally cap trigger words."""
    if not isinstance(raw, list):
        return []
    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = str(item).strip()
        low = cleaned.lower()
        if not cleaned or low in _PLACEHOLDER_TRIGGERS or low in seen:
            continue
        seen.add(low)
        deduped.append(cleaned)
        if max_items is not None and len(deduped) >= max_items:
            break
    return deduped


def _resolve_card_trigger_words(
    raw_trained_words: Any,
    llm_trigger_words: Any,
    max_items: int = 8,
) -> list[str]:
    """Preserve explicit metadata trained_words verbatim when present; fall back to LLM output otherwise."""
    explicit = _clean_trigger_words(raw_trained_words, max_items=max_items)
    if explicit:
        return explicit
    return _clean_trigger_words(llm_trigger_words, max_items=max_items)


def _extract_header_trigger_words(meta: dict[str, Any]) -> list[str]:
    """Extract explicit trigger words from safetensors header metadata."""
    candidates: list[str] = []
    for key in ("trigger_words", "trigger_word", "activation_text", "modelspec.trigger_phrase"):
        val = meta.get(key)
        if isinstance(val, list):
            candidates.extend(str(x).strip() for x in val if str(x).strip())
        elif isinstance(val, str) and val.strip():
            candidates.extend(_split_trigger_text(val))
        if candidates:
            break

    if not candidates:
        usage_hint = str(meta.get("modelspec.usage_hint") or "").strip()
        if usage_hint:
            m = re.search(
                r"\btrigger(?:\s+words?)?\s*[:：]\s*([^|\n;]+)",
                usage_hint,
                flags=re.IGNORECASE,
            )
            if m:
                candidates.extend(_split_trigger_text(m.group(1)))

    return _clean_trigger_words(candidates)


def _extract_header_weights(meta: dict[str, Any]) -> tuple[str, str]:
    """Extract (hint_weight, hint_weight_range) from safetensors header metadata."""
    hint_weight = ""
    hint_weight_range = ""

    for key in ("recommended_weight", "suggested_weight", "preferred_weight"):
        raw = meta.get(key)
        if raw is None or not str(raw).strip():
            continue
        if not hint_weight:
            hint_weight = _parse_single_weight(raw)
        if not hint_weight_range:
            hint_weight_range = _normalize_weight_range(raw)

    if not hint_weight or not hint_weight_range:
        usage_hint = str(meta.get("modelspec.usage_hint") or "").strip()
        if usage_hint:
            m = re.search(
                r"(?:(?:suggested|recommended|starting)\s+)*weight\s*[:：]\s*([^|\n;]+)",
                usage_hint,
                flags=re.IGNORECASE,
            )
            if m:
                raw_hint = m.group(1).strip()
                if not hint_weight:
                    hint_weight = _parse_single_weight(raw_hint)
                if not hint_weight_range:
                    hint_weight_range = _normalize_weight_range(raw_hint)

    return hint_weight, hint_weight_range


def read_safetensors_header(file_path: Path) -> dict[str, Any]:
    """Extract training metadata from a .safetensors header and prompts from matching previews."""
    meta: dict[str, Any] = {}
    try:
        with file_path.open("rb") as f:
            len_bytes = f.read(8)
            if len(len_bytes) == 8:
                header_len = struct.unpack("<Q", len_bytes)[0]
                if 0 < header_len <= 10 * 1024 * 1024:
                    header_data = json.loads(f.read(header_len).decode("utf-8"))
                    if isinstance(header_data.get("__metadata__"), dict):
                        meta = header_data["__metadata__"]
    except Exception:
        pass

    raw_arch = str(
        meta.get("modelspec.architecture")
        or meta.get("ss_base_model_version")
        or meta.get("ss_sd_model_name")
        or ""
    ).strip()
    base_model = re.sub(r"/lora$", "", raw_arch, flags=re.IGNORECASE).strip() or "Unknown"

    trained_words = _extract_header_trigger_words(meta)
    hint_weight, hint_weight_range = _extract_header_weights(meta)
    description = clean_html(meta.get("modelspec.description"))

    # 1. Extract the 30 most frequent training tags after filtering.
    top_tags: list[str] = []
    raw_freq = meta.get("ss_tag_frequency")
    if isinstance(raw_freq, str):
        try:
            freq_dict = json.loads(raw_freq)
            tag_counts: dict[str, int] = {}
            for dataset_tags in freq_dict.values():
                if isinstance(dataset_tags, dict):
                    for tag, count in dataset_tags.items():
                        clean_t = str(tag).strip()
                        if clean_t.lower() not in BOILERPLATE_TAGS:
                            tag_counts[clean_t] = tag_counts.get(clean_t, 0) + int(count)
            sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)
            top_tags = [t[0] for t in sorted_tags[:30]]
        except Exception:
            pass

    # 2. Collect usage hints, training directories, author notes, and embedded preview prompts.
    extra_clues: list[str] = []
    if meta.get("modelspec.usage_hint"):
        extra_clues.append(str(meta["modelspec.usage_hint"]).strip())
    if meta.get("ss_training_comment"):
        extra_clues.append(str(meta["ss_training_comment"]))
    if isinstance(meta.get("ss_dataset_dirs"), str):
        try:
            dirs = list(json.loads(meta["ss_dataset_dirs"]).keys())
            if dirs:
                extra_clues.append("dataset_dirs: " + ", ".join(dirs[:5]))
        except Exception:
            pass

    preview_prompt = extract_png_prompt_text(file_path)
    if preview_prompt:
        extra_clues.append("preview_prompt: " + preview_prompt)

    return {
        "source": "safetensors_header",
        "model_name": meta.get("modelspec.title") or meta.get("ss_output_name") or file_path.stem,
        "base_model": base_model,
        "trained_words": trained_words,
        "tags": top_tags,
        "hint_weight": hint_weight,
        "hint_weight_range": hint_weight_range,
        "notes": " | ".join(extra_clues)[:800],
        "nsfw": False,
        "description": description,
    }


def _build_distill_system_prompt(
    categories_map: dict[str, str],
    fallback_category: str,
    lang: str,
) -> str:
    """Build the stage-1 system prompt used for single-LoRA LLM distillation."""
    allowed_keys = list(categories_map.keys())
    rules_text = "\n".join(f"  - {cat}: {desc}" for cat, desc in categories_map.items())

    if lang == "en":
        return (
            "You are a ComfyUI LoRA metadata classification and distillation assistant. "
            "Analyze the filename, folder_hint, trigger words, tags, and metadata to output a compact structured JSON for workflow pairing. "
            "Output ONLY valid JSON without Markdown code blocks.\n"
            f"category MUST be one of the following exact keys: {json.dumps(allowed_keys, ensure_ascii=False)}\n"
            "Anti-fallback rule: Determine primary_function FIRST. If a LoRA spans multiple aspects (e.g. anatomy + action, style + lighting, or an AIO/unlocker pack), "
            f"pick the SINGLE closest specific category for its main effect/purpose "
            f"(use Utility_Accel ONLY for AIO packs, unlockers, step-distillation/acceleration, or motion/speed sliders; "
            f"classify attribute/effect sliders by their primary_function, e.g., realism/style slider -> Style, detail/sharpness slider -> Detail_Enhancer, body/hair slider -> Anatomy_Body). "
            f"Do NOT choose {fallback_category} merely because it spans multiple categories or is slightly ambiguous.\n"
            f"Category definitions:\n{rules_text}\n"
            "Required JSON fields (in order):\n"
            '- "clean_name": Clean, concise English name without version numbers or clutter\n'
            '- "primary_function": Concise phrase stating the single core visual or technical effect this LoRA controls\n'
            '- "category": One of the exact category keys above matching primary_function\n'
            '- "is_nsfw": Boolean (true/false), true if adult/NSFW content, otherwise false\n'
            f'- "base_model": Standardized base model name (e.g., {", ".join(BASE_MODEL_EXAMPLES)}; map ZIB to ZImageBase and ZIT to ZImageTurbo)\n'
            '- "trigger_words": List of explicit trigger words ONLY (max 8 items, or empty list []). If trained_words is non-empty, copy it verbatim without adding, removing, or rewriting items. If trained_words is empty, only extract explicitly named trigger/activation words from notes/description—do NOT invent or extract ordinary descriptive tags, poses, camera angles, or garment states; otherwise return []\n'
            '- "recommended_weight": Single default numeric strength string (e.g., "0.8"). Never put a range here; for sliders, pick a safe non-zero default point\n'
            '- "weight_range": Optional safe strength range string (e.g., "-2.0 to 2.0" or "0.5 to 1.0") ONLY if metadata explicitly states a range or it is clearly a slider LoRA; otherwise ""\n'
            '- "summary": Concise English summary (under 25 words) describing visual effects and use cases (for sliders, briefly note positive/negative direction)'
        )
    output_language = "Chinese" if lang == "zh" else "English"
    return (
        "You are a ComfyUI LoRA metadata classification and distillation assistant. Analyze the filename, folder_hint, trigger words, tags, and metadata to produce compact structured JSON for workflow pairing. Output valid JSON only, without Markdown code fences.\n"
        f"category must be exactly one of these keys: {json.dumps(allowed_keys, ensure_ascii=False)}\n"
        "Anti-fallback rule: Determine primary_function FIRST. If a LoRA spans multiple aspects (for example anatomy + action, style + lighting, or an AIO/unlocker pack), "
        f"choose the SINGLE closest specific category based on its main visual/technical purpose "
        f"(use Utility_Accel ONLY for AIO packs, unlockers, step-distillation/acceleration, or motion/speed sliders; "
        f"classify attribute/effect sliders by their primary_function, e.g., realism/style slider -> Style, detail/sharpness slider -> Detail_Enhancer, body/hair slider -> Anatomy_Body). "
        f"Never choose {fallback_category} merely because a LoRA spans multiple categories or is slightly ambiguous.\n"
        f"Category definitions:\n{rules_text}\n"
        f"Required JSON fields (write natural-language values in {output_language}):\n"
        '- "clean_name": A clear, concise name without version numbers or clutter\n'
        '- "primary_function": Short phrase describing the single core visual or technical effect controlled by this LoRA\n'
        '- "category": One of the exact category keys above matching primary_function\n'
        '- "is_nsfw": Boolean (true/false); true for adult or explicit content, otherwise false\n'
        f'- "base_model": Standardized base model name; prefer values in folder_hint and raw_meta, mapping ZIB to ZImageBase and ZIT to ZImageTurbo (for example {", ".join(BASE_MODEL_EXAMPLES)})\n'
        '- "trigger_words": List of explicit trigger words ONLY (max 8 items, or empty list []). If trained_words is non-empty, copy it verbatim without adding, removing, or rewriting items. If trained_words is empty, only extract explicitly named trigger/activation words from notes/description—do NOT invent or extract ordinary descriptive tags, poses, camera angles, or garment states; otherwise return []\n'
        '- "recommended_weight": Single default numeric strength as a string (for example "0.8"). Never put a range here; for sliders, pick a safe non-zero default point\n'
        '- "weight_range": Optional safe strength range string (for example "-2.0 to 2.0" or "0.5 to 1.0") ONLY when metadata explicitly states a range or it is clearly a slider LoRA; otherwise ""\n'
        '- "summary": A concise description of visual effects and use cases, under 40 Chinese characters or 25 English words (for sliders, briefly note positive/negative direction)'
    )


def _build_reclassify_system_prompt(
    categories_map: dict[str, str],
    fallback_category: str,
    lang: str,
) -> str:
    """Build the stage-2 re-judgment prompt with fallback_category removed from options."""
    specific_categories = {k: v for k, v in categories_map.items() if k != fallback_category}
    specific_keys = list(specific_categories.keys())
    rules_text = "\n".join(f"  - {cat}: {desc}" for cat, desc in specific_categories.items())
    output_language = "English" if lang == "en" else "Chinese"

    return (
        "You are performing a focused stage-2 LoRA category re-classification. "
        "Your previous pass failed to pick a specific category. Re-evaluate the filename, folder_hint, trigger words, tags, and metadata carefully, "
        "and assign the SINGLE closest specific category from the list below. Output valid JSON only without Markdown code fences.\n"
        f"Allowed specific category keys: {json.dumps(specific_keys, ensure_ascii=False)}\n"
        f"Category boundaries:\n{rules_text}\n"
        f"Required JSON fields (natural-language values in {output_language}):\n"
        '- "primary_function": Short phrase stating the core effect or purpose of this LoRA\n'
        '- "category": Exact key from the allowed specific category list above (pick the closest single fit even if the LoRA spans multiple traits)\n'
        '- "unclassifiable": Boolean (false by default). Set true ONLY if metadata is severely missing and the LoRA purpose is genuinely impossible to identify\n'
        '- "reason": Brief reason for the chosen category or why metadata is insufficient to classify'
    )


def _compute_distill_prompt_hash(
    categories_map: dict[str, str],
    fallback_category: str,
    lang: str,
) -> str:
    """Compute a stable SHA-256 hash of the active stage-1 and stage-2 prompt templates."""
    system_prompt = _build_distill_system_prompt(categories_map, fallback_category, lang)
    reclassify_prompt = _build_reclassify_system_prompt(categories_map, fallback_category, lang)
    user_template_spec = (
        "folder_hint,file_stem,model_name,base_model,nsfw_flag,"
        "trained_words[:12],tags[:15],hint_weight,hint_weight_range,notes[:400],description[:500]"
    )
    payload = json.dumps(
        {
            "system_prompt": system_prompt,
            "reclassify_prompt": reclassify_prompt,
            "user_template": user_template_spec,
        },
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _format_http_error(err: urllib.error.HTTPError) -> str:
    """Format an HTTPError including a compact preview of the server response body."""
    detail = ""
    try:
        raw_body = err.read()
        if raw_body:
            detail = re.sub(r"\s+", " ", raw_body.decode("utf-8", errors="replace")).strip()
            if len(detail) > 300:
                detail = detail[:300] + "..."
    except Exception:
        detail = ""
    base = f"HTTP Error {err.code}: {err.reason}"
    return f"{base} | {detail}" if detail else base


def _is_transient_llm_error(err: Exception) -> bool:
    """Return True if an LLM failure looks like a timeout or transient 5xx/rate-limit error."""
    if isinstance(err, TimeoutError):
        return True
    if isinstance(err, urllib.error.HTTPError) and err.code in {429, 500, 502, 503, 504}:
        return True
    if isinstance(err, urllib.error.URLError) and isinstance(getattr(err, "reason", None), TimeoutError):
        return True
    msg = str(err).lower()
    return any(tok in msg for tok in ("timed out", "timeout", "http error 5", "http error 429"))


def _call_local_llm_json(
    endpoint: str,
    llm_model: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    timeout: float = LLM_TIMEOUT_SECONDS,
    max_tokens: int = LLM_MAX_TOKENS,
    max_retries: int = LLM_MAX_RETRIES,
) -> dict[str, Any]:
    """Send a chat completion request to the local LLM and parse its JSON object response."""
    req_body = json.dumps({
        "model": llm_model,
        "temperature": LLM_TEMPERATURE,
        "seed": LLM_SEED,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }).encode("utf-8")

    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            endpoint,
            data=req_body,
            headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                content = result["choices"][0]["message"]["content"].strip()
                content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
                parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError("LLM response is not a JSON object")
            return parsed
        except urllib.error.HTTPError as e:
            formatted = _format_http_error(e)
            last_err = RuntimeError(formatted)
            if e.code in {429, 500, 502, 503, 504} and attempt < max_retries:
                wait_s = LLM_RETRY_BACKOFF_SECONDS * (attempt + 1)
                print(f"  [Retry] {formatted}; waiting {wait_s:g}s before retry {attempt + 1}/{max_retries}...")
                time.sleep(wait_s)
                continue
            raise last_err from e
        except (TimeoutError, urllib.error.URLError) as e:
            last_err = e
            if _is_transient_llm_error(e) and attempt < max_retries:
                wait_s = LLM_RETRY_BACKOFF_SECONDS * (attempt + 1)
                print(f"  [Retry] {e}; waiting {wait_s:g}s before retry {attempt + 1}/{max_retries}...")
                time.sleep(wait_s)
                continue
            raise

    if last_err is not None:
        raise last_err
    raise RuntimeError("LLM request failed without an error")


def distill_with_local_llm(
    raw_meta: dict[str, Any],
    rel_path: str,
    file_stem: str,
    categories_map: dict[str, str],
    fallback_category: str,
    llm_base_url: str,
    llm_model: str,
    lang: str = "zh",
    llm_timeout: float = LLM_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    path_parts = Path(rel_path).parts
    folder_hint = "/".join(path_parts[:-1]) if len(path_parts) > 1 else ""
    top_folder_hint = path_parts[0] if len(path_parts) > 1 else ""
    system_prompt = _build_distill_system_prompt(categories_map, fallback_category, lang)

    user_payload = {
        "folder_hint": folder_hint,
        "file_stem": file_stem,
        "model_name": raw_meta.get("model_name"),
        "base_model": raw_meta.get("base_model"),
        "nsfw_flag": raw_meta.get("nsfw", False),
        "trained_words": [str(w).strip() for w in (raw_meta.get("trained_words") or []) if str(w).strip()][:12],
        "tags": [str(t).strip() for t in (raw_meta.get("tags") or []) if str(t).strip()][:15],
        "hint_weight": raw_meta.get("hint_weight", ""),
        "hint_weight_range": raw_meta.get("hint_weight_range", ""),
        "notes": str(raw_meta.get("notes") or "")[:400],
        "description": str(raw_meta.get("description") or "")[:500],
    }

    endpoint = f"{llm_base_url.rstrip('/')}/chat/completions"
    card = _call_local_llm_json(
        endpoint, llm_model, system_prompt, user_payload, timeout=llm_timeout
    )

    specific_categories = {k: v for k, v in categories_map.items() if k != fallback_category}
    lower_to_specific = {k.lower(): k for k in specific_categories}

    primary_function = str(card.get("primary_function") or "").strip()
    raw_cat = str(card.get("category") or "").strip()
    matched_specific = lower_to_specific.get(raw_cat.lower())

    needs_manual_review = False
    review_reason = ""

    if matched_specific:
        category = matched_specific
    else:
        print(f"  [Reclassify Gate] {rel_path}: stage-1 returned {raw_cat!r}, running stage-2 check...")
        reclassify_prompt = _build_reclassify_system_prompt(categories_map, fallback_category, lang)
        reclassify_payload = dict(user_payload)
        reclassify_payload["stage1_primary_function"] = primary_function
        reclassify_payload["stage1_raw_category"] = raw_cat

        card2 = _call_local_llm_json(
            endpoint, llm_model, reclassify_prompt, reclassify_payload, timeout=llm_timeout
        )
        unclassifiable = parse_bool(card2.get("unclassifiable"))
        raw_cat2 = str(card2.get("category") or "").strip()
        matched_specific2 = lower_to_specific.get(raw_cat2.lower())
        stage2_pf = str(card2.get("primary_function") or "").strip()
        if stage2_pf:
            primary_function = stage2_pf

        if not unclassifiable and matched_specific2:
            category = matched_specific2
        else:
            category = fallback_category
            needs_manual_review = True
            review_reason = str(
                card2.get("reason")
                or stage2_pf
                or (
                    "Marked unclassifiable in stage 2"
                    if unclassifiable
                    else f"Stage 2 returned invalid category: {raw_cat2!r}"
                )
            ).strip()

    trigger_words = _resolve_card_trigger_words(
        raw_meta.get("trained_words"),
        card.get("trigger_words"),
        max_items=8,
    )

    norm_base = normalize_base_model(
        llm_base=str(card.get("base_model") or ""),
        raw_base=str(raw_meta.get("base_model") or ""),
        top_folder_hint=top_folder_hint,
        file_stem=file_stem,
    )

    is_nsfw = parse_bool(card.get("is_nsfw")) or parse_bool(raw_meta.get("nsfw"))
    recommended_weight, weight_range = _resolve_card_weights(
        llm_weight=card.get("recommended_weight"),
        llm_range=card.get("weight_range"),
        hint_weight=raw_meta.get("hint_weight"),
        hint_range=raw_meta.get("hint_weight_range"),
        default="0.8",
    )

    result_card: dict[str, Any] = {
        "clean_name": str(card.get("clean_name") or raw_meta.get("model_name") or file_stem),
        "category": category,
        "is_nsfw": is_nsfw,
        "base_model": norm_base,
        "trigger_words": trigger_words,
        "recommended_weight": recommended_weight,
        "summary": str(card.get("summary") or ""),
        "needs_manual_review": needs_manual_review,
    }
    if weight_range:
        result_card["weight_range"] = weight_range
    if primary_function:
        result_card["primary_function"] = primary_function
    if needs_manual_review and review_reason:
        result_card["review_reason"] = review_reason
    return result_card


def _normalize_sha256(value: Any) -> str:
    """Return an uppercase 64-char hex SHA-256 string if valid, otherwise ''."""
    if isinstance(value, str):
        cleaned = value.strip().upper()
        if len(cleaned) == 64 and all(c in "0123456789ABCDEF" for c in cleaned):
            return cleaned
    return ""


def _find_moved_entry_key(
    unclaimed_old: dict[str, dict[str, Any]],
    sha256: str,
    size: int,
    mtime: float,
    filename: str,
) -> str | None:
    """Match an unclaimed old catalog entry for a moved or renamed file."""
    hash_candidates = [
        old_k
        for old_k, old_v in unclaimed_old.items()
        if _normalize_sha256(old_v.get("sha256")) == sha256 and old_v.get("size") == size
    ]
    if hash_candidates:
        same_name = [old_k for old_k in hash_candidates if Path(old_k).name == filename]
        return same_name[0] if same_name else hash_candidates[0]

    # Fallback for legacy entries without sha256: accept only a unique match.
    no_hash_unclaimed = [
        (old_k, old_v)
        for old_k, old_v in unclaimed_old.items()
        if not _normalize_sha256(old_v.get("sha256"))
    ]
    name_size_mtime_matches = [
        old_k
        for old_k, old_v in no_hash_unclaimed
        if Path(old_k).name == filename
        and old_v.get("size") == size
        and old_v.get("mtime") == mtime
    ]
    if len(name_size_mtime_matches) == 1:
        return name_size_mtime_matches[0]
    if len(name_size_mtime_matches) == 0:
        size_mtime_matches = [
            old_k
            for old_k, old_v in no_hash_unclaimed
            if old_v.get("size") == size and old_v.get("mtime") == mtime
        ]
        if len(size_mtime_matches) == 1:
            return size_mtime_matches[0]
    return None


def _find_duplicate_entry(
    claimed_entries: dict[str, dict[str, Any]],
    sha256: str,
    size: int,
    target_lang: str,
) -> tuple[str, dict[str, Any]] | None:
    """Find an already-claimed entry with identical (sha256, size) for duplicate reuse."""
    for src_rel, src_entry in claimed_entries.items():
        if (
            src_entry.get("lang", "zh") == target_lang
            and isinstance(src_entry.get("card"), dict)
            and _normalize_sha256(src_entry.get("sha256")) == sha256
            and src_entry.get("size") == size
        ):
            return src_rel, src_entry
    return None


def _compute_sidecar_hash(cand: Path, suffix: str) -> str:
    """Hash semantic fields for .metadata.json to ignore timestamp/stats churn, or raw bytes otherwise."""
    if suffix == ".metadata.json":
        parsed = _parse_lora_manager_metadata(cand)
        if parsed is not None:
            return (
                hashlib.sha256(
                    json.dumps(parsed, sort_keys=True, ensure_ascii=False).encode("utf-8")
                )
                .hexdigest()
                .upper()
            )
    return compute_sha256(cand)


def _collect_sidecar_hashes(
    sf_path: Path,
    root: Path,
    excluded_names: set[str],
    excluded_paths: set[Path],
) -> list[list[str]]:
    """Collect sorted [rel_path, sha256] pairs for sidecars actually read by the indexer."""
    sidecars: list[list[str]] = []
    for suffix in SIDECAR_SUFFIXES:
        cand = sf_path.with_suffix(suffix)
        if not cand.is_file():
            continue
        if cand.name in excluded_names or cand.name.endswith(".tmp") or ".tmp." in cand.name:
            continue
        try:
            if cand.resolve() in excluded_paths:
                continue
            rel_sidecar = cand.relative_to(root).as_posix()
        except ValueError:
            rel_sidecar = cand.name
        sidecars.append([rel_sidecar, _compute_sidecar_hash(cand, suffix)])
    sidecars.sort(key=lambda item: item[0])
    return sidecars


def _compute_categories_state_hash(
    categories_map: dict[str, str],
    fallback_category: str,
    default_template_path: str | Path = SRC_DIR / "categories.default.json",
) -> str:
    """Hash both active categories and categories.default.json so edits to either trigger rebuild."""
    default_bytes_sha = ""
    default_file = Path(default_template_path)
    if default_file.is_file():
        default_bytes_sha = hashlib.sha256(default_file.read_bytes()).hexdigest()
    payload = {
        "active": {"fallback_category": fallback_category, "categories": categories_map},
        "default_file_sha256": default_bytes_sha,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _build_entry_fingerprint_from_config(
    sf_path: Path,
    rel_path: str,
    stat: os.stat_result,
    root: Path,
    config_snapshot: dict[str, Any],
    excluded_names: set[str],
    excluded_paths: set[Path],
) -> tuple[str, dict[str, str]]:
    """Compute source_fingerprint and component hashes using a saved config_snapshot."""
    weight_meta = {
        "rel_path": rel_path,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "edge_sha256": compute_edge_sha256(sf_path),
    }
    sidecars_list = _collect_sidecar_hashes(sf_path, root, excluded_names, excluded_paths)
    fp_payload = {
        "schema_version": config_snapshot["schema_version"],
        "weight": weight_meta,
        "sidecars": sidecars_list,
        "prompt_hash": config_snapshot["prompt_hash"],
        "categories_hash": config_snapshot["categories_hash"],
        "llm_config": config_snapshot["llm_config"],
    }
    source_fp = hashlib.sha256(
        json.dumps(fp_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    part_hashes = {
        "weight": hashlib.sha256(
            json.dumps(weight_meta, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "sidecars": hashlib.sha256(
            json.dumps(sidecars_list, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "config": hashlib.sha256(
            json.dumps(
                {
                    "schema_version": config_snapshot["schema_version"],
                    "prompt_hash": config_snapshot["prompt_hash"],
                    "categories_hash": config_snapshot["categories_hash"],
                    "llm_config": config_snapshot["llm_config"],
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest(),
    }
    return source_fp, part_hashes


def _compute_source_fingerprint(
    sf_path: Path,
    rel_path: str,
    stat: os.stat_result,
    root: Path,
    prompt_hash: str,
    categories_hash: str,
    llm_model: str,
    target_lang: str,
    excluded_names: set[str],
    excluded_paths: set[Path],
) -> tuple[str, dict[str, str]]:
    """Compute a deterministic source_fingerprint and component hashes for a LoRA entry."""
    config_snapshot = {
        "schema_version": INDEXER_SCHEMA_VERSION,
        "prompt_hash": prompt_hash,
        "categories_hash": categories_hash,
        "llm_config": {
            "model": llm_model,
            "lang": target_lang,
            "temperature": LLM_TEMPERATURE,
            "seed": LLM_SEED,
            "response_format": "json_object",
        },
    }
    return _build_entry_fingerprint_from_config(
        sf_path=sf_path,
        rel_path=rel_path,
        stat=stat,
        root=root,
        config_snapshot=config_snapshot,
        excluded_names=excluded_names,
        excluded_paths=excluded_paths,
    )


def _compute_catalog_fingerprint(
    entry_pairs: list[tuple[str, str]],
    categories_map: dict[str, str],
    fallback_category: str,
) -> str:
    """Compute a deterministic catalog_fingerprint for downstream pairing_catalog output."""
    agg_prompt_hash = hashlib.sha256(CATALOG_AGGREGATION_PROMPT.encode("utf-8")).hexdigest()
    categories_hash = hashlib.sha256(
        json.dumps(
            {"fallback_category": fallback_category, "categories": categories_map},
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    payload = {
        "catalog_schema_version": CATALOG_SCHEMA_VERSION,
        "aggregation_prompt_hash": agg_prompt_hash,
        "aggregation_model": "",
        "categories_hash": categories_hash,
        "entries": [[k, fp] for k, fp in sorted(entry_pairs, key=lambda item: item[0])],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _is_valid_catalog_entry(entry: Any) -> bool:
    """Return True if an existing catalog entry has valid required fields and fingerprint."""
    if not isinstance(entry, dict):
        return False
    if not isinstance(entry.get("rel_path"), str) or not entry["rel_path"].strip():
        return False
    fp = entry.get("source_fingerprint")
    if not isinstance(fp, str) or len(fp) != 64:
        return False
    card = entry.get("card")
    if not isinstance(card, dict):
        return False
    clean_name = card.get("clean_name")
    category = card.get("category")
    return (
        isinstance(clean_name, str)
        and bool(clean_name.strip())
        and isinstance(category, str)
        and bool(category.strip())
    )


def _needs_reclassify_other(
    entry: Any,
    categories_map: dict[str, str],
    fallback_category: str,
) -> bool:
    """Return True if an existing entry is fallback/review-flagged/invalid and needs re-classification."""
    if not isinstance(entry, dict) or not isinstance(entry.get("card"), dict):
        return True
    card = entry["card"]
    cat = str(card.get("category") or "").strip()
    if not cat or cat not in categories_map:
        return True
    if cat.lower() == fallback_category.lower():
        return True
    if parse_bool(card.get("needs_manual_review")):
        return True
    return False


def _detect_rebuild_reason(
    force: bool,
    reclassify_other: bool,
    rel_path: str,
    old_catalog: dict[str, Any],
    old_part_hashes: dict[str, Any],
    new_part_hashes: dict[str, str],
    categories_map: dict[str, str],
    fallback_category: str,
) -> str:
    """Describe why a LoRA entry is being rebuilt."""
    if force:
        return "force"
    if rel_path not in old_catalog:
        return "new"
    old_entry = old_catalog.get(rel_path)
    if reclassify_other and _needs_reclassify_other(old_entry, categories_map, fallback_category):
        return "reclassify-other"
    if not _is_valid_catalog_entry(old_entry):
        return "missing/invalid fingerprint"
    prev_parts = old_part_hashes.get(rel_path)
    if isinstance(prev_parts, dict):
        reasons: list[str] = []
        if prev_parts.get("weight") != new_part_hashes["weight"]:
            reasons.append("weight changed")
        if prev_parts.get("sidecars") != new_part_hashes["sidecars"]:
            reasons.append("sidecar changed")
        if prev_parts.get("config") != new_part_hashes["config"]:
            reasons.append("prompt/model/schema changed")
        if reasons:
            return ", ".join(reasons)
    return "fingerprint changed"


def _normalize_target_rel_paths(target_rel_paths: Any) -> set[str] | None:
    """Normalize an iterable of target relative paths to POSIX keys, or None when unset."""
    if target_rel_paths is None:
        return None
    normalized: set[str] = set()
    for raw in target_rel_paths:
        cleaned = str(raw or "").strip().replace("\\", "/")
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        cleaned = cleaned.strip("/")
        if cleaned:
            normalized.add(cleaned)
    return normalized


def _resolve_target_matches(
    available_rels: set[str],
    target_set: set[str],
) -> tuple[set[str], list[str]]:
    """Match requested target rel_paths against disk paths (exact POSIX, then case-insensitive)."""
    lower_to_actual = {p.lower(): p for p in available_rels}
    matched: set[str] = set()
    missing: list[str] = []
    for target in sorted(target_set):
        if target in available_rels:
            matched.add(target)
        elif target.lower() in lower_to_actual:
            matched.add(lower_to_actual[target.lower()])
        else:
            missing.append(target)
    return matched, missing


def build_pairing_catalog(
    lora_dir: str | Path,
    catalog_path: str | Path = WORKSPACE_DIR / "pairing_catalog.json",
    llm_base_url: str = "http://127.0.0.1:11434/v1",
    llm_model: str = "qwen4",
    categories_path: str | Path = WORKSPACE_DIR / "categories.json",
    lang: str = "zh",
    api_delay: float = 0.35,
    force: bool = False,
    reclassify_other: bool = False,
    target_rel_paths: Any = None,
    stop_event: Any = None,
    progress_cb: Any = None,
    llm_timeout: float = LLM_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    root = Path(lora_dir).resolve()

    cat_file = Path(catalog_path)
    cat_file.parent.mkdir(parents=True, exist_ok=True)
    mirror_file = root / ".pairing_catalog.json"
    state_file = cat_file.with_suffix(".state.json")
    categories_mirror_file = root / ".categories.json"
    mirror_error: OSError | None = None

    def save_catalog_files(data: dict[str, Any]) -> None:
        nonlocal mirror_error
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        _write_text_atomic(cat_file, payload)
        try:
            _write_text_atomic(mirror_file, payload)
            mirror_error = None
        except OSError as e:
            mirror_error = e

    def save_state_file(catalog_fp: str, entry_pairs: list[tuple[str, str]], entry_parts: dict[str, dict[str, str]]) -> None:
        state_payload = json.dumps(
            {
                "catalog_schema_version": CATALOG_SCHEMA_VERSION,
                "catalog_fingerprint": catalog_fp,
                "config_snapshot": config_snapshot,
                "entries": [[k, fp] for k, fp in sorted(entry_pairs, key=lambda item: item[0])],
                "entry_parts": entry_parts,
            },
            ensure_ascii=False,
            indent=2,
        )
        _write_text_atomic(state_file, state_payload)

    civitai_key = os.getenv("CIVITAI_API_KEY")
    categories_map, fallback_category = load_categories_config(categories_path)
    target_lang = "en" if str(lang).strip().lower().startswith("en") else "zh"
    prompt_hash = _compute_distill_prompt_hash(categories_map, fallback_category, target_lang)
    categories_hash = _compute_categories_state_hash(categories_map, fallback_category)
    config_snapshot = {
        "schema_version": INDEXER_SCHEMA_VERSION,
        "prompt_hash": prompt_hash,
        "categories_hash": categories_hash,
        "llm_config": {
            "model": llm_model,
            "lang": target_lang,
            "temperature": LLM_TEMPERATURE,
            "seed": LLM_SEED,
            "response_format": "json_object",
        },
    }

    old_catalog: dict[str, Any] = {}
    old_catalog_valid = False
    if cat_file.is_file():
        try:
            loaded_catalog = json.loads(cat_file.read_text(encoding="utf-8"))
            if isinstance(loaded_catalog, dict):
                old_catalog = loaded_catalog
                old_catalog_valid = True
        except Exception:
            old_catalog = {}

    mirror_valid = False
    if mirror_file.is_file() and old_catalog_valid:
        try:
            mirror_loaded = json.loads(mirror_file.read_text(encoding="utf-8"))
            mirror_valid = isinstance(mirror_loaded, dict) and cat_file.read_bytes() == mirror_file.read_bytes()
        except Exception:
            mirror_valid = False

    old_state: dict[str, Any] = {}
    if state_file.is_file():
        try:
            loaded_state = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(loaded_state, dict):
                old_state = loaded_state
        except Exception:
            old_state = {}
    old_part_hashes: dict[str, Any] = (
        old_state.get("entry_parts") if isinstance(old_state.get("entry_parts"), dict) else {}
    )

    excluded_sidecar_names = {
        "pairing_catalog.json",
        ".pairing_catalog.json",
        "pairing_catalog.state.json",
        "categories.json",
        ".categories.json",
        "move_manifest.json",
        cat_file.name,
        mirror_file.name,
        state_file.name,
    }
    excluded_sidecar_paths = {
        cat_file.resolve(),
        mirror_file.resolve(),
        state_file.resolve(),
        categories_mirror_file.resolve(),
    }

    target_set = _normalize_target_rel_paths(target_rel_paths)
    targeted_mode = target_set is not None
    if targeted_mode and not target_set:
        print("[Warning] No valid target paths provided; skipping targeted rebuild.")
        return old_catalog

    scanned_paths = sorted(
        {
            sf_path
            for ext in SUPPORTED_LORA_EXTENSIONS
            for sf_path in root.rglob(f"*{ext}")
        }
    )
    path_by_rel: dict[str, Path] = {
        sf_path.relative_to(root).as_posix(): sf_path
        for sf_path in scanned_paths
    }
    scanned_rel_set = set(path_by_rel.keys())
    matched_targets: set[str] = set()
    if targeted_mode and target_set is not None:
        matched_targets, missing_targets = _resolve_target_matches(scanned_rel_set, target_set)
        for missing_rel in missing_targets:
            print(f"[Warning] Target file not found on disk, skipping: {missing_rel}")
        print(f"[Targeted Rebuild] {len(matched_targets)} file(s) selected for forced re-indexing.")

    scanned_files: list[tuple[Path, str, os.stat_result, str, dict[str, str]]] = []
    for rel_path in sorted(matched_targets if targeted_mode else path_by_rel.keys()):
        sf_path = path_by_rel[rel_path]
        stat = sf_path.stat()
        source_fp, part_hashes = _compute_source_fingerprint(
            sf_path=sf_path,
            rel_path=rel_path,
            stat=stat,
            root=root,
            prompt_hash=prompt_hash,
            categories_hash=categories_hash,
            llm_model=llm_model,
            target_lang=target_lang,
            excluded_names=excluded_sidecar_names,
            excluded_paths=excluded_sidecar_paths,
        )
        scanned_files.append((sf_path, rel_path, stat, source_fp, part_hashes))

    pending_old: dict[str, Any] = dict(old_catalog)
    new_catalog: dict[str, Any] = {}
    new_part_hashes: dict[str, dict[str, str]] = {}
    claimed_old_keys: set[str] = set()
    moved_old_keys: set[str] = set()
    to_process: list[tuple[Path, str, os.stat_result, str, dict[str, str]]] = []
    save_ops = 0
    rebuilt_count = 0
    skipped_count = 0
    failed_count = 0
    dirty = False

    def maybe_checkpoint() -> None:
        if save_ops > 0 and save_ops % 5 == 0:
            save_catalog_files({**pending_old, **new_catalog})

    if targeted_mode:
        # Preserve every non-targeted cached entry untouched; force rebuild only matched targets.
        for old_k, old_v in old_catalog.items():
            if old_k in matched_targets:
                continue
            new_catalog[old_k] = old_v
            if isinstance(old_part_hashes.get(old_k), dict):
                new_part_hashes[old_k] = old_part_hashes[old_k]
            claimed_old_keys.add(old_k)
            pending_old.pop(old_k, None)
            skipped_count += 1
        to_process.extend(scanned_files)
    else:
        # Pass 1: Skip unchanged files whose source_fingerprint matches (unless targeted by --reclassify-other).
        for sf_path, rel_path, stat, source_fp, part_hashes in scanned_files:
            cached = old_catalog.get(rel_path) if old_catalog_valid else None
            reclassify_hit = reclassify_other and _needs_reclassify_other(
                cached, categories_map, fallback_category
            )
            if (
                not force
                and not reclassify_hit
                and _is_valid_catalog_entry(cached)
                and cached.get("lang", "zh") == target_lang
                and cached.get("source_fingerprint") == source_fp
            ):
                new_catalog[rel_path] = cached
                new_part_hashes[rel_path] = part_hashes
                claimed_old_keys.add(rel_path)
                pending_old.pop(rel_path, None)
                skipped_count += 1
                continue

            to_process.append((sf_path, rel_path, stat, source_fp, part_hashes))

    # Build unclaimed old entries pool (only entries absent from disk, same lang, valid card).
    unclaimed_old: dict[str, dict[str, Any]] = {} if targeted_mode else {
        old_k: old_v
        for old_k, old_v in old_catalog.items()
        if old_k not in claimed_old_keys
        and old_k not in scanned_rel_set
        and isinstance(old_v, dict)
        and old_v.get("lang", "zh") == target_lang
        and isinstance(old_v.get("card"), dict)
    }

    # Pass 2 & Pass 3: Track moved/duplicated new paths when compatible, otherwise rebuild.
    stopped_early = False
    total_to_process = len(to_process)
    if progress_cb is not None:
        progress_cb({"phase": "index", "current": 0, "total": total_to_process, "item": ""})
    for idx_proc, (sf_path, rel_path, stat, source_fp, part_hashes) in enumerate(to_process, 1):
        if stop_event is not None and stop_event.is_set():
            stopped_early = True
            print("[Stopped] Stop requested. Saving completed progress for resume...")
            break
        if progress_cb is not None:
            progress_cb({"phase": "index", "current": idx_proc - 1, "total": total_to_process, "item": rel_path})
        sha256: str | None = None
        is_new_path = rel_path not in old_catalog

        if not force and not targeted_mode and is_new_path:
            sha256 = compute_sha256(sf_path)
            matched_old_key = _find_moved_entry_key(
                unclaimed_old=unclaimed_old,
                sha256=sha256,
                size=stat.st_size,
                mtime=stat.st_mtime,
                filename=sf_path.name,
            )
            if matched_old_key is not None:
                prev_parts = old_part_hashes.get(matched_old_key)
                parts_compatible = (
                    not isinstance(prev_parts, dict)
                    or (
                        prev_parts.get("config") == part_hashes["config"]
                        and prev_parts.get("sidecars") == part_hashes["sidecars"]
                    )
                )
                if parts_compatible:
                    old_entry = unclaimed_old.pop(matched_old_key)
                    pending_old.pop(matched_old_key, None)
                    moved_old_keys.add(matched_old_key)
                    reused_entry = copy.deepcopy(old_entry)
                    reused_entry["rel_path"] = rel_path
                    reused_entry["size"] = stat.st_size
                    reused_entry["mtime"] = stat.st_mtime
                    reused_entry["sha256"] = sha256
                    reused_entry["source_fingerprint"] = source_fp
                    new_catalog[rel_path] = reused_entry
                    new_part_hashes[rel_path] = part_hashes
                    dirty = True
                    skipped_count += 1
                    save_ops += 1
                    print(f"[Moved] {matched_old_key} -> {rel_path} (reused cached card)")
                    maybe_checkpoint()
                    continue

            dup_hit = _find_duplicate_entry(
                claimed_entries=new_catalog,
                sha256=sha256,
                size=stat.st_size,
                target_lang=target_lang,
            )
            if dup_hit is not None:
                src_rel, src_entry = dup_hit
                src_parts = new_part_hashes.get(src_rel)
                parts_compatible = (
                    not isinstance(src_parts, dict)
                    or (
                        src_parts.get("config") == part_hashes["config"]
                        and src_parts.get("sidecars") == part_hashes["sidecars"]
                    )
                )
                if parts_compatible:
                    dup_entry = copy.deepcopy(src_entry)
                    dup_entry["rel_path"] = rel_path
                    dup_entry["size"] = stat.st_size
                    dup_entry["mtime"] = stat.st_mtime
                    dup_entry["sha256"] = sha256
                    dup_entry["source_fingerprint"] = source_fp
                    new_catalog[rel_path] = dup_entry
                    new_part_hashes[rel_path] = part_hashes
                    dirty = True
                    skipped_count += 1
                    save_ops += 1
                    print(f"[Duplicate Reused] {src_rel} -> {rel_path} (reused cached card)")
                    maybe_checkpoint()
                    continue

        reason = "targeted" if targeted_mode else _detect_rebuild_reason(
            force=force,
            reclassify_other=reclassify_other,
            rel_path=rel_path,
            old_catalog=old_catalog if old_catalog_valid else {},
            old_part_hashes=old_part_hashes,
            new_part_hashes=part_hashes,
            categories_map=categories_map,
            fallback_category=fallback_category,
        )
        print(f"[Rebuilding ({target_lang}, {reason})] {rel_path}")

        if sha256 is None:
            sha256 = compute_sha256(sf_path)

        sidecar_meta = read_existing_sidecar(sf_path)
        if sidecar_meta is not None and _has_meaningful_sidecar_meta(sidecar_meta, sf_path.stem):
            raw_meta = sidecar_meta
        else:
            raw_meta = fetch_civitai_by_hash(sha256, api_key=civitai_key)
            time.sleep(api_delay)
        if raw_meta is None:
            raw_meta = read_safetensors_header(sf_path)
        elif _needs_header_backfill(raw_meta, sf_path.stem):
            raw_meta = _merge_missing_metadata(
                raw_meta, read_safetensors_header(sf_path), sf_path.stem
            )

        try:
            card = distill_with_local_llm(
                raw_meta=raw_meta,
                rel_path=rel_path,
                file_stem=sf_path.stem,
                categories_map=categories_map,
                fallback_category=fallback_category,
                llm_base_url=llm_base_url,
                llm_model=llm_model,
                lang=target_lang,
                llm_timeout=llm_timeout,
            )
            if (
                not isinstance(card, dict)
                or not isinstance(card.get("clean_name"), str)
                or not card["clean_name"].strip()
                or not isinstance(card.get("category"), str)
                or not card["category"].strip()
            ):
                raise ValueError("LLM returned invalid card structure")
        except Exception as e:
            failed_count += 1
            print(f"  [Failed] {rel_path}: {e}")
            old_entry = old_catalog.get(rel_path) if old_catalog_valid else None
            if isinstance(old_entry, dict) and isinstance(old_entry.get("card"), dict):
                # Keep previous entry without stamping the new source_fingerprint so next run retries.
                new_catalog[rel_path] = copy.deepcopy(old_entry)
                if isinstance(old_part_hashes.get(rel_path), dict):
                    new_part_hashes[rel_path] = old_part_hashes[rel_path]
                pending_old.pop(rel_path, None)
            if _is_transient_llm_error(e) and not (stop_event is not None and stop_event.is_set()):
                time.sleep(LLM_ERROR_COOLDOWN_SECONDS)
            continue

        new_catalog[rel_path] = {
            "rel_path": rel_path,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "sha256": sha256,
            "source_fingerprint": source_fp,
            "lang": target_lang,
            "meta_source": raw_meta.get("source", "unknown"),
            "card": card,
        }
        new_part_hashes[rel_path] = part_hashes
        pending_old.pop(rel_path, None)
        rebuilt_count += 1
        dirty = True
        save_ops += 1
        maybe_checkpoint()

    if stopped_early:
        partial_catalog = {k: v for k, v in sorted({**pending_old, **new_catalog}.items())}
        save_catalog_files(partial_catalog)
        print(
            f"[Stopped] Partial progress saved ({len(partial_catalog)} entries, "
            f"rebuilt={rebuilt_count}, skipped={skipped_count}, failed={failed_count}) -> {cat_file}"
        )
        return partial_catalog

    removed_keys = [] if targeted_mode else [
        old_k for old_k in old_catalog
        if old_k not in scanned_rel_set and old_k not in moved_old_keys
    ]
    removed_count = len(removed_keys)
    if removed_count > 0:
        dirty = True

    new_catalog = {k: new_catalog[k] for k in sorted(new_catalog)}
    entry_pairs = [
        (k, str(v.get("source_fingerprint") or ""))
        for k, v in new_catalog.items()
    ]
    catalog_fp = _compute_catalog_fingerprint(
        entry_pairs=entry_pairs,
        categories_map=categories_map,
        fallback_category=fallback_category,
    )
    saved_catalog_fp = old_state.get("catalog_fingerprint")
    needs_catalog_rebuild = (
        force
        or dirty
        or not old_catalog_valid
        or not mirror_valid
        or not categories_mirror_file.is_file()
        or saved_catalog_fp != catalog_fp
    )

    categories_mirror_error: OSError | None = None
    if needs_catalog_rebuild:
        save_catalog_files(new_catalog)
        active_cat_file = resolve_active_categories_file(categories_path)
        try:
            if active_cat_file is not None:
                cat_payload = active_cat_file.read_bytes()
            else:
                cat_payload = json.dumps(
                    {"fallback_category": fallback_category, "categories": categories_map},
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8")
            _write_bytes_atomic(categories_mirror_file, cat_payload)
        except OSError as e:
            categories_mirror_error = e
        save_state_file(catalog_fp, entry_pairs, new_part_hashes)
    elif old_state.get("config_snapshot") != config_snapshot:
        save_state_file(catalog_fp, entry_pairs, new_part_hashes)

    print(
        f"Done. Total: {len(new_catalog)} LoRAs "
        f"(rebuilt={rebuilt_count}, skipped={skipped_count}, removed={removed_count}, failed={failed_count}) -> {cat_file}"
    )
    print("Indexing does not move any LoRA files or folders.")
    if needs_catalog_rebuild:
        if mirror_error is None:
            print(f"[Open WebUI] Mirror index synced to {mirror_file}")
        else:
            print(f"[Warning] Could not sync mirror index to {mirror_file}: {mirror_error}")
        if categories_mirror_error is None:
            print(f"[Open WebUI] Mirror categories synced to {categories_mirror_file}")
        else:
            print(f"[Warning] Could not sync mirror categories to {categories_mirror_file}: {categories_mirror_error}")
    if progress_cb is not None and not stopped_early:
        progress_cb({"phase": "done", "current": total_to_process, "total": total_to_process, "item": ""})
    return new_catalog


if __name__ == "__main__":
    build_pairing_catalog(
        lora_dir="./models/loras",
        catalog_path="./pairing_catalog.json",
        llm_base_url=os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
        llm_model=os.getenv("LLM_MODEL", "qwen4"),
    )
