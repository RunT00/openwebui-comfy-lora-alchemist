"""
title: Video URL Bridge Filter
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Forwards attached video files as inline base64 video_url blocks to OpenAI-compatible multimodal backends (e.g., Basalt) and skips RAG file lookup.
required_open_webui_version: 0.4.0
requirements: pydantic
version: 0.1.0
license: MIT
"""

import base64
import mimetypes
import os
from typing import Any, Optional

from pydantic import BaseModel, Field

_FALLBACK_MIMES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
}


class Filter:
    class Valves(BaseModel):
        max_video_mb: int = Field(
            default=30,
            ge=1,
            description="Max video size (MB) to inline as a base64 data URL.",
        )
        upload_dir: str = Field(
            default="/app/backend/data/uploads",
            description="Allowed upload directory inside the container (update if DATA_DIR is customized).",
        )
        remove_from_files: bool = Field(
            default=True,
            description="Remove forwarded videos from body['files'] to avoid RAG/metadata lookup.",
        )
        debug_log: bool = Field(
            default=False,
            description="Log diagnostic info immediately to container stdout.",
        )

    def __init__(self) -> None:
        self.valves = self.Valves()

    def _log(self, msg: str) -> None:
        if self.valves.debug_log:
            print(f"[video-bridge] {msg}", flush=True)

    def _is_within_dir(self, path: str, base_dir: str) -> bool:
        if not path or not base_dir:
            return False
        try:
            real_base = os.path.realpath(base_dir)
            real_path = os.path.realpath(path)
            return os.path.commonpath([real_base, real_path]) == real_base
        except (ValueError, OSError):
            return False

    def _item_key(self, item: dict[str, Any], file_meta: dict[str, Any]) -> str:
        file_id = item.get("id") or file_meta.get("id")
        if file_id:
            return f"id:{file_id}"
        name = item.get("name") or file_meta.get("filename") or ""
        path = item.get("path") or file_meta.get("path") or ""
        return f"np:{name}|{path}"

    def _resolve_path(
        self,
        item: dict[str, Any],
        file_meta: dict[str, Any],
        file_id: Optional[str],
    ) -> Optional[str]:
        base_dir = self.valves.upload_dir
        if not base_dir or not os.path.isdir(base_dir):
            self._log(f"upload_dir does not exist or is not a directory: {base_dir!r}")
            return None

        for candidate in (file_meta.get("path"), item.get("path")):
            if isinstance(candidate, str) and self._is_within_dir(candidate, base_dir):
                real_path = os.path.realpath(candidate)
                if os.path.isfile(real_path):
                    return real_path

        if isinstance(file_id, str) and file_id:
            safe_id = os.path.basename(file_id)
            if (
                safe_id == file_id
                and safe_id not in (".", "..")
                and "/" not in file_id
                and "\\" not in file_id
            ):
                prefix = f"{safe_id}_"
                try:
                    for fname in os.listdir(base_dir):
                        if fname.startswith(prefix) or fname == safe_id:
                            candidate = os.path.join(base_dir, fname)
                            if self._is_within_dir(candidate, base_dir):
                                real_path = os.path.realpath(candidate)
                                if os.path.isfile(real_path):
                                    return real_path
                except OSError as exc:
                    self._log(f"upload_dir scan failed: {exc}")

        return None

    def inlet(
        self,
        body: dict[str, Any],
        __files__: Optional[list[dict[str, Any]]] = None,
        __metadata__: Optional[dict[str, Any]] = None,
        __user__: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        src_files = __files__ if isinstance(__files__, list) else []
        body_files = body.get("files") if isinstance(body.get("files"), list) else []
        meta_files = (
            __metadata__.get("files")
            if isinstance(__metadata__, dict) and isinstance(__metadata__.get("files"), list)
            else []
        )

        self._log(
            f"inlet hit: __files__={len(src_files)} body.files={len(body_files)} "
            f"meta.files={len(meta_files)} model={body.get('model')!r}"
        )

        combined = src_files + body_files + meta_files
        if not combined:
            return body

        video_blocks: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        injected_keys: set[str] = set()
        video_exts = tuple(_FALLBACK_MIMES.keys())

        for item in combined:
            if not isinstance(item, dict):
                continue

            file_meta = item.get("file") if isinstance(item.get("file"), dict) else {}
            nested_meta = file_meta.get("meta") if isinstance(file_meta.get("meta"), dict) else {}

            dedup_key = self._item_key(item, file_meta)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            file_id = item.get("id") or file_meta.get("id")
            name = item.get("name") or file_meta.get("filename") or ""
            mime = (
                item.get("content_type")
                or nested_meta.get("content_type")
                or mimetypes.guess_type(name)[0]
                or ""
            )

            self._log(
                f"item id={file_id!r} name={name!r} mime={mime!r} "
                f"keys={list(item.keys())} file_keys={list(file_meta.keys())}"
            )

            is_video = mime.startswith("video/") or name.lower().endswith(video_exts)
            if not is_video:
                continue

            path = self._resolve_path(
                item,
                file_meta,
                file_id if isinstance(file_id, str) else None,
            )
            if not path:
                self._log(
                    f"skip {name!r}: path missing or outside allowed upload_dir"
                )
                continue

            try:
                size_mb = os.path.getsize(path) / (1024 * 1024)
                if size_mb > self.valves.max_video_mb:
                    self._log(
                        f"skip {name!r}: {size_mb:.1f} MB > limit {self.valves.max_video_mb} MB"
                    )
                    continue

                with open(path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("ascii")
            except OSError as exc:
                self._log(f"skip {name!r}: failed to read {path!r}: {exc}")
                continue

            ext = os.path.splitext(name.lower())[1] or os.path.splitext(path.lower())[1]
            out_mime = (
                mime
                if mime.startswith("video/")
                else _FALLBACK_MIMES.get(ext, "video/mp4")
            )
            video_blocks.append(
                {
                    "type": "video_url",
                    "video_url": {"url": f"data:{out_mime};base64,{b64}"},
                }
            )
            injected_keys.add(dedup_key)
            self._log(f"injected {name!r} from {path!r} ({size_mb:.2f} MB, {out_mime})")

        if not video_blocks:
            return body

        updated = False
        messages = body.get("messages") or []
        for msg in reversed(messages):
            if msg.get("role") == "user":
                content = msg.get("content")
                if isinstance(content, str):
                    msg["content"] = (
                        [{"type": "text", "text": content}] + video_blocks
                        if content
                        else list(video_blocks)
                    )
                elif isinstance(content, list):
                    msg["content"] = list(content) + video_blocks
                else:
                    msg["content"] = list(video_blocks)

                part_types = [p.get("type") for p in msg["content"] if isinstance(p, dict)]
                self._log(f"updated last user msg parts={part_types}")
                updated = True
                break

        if updated and self.valves.remove_from_files and isinstance(body.get("files"), list):
            kept_files = []
            for item in body["files"]:
                if isinstance(item, dict):
                    file_meta = item.get("file") if isinstance(item.get("file"), dict) else {}
                    if self._item_key(item, file_meta) in injected_keys:
                        continue
                kept_files.append(item)
            body["files"] = kept_files

        return body
