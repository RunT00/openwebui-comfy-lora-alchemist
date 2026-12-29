"""
model_organizer - Local diffusion model metadata indexer and organizer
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
USER_AGENT = "Model-Organizer-Tool/1.0 (Read-Only Indexer)"
INDEXER_SCHEMA_VERSION = "1"
CATALOG_SCHEMA_VERSION = "1"
SUPPORTED_MODEL_EXTENSIONS = (".safetensors", ".gguf", ".ckpt", ".pt", ".bin", ".pth")
SIDECAR_SUFFIXES = (".metadata.json", ".civitai.info", ".json", ".preview.png", ".png")
EDGE_HASH_BYTES = 64 * 1024
LLM_TEMPERATURE = 0.0
LLM_SEED = 42
LLM_TIMEOUT_SECONDS = 90
LLM_MAX_RETRIES = 1
LLM_RETRY_BACKOFF_SECONDS = 3.0
ROOT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT_DIR.parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
CONFIG_DIR = REPO_ROOT / "config"
DEFAULT_BASE_MODELS_PATH = CONFIG_DIR / "base_models.default.json"
LOCAL_BASE_MODELS_PATH = CONFIG_DIR / "base_models.local.json"
USER_BASE_MODELS_PATH = WORKSPACE_DIR / "base_models.json"


def _derive_custom_base_model_rules(
    name: str, extra_aliases: list[str] | None = None
) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Derive separator-variant aliases and a word-bounded filename regex from a model name."""
    cleaned = name.strip()
    low = cleaned.lower()
    derived_aliases: dict[str, str] = {low: cleaned}
    compact = re.sub(r"[-_\s.]+", "", low)
    if compact:
        derived_aliases[compact] = cleaned
    for sep in ("_", "-", " "):
        variant = re.sub(r"[-_\s]+", sep, low)
        if variant:
            derived_aliases[variant] = cleaned
    for raw_a in extra_aliases or []:
        alias = str(raw_a).strip().lower()
        if alias:
            derived_aliases[alias] = cleaned

    tokens = [
        re.escape(tok)
        for chunk in re.split(r"[-_\s.]+", low)
        for tok in re.findall(r"[a-z]+|\d+|[^a-z\d]+", chunk)
        if tok
    ]
    patterns: list[tuple[str, str]] = []
    if tokens:
        body = r"[-_\s.]?".join(tokens)
        patterns.append((rf"(?:^|[^a-z0-9]){body}(?:$|[^a-z0-9])", cleaned))
    return derived_aliases, patterns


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
    scope: str = "model",
) -> tuple[dict[str, str], set[str], list[tuple[str, str]], list[str]]:
    """
    Load shared base model aliases, non-base folder exclusions, filename patterns,
    and canonical prompt examples from config/base_models.default.json, incrementally merging
    config/base_models.local.json (shared) and workspace/base_models.json (per-organizer).
    """
    aliases: dict[str, str] = {}
    excluded: set[str] = set()
    patterns: list[tuple[str, str]] = []
    examples: list[str] = []

    def _merge_file(cfg_path: Path, is_override: bool = False) -> None:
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
                patterns[:] = [
                    (pat, rename_map.get(can.lower(), can))
                    for pat, can in patterns
                ]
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
        raw_patterns = data.get("filename_patterns")
        if isinstance(raw_patterns, list):
            parsed_pats: list[tuple[str, str]] = []
            for item in raw_patterns:
                if isinstance(item, dict):
                    pat = str(item.get("pattern") or "").strip()
                    can = str(item.get("canonical") or "").strip()
                elif isinstance(item, (list, tuple)) and len(item) == 2:
                    pat, can = str(item[0]).strip(), str(item[1]).strip()
                else:
                    continue
                if pat and can:
                    re.compile(pat)
                    parsed_pats.append((pat, can))
            if is_override:
                patterns[:0] = parsed_pats
            else:
                patterns.extend(parsed_pats)
        raw_examples = data.get("canonical_examples")
        if isinstance(raw_examples, list):
            cleaned_ex = [str(x).strip() for x in raw_examples if str(x).strip()]
            if data.get("replace_canonical_examples"):
                examples.clear()
            _append_unique(examples, cleaned_ex)

        # Expand simple user-added custom_base_models without requiring manual regex.
        custom_entries = _parse_custom_base_models(data.get("custom_base_models"))
        custom_pats: list[tuple[str, str]] = []
        for cname, caliases in custom_entries:
            _append_unique(examples, [cname])
            d_aliases, d_pats = _derive_custom_base_model_rules(cname, caliases)
            aliases.update(d_aliases)
            custom_pats.extend(d_pats)
        if custom_pats:
            patterns[:0] = custom_pats

    def_file = Path(default_path)
    if def_file.is_file():
        _merge_file(def_file, is_override=False)
    else:
        print(f"[Warning] Shared base model config not found: {def_file}; using identity normalization.")

    for extra_path in (local_path, override_path):
        if extra_path:
            ov_file = Path(extra_path)
            if ov_file.is_file():
                try:
                    _merge_file(ov_file, is_override=True)
                except Exception as e:
                    print(f"[Warning] Failed to load base model overrides from {ov_file}: {e}")

    return aliases, excluded, patterns, examples


BASE_MODEL_ALIASES: dict[str, str]
NON_BASE_MODEL_FOLDERS: set[str]
FILENAME_BASE_PATTERNS: list[tuple[str, str]]
BASE_MODEL_EXAMPLES: list[str]
(
    BASE_MODEL_ALIASES,
    NON_BASE_MODEL_FOLDERS,
    FILENAME_BASE_PATTERNS,
    BASE_MODEL_EXAMPLES,
) = load_base_model_config(scope="model")


def reload_base_model_config(
    override_path: str | Path | None = USER_BASE_MODELS_PATH,
    local_path: str | Path | None = LOCAL_BASE_MODELS_PATH,
) -> None:
    """Reload base model rules in-place (used when overriding config path dynamically)."""
    aliases, excluded, patterns, examples = load_base_model_config(
        override_path=override_path, local_path=local_path, scope="model"
    )
    BASE_MODEL_ALIASES.clear()
    BASE_MODEL_ALIASES.update(aliases)
    NON_BASE_MODEL_FOLDERS.clear()
    NON_BASE_MODEL_FOLDERS.update(excluded)
    FILENAME_BASE_PATTERNS[:] = patterns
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
    _write_text_atomic(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    reload_base_model_config(local_path=target)
    return target

PRECISION_PATTERNS: list[tuple[str, str]] = [
    (r"(?:^|[^a-z0-9])(nvfp4|fp4)(?:$|[^a-z0-9])", "nvfp4"),
    (r"(?:^|[^a-z0-9])(fp8_e4m3fn|fp8_e5m2|fp8)(?:$|[^a-z0-9])", "fp8"),
    (r"(?:^|[^a-z0-9])bf16(?:$|[^a-z0-9])", "bf16"),
    (r"(?:^|[^a-z0-9])fp16(?:$|[^a-z0-9])", "fp16"),
    (r"(?:^|[^a-z0-9])fp32(?:$|[^a-z0-9])", "fp32"),
    (r"(?:^|[^a-z0-9])(q[2-8]_[01k](?:_[sml])?|iq[1-4]_[a-z]+)(?:$|[^a-z0-9])", ""),
]


def _write_text_atomic(target_path: Path, text: str) -> None:
    """Write UTF-8 text atomically within the target directory using a .tmp file and os.replace."""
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


def parse_bool(value: Any) -> bool:
    """Parse boolean values safely so the string 'false' is not treated as True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y"}
    return False


def _normalize_sha256(value: Any) -> str:
    """Return an uppercase 64-char hex SHA-256 string if valid, otherwise ''."""
    if isinstance(value, str):
        cleaned = value.strip().upper()
        if len(cleaned) == 64 and all(c in "0123456789ABCDEF" for c in cleaned):
            return cleaned
    return ""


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


def infer_precision_hint(file_path: Path, header_dtypes: set[str] | None = None) -> str:
    """Infer weight precision or GGUF quantization from filename or header tensor dtypes."""
    stem_lower = file_path.stem.lower()
    for pattern, label in PRECISION_PATTERNS:
        m = re.search(pattern, stem_lower)
        if m:
            return label or m.group(1).upper()
    if header_dtypes:
        priority = ("F8_E4M3", "F8_E5M2", "BF16", "F16", "F32")
        for dt in priority:
            if dt in header_dtypes:
                return {
                    "F8_E4M3": "fp8",
                    "F8_E5M2": "fp8",
                    "BF16": "bf16",
                    "F16": "fp16",
                    "F32": "fp32",
                }[dt]
    return ""


def normalize_base_model(
    llm_base: str = "",
    raw_base: str = "",
    top_folder_hint: str = "",
    file_stem: str = "",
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

    # 1. Prefer explicit base model values from LLM, Civitai, or sidecar/header metadata.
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
            if "ZIB" in stem_upper or "BASE" in stem_upper:
                return "ZImageBase"
            if "ZIT" in stem_upper or "TURBO" in stem_upper:
                return "ZImageTurbo"
            hint_alias = BASE_MODEL_ALIASES.get(top_folder_hint.strip().lower())
            if hint_alias in {"ZImageBase", "ZImageTurbo"}:
                return hint_alias
        for pattern, canonical in FILENAME_BASE_PATTERNS:
            if re.search(pattern, cleaned_lower):
                return canonical
        normalized = re.sub(r"[\s\-]+", "_", cleaned)
        return BASE_MODEL_ALIASES.get(normalized.lower(), normalized)

    # 2. Check filename stem patterns (e.g., krea2_dev, moss_image, z_image_base).
    stem_lower = file_stem.strip().lower()
    for pattern, canonical in FILENAME_BASE_PATTERNS:
        if re.search(pattern, stem_lower):
            return canonical

    # 3. Fall back to top-level folder hint if it is not a generic folder name.
    if top_folder_hint:
        cleaned_hint = top_folder_hint.strip()
        if cleaned_hint.lower() not in excluded and cleaned_hint.lower() not in {"unknown", "none", ""}:
            alias_hit = BASE_MODEL_ALIASES.get(cleaned_hint.lower())
            if alias_hit:
                return alias_hit
            for pattern, canonical in FILENAME_BASE_PATTERNS:
                if re.search(pattern, cleaned_hint.lower()):
                    return canonical
            normalized = re.sub(r"[\s\-]+", "_", cleaned_hint)
            return BASE_MODEL_ALIASES.get(normalized.lower(), normalized)

    return "Unknown"


def _parse_model_manager_metadata(
    meta_path: Path, actual_sha256: str = ""
) -> tuple[dict[str, Any] | None, bool]:
    """
    Parse semantic fields from a .metadata.json sidecar and check whether any recorded sha256 matches.
    Returns (parsed_meta, hash_mismatch).
    """
    if not meta_path.exists():
        return None, False
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None, False

        sidecar_sha = _normalize_sha256(data.get("sha256"))
        if actual_sha256 and sidecar_sha and sidecar_sha != actual_sha256:
            return None, True

        civitai = data.get("civitai") if isinstance(data.get("civitai"), dict) else {}
        model_info = civitai.get("model") if isinstance(civitai.get("model"), dict) else {}

        fallback_stem = (
            meta_path.name[: -len(".metadata.json")]
            if meta_path.name.endswith(".metadata.json")
            else meta_path.stem
        )
        civitai_block: dict[str, Any] = {}
        if civitai.get("id") or civitai.get("modelId") or model_info.get("name"):
            civitai_block = {
                "model_id": civitai.get("modelId") or model_info.get("id"),
                "version_id": civitai.get("id"),
                "model_name": model_info.get("name") or data.get("model_name") or "",
                "version_name": civitai.get("name") or "",
                "base_model": civitai.get("baseModel") or data.get("base_model") or "",
                "model_type": model_info.get("type") or "",
            }

        return {
            "source": "sidecar_metadata_json",
            "model_name": data.get("model_name") or model_info.get("name") or fallback_stem,
            "base_model": data.get("base_model") or civitai.get("baseModel") or "Unknown",
            "trained_words": civitai.get("trainedWords", []),
            "tags": data.get("tags") or model_info.get("tags", []),
            "notes": data.get("notes", ""),
            "nsfw": (
                parse_bool(data.get("nsfw"))
                or parse_bool(civitai.get("is_nsfw"))
                or parse_bool(civitai.get("nsfw"))
                or parse_bool(model_info.get("nsfw"))
            ),
            "description": clean_html(data.get("modelDescription") or civitai.get("description")),
            "civitai": civitai_block,
        }, False
    except Exception:
        return None, False


def _extract_civitai_info_hashes(data: dict[str, Any]) -> set[str]:
    hashes: set[str] = set()
    files = data.get("files")
    if isinstance(files, list):
        for item in files:
            if not isinstance(item, dict):
                continue
            item_hashes = item.get("hashes")
            if isinstance(item_hashes, dict):
                h = _normalize_sha256(item_hashes.get("SHA256") or item_hashes.get("sha256"))
                if h:
                    hashes.add(h)
    return hashes


def read_existing_sidecar(
    model_path: Path, actual_sha256: str = ""
) -> tuple[dict[str, Any] | None, bool]:
    """Read local sidecar metadata when valid and consistent with actual_sha256."""
    lm_meta, lm_mismatch = _parse_model_manager_metadata(
        model_path.with_suffix(".metadata.json"), actual_sha256=actual_sha256
    )
    if lm_mismatch:
        return None, True
    if lm_meta is not None:
        return lm_meta, False

    for ext in (".civitai.info", ".json"):
        info_path = model_path.with_suffix(ext)
        if info_path.exists():
            try:
                data = json.loads(info_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and (
                    "baseModel" in data or "modelId" in data or "trainedWords" in data
                ):
                    info_hashes = _extract_civitai_info_hashes(data)
                    if actual_sha256 and info_hashes and actual_sha256 not in info_hashes:
                        return None, True
                    model_info = data.get("model") if isinstance(data.get("model"), dict) else {}
                    return {
                        "source": "civitai_info_readonly",
                        "model_name": model_info.get("name") or data.get("name") or model_path.stem,
                        "base_model": data.get("baseModel", "Unknown"),
                        "trained_words": data.get("trainedWords", []),
                        "tags": model_info.get("tags", []),
                        "notes": "",
                        "nsfw": (
                            parse_bool(data.get("nsfw"))
                            or parse_bool(data.get("is_nsfw"))
                            or parse_bool(model_info.get("nsfw"))
                        ),
                        "description": clean_html(data.get("description")),
                        "civitai": {
                            "model_id": data.get("modelId") or model_info.get("id"),
                            "version_id": data.get("id"),
                            "model_name": model_info.get("name") or "",
                            "version_name": data.get("name") or "",
                            "base_model": data.get("baseModel") or "",
                            "model_type": model_info.get("type") or "",
                        },
                    }, False
            except Exception:
                pass

    return None, False


def fetch_civitai_by_hash(sha256: str, api_key: str | None = None) -> dict[str, Any] | None:
    """Query Civitai API by full SHA-256 hash to recover model identity and base_model."""
    url = CIVITAI_HASH_API.format(sha256)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, headers=headers)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                model_info = data.get("model") if isinstance(data.get("model"), dict) else {}
                return {
                    "source": "civitai_hash_api",
                    "model_name": model_info.get("name") or data.get("name") or "",
                    "base_model": data.get("baseModel", "Unknown"),
                    "trained_words": data.get("trainedWords", []),
                    "tags": model_info.get("tags", []),
                    "notes": "",
                    "nsfw": (
                        parse_bool(data.get("nsfw"))
                        or parse_bool(data.get("is_nsfw"))
                        or parse_bool(model_info.get("nsfw"))
                    ),
                    "description": clean_html(data.get("description")),
                    "civitai": {
                        "model_id": data.get("modelId") or model_info.get("id"),
                        "version_id": data.get("id"),
                        "model_name": model_info.get("name") or "",
                        "version_name": data.get("name") or "",
                        "base_model": data.get("baseModel") or "",
                        "model_type": model_info.get("type") or "",
                    },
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
                    "(restricted models may require CIVITAI_API_KEY)."
                )
            return None
        except Exception:
            return None
    return None


def _read_gguf_string(f) -> str:
    raw_len = f.read(8)
    if len(raw_len) < 8:
        raise EOFError("Unexpected EOF reading GGUF string length")
    str_len = struct.unpack("<Q", raw_len)[0]
    if str_len > 256 * 1024:
        f.seek(str_len, os.SEEK_CUR)
        return ""
    data = f.read(str_len)
    return data.decode("utf-8", errors="ignore")


_GGUF_SCALAR_SIZES = {
    0: ("B", 1),
    1: ("b", 1),
    2: ("H", 2),
    3: ("h", 2),
    4: ("I", 4),
    5: ("i", 4),
    6: ("f", 4),
    7: ("?", 1),
    10: ("Q", 8),
    11: ("q", 8),
    12: ("d", 8),
}


def _read_gguf_value(f, vtype: int, depth: int = 0) -> Any:
    if depth > 4:
        raise ValueError("GGUF nesting too deep")
    if vtype in _GGUF_SCALAR_SIZES:
        fmt, size = _GGUF_SCALAR_SIZES[vtype]
        raw = f.read(size)
        if len(raw) < size:
            raise EOFError("Unexpected EOF reading GGUF scalar")
        return struct.unpack(f"<{fmt}", raw)[0]
    if vtype == 8:
        return _read_gguf_string(f)
    if vtype == 9:
        hdr = f.read(12)
        if len(hdr) < 12:
            raise EOFError("Unexpected EOF reading GGUF array header")
        elem_type, count = struct.unpack("<IQ", hdr)
        if elem_type in _GGUF_SCALAR_SIZES:
            _, size = _GGUF_SCALAR_SIZES[elem_type]
            f.seek(size * count, os.SEEK_CUR)
            return f"<array[{count}]>"
        if count > 4096:
            raise ValueError("Large non-scalar GGUF array")
        for _ in range(count):
            _read_gguf_value(f, elem_type, depth + 1)
        return f"<array[{count}]>"
    raise ValueError(f"Unsupported GGUF value type {vtype}")


def read_gguf_header(file_path: Path) -> dict[str, Any]:
    """Read general GGUF metadata KVs using only the Python standard library."""
    kv: dict[str, Any] = {}
    try:
        with file_path.open("rb") as f:
            if f.read(4) != b"GGUF":
                return {}
            hdr = f.read(20)
            if len(hdr) < 20:
                return {}
            version, _tensor_count, kv_count = struct.unpack("<IQQ", hdr)
            if version < 1 or version > 10:
                return {}
            for _ in range(min(kv_count, 128)):
                key = _read_gguf_string(f)
                raw_type = f.read(4)
                if len(raw_type) < 4:
                    break
                vtype = struct.unpack("<I", raw_type)[0]
                val = _read_gguf_value(f, vtype)
                if key.startswith("general.") or key.endswith(".architecture"):
                    kv[key] = val
    except Exception:
        pass
    return kv


def read_safetensors_header(file_path: Path) -> dict[str, Any]:
    """Extract metadata and lightweight tensor schema hints from a .safetensors header."""
    meta: dict[str, Any] = {}
    dtypes: set[str] = set()
    tensor_keys: list[str] = []
    try:
        with file_path.open("rb") as f:
            len_bytes = f.read(8)
            if len(len_bytes) == 8:
                header_len = struct.unpack("<Q", len_bytes)[0]
                if 0 < header_len <= 64 * 1024 * 1024:
                    header_data = json.loads(f.read(header_len).decode("utf-8"))
                    if isinstance(header_data, dict):
                        if isinstance(header_data.get("__metadata__"), dict):
                            meta = header_data["__metadata__"]
                        for k, v in header_data.items():
                            if k == "__metadata__" or not isinstance(v, dict):
                                continue
                            if len(tensor_keys) < 60:
                                tensor_keys.append(k)
                            dt = v.get("dtype")
                            if isinstance(dt, str):
                                dtypes.add(dt.upper())
    except Exception:
        pass

    arch_hint = (
        meta.get("modelspec.architecture")
        or meta.get("ss_base_model_version")
        or meta.get("ss_sd_model_name")
        or ""
    )
    if not arch_hint and tensor_keys:
        joined = " ".join(tensor_keys[:30])
        if "cap_embedder" in joined or "context_refiner" in joined:
            arch_hint = "Lumina2/Z-Image"
        elif "double_blocks." in joined and "single_blocks." in joined:
            arch_hint = "Flux"
        elif "blocks.0.cross_attn" in joined and "time_projection" in joined:
            arch_hint = "Wan"

    precision = infer_precision_hint(file_path, dtypes)
    notes_parts = []
    if meta.get("modelspec.description"):
        notes_parts.append(str(meta["modelspec.description"]))
    if meta.get("modelspec.resolution"):
        notes_parts.append(f"resolution={meta['modelspec.resolution']}")
    if precision:
        notes_parts.append(f"precision={precision}")

    return {
        "source": "safetensors_header",
        "model_name": meta.get("modelspec.title") or meta.get("ss_output_name") or file_path.stem,
        "base_model": arch_hint or "Unknown",
        "trained_words": [],
        "tags": [],
        "notes": " | ".join(notes_parts)[:800],
        "nsfw": False,
        "description": "",
        "header_info": {
            "architecture": str(arch_hint or ""),
            "title": str(meta.get("modelspec.title") or ""),
            "precision": precision,
        },
        "civitai": {},
    }


def read_model_header(file_path: Path) -> dict[str, Any]:
    """Read header metadata for .safetensors, .gguf, or other supported model weights."""
    suffix = file_path.suffix.lower()
    if suffix == ".safetensors":
        return read_safetensors_header(file_path)
    if suffix == ".gguf":
        kv = read_gguf_header(file_path)
        arch = str(kv.get("general.architecture") or "")
        name = str(kv.get("general.name") or kv.get("general.basename") or file_path.stem)
        precision = infer_precision_hint(file_path)
        notes = f"gguf_arch={arch}" if arch else ""
        if precision:
            notes = f"{notes} | precision={precision}".strip(" |")
        return {
            "source": "gguf_header",
            "model_name": name,
            "base_model": arch or "Unknown",
            "trained_words": [],
            "tags": [],
            "notes": notes,
            "nsfw": False,
            "description": "",
            "header_info": {
                "architecture": arch,
                "title": name,
                "precision": precision,
            },
            "civitai": {},
        }
    return {
        "source": "filename_only",
        "model_name": file_path.stem,
        "base_model": "Unknown",
        "trained_words": [],
        "tags": [],
        "notes": "",
        "nsfw": False,
        "description": "",
        "header_info": {
            "architecture": "",
            "title": "",
            "precision": infer_precision_hint(file_path),
        },
        "civitai": {},
    }


def compute_semantic_hash(
    raw_meta: dict[str, Any],
    header_meta: dict[str, Any],
    base_model: str,
) -> str:
    """
    Compute a deterministic SHA-256 semantic hash over model identity and metadata,
    ignoring volatile timestamps, download counters, and local file paths.
    """
    civitai = raw_meta.get("civitai") if isinstance(raw_meta.get("civitai"), dict) else {}
    header_info = (
        header_meta.get("header_info")
        if isinstance(header_meta.get("header_info"), dict)
        else {}
    )
    semantic_payload = {
        "model_name": str(raw_meta.get("model_name") or "").strip(),
        "base_model": str(base_model or raw_meta.get("base_model") or "Unknown").strip(),
        "nsfw": bool(raw_meta.get("nsfw", False)),
        "tags": sorted({str(t).strip().lower() for t in (raw_meta.get("tags") or []) if str(t).strip()}),
        "trained_words": sorted(
            {str(w).strip() for w in (raw_meta.get("trained_words") or []) if str(w).strip()}
        ),
        "description": str(raw_meta.get("description") or "").strip(),
        "notes": str(raw_meta.get("notes") or "").strip(),
        "civitai": {
            "model_id": civitai.get("model_id"),
            "version_id": civitai.get("version_id"),
            "model_name": str(civitai.get("model_name") or "").strip(),
            "version_name": str(civitai.get("version_name") or "").strip(),
            "base_model": str(civitai.get("base_model") or "").strip(),
            "model_type": str(civitai.get("model_type") or "").strip(),
        },
        "header_info": {
            "architecture": str(header_info.get("architecture") or "").strip(),
            "title": str(header_info.get("title") or "").strip(),
            "precision": str(header_info.get("precision") or "").strip(),
        },
    }
    return (
        hashlib.sha256(
            json.dumps(semantic_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        )
        .hexdigest()
        .upper()
    )


def _build_distill_system_prompt(lang: str) -> str:
    output_language = "English" if lang == "en" else "Chinese"
    return (
        "You are a ComfyUI diffusion model metadata standardization assistant. "
        "Analyze the filename, folder_hint, header info, tags, and Civitai metadata to produce a compact structured JSON card. "
        "Output ONLY valid JSON without Markdown code blocks.\n"
        f"Required JSON fields (write natural-language values in {output_language}):\n"
        '- "clean_name": Concise human-readable model name without cluttered file extensions\n'
        f'- "base_model": Standardized base model family name (e.g., {", ".join(BASE_MODEL_EXAMPLES)}; map ZIB to ZImageBase and ZIT to ZImageTurbo)\n'
        '- "precision": Quantization or precision string if known (e.g., bf16, fp8, fp16, Q4_K_M, Q8_0, or "")\n'
        '- "is_nsfw": Boolean (true/false)\n'
        '- "summary": Concise 1-sentence description of the diffusion model architecture and intended use'
    )


def _compute_distill_prompt_hash(lang: str) -> str:
    system_prompt = _build_distill_system_prompt(lang)
    user_spec = "folder_hint,file_stem,file_ext,model_name,base_model,civitai,tags[:15],notes[:400],description[:500]"
    payload = json.dumps(
        {"system_prompt": system_prompt, "user_template": user_spec},
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_transient_llm_error(err: BaseException) -> bool:
    """Return True if an LLM failure looks like a timeout or transient 5xx/rate-limit error."""
    if isinstance(err, TimeoutError):
        return True
    if isinstance(err, urllib.error.HTTPError):
        return err.code in {429, 500, 502, 503, 504}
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
    max_retries: int = LLM_MAX_RETRIES,
) -> dict[str, Any]:
    req_body = json.dumps(
        {
            "model": llm_model,
            "temperature": LLM_TEMPERATURE,
            "seed": LLM_SEED,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
        }
    ).encode("utf-8")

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
            last_err = e
            if e.code in {429, 500, 502, 503, 504} and attempt < max_retries:
                wait_s = LLM_RETRY_BACKOFF_SECONDS * (attempt + 1)
                print(f"  [Retry] HTTP {e.code}; waiting {wait_s:g}s before retry {attempt + 1}/{max_retries}...")
                time.sleep(wait_s)
                continue
            raise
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
    raise RuntimeError("LLM request failed without an exception")


def build_deterministic_card(
    raw_meta: dict[str, Any],
    header_meta: dict[str, Any],
    rel_path: str,
    file_path: Path,
) -> dict[str, Any]:
    path_parts = Path(rel_path).parts
    top_folder_hint = path_parts[0] if len(path_parts) > 1 else ""
    norm_base = normalize_base_model(
        raw_base=str(raw_meta.get("base_model") or ""),
        top_folder_hint=top_folder_hint,
        file_stem=file_path.stem,
    )
    header_info = header_meta.get("header_info") or {}
    precision = str(header_info.get("precision") or infer_precision_hint(file_path) or "")
    clean_name = str(raw_meta.get("model_name") or file_path.stem).strip() or file_path.stem
    summary = str(raw_meta.get("description") or raw_meta.get("notes") or "").strip()[:200]
    if not summary:
        parts = [norm_base]
        if precision:
            parts.append(precision)
        parts.append(file_path.suffix.lstrip(".").lower())
        summary = f"Diffusion model ({', '.join(parts)})"

    return {
        "clean_name": clean_name,
        "base_model": norm_base,
        "format": file_path.suffix.lstrip(".").lower(),
        "precision": precision,
        "is_nsfw": parse_bool(raw_meta.get("nsfw")),
        "summary": summary,
    }


def distill_with_local_llm(
    raw_meta: dict[str, Any],
    header_meta: dict[str, Any],
    rel_path: str,
    file_path: Path,
    llm_base_url: str,
    llm_model: str,
    lang: str = "zh",
    llm_timeout: float = LLM_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    path_parts = Path(rel_path).parts
    folder_hint = "/".join(path_parts[:-1]) if len(path_parts) > 1 else ""
    top_folder_hint = path_parts[0] if len(path_parts) > 1 else ""
    system_prompt = _build_distill_system_prompt(lang)

    user_payload = {
        "folder_hint": folder_hint,
        "file_stem": file_path.stem,
        "file_ext": file_path.suffix.lower(),
        "model_name": raw_meta.get("model_name"),
        "base_model": raw_meta.get("base_model"),
        "civitai": raw_meta.get("civitai") or {},
        "tags": [str(t).strip() for t in (raw_meta.get("tags") or []) if str(t).strip()][:15],
        "notes": str(raw_meta.get("notes") or "")[:400],
        "description": str(raw_meta.get("description") or "")[:500],
    }

    endpoint = f"{llm_base_url.rstrip('/')}/chat/completions"
    card = _call_local_llm_json(
        endpoint, llm_model, system_prompt, user_payload, timeout=llm_timeout
    )

    norm_base = normalize_base_model(
        llm_base=str(card.get("base_model") or ""),
        raw_base=str(raw_meta.get("base_model") or ""),
        top_folder_hint=top_folder_hint,
        file_stem=file_path.stem,
    )
    header_info = header_meta.get("header_info") or {}
    precision = str(
        card.get("precision") or header_info.get("precision") or infer_precision_hint(file_path) or ""
    ).strip()

    return {
        "clean_name": str(card.get("clean_name") or raw_meta.get("model_name") or file_path.stem).strip(),
        "base_model": norm_base,
        "format": file_path.suffix.lstrip(".").lower(),
        "precision": precision,
        "is_nsfw": parse_bool(card.get("is_nsfw")) or parse_bool(raw_meta.get("nsfw")),
        "summary": str(card.get("summary") or "").strip(),
    }


def _compute_sidecar_hash(cand: Path, suffix: str) -> str:
    """Hash semantic fields for .metadata.json to ignore timestamp/stats churn, or raw bytes otherwise."""
    if suffix == ".metadata.json":
        parsed, _ = _parse_model_manager_metadata(cand)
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
    model_path: Path,
    root: Path,
    excluded_names: set[str],
    excluded_paths: set[Path],
) -> list[list[str]]:
    sidecars: list[list[str]] = []
    for suffix in SIDECAR_SUFFIXES:
        cand = model_path.with_suffix(suffix)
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


def _build_entry_fingerprint_from_config(
    model_path: Path,
    rel_path: str,
    stat: os.stat_result,
    root: Path,
    config_snapshot: dict[str, Any],
    excluded_names: set[str],
    excluded_paths: set[Path],
) -> tuple[str, dict[str, str], str]:
    """Compute source_fingerprint, component hashes, and edge_sha256."""
    edge_sha = compute_edge_sha256(model_path)
    weight_meta = {
        "rel_path": rel_path,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "edge_sha256": edge_sha,
    }
    sidecars_list = _collect_sidecar_hashes(model_path, root, excluded_names, excluded_paths)
    fp_payload = {
        "schema_version": config_snapshot["schema_version"],
        "weight": weight_meta,
        "sidecars": sidecars_list,
        "prompt_hash": config_snapshot["prompt_hash"],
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
                    "llm_config": config_snapshot["llm_config"],
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest(),
    }
    return source_fp, part_hashes, edge_sha


def _compute_catalog_fingerprint(entry_pairs: list[tuple[str, str]]) -> str:
    payload = {
        "catalog_schema_version": CATALOG_SCHEMA_VERSION,
        "entries": [[k, fp] for k, fp in sorted(entry_pairs, key=lambda item: item[0])],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _is_valid_catalog_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if not isinstance(entry.get("rel_path"), str) or not entry["rel_path"].strip():
        return False
    fp = entry.get("source_fingerprint")
    if not isinstance(fp, str) or len(fp) != 64:
        return False
    if not _normalize_sha256(entry.get("sha256")):
        return False
    if not _normalize_sha256(entry.get("semantic_hash")):
        return False
    card = entry.get("card")
    if not isinstance(card, dict):
        return False
    clean_name = card.get("clean_name")
    base_model = card.get("base_model")
    return (
        isinstance(clean_name, str)
        and bool(clean_name.strip())
        and isinstance(base_model, str)
        and bool(base_model.strip())
    )


def _find_moved_entry_key(
    unclaimed_old: dict[str, dict[str, Any]],
    sha256: str,
    size: int,
    filename: str,
) -> str | None:
    hash_candidates = [
        old_k
        for old_k, old_v in unclaimed_old.items()
        if _normalize_sha256(old_v.get("sha256")) == sha256 and old_v.get("size") == size
    ]
    if hash_candidates:
        same_name = [old_k for old_k in hash_candidates if Path(old_k).name == filename]
        return same_name[0] if same_name else hash_candidates[0]
    return None


def _find_duplicate_entry(
    claimed_entries: dict[str, dict[str, Any]],
    sha256: str,
    size: int,
    target_lang: str,
) -> tuple[str, dict[str, Any]] | None:
    for src_rel, src_entry in claimed_entries.items():
        if (
            src_entry.get("lang", "zh") == target_lang
            and isinstance(src_entry.get("card"), dict)
            and _normalize_sha256(src_entry.get("sha256")) == sha256
            and src_entry.get("size") == size
        ):
            return src_rel, src_entry
    return None


def _detect_rebuild_reason(
    force: bool,
    verify_hashes: bool,
    rel_path: str,
    old_catalog: dict[str, Any],
    old_part_hashes: dict[str, Any],
    new_part_hashes: dict[str, str],
) -> str:
    if force:
        return "force"
    if rel_path not in old_catalog:
        return "new"
    old_entry = old_catalog.get(rel_path)
    if not _is_valid_catalog_entry(old_entry):
        return "missing/invalid fields"
    prev_parts = old_part_hashes.get(rel_path)
    if isinstance(prev_parts, dict):
        reasons: list[str] = []
        if prev_parts.get("weight") != new_part_hashes["weight"]:
            reasons.append("weight changed")
        if prev_parts.get("sidecars") != new_part_hashes["sidecars"]:
            reasons.append("sidecar changed")
        if prev_parts.get("config") != new_part_hashes["config"]:
            reasons.append("config changed")
        if reasons:
            return ", ".join(reasons)
    if verify_hashes:
        return "verify-hashes"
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


def build_model_catalog(
    model_dir: str | Path,
    catalog_path: str | Path = WORKSPACE_DIR / "model_catalog.json",
    llm_base_url: str = "http://127.0.0.1:11434/v1",
    llm_model: str = "qwen4",
    lang: str = "zh",
    api_delay: float = 0.35,
    force: bool = False,
    use_llm: bool = True,
    verify_hashes: bool = False,
    refresh_civitai: bool = False,
    target_rel_paths: Any = None,
    stop_event: Any = None,
    progress_cb: Any = None,
    llm_timeout: float = LLM_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """
    Scan diffusion models, verify SHA-256 and semantic hashes, query Civitai by hash,
    and write model_catalog.json plus its root mirror .model_catalog.json.
    """
    root = Path(model_dir).resolve()
    cat_file = Path(catalog_path)
    cat_file.parent.mkdir(parents=True, exist_ok=True)
    mirror_file = root / ".model_catalog.json"
    state_file = cat_file.with_suffix(".state.json")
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

    def save_state_file(
        catalog_fp: str,
        entry_pairs: list[tuple[str, str]],
        entry_parts: dict[str, dict[str, str]],
    ) -> None:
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
    target_lang = "en" if str(lang).strip().lower().startswith("en") else "zh"
    llm_enabled = bool(use_llm and str(llm_base_url or "").strip() and str(llm_model or "").strip())
    prompt_hash = _compute_distill_prompt_hash(target_lang)
    config_snapshot = {
        "schema_version": INDEXER_SCHEMA_VERSION,
        "prompt_hash": prompt_hash,
        "llm_config": {
            "enabled": llm_enabled,
            "model": llm_model if llm_enabled else "",
            "lang": target_lang,
            "temperature": LLM_TEMPERATURE,
            "seed": LLM_SEED,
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
            mirror_valid = (
                isinstance(mirror_loaded, dict)
                and cat_file.read_bytes() == mirror_file.read_bytes()
            )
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
    excluded_sidecar_paths = {
        cat_file.resolve(),
        mirror_file.resolve(),
        state_file.resolve(),
    }

    target_set = _normalize_target_rel_paths(target_rel_paths)
    targeted_mode = target_set is not None
    if targeted_mode and not target_set:
        print("[Warning] No valid target paths provided; skipping targeted rebuild.")
        return old_catalog

    scanned_paths = sorted(
        {
            model_path
            for ext in SUPPORTED_MODEL_EXTENSIONS
            for model_path in root.rglob(f"*{ext}")
        }
    )
    path_by_rel: dict[str, Path] = {
        model_path.relative_to(root).as_posix(): model_path
        for model_path in scanned_paths
    }
    scanned_rel_set = set(path_by_rel.keys())
    matched_targets: set[str] = set()
    if targeted_mode and target_set is not None:
        matched_targets, missing_targets = _resolve_target_matches(scanned_rel_set, target_set)
        for missing_rel in missing_targets:
            print(f"[Warning] Target file not found on disk, skipping: {missing_rel}")
        print(f"[Targeted Rebuild] {len(matched_targets)} model(s) selected for forced re-indexing.")

    scanned_files: list[tuple[Path, str, os.stat_result, str, dict[str, str], str]] = []
    for rel_path in sorted(matched_targets if targeted_mode else path_by_rel.keys()):
        model_path = path_by_rel[rel_path]
        stat = model_path.stat()
        source_fp, part_hashes, edge_sha = _build_entry_fingerprint_from_config(
            model_path=model_path,
            rel_path=rel_path,
            stat=stat,
            root=root,
            config_snapshot=config_snapshot,
            excluded_names=excluded_sidecar_names,
            excluded_paths=excluded_sidecar_paths,
        )
        scanned_files.append((model_path, rel_path, stat, source_fp, part_hashes, edge_sha))

    pending_old: dict[str, Any] = dict(old_catalog)
    new_catalog: dict[str, Any] = {}
    new_part_hashes: dict[str, dict[str, str]] = {}
    claimed_old_keys: set[str] = set()
    moved_old_keys: set[str] = set()
    to_process: list[tuple[Path, str, os.stat_result, str, dict[str, str], str]] = []
    save_ops = 0
    rebuilt_count = 0
    verified_unchanged_count = 0
    skipped_count = 0
    changed_hash_count = 0
    dirty = False

    def maybe_checkpoint() -> None:
        if save_ops > 0 and save_ops % 3 == 0:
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
        # Pass 1: Fast skip when source_fingerprint matches (unless force / verify_hashes / refresh_civitai).
        for model_path, rel_path, stat, source_fp, part_hashes, edge_sha in scanned_files:
            cached = old_catalog.get(rel_path) if old_catalog_valid else None
            if (
                not force
                and not verify_hashes
                and not (refresh_civitai and isinstance(cached, dict) and not cached.get("civitai"))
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

            to_process.append((model_path, rel_path, stat, source_fp, part_hashes, edge_sha))

    unclaimed_old: dict[str, dict[str, Any]] = {} if targeted_mode else {
        old_k: old_v
        for old_k, old_v in old_catalog.items()
        if old_k not in claimed_old_keys
        and old_k not in scanned_rel_set
        and isinstance(old_v, dict)
        and old_v.get("lang", "zh") == target_lang
        and isinstance(old_v.get("card"), dict)
    }

    stopped_early = False
    total_to_process = len(to_process)
    if progress_cb is not None:
        progress_cb({"phase": "index", "current": 0, "total": total_to_process, "item": ""})
    for idx_proc, (model_path, rel_path, stat, source_fp, part_hashes, edge_sha) in enumerate(to_process, 1):
        if stop_event is not None and stop_event.is_set():
            stopped_early = True
            print("[Stopped] Stop requested. Saving completed progress for resume...")
            break
        if progress_cb is not None:
            progress_cb({"phase": "index", "current": idx_proc - 1, "total": total_to_process, "item": rel_path})
        is_new_path = rel_path not in old_catalog
        print(f"[Hashing SHA-256] {rel_path}")
        sha256 = compute_sha256(model_path)

        if not force and not targeted_mode and is_new_path:
            matched_old_key = _find_moved_entry_key(
                unclaimed_old=unclaimed_old,
                sha256=sha256,
                size=stat.st_size,
                filename=model_path.name,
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
                    reused_entry["edge_sha256"] = edge_sha
                    reused_entry["source_fingerprint"] = source_fp
                    new_catalog[rel_path] = reused_entry
                    new_part_hashes[rel_path] = part_hashes
                    dirty = True
                    skipped_count += 1
                    save_ops += 1
                    print(f"[Moved] {matched_old_key} -> {rel_path} (SHA-256 verified, reused card)")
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
                    dup_entry["edge_sha256"] = edge_sha
                    dup_entry["source_fingerprint"] = source_fp
                    new_catalog[rel_path] = dup_entry
                    new_part_hashes[rel_path] = part_hashes
                    dirty = True
                    skipped_count += 1
                    save_ops += 1
                    print(f"[Duplicate Reused] {src_rel} -> {rel_path} (SHA-256 verified)")
                    maybe_checkpoint()
                    continue

        old_entry = old_catalog.get(rel_path) if old_catalog_valid else None
        old_sha256 = _normalize_sha256(old_entry.get("sha256")) if isinstance(old_entry, dict) else ""
        old_sem_hash = (
            _normalize_sha256(old_entry.get("semantic_hash"))
            if isinstance(old_entry, dict)
            else ""
        )
        weight_sha_changed = bool(old_sha256 and old_sha256 != sha256)
        if weight_sha_changed:
            changed_hash_count += 1
            print(
                f"  [Changed: Weight SHA-256] {rel_path} "
                f"({old_sha256[:12]}... -> {sha256[:12]}...)"
            )

        header_meta = read_model_header(model_path)
        raw_meta, sidecar_hash_mismatch = read_existing_sidecar(
            model_path, actual_sha256=sha256
        )
        if sidecar_hash_mismatch:
            print(
                f"  [Notice] Sidecar hash mismatch for {rel_path}; ignoring stale sidecar and querying Civitai with live SHA-256."
            )

        if raw_meta is None or (refresh_civitai and not raw_meta.get("civitai")):
            civitai_meta = fetch_civitai_by_hash(sha256, api_key=civitai_key)
            time.sleep(api_delay)
            if civitai_meta is not None:
                raw_meta = civitai_meta

        if raw_meta is None:
            raw_meta = header_meta
        elif not raw_meta.get("notes") and header_meta.get("notes"):
            raw_meta = dict(raw_meta)
            raw_meta["notes"] = header_meta["notes"]

        prelim_base = normalize_base_model(
            raw_base=str(raw_meta.get("base_model") or ""),
            top_folder_hint=Path(rel_path).parts[0] if len(Path(rel_path).parts) > 1 else "",
            file_stem=model_path.stem,
        )
        semantic_hash = compute_semantic_hash(raw_meta, header_meta, prelim_base)
        semantic_changed = bool(old_sem_hash and old_sem_hash != semantic_hash)
        if semantic_changed:
            print(
                f"  [Changed: Semantic Hash] {rel_path} "
                f"({old_sem_hash[:12]}... -> {semantic_hash[:12]}...)"
            )

        # If both SHA-256 and semantic_hash match an existing valid entry (e.g., mtime touch or verify-hashes),
        # preserve the existing card and refresh fingerprint/mtime without redundant LLM calls.
        if (
            not force
            and not targeted_mode
            and _is_valid_catalog_entry(old_entry)
            and old_entry.get("lang", "zh") == target_lang
            and old_sha256 == sha256
            and old_sem_hash == semantic_hash
            and (
                not isinstance(old_part_hashes.get(rel_path), dict)
                or old_part_hashes[rel_path].get("config") == part_hashes["config"]
            )
        ):
            refreshed_entry = copy.deepcopy(old_entry)
            refreshed_entry["size"] = stat.st_size
            refreshed_entry["mtime"] = stat.st_mtime
            refreshed_entry["edge_sha256"] = edge_sha
            refreshed_entry["source_fingerprint"] = source_fp
            new_catalog[rel_path] = refreshed_entry
            new_part_hashes[rel_path] = part_hashes
            pending_old.pop(rel_path, None)
            verified_unchanged_count += 1
            if refreshed_entry != old_entry:
                dirty = True
            print(f"[Verified Unchanged] {rel_path} (SHA-256 & semantic_hash match)")
            continue

        reason = "targeted" if targeted_mode else _detect_rebuild_reason(
            force=force,
            verify_hashes=verify_hashes,
            rel_path=rel_path,
            old_catalog=old_catalog if old_catalog_valid else {},
            old_part_hashes=old_part_hashes,
            new_part_hashes=part_hashes,
        )
        print(f"[Indexing ({target_lang}, {reason})] {rel_path}")

        card: dict[str, Any]
        if llm_enabled:
            try:
                card = distill_with_local_llm(
                    raw_meta=raw_meta,
                    header_meta=header_meta,
                    rel_path=rel_path,
                    file_path=model_path,
                    llm_base_url=llm_base_url,
                    llm_model=llm_model,
                    lang=target_lang,
                    llm_timeout=llm_timeout,
                )
            except Exception as e:
                print(f"  [LLM Fallback] {rel_path}: {e}; using deterministic metadata.")
                card = build_deterministic_card(raw_meta, header_meta, rel_path, model_path)
        else:
            card = build_deterministic_card(raw_meta, header_meta, rel_path, model_path)

        # Recompute semantic_hash using the finalized base_model.
        semantic_hash = compute_semantic_hash(raw_meta, header_meta, card["base_model"])

        entry_obj: dict[str, Any] = {
            "rel_path": rel_path,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "sha256": sha256,
            "edge_sha256": edge_sha,
            "semantic_hash": semantic_hash,
            "source_fingerprint": source_fp,
            "lang": target_lang,
            "meta_source": raw_meta.get("source", "unknown"),
            "card": card,
        }
        if raw_meta.get("civitai"):
            entry_obj["civitai"] = raw_meta["civitai"]

        new_catalog[rel_path] = entry_obj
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
            f"indexed={rebuilt_count}, verified_unchanged={verified_unchanged_count}, "
            f"skipped={skipped_count}, sha256_changed={changed_hash_count}) -> {cat_file}"
        )
        return partial_catalog

    removed_keys = [] if targeted_mode else [
        old_k
        for old_k in old_catalog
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
    catalog_fp = _compute_catalog_fingerprint(entry_pairs)
    saved_catalog_fp = old_state.get("catalog_fingerprint")
    needs_catalog_rebuild = (
        force
        or dirty
        or not old_catalog_valid
        or not mirror_valid
        or saved_catalog_fp != catalog_fp
    )

    if needs_catalog_rebuild:
        save_catalog_files(new_catalog)
        save_state_file(catalog_fp, entry_pairs, new_part_hashes)
    elif old_state.get("config_snapshot") != config_snapshot:
        save_state_file(catalog_fp, entry_pairs, new_part_hashes)

    print(
        f"Done. Total: {len(new_catalog)} diffusion models "
        f"(indexed={rebuilt_count}, verified_unchanged={verified_unchanged_count}, "
        f"skipped={skipped_count}, sha256_changed={changed_hash_count}, removed={removed_count}) -> {cat_file}"
    )
    print("Indexing does not move any model files or folders.")
    if needs_catalog_rebuild:
        if mirror_error is None:
            print(f"[Mirror] Model catalog synced to {mirror_file}")
        else:
            print(f"[Warning] Could not sync mirror catalog to {mirror_file}: {mirror_error}")
    if progress_cb is not None and not stopped_early:
        progress_cb({"phase": "done", "current": total_to_process, "total": total_to_process, "item": ""})
    return new_catalog


def verify_model_catalog(
    model_dir: str | Path,
    catalog_path: str | Path = WORKSPACE_DIR / "model_catalog.json",
    fast: bool = False,
    stop_event: Any = None,
    progress_cb: Any = None,
) -> dict[str, Any]:
    """
    Verify all indexed diffusion models on disk against stored hashes and semantic_hash values.
    When fast=True, check size, mtime, first/last 64KB edge_sha256, and semantic_hash without
    reading full multi-GB weights. Reports missing, unindexed, weight-modified, and
    semantic-metadata-modified models.
    """
    root = Path(model_dir).resolve()
    cat_file = Path(catalog_path)
    mirror_file = root / ".model_catalog.json"
    source_file = cat_file if cat_file.is_file() else mirror_file
    if not source_file.is_file():
        raise FileNotFoundError(f"Catalog not found: {cat_file}. Run index first.")

    catalog: dict[str, Any] = json.loads(source_file.read_text(encoding="utf-8"))
    scanned_paths = sorted(
        {
            p
            for ext in SUPPORTED_MODEL_EXTENSIONS
            for p in root.rglob(f"*{ext}")
        }
    )
    disk_rels = {p.relative_to(root).as_posix(): p for p in scanned_paths}

    report: dict[str, list[str]] = {
        "ok": [],
        "missing_on_disk": [],
        "unindexed_on_disk": [],
        "sha256_changed": [],
        "semantic_changed": [],
    }

    catalog_items = sorted(catalog.items())
    total_verify = len(catalog_items)
    if progress_cb is not None:
        progress_cb({"phase": "verify", "current": 0, "total": total_verify, "item": ""})
    for idx_v, (rel_path, entry) in enumerate(catalog_items, 1):
        if stop_event is not None and stop_event.is_set():
            print("[Stopped] Verify stop requested.")
            break
        if progress_cb is not None:
            progress_cb({"phase": "verify", "current": idx_v - 1, "total": total_verify, "item": rel_path})
        model_path = disk_rels.get(rel_path)
        if model_path is None:
            report["missing_on_disk"].append(rel_path)
            print(f"[Missing] {rel_path}")
            continue

        expected_sha = _normalize_sha256(entry.get("sha256"))
        if fast:
            stat = model_path.stat()
            expected_size = entry.get("size")
            expected_mtime = entry.get("mtime")
            expected_edge = _normalize_sha256(entry.get("edge_sha256"))
            actual_edge = compute_edge_sha256(model_path)
            size_mismatch = expected_size is not None and int(expected_size) != stat.st_size
            mtime_mismatch = (
                expected_mtime is not None
                and abs(float(expected_mtime) - stat.st_mtime) > 1e-3
            )
            edge_mismatch = bool(expected_edge and actual_edge != expected_edge)
            if size_mismatch or mtime_mismatch or edge_mismatch:
                reasons: list[str] = []
                if size_mismatch:
                    reasons.append(f"size {expected_size} -> {stat.st_size}")
                if mtime_mismatch:
                    reasons.append("mtime changed")
                if edge_mismatch:
                    reasons.append(f"edge_sha256 {expected_edge[:12]}... -> {actual_edge[:12]}...")
                report["sha256_changed"].append(rel_path)
                print(f"[Fast Weight Changed] {rel_path}: {', '.join(reasons)}")
                continue
            if not expected_edge:
                print(f"[Notice] {rel_path}: missing edge_sha256 in catalog; run full verify for weight integrity.")
            sidecar_check_sha = expected_sha
        else:
            actual_sha = compute_sha256(model_path)
            if expected_sha and actual_sha != expected_sha:
                report["sha256_changed"].append(rel_path)
                print(
                    f"[Weight Changed] {rel_path}: "
                    f"catalog={expected_sha[:12]}... disk={actual_sha[:12]}..."
                )
                continue
            sidecar_check_sha = actual_sha

        header_meta = read_model_header(model_path)
        raw_meta, sidecar_mismatch = read_existing_sidecar(model_path, actual_sha256=sidecar_check_sha)
        if sidecar_mismatch:
            report["semantic_changed"].append(rel_path)
            print(f"[Semantic/Sidecar Mismatch] {rel_path}: sidecar hash differs from file SHA-256")
            continue

        if raw_meta is None:
            civitai_block = entry.get("civitai") if isinstance(entry.get("civitai"), dict) else {}
            if civitai_block:
                raw_meta = {
                    "model_name": civitai_block.get("model_name") or entry.get("card", {}).get("clean_name", ""),
                    "base_model": civitai_block.get("base_model") or entry.get("card", {}).get("base_model", "Unknown"),
                    "nsfw": entry.get("card", {}).get("is_nsfw", False),
                    "tags": [],
                    "trained_words": [],
                    "description": "",
                    "notes": header_meta.get("notes", ""),
                    "civitai": civitai_block,
                }
            else:
                raw_meta = header_meta
        elif not raw_meta.get("notes") and header_meta.get("notes"):
            raw_meta = dict(raw_meta)
            raw_meta["notes"] = header_meta["notes"]

        expected_sem = _normalize_sha256(entry.get("semantic_hash"))
        card_base = str((entry.get("card") or {}).get("base_model") or "Unknown")
        # Compare semantic hash when sidecar or header metadata is present on disk.
        if raw_meta.get("source") in {"sidecar_metadata_json", "civitai_info_readonly", "safetensors_header", "gguf_header", "filename_only"}:
            actual_sem = compute_semantic_hash(raw_meta, header_meta, card_base)
            if expected_sem and actual_sem != expected_sem and entry.get("meta_source") == raw_meta.get("source"):
                report["semantic_changed"].append(rel_path)
                print(
                    f"[Semantic Changed] {rel_path}: "
                    f"catalog={expected_sem[:12]}... current={actual_sem[:12]}..."
                )
                continue

        report["ok"].append(rel_path)

    for rel_path in sorted(disk_rels):
        if rel_path not in catalog:
            report["unindexed_on_disk"].append(rel_path)
            print(f"[Unindexed] {rel_path}")

    mode_label = "fast" if fast else "full"
    print(
        f"\nVerification summary ({mode_label}): ok={len(report['ok'])}, "
        f"sha256_changed={len(report['sha256_changed'])}, "
        f"semantic_changed={len(report['semantic_changed'])}, "
        f"missing={len(report['missing_on_disk'])}, "
        f"unindexed={len(report['unindexed_on_disk'])}"
    )
    return report
