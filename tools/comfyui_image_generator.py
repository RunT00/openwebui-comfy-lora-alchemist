"""
title: ComfyUI Image Generator with LoRA Recipes
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Generate images through ComfyUI, manage LoRA selections with distilled catalog support, and import or export recipes.
required_open_webui_version: 0.4.0
requirements: Pillow,pydantic
version: 2.12.3
license: MIT
"""

import asyncio
import base64
import copy
import difflib
import hashlib
import inspect
import io
import json
import logging
import math
import random
import re
import ssl
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

try:
    from PIL import Image
except ImportError:
    Image = None

try:
    from open_webui.models.chats import Chats
except ImportError:
    Chats = None

try:
    from open_webui.models.files import FileForm, Files
    from open_webui.storage.provider import Storage
except ImportError:
    FileForm = None
    Files = None
    Storage = None

logger = logging.getLogger(__name__)


class _ComfyUIWsClient:
    """Minimal stdlib asyncio RFC 6455 WebSocket client for ComfyUI progress events."""

    def __init__(self, ws_url: str, connect_timeout: float = 5.0):
        self.ws_url = ws_url
        self.connect_timeout = connect_timeout
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._buf = bytearray()
        self._closed = False

    async def connect(self) -> None:
        parsed = urllib.parse.urlparse(self.ws_url)
        scheme = parsed.scheme.lower()
        if scheme not in ("ws", "wss"):
            raise ValueError(f"Unsupported WebSocket scheme: {scheme!r}")
        host = parsed.hostname
        if not host:
            raise ValueError(f"Invalid WebSocket URL (missing host): {self.ws_url!r}")
        port = parsed.port or (443 if scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        ssl_ctx = ssl.create_default_context() if scheme == "wss" else None
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ssl_ctx),
            timeout=self.connect_timeout,
        )

        sec_key = base64.b64encode(uuid.uuid4().bytes).decode("ascii")
        host_header = f"[{host}]" if ":" in host else host
        if (scheme == "ws" and port != 80) or (scheme == "wss" and port != 443):
            host_header = f"{host_header}:{port}"
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {sec_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"\r\n"
        ).encode("ascii")
        self._writer.write(handshake)
        await asyncio.wait_for(self._writer.drain(), timeout=self.connect_timeout)

        # Read until end of HTTP response headers while keeping any trailing WS bytes.
        header_buf = bytearray()
        while b"\r\n\r\n" not in header_buf:
            chunk = await asyncio.wait_for(
                self._reader.read(4096), timeout=self.connect_timeout
            )
            if not chunk:
                raise ConnectionError("ComfyUI WebSocket closed during handshake.")
            header_buf.extend(chunk)
            if len(header_buf) > 65536:
                raise ConnectionError("ComfyUI WebSocket handshake headers too large.")

        sep_idx = header_buf.index(b"\r\n\r\n")
        raw_headers = bytes(header_buf[:sep_idx]).decode("latin-1", errors="replace")
        self._buf.extend(header_buf[sep_idx + 4 :])
        status_line = raw_headers.splitlines()[0] if raw_headers else ""
        if " 101 " not in f"{status_line} ":
            raise ConnectionError(
                f"ComfyUI WebSocket handshake failed: {status_line.strip()}"
            )

    async def _read_exact(self, n: int, timeout: Optional[float] = None) -> bytes:
        if n <= 0:
            return b""
        while len(self._buf) < n:
            if not self._reader:
                raise ConnectionError("WebSocket reader is not initialized.")
            coro = self._reader.read(max(4096, n - len(self._buf)))
            chunk = (
                await asyncio.wait_for(coro, timeout=timeout)
                if timeout is not None
                else await coro
            )
            if not chunk:
                raise EOFError("WebSocket connection closed by peer.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    async def _send_frame(self, opcode: int, payload: bytes = b"") -> None:
        if self._closed or not self._writer:
            return
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        mask_key = bytes(random.getrandbits(8) for _ in range(4))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self._writer.write(bytes(header) + masked)
        await self._writer.drain()

    async def recv_text(self, timeout: float = 30.0) -> Optional[str]:
        """Receive the next complete text message, skipping binary frames and answering pings."""
        fragments: List[bytes] = []
        in_fragmented_text = False
        while not self._closed:
            try:
                head = await self._read_exact(2, timeout=timeout)
            except (asyncio.TimeoutError, EOFError, ConnectionError, OSError):
                return None

            b0, b1 = head[0], head[1]
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F

            try:
                if length == 126:
                    length = struct.unpack("!H", await self._read_exact(2, timeout=5.0))[0]
                elif length == 127:
                    length = struct.unpack("!Q", await self._read_exact(8, timeout=5.0))[0]
                mask_key = await self._read_exact(4, timeout=5.0) if masked else b""
                payload = await self._read_exact(length, timeout=15.0) if length else b""
            except (asyncio.TimeoutError, EOFError, ConnectionError, OSError):
                return None

            if masked and mask_key:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                await self.close()
                return None
            if opcode == 0x9:  # Ping -> reply Pong
                try:
                    await self._send_frame(0xA, payload[:125])
                except Exception:
                    return None
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode == 0x2:  # Binary preview frame (ignore)
                in_fragmented_text = False
                fragments.clear()
                continue
            if opcode == 0x1:  # Text frame
                if fin:
                    return payload.decode("utf-8", errors="replace")
                in_fragmented_text = True
                fragments = [payload]
                continue
            if opcode == 0x0 and in_fragmented_text:  # Continuation
                fragments.append(payload)
                if fin:
                    raw = b"".join(fragments)
                    fragments.clear()
                    in_fragmented_text = False
                    return raw.decode("utf-8", errors="replace")
                continue
        return None

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        writer = self._writer
        self._writer = None
        self._reader = None
        if writer:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
            except Exception:
                pass


class _ComfyUIProgressTracker:
    """Track overall workflow percentage and active node sampling progress from ComfyUI WS events."""

    def __init__(
        self,
        workflow: Dict[str, Any],
        whitelist: Optional[List[str]] = None,
    ):
        reachable, node_classes = self._compute_reachable_nodes(workflow, whitelist or [])
        self.reachable_nodes: set = reachable
        self.node_classes: Dict[str, str] = node_classes
        self.total_nodes: int = max(1, len(reachable))
        self.prompt_id: Optional[str] = None
        self.done_nodes: set = set()
        self.current_node: Optional[str] = None
        self.node_value: Optional[float] = None
        self.node_max: Optional[float] = None
        self.progress_state_nodes: Dict[str, Dict[str, Any]] = {}
        self.execution_done: bool = False
        self.execution_error: bool = False
        self.ws_connected: bool = False
        self.saw_event: bool = False
        self.wake_event: asyncio.Event = asyncio.Event()
        self._last_emit_ts: float = 0.0
        self._last_emit_total_pct: int = -1
        self._last_emit_node: Optional[str] = None
        self._last_emit_node_pct: int = -1
        self._last_emit_had_steps: bool = False

    @staticmethod
    def _compute_reachable_nodes(
        workflow: Dict[str, Any], whitelist: List[str]
    ) -> Tuple[set, Dict[str, str]]:
        node_classes: Dict[str, str] = {}
        for nid, node in workflow.items():
            if isinstance(node, dict) and node.get("class_type"):
                node_classes[str(nid)] = str(node.get("class_type") or "").strip()

        seeds = [str(w).strip() for w in whitelist if str(w).strip() in node_classes]
        if not seeds:
            return set(node_classes.keys()), node_classes

        visited = set()
        stack = list(seeds)
        while stack:
            nid = stack.pop()
            if nid in visited:
                continue
            node = workflow.get(nid)
            if not isinstance(node, dict):
                continue
            visited.add(nid)
            inputs = node.get("inputs")
            if isinstance(inputs, dict):
                for val in inputs.values():
                    if isinstance(val, list) and len(val) >= 1:
                        src = str(val[0]).strip()
                        if src in node_classes and src not in visited:
                            stack.append(src)
        return (visited or set(node_classes.keys())), node_classes

    def set_prompt_id(self, prompt_id: str) -> None:
        self.prompt_id = str(prompt_id).strip()

    def _matches_prompt(self, data: Dict[str, Any]) -> bool:
        evt_pid = data.get("prompt_id")
        if not self.prompt_id or not evt_pid:
            return True
        return str(evt_pid).strip() == self.prompt_id

    def handle_message(self, raw_text: str) -> None:
        try:
            msg = json.loads(raw_text)
        except Exception:
            return
        if not isinstance(msg, dict):
            return
        msg_type = str(msg.get("type") or "").strip()
        data = msg.get("data")
        if not isinstance(data, dict):
            return
        if msg_type == "status":
            return
        if not self._matches_prompt(data):
            return

        self.saw_event = True
        changed_meaningfully = False

        if msg_type == "execution_cached":
            nodes = data.get("nodes")
            if isinstance(nodes, list):
                for nid in nodes:
                    nid_str = str(nid).strip()
                    if nid_str:
                        self.done_nodes.add(nid_str)
                changed_meaningfully = True
        elif msg_type == "executed":
            nid = str(data.get("node") or "").strip()
            if nid:
                self.done_nodes.add(nid)
                if self.current_node == nid:
                    self.node_value = None
                    self.node_max = None
                changed_meaningfully = True
        elif msg_type == "executing":
            raw_node = data.get("node")
            if raw_node is None:
                self.execution_done = True
                self.current_node = None
                self.node_value = None
                self.node_max = None
                changed_meaningfully = True
            else:
                new_nid = str(raw_node).strip()
                if self.current_node and self.current_node != new_nid:
                    self.done_nodes.add(self.current_node)
                if new_nid != self.current_node:
                    self.current_node = new_nid
                    self.node_value = None
                    self.node_max = None
                    changed_meaningfully = True
        elif msg_type == "progress":
            try:
                val = float(data.get("value", 0))
                mx = float(data.get("max", 0))
            except (TypeError, ValueError):
                return
            evt_node = str(data.get("node") or "").strip()
            if evt_node:
                self.current_node = evt_node
            if mx > 0:
                self.node_value = max(0.0, min(val, mx))
                self.node_max = mx
                if self.current_node and self.current_node in self.progress_state_nodes:
                    self.progress_state_nodes[self.current_node]["value"] = self.node_value
                    self.progress_state_nodes[self.current_node]["max"] = mx
                changed_meaningfully = True
        elif msg_type == "progress_state":
            nodes_map = data.get("nodes")
            if isinstance(nodes_map, dict):
                self.progress_state_nodes = {
                    str(k): v for k, v in nodes_map.items() if isinstance(v, dict)
                }
                for nid_str, info in self.progress_state_nodes.items():
                    state = str(info.get("state") or "").lower()
                    if state == "finished":
                        self.done_nodes.add(nid_str)
                # Prefer running node with positive max as the displayed active node.
                for nid_str, info in self.progress_state_nodes.items():
                    state = str(info.get("state") or "").lower()
                    if state == "running":
                        try:
                            mx = float(info.get("max") or 0)
                            val = float(info.get("value") or 0)
                        except (TypeError, ValueError):
                            mx, val = 0.0, 0.0
                        if mx > 0:
                            self.current_node = nid_str
                            self.node_value = max(0.0, min(val, mx))
                            self.node_max = mx
                            break
                changed_meaningfully = True
        elif msg_type == "execution_error":
            self.execution_error = True
            self.execution_done = True
            changed_meaningfully = True
        elif msg_type == "execution_success":
            self.execution_done = True
            changed_meaningfully = True

        if changed_meaningfully:
            self.wake_event.set()

    def _compute_percentages(self) -> Tuple[int, Optional[int], Optional[str]]:
        """Return (total_pct, node_pct_or_None, step_label_or_None)."""
        node_pct: Optional[int] = None
        step_label: Optional[str] = None
        node_frac = 0.0
        if self.node_value is not None and self.node_max and self.node_max > 0:
            node_frac = max(0.0, min(1.0, self.node_value / self.node_max))
            node_pct = int(round(node_frac * 100))
            v_str = (
                str(int(round(self.node_value)))
                if abs(self.node_value - round(self.node_value)) < 1e-6
                else f"{self.node_value:.1f}"
            )
            m_str = (
                str(int(round(self.node_max)))
                if abs(self.node_max - round(self.node_max)) < 1e-6
                else f"{self.node_max:.1f}"
            )
            step_label = f"{v_str}/{m_str}"

        if self.execution_done and not self.execution_error:
            return 100, node_pct, step_label

        if self.progress_state_nodes:
            all_ids = self.reachable_nodes | set(self.progress_state_nodes.keys()) | self.done_nodes
            denom = max(len(all_ids), 1)
            completed = 0.0
            for nid in all_ids:
                info = self.progress_state_nodes.get(nid)
                if nid in self.done_nodes or (
                    isinstance(info, dict)
                    and str(info.get("state") or "").lower() == "finished"
                ):
                    completed += 1.0
                elif isinstance(info, dict) and str(info.get("state") or "").lower() == "running":
                    try:
                        mx = float(info.get("max") or 0)
                        val = float(info.get("value") or 0)
                    except (TypeError, ValueError):
                        mx, val = 0.0, 0.0
                    if mx > 0:
                        completed += max(0.0, min(1.0, val / mx))
            total_pct = int(round(min(0.99, completed / denom) * 100))
        else:
            denom = max(self.total_nodes, len(self.done_nodes), 1)
            completed = float(len(self.done_nodes))
            if self.current_node and self.current_node not in self.done_nodes:
                completed += node_frac
            total_pct = int(round(min(0.99, completed / denom) * 100))

        return max(0, min(99, total_pct)), node_pct, step_label

    def _node_label(self) -> str:
        if not self.current_node:
            return ""
        cls_name = self.node_classes.get(self.current_node, "")
        if cls_name:
            return f"{cls_name} #{self.current_node}"
        return f"node {self.current_node}"

    def format_status(self, progress_prefix: str, elapsed: int) -> str:
        total_pct, node_pct, step_label = self._compute_percentages()
        node_lbl = self._node_label()
        if node_pct is not None and step_label:
            label = node_lbl or "sampling"
            return (
                f"{progress_prefix} {total_pct}% total · "
                f"{label} {node_pct}% ({step_label})..."
            )
        if self.current_node:
            return (
                f"{progress_prefix} {total_pct}% total · "
                f"{node_lbl} ({elapsed}s elapsed)..."
            )
        if self.done_nodes and total_pct > 0:
            return f"{progress_prefix} {total_pct}% total ({elapsed}s elapsed)..."
        return f"{progress_prefix} rendering in ComfyUI ({elapsed}s elapsed)..."

    def should_emit(self, now: float) -> bool:
        total_pct, node_pct, _ = self._compute_percentages()
        has_steps = node_pct is not None
        if self._last_emit_ts <= 0.0:
            # First emit right away if we have real progress, or wait ~2s for initial fallback.
            return has_steps or bool(self.current_node) or now >= 0.0
        # Emit immediately when entering/leaving a node with step progress.
        if has_steps and not self._last_emit_had_steps:
            return True
        if has_steps and self.current_node != self._last_emit_node:
            return True
        # Emit on >= 10% jump in either total progress or active node progress.
        if has_steps and self._last_emit_node_pct >= 0:
            if abs((node_pct or 0) - self._last_emit_node_pct) >= 10:
                return True
        if total_pct >= 0 and self._last_emit_total_pct >= 0:
            if abs(total_pct - self._last_emit_total_pct) >= 10 and (
                has_steps or (now - self._last_emit_ts) >= 3.0
            ):
                return True
        # Heartbeat every ~10s so queued / model-loading states keep showing live elapsed time.
        if (now - self._last_emit_ts) >= 10.0:
            return True
        return False

    def mark_emitted(self, now: float) -> None:
        total_pct, node_pct, _ = self._compute_percentages()
        self._last_emit_ts = now
        self._last_emit_total_pct = total_pct
        self._last_emit_node = self.current_node
        self._last_emit_node_pct = node_pct if node_pct is not None else -1
        self._last_emit_had_steps = node_pct is not None


_DEFAULT_WORKFLOW_PROFILES_TEMPLATE = """# Fill in one workflow block per ComfyUI API workflow (no JSON quotes or braces needed).
# Wrap each workflow between '=== start ===' and '=== end ==='.
# Existing JSON format starting with '{' is still fully supported.
# Optional blank fields can be left empty. Full-line comments start with '#'.

=== start ===
[default]

desc = Default text-to-image workflow

# Relative paths resolve under WORKFLOW_DIR (default: /workflows); absolute paths also work.
workflow_path =

# Format: <id>:<input_key> (comma-separated for multiple nodes), e.g. '6:text' or '6:text, 7:prompt'. Legacy '<id>.<input_key>' also works.
positive_node_id_and_key =

# Optional; same format: <id>:<input_key>, e.g. '7:text' or '7:text, 8:prompt'. Legacy '<id>.<input_key>' also works.
negative_node_id_and_key =

# Optional resolution node ID(s). Use '5' or '5, 18' to follow Valve/LLM/megapixel;
# use '5:832x1216, 18:1024x1024' to pin fixed width/height per node (matches ComfyUI inputs).
latent_node_id =

output_node_whitelist =

ksampler = base:

# LoRA format: <folder_or_base_model>:<node_id> | optional description
# e.g. 'lora = Flux/:10 | Flux LoRA' or 'lora = wan2.2/high_noise/:10 | Wan high-noise LoRA'
# Repeat the 'lora =' line for multiple loaders (use '*:<node_id>' only if all LoRAs share one base model).
lora =

# Optional always-loaded LoRAs (repeat the line for multiple fixed LoRAs):
# Format: <node_id>:<relative_path>[:<strength>] | optional description
# e.g. 'fixed_lora = 10:Flux/style.safetensors:0.8 | House style'
fixed_lora =

load_image_node_id =

# Optional model loader overrides (no quotes needed; format: <node_id>:<relative_path>, or '|' for DualCLIPLoader):
# e.g. 'load_model = 12:ZImageBase/model.safetensors', 'load_clip = 11:clip_l.safetensors | t5xxl.safetensors', 'load_vae = 13:ae.safetensors'
load_model =
load_clip =
load_vae =
# Optional boolean switch overrides (format: <name>:<node_id>.<input_key>[=<true|false>] | optional desc)
# Repeat the 'switch =' line for multiple boolean switch nodes.
# e.g. 'switch = sd_upscale:999.boolean=true | SD Upscale (Ultimate SD Upscale)'
switch =
=== end ==="""


class Tools:
    class Valves(BaseModel):
        COMFYUI_URL: str = Field(
            default="http://host.docker.internal:8188",
            description="ComfyUI API base URL reachable from the Open WebUI process.",
        )
        PUBLIC_COMFYUI_URL: str = Field(
            default="http://127.0.0.1:8188",
            description="Optional ComfyUI URL reachable directly from the user's browser.",
        )
        LORA_DIR: str = Field(
            default="/loras",
            description="LoRA root path mounted inside the Open WebUI process environment.",
        )
        LORA_CATALOG_PATH: str = Field(
            default="",
            description="Optional explicit path to pairing_catalog.json. Leave blank to auto-detect .pairing_catalog.json inside LORA_DIR.",
        )
        ENABLE_NSFW_LORAS: bool = Field(
            default=False,
            description="Whether to include LoRAs flagged as NSFW when listing indexed LoRAs.",
        )
        OUTPUT_DIR: str = Field(
            default="/outputs",
            description="ComfyUI output path mounted inside the Open WebUI process environment.",
        )
        LOCAL_IMAGE_DIR: str = Field(
            default="",
            description="Optional extra mounted folder(s) (comma-separated) containing original ComfyUI images for workflow inspection/editing. OUTPUT_DIR is always included.",
        )
        WORKFLOW_DIR: str = Field(
            default="/workflows",
            description="Workflow root path mounted inside the Open WebUI process environment. Relative workflow_path values resolve under this directory.",
        )
        OPEN_WEBUI_UPLOADS_DIR: str = Field(
            default="/app/backend/data/uploads",
            description="Open WebUI uploads directory used as a fallback for generated recipe files.",
        )
        GENERATED_IMAGE_CACHE_DIR: str = Field(
            default="/app/backend/data/cache/image/generations",
            description="Open WebUI image cache directory used when publishing generated images.",
        )
        RECIPE_EXPORT_DIR: str = Field(
            default="",
            description="Optional mounted recipe directory. Exported recipes are also written here when configured.",
        )
        DEFAULT_WORKFLOW: str = Field(
            default="default",
            description="Default workflow profile key. It must match an entry in WORKFLOW_PROFILES.",
        )
        SEED: str = Field(
            default="",
            description="Seed mode. Random: default (leave blank) or any negative integer (e.g. -1) generates a random seed each time. Fixed: 0 or any positive integer uses that fixed seed.",
        )
        RESOLUTION: str = Field(
            default="",
            description="Optional fixed resolution (leave blank for dynamic/default sizing). Format: '832x1216' (global; user can still override ratio/size in chat) or per-node fixed sizes like '5:832x1216, 18:1024x1024'. Only a global 'WxH' skips MEGAPIXEL and ASPECT_RATIO for unpinned nodes; per-node 'id:WxH' only pins the named node(s). Aborts with an error if no matching writable resolution node exists.",
        )
        MEGAPIXEL: str = Field(
            default="",
            description="Optional target megapixel budget (1024x1024 = 1.0 MP base), e.g. '1.0', '1.5', or '2.0'. Leave blank to disable. Skipped for unpinned nodes only when a global RESOLUTION is set. Combined with ASPECT_RATIO when set, or lets the model pick width/height freely (rescaled to target MP, aligned to multiples of 16).",
        )
        ASPECT_RATIO: str = Field(
            default="",
            description="Optional aspect ratio as 'W:H' (e.g. '4:3', '16:9', '9:16', '2.35:1'; also accepts fullwidth '：' or '/'). Active whenever no global RESOLUTION is set; combines with MEGAPIXEL when set, or uses the default 1.0 MP (1024x1024 base) when MEGAPIXEL is blank.",
        )
        AUTO_FREE_MEMORY: bool = Field(
            default=True,
            description="Automatically request ComfyUI to unload models and free GPU/RAM memory (POST /free) once a generation job or batch finishes and the queue is idle.",
        )
        AUTO_REFRESH_SAVE_DATE: bool = Field(
            default=True,
            description="Before submitting a workflow to ComfyUI (both normal generation and edit-and-rerun), expand unexpanded %date:...% placeholders and refresh frozen date/time path segments (e.g. 2026-12-21/013339) in SaveImage filename_prefix inputs using the current time. Skips nodes explicitly patched via overrides.",
        )
        SAVE_DATE_TIMEZONE: str = Field(
            default="",
            description="Optional timezone used by AUTO_REFRESH_SAVE_DATE (e.g. 'Asia/Shanghai', 'America/New_York', 'UTC+8', or '+08:00'). Leave blank to use the Open WebUI container/system local clock.",
        )
        LORA_SELECTION_MODE: str = Field(
            default="auto",
            description="Policy exposed to the model via lora_selection_policy in list_local_loras: 'auto' (default: allow auto-pairing on normal prompts, do NOT add extra selected_loras on verbatim/passthrough prompts unless requested), 'always' (may auto-pair even on verbatim prompts), or 'explicit_only' (only add selected_loras when explicitly requested). Blank/unknown falls back to 'auto'.",
        )
        SUGGESTED_LORA_COUNT: str = Field(
            default="",
            description="Optional soft target for total active LoRAs (including ACTIVE_IN_WORKFLOW / FIXED_IN_PROFILE) when auto-selecting LoRAs, e.g. '0' (prefer no extra LoRAs), '0-2', '3', or '2-4'. Exposed inside lora_selection_policy (ignored when LORA_SELECTION_MODE='explicit_only'). Leave blank (switch to Default in Open WebUI) or enter '-1' (any negative integer) for no count guidance.",
        )
        GENERATION_TIMEOUT_SEC: str = Field(
            default="1200",
            description="Per-image ComfyUI generation timeout in seconds for both normal generation and edit-and-rerun (minimum 30; leave blank to default to 1200 = 20 minutes).",
        )
        WORKFLOW_PROFILES: str = Field(
            default=_DEFAULT_WORKFLOW_PROFILES_TEMPLATE,
            description="Workflow profiles in simple key=value INI format (recommended; wrap each workflow block in '=== start ===' / '=== end ===' with '#' comments) or legacy JSON object format starting with '{'. Route LoRAs via 'lora = <folder_or_base_model>:<node_id> | optional desc' (longest folder prefix first, then indexed base_model, then '*') and optionally pin always-loaded LoRAs via repeatable 'fixed_lora = <node_id>:<relative_path>[:<strength>] | optional desc'. Supports optional ksampler parameter defaults like 'ksampler = base:3 (steps=25, cfg=4.0, denoise=1.0, sampler_name=euler, scheduler=simple) | desc', load_model/load_clip/load_vae overrides (<node_id>:<relative_path>), and boolean switch entries (<name>:<node_id>.<input_key>[=<true|false>] | optional desc).",
        )

    class UserValves(BaseModel):
        PREFERRED_WORKFLOW: str = Field(
            default="",
            description="Optional per-user workflow profile key. Leave blank to use the requested or default workflow.",
        )

    _FALLBACK_TURN_IDLE_SEC = 300
    _NONE_TURN_IDLE_SEC = 120
    _MAX_TRACKED_TURNS = 64

    def __init__(self):
        self.valves = self.Valves()
        self._is_generating: bool = False
        self._turn_states: Dict[Optional[tuple], Dict[str, Any]] = {}
        self._last_generation_snapshot: Optional[Dict[str, Any]] = None

    @staticmethod
    def _build_turn_key(
        __user__: Optional[Dict[str, Any]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[tuple], bool]:
        """Return (turn_key, has_unique_id) scoped to the active conversation turn."""
        meta = __metadata__ if isinstance(__metadata__, dict) else {}
        raw_chat_id = str(__chat_id__ or meta.get("chat_id") or "").strip()
        chat_id = (
            raw_chat_id
            if raw_chat_id and raw_chat_id.lower() not in ("none", "null", "local")
            else None
        )
        raw_message_id = str(__message_id__ or meta.get("message_id") or "").strip()
        message_id = (
            raw_message_id
            if raw_message_id and raw_message_id.lower() not in ("none", "null")
            else None
        )
        user_id = (
            str(
                (__user__.get("id") if isinstance(__user__, dict) else None)
                or meta.get("user_id")
                or ""
            ).strip()
            or None
        )

        msg_sig = None
        if __messages__:
            user_msgs = [
                m.get("content", "")
                for m in __messages__
                if isinstance(m, dict) and m.get("role") == "user"
            ]
            if user_msgs:
                msg_sig = (len(user_msgs), str(user_msgs[-1]))

        if chat_id or message_id:
            return (user_id, chat_id, message_id, msg_sig), True
        if msg_sig is not None:
            return (user_id, None, None, msg_sig), False
        return None, False

    def _get_turn_state(
        self, turn_key: Optional[tuple], has_unique_id: bool
    ) -> Dict[str, Any]:
        """Fetch or initialize per-turn generation tracking state with bounded LRU storage."""
        now = time.time()
        state = self._turn_states.pop(turn_key, None)
        should_reset = state is None
        if state is not None and not has_unique_id:
            idle_limit = (
                self._NONE_TURN_IDLE_SEC
                if turn_key is None
                else self._FALLBACK_TURN_IDLE_SEC
            )
            last_ts = float(state.get("last_finish_ts") or 0.0)
            if last_ts > 0.0 and now - last_ts > idle_limit:
                should_reset = True

        if should_reset:
            state = {
                "last_served_sig": None,
                "gen_count": 0,
                "last_finish_ts": 0.0,
                "consecutive_blocks": 0,
                "megapixel_nudged_key": None,
                "emitted_files": [],
            }

        self._turn_states[turn_key] = state
        while len(self._turn_states) > self._MAX_TRACKED_TURNS:
            self._turn_states.pop(next(iter(self._turn_states)))
        return state

    @staticmethod
    def _is_temporary_chat(
        __chat_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Return True when Open WebUI is running an unsaved temporary chat (`local:*`)."""
        meta = __metadata__ if isinstance(__metadata__, dict) else {}
        raw_chat_id = str(__chat_id__ or meta.get("chat_id") or "").strip().lower()
        return raw_chat_id.startswith("local:")

    @staticmethod
    def _file_dedup_key(item: Any) -> str:
        """Build a stable deduplication key for an Open WebUI message file entry."""
        if isinstance(item, dict):
            url = str(item.get("url") or "").strip()
            if url:
                return f"{str(item.get('type') or '').strip()}:{url}"
            try:
                return json.dumps(item, sort_keys=True, ensure_ascii=False)
            except Exception:
                return repr(item)
        return repr(item)

    @classmethod
    def _deduplicate_file_list(cls, items: List[Any]) -> List[Any]:
        """Return a new list keeping only the first occurrence of each file entry."""
        seen = set()
        deduped: List[Any] = []
        for item in items:
            key = cls._file_dedup_key(item)
            if key not in seen:
                seen.add(key)
                deduped.append(item)
        return deduped

    @staticmethod
    async def _call_maybe_async(fn: Callable[..., Any], *args: Any) -> Any:
        """Invoke a sync or async Open WebUI DB helper seamlessly."""
        if inspect.iscoroutinefunction(fn):
            return await fn(*args)
        res = await asyncio.to_thread(fn, *args)
        if inspect.isawaitable(res):
            return await res
        return res

    async def _deduplicate_persisted_message_files(
        self,
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Collapse duplicate entries written by Open WebUI's append-only `files` handler."""
        if Chats is None:
            logger.warning(
                "Message file dedup skipped: open_webui.models.chats.Chats could not be imported."
            )
            return
        meta = __metadata__ if isinstance(__metadata__, dict) else {}
        chat_id = str(__chat_id__ or meta.get("chat_id") or "").strip()
        message_id = str(__message_id__ or meta.get("message_id") or "").strip()
        if (
            not chat_id
            or not message_id
            or chat_id.lower() in ("none", "null", "local")
            or chat_id.lower().startswith("local:")
            or message_id.lower() in ("none", "null")
        ):
            logger.warning(
                "Message file dedup skipped: missing/non-persistent chat_id=%r message_id=%r.",
                chat_id,
                message_id,
            )
            return

        get_msg = getattr(Chats, "get_message_by_id_and_message_id", None)
        upsert_msg = getattr(Chats, "upsert_message_to_chat_by_id_and_message_id", None)
        if not callable(get_msg) or not callable(upsert_msg):
            logger.warning(
                "Message file dedup skipped: Chats missing get/upsert message methods (get=%s, upsert=%s).",
                callable(get_msg),
                callable(upsert_msg),
            )
            return

        try:
            msg = await self._call_maybe_async(get_msg, chat_id, message_id)
            if isinstance(msg, dict):
                existing = msg.get("files")
            elif hasattr(msg, "data") and isinstance(getattr(msg, "data"), dict):
                existing = msg.data.get("files")
            elif hasattr(msg, "files"):
                existing = getattr(msg, "files")
            else:
                logger.warning(
                    "Message file dedup skipped: unexpected message payload type=%s for chat_id=%s message_id=%s.",
                    type(msg).__name__,
                    chat_id,
                    message_id,
                )
                return

            if not isinstance(existing, list) or len(existing) < 2:
                logger.info(
                    "Message file dedup no-op: chat_id=%s message_id=%s existing_count=%s.",
                    chat_id,
                    message_id,
                    len(existing) if isinstance(existing, list) else type(existing).__name__,
                )
                return
            deduped = self._deduplicate_file_list(existing)
            if len(deduped) < len(existing):
                await self._call_maybe_async(
                    upsert_msg, chat_id, message_id, {"files": deduped}
                )
                logger.info(
                    "Message file dedup collapsed %d -> %d entries for chat_id=%s message_id=%s.",
                    len(existing),
                    len(deduped),
                    chat_id,
                    message_id,
                )
            else:
                logger.info(
                    "Message file dedup no-op (already unique %d) for chat_id=%s message_id=%s.",
                    len(existing),
                    chat_id,
                    message_id,
                )
        except Exception as e:
            logger.warning(
                "Failed to deduplicate persisted message files (non-fatal): %s: %s",
                type(e).__name__,
                e,
            )

    async def _emit_turn_files(
        self,
        turn_key: Optional[tuple],
        turn_state: Dict[str, Any],
        new_files: List[Dict[str, Any]],
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]],
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Accumulate generated files for the active turn and emit them to Open WebUI.

        In saved (non-temporary) chats, Open WebUI's frontend replaces `message.files`
        with each incoming `files` event payload while the backend may append without
        deduplicating. Emit the cumulative list for live display, then collapse any
        duplicate entries in the persisted message record. In temporary (`local:*`)
        chats, the frontend appends incoming files, so emit only newly added entries.
        """
        if not new_files:
            return
        emitted: List[Dict[str, Any]] = turn_state.setdefault("emitted_files", [])
        seen = {self._file_dedup_key(f) for f in emitted}
        added: List[Dict[str, Any]] = []
        for item in new_files:
            if not isinstance(item, dict):
                continue
            sig = self._file_dedup_key(item)
            if sig not in seen:
                seen.add(sig)
                emitted.append(item)
                added.append(item)

        # Keep the turn entry fresh in the bounded LRU dict.
        turn_state["last_finish_ts"] = time.time()
        self._turn_states.pop(turn_key, None)
        self._turn_states[turn_key] = turn_state
        while len(self._turn_states) > self._MAX_TRACKED_TURNS:
            self._turn_states.pop(next(iter(self._turn_states)))

        if not __event_emitter__:
            return

        is_temp = self._is_temporary_chat(
            __chat_id__=__chat_id__, __metadata__=__metadata__
        )
        payload_files = added if is_temp else list(emitted)
        if payload_files:
            await __event_emitter__(
                {
                    "type": "files",
                    "data": {"files": payload_files},
                }
            )
            if not is_temp:
                await self._deduplicate_persisted_message_files(
                    __chat_id__=__chat_id__,
                    __message_id__=__message_id__,
                    __metadata__=__metadata__,
                )

    def _http_get_json(self, url: str, timeout: int = 10) -> Dict[str, Any]:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _http_post_json(
        self,
        url: str,
        payload_obj: Dict[str, Any],
        timeout: int = 15,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        data = json.dumps(payload_obj).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8").strip()
            return json.loads(raw) if raw else {}

    async def _free_comfyui_memory(self) -> None:
        """Best-effort request to unload ComfyUI models and free GPU/RAM memory when idle."""
        if not getattr(self.valves, "AUTO_FREE_MEMORY", True):
            return
        base_url = str(getattr(self.valves, "COMFYUI_URL", "") or "").strip().rstrip("/")
        if not base_url:
            return

        try:
            queue_data = await asyncio.to_thread(
                self._http_get_json, f"{base_url}/queue", 5
            )
            if isinstance(queue_data, dict):
                running = queue_data.get("queue_running") or []
                pending = queue_data.get("queue_pending") or []
                if running or pending:
                    logger.debug(
                        "Skipping ComfyUI /free cleanup while queue is active (running=%d, pending=%d).",
                        len(running),
                        len(pending),
                    )
                    return
        except Exception as e:
            logger.debug("ComfyUI /queue check failed before /free cleanup: %s", e)

        try:
            await asyncio.to_thread(
                self._http_post_json,
                f"{base_url}/free",
                {"unload_models": True, "free_memory": True},
                10,
            )
        except Exception as e:
            logger.warning("ComfyUI /free memory cleanup failed (non-fatal): %s", e)

    # -------------------------------------------------------------------------
    # Distilled pairing_catalog.json resolution & helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def _format_prompt_preview(text: str, max_len: int = 500) -> str:
        """Format prompt text for tool return diagnostics, truncating only extreme lengths."""
        if len(text) <= max_len:
            return json.dumps(text, ensure_ascii=False)
        return (
            f"{json.dumps(text[:max_len], ensure_ascii=False)}... "
            f"(truncated, total {len(text)} chars)"
        )

    _LOADER_ROLE_KEYS = ("load_model", "load_clip", "load_vae")
    _LOADER_DEFAULT_INPUT_KEYS = {
        "load_model": ("unet_name", "ckpt_name", "model_name", "diffusion_model", "model"),
        "load_clip": ("clip_name", "clip_name1", "text_encoder", "model_name"),
        "load_vae": ("vae_name", "model_name"),
    }
    _LOADER_MULTI_CLIP_KEYS = ("clip_name1", "clip_name2", "clip_name3", "clip_name4")
    _LOADER_PATH_ALIAS_KEYS = (
        "model_path",
        "path",
        "weight_path",
        "file_path",
        "unet_name",
        "ckpt_name",
        "clip_name",
        "vae_name",
    )
    _COMMON_LOADER_CLASS_TYPES = {
        "UNETLoader",
        "UnetLoaderGGUF",
        "CheckpointLoaderSimple",
        "CheckpointLoader",
        "CLIPLoader",
        "DualCLIPLoader",
        "TripleCLIPLoader",
        "QuadrupleCLIPLoader",
        "CLIPLoaderGGUF",
        "DualCLIPLoaderGGUF",
        "VAELoader",
        "ModelLoader",
    }
    _PATH_PREFIX_HINTS = (
        "comfyui/models/",
        "models/",
        "diffusion_models/",
        "unet/",
        "checkpoints/",
        "clip/",
        "text_encoders/",
        "vae/",
        "loras/",
    )

    @staticmethod
    def _extract_comfyui_node_errors(
        node_errors: Any, max_len: int = 1200
    ) -> Tuple[str, set]:
        """Format ComfyUI `node_errors` into a concise, actionable string and collect affected output node IDs."""
        if not isinstance(node_errors, dict) or not node_errors:
            return ("", set())

        parts: List[str] = []
        affected_outputs = set()
        for nid, info in node_errors.items():
            if not isinstance(info, dict):
                parts.append(f"Node {nid}: {str(info)[:200]}")
                continue

            dep_outputs = info.get("dependent_outputs")
            if isinstance(dep_outputs, list):
                for out_id in dep_outputs:
                    out_str = str(out_id).strip()
                    if out_str:
                        affected_outputs.add(out_str)

            cls = str(info.get("class_type") or "").strip()
            err_items = info.get("errors")
            err_texts: List[str] = []
            if isinstance(err_items, list):
                for err in err_items:
                    if not isinstance(err, dict):
                        err_texts.append(str(err)[:200])
                        continue
                    err_type = str(err.get("type") or "").strip()
                    msg = str(err.get("message") or err_type or "").strip()
                    detail = str(err.get("details") or "").strip()
                    extra = err.get("extra_info") if isinstance(err.get("extra_info"), dict) else {}
                    inp = str(extra.get("input_name") or "").strip()
                    if err_type == "value_not_in_list" and inp and "received_value" in extra:
                        detail = f"field '{inp}' rejected value {extra.get('received_value')!r} (not found in ComfyUI's available list)"
                    elif not detail and inp and "received_value" in extra:
                        detail = f"{inp}={extra.get('received_value')!r}"
                    if len(detail) > 300:
                        detail = detail[:297] + "..."
                    if msg and detail and detail not in msg:
                        err_texts.append(f"{msg} - {detail}")
                    elif detail or msg:
                        err_texts.append(detail or msg)
                    else:
                        err_texts.append(str(err)[:200])

            joined_errs = "; ".join(err_texts) if err_texts else str(info)[:200]
            prefix = f"Node {nid} ({cls})" if cls else f"Node {nid}"
            parts.append(f"{prefix}: {joined_errs}")

        summary = "; ".join(parts)
        if len(summary) > max_len:
            summary = summary[: max_len - 3] + "..."
        return (summary, affected_outputs)

    def _describe_workflow_loaders(self, workflow: Dict[str, Any]) -> List[str]:
        """List loader-like nodes present in a ComfyUI API workflow for diagnostic error messages."""
        found: List[str] = []
        candidate_keys = (
            "unet_name",
            "ckpt_name",
            "clip_name",
            "clip_name1",
            "clip_name2",
            "vae_name",
            "model_name",
        )
        for nid, node in workflow.items():
            if not isinstance(node, dict):
                continue
            cls = str(node.get("class_type") or "").strip()
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            matched_inputs = {k: inputs[k] for k in candidate_keys if k in inputs}
            if cls in self._COMMON_LOADER_CLASS_TYPES or matched_inputs:
                preview = ", ".join(f"{k}={v!r}" for k, v in matched_inputs.items())
                found.append(f"Node #{nid} ({cls}: {preview or list(inputs.keys())})")
        return found

    @staticmethod
    def _pick_prompt_input_key(inputs: Dict[str, Any]) -> str:
        """Pick the most likely prompt text input field from a ComfyUI node's inputs."""
        preferred = ("text", "prompt", "text_a", "string", "text_g", "text_l", "positive", "negative")
        for key in preferred:
            if key in inputs and isinstance(inputs[key], str):
                return key
        for key, val in inputs.items():
            if isinstance(val, str) and key not in ("lora_name", "unet_name", "ckpt_name", "vae_name", "image"):
                return key
        return "text"

    @staticmethod
    def _trace_upstream_text_nodes(
        workflow: Dict[str, Any], start_ref: Any, max_depth: int = 6
    ) -> List[Tuple[str, str, str]]:
        """Follow ComfyUI [node_id, output_idx] links upstream to find text prompt nodes."""
        results: List[Tuple[str, str, str]] = []
        visited = set()
        queue: List[Tuple[Any, int]] = [(start_ref, 0)]
        skip_classes = {
            "CheckpointLoaderSimple",
            "CheckpointLoader",
            "UNETLoader",
            "UnetLoaderGGUF",
            "CLIPLoader",
            "DualCLIPLoader",
            "TripleCLIPLoader",
            "QuadrupleCLIPLoader",
            "VAELoader",
            "LoraLoader",
            "LoraLoaderModelOnly",
        }
        while queue:
            ref, depth = queue.pop(0)
            if depth > max_depth or not (isinstance(ref, list) and len(ref) >= 1):
                continue
            nid = str(ref[0]).strip()
            if not nid or nid in visited:
                continue
            visited.add(nid)
            node = workflow.get(nid)
            if not isinstance(node, dict):
                continue
            cls = str(node.get("class_type") or "").strip()
            inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
            if cls in skip_classes:
                continue
            cls_low = cls.lower()
            has_text_input = any(
                k in inputs and isinstance(inputs[k], str)
                for k in ("text", "prompt", "text_a", "text_b", "string", "text_g", "text_l")
            )
            if has_text_input or "textencode" in cls_low or "string" in cls_low:
                key = Tools._pick_prompt_input_key(inputs)
                if key in inputs and isinstance(inputs[key], str):
                    results.append((nid, cls, key))
                    continue
            for v in inputs.values():
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)):
                    queue.append((v, depth + 1))
        return results

    @staticmethod
    def _trace_upstream_base_model(
        workflow: Dict[str, Any], start_node_id: str, max_depth: int = 8
    ) -> str:
        """Trace upstream model links from a LoRA node to report its connected base weight file."""
        visited = set()
        queue: List[Tuple[str, int]] = [(str(start_node_id), 0)]
        model_keys = ("unet_name", "ckpt_name", "model_name", "diffusion_model")
        while queue:
            nid, depth = queue.pop(0)
            if depth > max_depth or nid in visited:
                continue
            visited.add(nid)
            node = workflow.get(nid)
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
            if nid != str(start_node_id):
                for mk in model_keys:
                    val = inputs.get(mk)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            for lk in ("model", "unet", "clip"):
                ref = inputs.get(lk)
                if isinstance(ref, list) and len(ref) >= 1:
                    queue.append((str(ref[0]), depth + 1))
        return ""

    @classmethod
    def _scan_workflow_candidates(cls, workflow: Dict[str, Any]) -> Dict[str, Any]:
        """Scan a ComfyUI API workflow JSON and collect candidate node IDs for profile drafting."""
        samplers: List[Dict[str, str]] = []
        loras: List[Dict[str, str]] = []
        latents: List[Dict[str, str]] = []
        outputs: List[Dict[str, str]] = []
        load_images: List[Dict[str, str]] = []
        pos_candidates: List[Tuple[str, str, str]] = []
        neg_candidates: List[Tuple[str, str, str]] = []
        other_prompts: List[Tuple[str, str, str]] = []
        model_loaders: List[Dict[str, Any]] = []
        clip_loaders: List[Dict[str, Any]] = []
        vae_loaders: List[Dict[str, Any]] = []

        def _sort_key(nid: str) -> Tuple[int, Any]:
            return (0, int(nid)) if str(nid).isdigit() else (1, str(nid))

        for nid in sorted(workflow.keys(), key=_sort_key):
            node = workflow.get(nid)
            if not isinstance(node, dict):
                continue
            cls_type = str(node.get("class_type") or "").strip()
            cls_low = cls_type.lower()
            inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}

            if cls_type in (
                "KSampler",
                "KSamplerAdvanced",
                "SamplerCustom",
                "SamplerCustomAdvanced",
            ) or (
                ("steps" in inputs and ("cfg" in inputs or "denoise" in inputs))
                or ("noise_seed" in inputs)
            ):
                samplers.append({"node_id": str(nid), "class_type": cls_type})
                if "positive" in inputs:
                    pos_candidates.extend(cls._trace_upstream_text_nodes(workflow, inputs["positive"]))
                if "negative" in inputs:
                    neg_candidates.extend(cls._trace_upstream_text_nodes(workflow, inputs["negative"]))

            if cls_type in ("LoraLoader", "LoraLoaderModelOnly", "Power Lora Loader (rgthree)") or (
                "lora_name" in inputs or "lora_1" in inputs
            ):
                raw_lora = inputs.get("lora_name")
                lora_folder = ""
                if isinstance(raw_lora, str) and raw_lora.strip():
                    norm_l = raw_lora.replace("\\", "/").strip("/")
                    if "/" in norm_l:
                        lora_folder = norm_l.rsplit("/", 1)[0] + "/"
                upstream_model = cls._trace_upstream_base_model(workflow, str(nid))
                loras.append(
                    {
                        "node_id": str(nid),
                        "class_type": cls_type,
                        "lora_folder": lora_folder,
                        "upstream_model": upstream_model,
                    }
                )

            if (
                cls_type in (
                    "EmptyLatentImage",
                    "EmptySD3LatentImage",
                    "FluxEmptyLatent",
                    "EmptyFlux2LatentImage",
                    "EmptyHunyuanLatentVideo",
                    "EmptyMochiLatentVideo",
                    "EmptyLTXVLatentVideo",
                    "EmptyWanLatentVideo",
                )
                or ("empty" in cls_low and "latent" in cls_low)
            ) and ("width" in inputs and "height" in inputs):
                latents.append({"node_id": str(nid), "class_type": cls_type})

            if cls_type in (
                "SaveImage",
                "PreviewImage",
                "VHS_VideoCombine",
                "SaveAnimatedWEBP",
                "SaveAnimatedPNG",
                "SaveImageWebsocket",
            ):
                outputs.append({"node_id": str(nid), "class_type": cls_type})

            if cls_type in ("LoadImage", "LoadImageMask") or (
                "loadimage" in cls_low and "image" in inputs
            ):
                load_images.append({"node_id": str(nid), "class_type": cls_type})

            if cls_type in ("UNETLoader", "UnetLoaderGGUF", "CheckpointLoaderSimple", "CheckpointLoader", "ModelLoader"):
                for mk in ("unet_name", "ckpt_name", "model_name", "diffusion_model"):
                    if isinstance(inputs.get(mk), str) and inputs[mk].strip():
                        model_loaders.append(
                            {"node_id": str(nid), "class_type": cls_type, "key": mk, "value": inputs[mk].strip()}
                        )
                        break
            if cls_type in (
                "CLIPLoader",
                "DualCLIPLoader",
                "TripleCLIPLoader",
                "QuadrupleCLIPLoader",
                "CLIPLoaderGGUF",
                "DualCLIPLoaderGGUF",
            ):
                cvals = [
                    inputs[ck].strip()
                    for ck in ("clip_name", "clip_name1", "clip_name2", "clip_name3", "clip_name4")
                    if isinstance(inputs.get(ck), str) and inputs[ck].strip()
                ]
                if cvals:
                    clip_loaders.append(
                        {"node_id": str(nid), "class_type": cls_type, "values": cvals}
                    )
            if cls_type == "VAELoader" and isinstance(inputs.get("vae_name"), str) and inputs["vae_name"].strip():
                vae_loaders.append(
                    {"node_id": str(nid), "class_type": cls_type, "value": inputs["vae_name"].strip()}
                )

            if "textencode" in cls_low or "primitivestring" in cls_low or cls_type in ("StringLiteral", "CR Text"):
                key = cls._pick_prompt_input_key(inputs)
                if key in inputs and isinstance(inputs[key], str):
                    other_prompts.append((str(nid), cls_type, key))

        def _dedup_tuples(items: List[Tuple[str, str, str]]) -> List[Tuple[str, str, str]]:
            seen = set()
            out = []
            for it in items:
                if it[0] not in seen:
                    seen.add(it[0])
                    out.append(it)
            return out

        pos_dedup = _dedup_tuples(pos_candidates)
        neg_dedup = [it for it in _dedup_tuples(neg_candidates) if it[0] not in {p[0] for p in pos_dedup}]
        other_dedup = [
            it
            for it in _dedup_tuples(other_prompts)
            if it[0] not in {p[0] for p in pos_dedup + neg_dedup}
        ]
        if not pos_dedup and other_dedup:
            pos_dedup = [other_dedup[0]]
            other_dedup = other_dedup[1:]

        return {
            "samplers": samplers,
            "loras": loras,
            "latents": latents,
            "outputs": outputs,
            "load_images": load_images,
            "positive": pos_dedup,
            "negative": neg_dedup,
            "other_prompts": other_dedup,
            "load_model": model_loaders,
            "load_clip": clip_loaders,
            "load_vae": vae_loaders,
        }

    @classmethod
    def _format_workflow_profile_draft(
        cls,
        workflow: Dict[str, Any],
        wf_name: str = "default",
        wf_path_str: str = "",
        reason: str = "",
    ) -> str:
        """Build a concise error message plus a copy-paste-ready === start === / === end === draft."""
        c = cls._scan_workflow_candidates(workflow)
        lines: List[str] = []
        if reason:
            lines.append(reason)
        lines.append(
            f"Auto-scanned workflow [{wf_name}] and prepared a draft profile you can copy into Open WebUI Tool Valves (WORKFLOW_PROFILES):"
        )
        lines.append("")
        lines.append("=== start ===")
        lines.append(f"[{wf_name}]")
        lines.append("")
        lines.append("desc = Workflow description")
        lines.append("")
        lines.append("# Relative paths resolve under WORKFLOW_DIR (default: /workflows); absolute paths also work.")
        lines.append(f"workflow_path = {wf_path_str}")
        lines.append("")

        if c["positive"]:
            p_ids = ", ".join(f"{nid}:{key}" for nid, _, key in c["positive"][:4])
            p_note = ", ".join(f"#{nid} ({ctype}.{key})" for nid, ctype, key in c["positive"][:6])
            lines.append(f"# Detected positive prompt candidate(s): {p_note}")
            lines.append(f"positive_node_id_and_key = {p_ids}")
        else:
            lines.append("# No positive prompt node auto-detected; enter <id>:<input_key>, e.g. 6:text (legacy 6.text also works)")
            lines.append("positive_node_id_and_key =")
        if c["other_prompts"]:
            extra = ", ".join(f"#{nid} ({ctype}.{key})" for nid, ctype, key in c["other_prompts"][:6])
            lines.append(f"# Other text node(s) found: {extra}")
        lines.append("")

        if c["negative"]:
            n_ids = ", ".join(f"{nid}:{key}" for nid, _, key in c["negative"][:4])
            n_note = ", ".join(f"#{nid} ({ctype}.{key})" for nid, ctype, key in c["negative"][:6])
            lines.append(f"# Detected negative prompt candidate(s): {n_note}")
            lines.append(f"negative_node_id_and_key = {n_ids}")
        else:
            lines.append("# Optional negative prompt (<id>:<input_key>, legacy <id>.<input_key> also works); leave blank if unused")
            lines.append("negative_node_id_and_key =")
        lines.append("")

        if c["latents"]:
            l_note = ", ".join(f"#{x['node_id']} ({x['class_type']})" for x in c["latents"][:6])
            lines.append(f"# Detected latent candidate(s): {l_note}")
            lines.append(f"latent_node_id = {c['latents'][0]['node_id']}")
        else:
            lines.append("latent_node_id =")
        lines.append("")

        if c["outputs"]:
            o_note = ", ".join(f"#{x['node_id']} ({x['class_type']})" for x in c["outputs"][:6])
            lines.append(f"# Detected output candidate(s): {o_note}")
            lines.append(f"output_node_whitelist = {c['outputs'][0]['node_id']}")
        else:
            lines.append("output_node_whitelist =")
        lines.append("")

        if c["samplers"]:
            s_parts = []
            for idx, item in enumerate(c["samplers"][:6]):
                alias = "base" if idx == 0 else f"stage{idx + 1}"
                s_parts.append(f"{alias}:{item['node_id']}")
            s_note = ", ".join(f"#{x['node_id']} ({x['class_type']})" for x in c["samplers"][:6])
            lines.append(f"# Detected sampler candidate(s): {s_note}")
            lines.append(f"ksampler = {', '.join(s_parts)}")
        else:
            lines.append("ksampler = base:")
        lines.append("")

        if c["loras"]:
            lines.append("# Replace <folder_or_base_model> with your LoRA subfolder (e.g. Flux/) or indexed base_model name.")
            for item in c["loras"][:6]:
                hint_bits = [item["class_type"]]
                if item["upstream_model"]:
                    hint_bits.append(f"upstream model: {item['upstream_model']}")
                route_hint = item["lora_folder"] or "<folder_or_base_model>"
                lines.append(f"# Node #{item['node_id']} ({'; '.join(hint_bits)})")
                lines.append(f"lora = {route_hint}:{item['node_id']}")
        else:
            lines.append("# No LoRA loader node detected; leave blank or add <folder_or_base_model>:<node_id>")
            lines.append("lora =")
        lines.append("")

        if c["load_images"]:
            img_note = ", ".join(f"#{x['node_id']} ({x['class_type']})" for x in c["load_images"][:6])
            lines.append(f"# Detected LoadImage candidate(s) (leave blank for txt2img): {img_note}")
        lines.append("load_image_node_id =")
        lines.append("")

        lines.append("# Optional model loader overrides (uncomment only if you want to override workflow weights):")
        if c["load_model"]:
            for m in c["load_model"][:4]:
                lines.append(f"# load_model = {m['node_id']}:{m['value']}")
        else:
            lines.append("# load_model =")
        if c["load_clip"]:
            for cl in c["load_clip"][:4]:
                lines.append(f"# load_clip = {cl['node_id']}:{' | '.join(cl['values'])}")
        else:
            lines.append("# load_clip =")
        if c["load_vae"]:
            for v in c["load_vae"][:4]:
                lines.append(f"# load_vae = {v['node_id']}:{v['value']}")
        else:
            lines.append("# load_vae =")
        lines.append("# Optional always-loaded LoRAs (repeat one line per fixed LoRA):")
        lines.append("# fixed_lora = 10:folder/style.safetensors:0.8 | Optional description")
        lines.append("# Optional boolean switch nodes (one 'switch =' line per switch):")
        lines.append("# switch = sd_upscale:999.boolean=true | Optional description")
        lines.append("=== end ===")
        return "\n".join(lines)

    def _parse_model_loader_overrides(
        self, profile: Dict[str, Any], wf_name: str = ""
    ) -> List[Dict[str, Any]]:
        """
        Parse optional `load_model`, `load_clip`, `load_vae` (and `model_loaders`) overrides
        from a WORKFLOW_PROFILES entry into a normalized list of loader specs.
        """
        specs: List[Dict[str, Any]] = []
        profile_label = f"WORKFLOW_PROFILES[{wf_name!r}]" if wf_name else "workflow profile"

        def _expand_role_entries(role: str, raw_cfg: Any) -> List[Dict[str, Any]]:
            if raw_cfg is None or raw_cfg == "" or raw_cfg == {} or raw_cfg == []:
                return []
            if isinstance(raw_cfg, str):
                raise ValueError(
                    f"Invalid '{role}' in {profile_label}: expected an object with 'node_id' and 'model_path' "
                    f"(e.g. {{\"node_id\": \"12\", \"model_path\": \"ZImageBase/model.safetensors\"}}), got string {raw_cfg!r}."
                )
            if isinstance(raw_cfg, dict):
                if "node_id" in raw_cfg:
                    return [dict(raw_cfg)]
                expanded: List[Dict[str, Any]] = []
                for k, v in raw_cfg.items():
                    nid = str(k or "").strip()
                    if not nid:
                        continue
                    if isinstance(v, str):
                        expanded.append({"node_id": nid, "model_path": v})
                    elif isinstance(v, dict):
                        item = dict(v)
                        item.setdefault("node_id", nid)
                        expanded.append(item)
                    else:
                        raise ValueError(
                            f"Invalid '{role}[{nid!r}]' in {profile_label}: value must be a path string or config object."
                        )
                if expanded:
                    return expanded
                raise ValueError(
                    f"Invalid '{role}' in {profile_label}: missing 'node_id' and weight path."
                )
            if isinstance(raw_cfg, list):
                out: List[Dict[str, Any]] = []
                for idx, elem in enumerate(raw_cfg):
                    if not isinstance(elem, dict):
                        raise ValueError(
                            f"Invalid '{role}[{idx}]' in {profile_label}: expected an object with 'node_id' and 'model_path'."
                        )
                    out.append(dict(elem))
                return out
            raise ValueError(
                f"Invalid '{role}' in {profile_label}: expected an object or list of objects, got {type(raw_cfg).__name__}."
            )

        role_sources: List[Tuple[str, Any]] = [
            (role, profile.get(role)) for role in self._LOADER_ROLE_KEYS
        ]
        if profile.get("model_loaders"):
            role_sources.append(("model_loaders", profile.get("model_loaders")))

        for role, raw_cfg in role_sources:
            for item in _expand_role_entries(role, raw_cfg):
                eff_role = str(item.get("role") or role).strip()
                node_id = str(item.get("node_id") or "").strip()
                if not node_id:
                    raise ValueError(
                        f"Missing 'node_id' in {profile_label}['{role}']: every loader override must specify the ComfyUI node ID string (e.g. \"12\")."
                    )

                explicit_input_key = str(item.get("input_key") or "").strip()
                explicit_inputs: Dict[str, Any] = {}
                if isinstance(item.get("inputs"), dict):
                    for ik, iv in item["inputs"].items():
                        ik_clean = str(ik or "").strip()
                        if ik_clean and iv is not None and str(iv).strip() != "":
                            explicit_inputs[ik_clean] = iv

                multi_paths: List[str] = []
                if "paths" in item and item["paths"] is not None:
                    if not isinstance(item["paths"], list) or not any(
                        str(p or "").strip() for p in item["paths"]
                    ):
                        raise ValueError(
                            f"Invalid 'paths' in {profile_label}['{role}'] (Node #{node_id}): expected a non-empty list of model weight paths."
                        )
                    multi_paths = [str(p or "").strip() for p in item["paths"]]

                for ck in self._LOADER_MULTI_CLIP_KEYS:
                    if ck in item and item[ck] is not None and str(item[ck]).strip():
                        explicit_inputs[ck] = str(item[ck]).strip()

                single_path = ""
                for alias in self._LOADER_PATH_ALIAS_KEYS:
                    val = item.get(alias)
                    if isinstance(val, str) and val.strip():
                        single_path = val.strip()
                        if (
                            not explicit_input_key
                            and alias in ("unet_name", "ckpt_name", "clip_name", "vae_name")
                        ):
                            explicit_input_key = alias
                        break

                if not single_path and not multi_paths and not explicit_inputs:
                    raise ValueError(
                        f"Missing model weight path in {profile_label}['{role}'] (Node #{node_id}): "
                        f"specify 'model_path' (or 'paths' / 'inputs')."
                    )

                specs.append(
                    {
                        "role": eff_role,
                        "config_key": role,
                        "node_id": node_id,
                        "input_key": explicit_input_key,
                        "single_path": single_path,
                        "multi_paths": multi_paths,
                        "explicit_inputs": explicit_inputs,
                    }
                )
        return specs

    def _get_comfy_object_info(
        self, class_type: str, cache: Dict[str, Any]
    ) -> Dict[str, Any]:
        if class_type in cache:
            return cache[class_type]
        quoted = urllib.parse.quote(class_type, safe="")
        info = self._http_get_json(
            f"{self.valves.COMFYUI_URL}/object_info/{quoted}", timeout=10
        )
        node_info = info.get(class_type) if isinstance(info, dict) else {}
        if not isinstance(node_info, dict):
            node_info = {}
        cache[class_type] = node_info
        return node_info

    @staticmethod
    def _extract_input_combo_options(
        node_info: Dict[str, Any], input_key: str
    ) -> Optional[List[str]]:
        input_block = node_info.get("input")
        if not isinstance(input_block, dict):
            return None
        for section in ("required", "optional"):
            sec_map = input_block.get(section)
            if isinstance(sec_map, dict) and input_key in sec_map:
                spec = sec_map[input_key]
                if (
                    isinstance(spec, list)
                    and spec
                    and isinstance(spec[0], list)
                ):
                    return [str(x) for x in spec[0]]
                return None
        return None

    def _match_or_diagnose_loader_path(
        self,
        raw_path: str,
        valid_options: List[str],
        wf_name: str,
        config_key: str,
        node_id: str,
        class_type: str,
        input_key: str,
    ) -> str:
        cleaned = raw_path.strip()
        cand_norm = cleaned.replace("\\", "/")
        while cand_norm.startswith("./"):
            cand_norm = cand_norm[2:]
        cand_stripped = cand_norm.lstrip("/")

        exact_slash_map: Dict[str, str] = {}
        lower_norm_map: Dict[str, str] = {}
        for opt in valid_options:
            opt_norm = opt.replace("\\", "/").lstrip("/")
            exact_slash_map[opt_norm] = opt
            lower_norm_map[opt_norm.lower()] = opt

        if cand_stripped in exact_slash_map:
            return exact_slash_map[cand_stripped]
        if cand_stripped.lower() in lower_norm_map:
            return lower_norm_map[cand_stripped.lower()]

        hints: List[str] = []
        if re.match(r"^[a-zA-Z]:[\\/]|^/", cleaned) or cand_stripped.lower().startswith(
            self._PATH_PREFIX_HINTS
        ):
            hints.append(
                "ComfyUI requires a path relative to its model subfolder (for example 'ZImageBase/model.safetensors'), "
                "NOT an absolute filesystem path or a 'ComfyUI/models/<subfolder>/' prefix."
            )

        target_name = Path(cand_stripped).name.lower()
        target_stem = Path(cand_stripped).stem.lower()
        same_name_matches = [
            opt
            for opt in valid_options
            if Path(opt.replace("\\", "/")).name.lower() == target_name
        ]
        if not same_name_matches and target_stem:
            same_name_matches = [
                opt
                for opt in valid_options
                if Path(opt.replace("\\", "/")).stem.lower() == target_stem
            ]
        if same_name_matches:
            formatted = ", ".join(repr(m.replace("\\", "/")) for m in same_name_matches[:5])
            hints.append(f"Did you mean (exact valid path(s) in ComfyUI): {formatted}?")

        fuzzy_keys = difflib.get_close_matches(
            cand_stripped.lower(), list(lower_norm_map.keys()), n=5, cutoff=0.45
        )
        fuzzy_matches = [
            lower_norm_map[k]
            for k in fuzzy_keys
            if lower_norm_map[k] not in same_name_matches
        ]
        if fuzzy_matches:
            formatted = ", ".join(repr(m.replace("\\", "/")) for m in fuzzy_matches[:5])
            hints.append(f"Closest valid paths in ComfyUI: {formatted}.")

        if not valid_options:
            hints.append(
                f"ComfyUI reported 0 files available for {class_type}.{input_key}. "
                "Check that the weight file is placed in ComfyUI's corresponding models folder and refresh/restart ComfyUI."
            )
        elif not same_name_matches and not fuzzy_matches:
            sample = ", ".join(repr(m.replace("\\", "/")) for m in valid_options[:5])
            hints.append(
                f"ComfyUI lists {len(valid_options)} available option(s); sample valid paths: {sample}."
            )

        hints_text = " ".join(hints)
        raise ValueError(
            f"Invalid model weight path in WORKFLOW_PROFILES[{wf_name!r}][{config_key!r}] "
            f"for Node #{node_id} ({class_type}), field '{input_key}': {raw_path!r} was not found in ComfyUI. "
            f"{hints_text} Update the path in Open WebUI Tool Valves (WORKFLOW_PROFILES) and retry."
        )

    def _apply_model_loader_overrides(
        self,
        workflow: Dict[str, Any],
        profile: Dict[str, Any],
        wf_name: str,
        validate_with_comfyui: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Apply `load_model`, `load_clip`, and `load_vae` path overrides onto the ComfyUI workflow graph,
        validating node IDs, input keys, and ComfyUI model path availability.
        """
        specs = self._parse_model_loader_overrides(profile, wf_name=wf_name)
        if not specs:
            return []

        object_info_cache: Dict[str, Any] = {}
        applied_records: List[Dict[str, Any]] = []

        for spec in specs:
            role = spec["role"]
            config_key = spec["config_key"]
            node_id = spec["node_id"]
            node = workflow.get(node_id)
            if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
                avail_loaders = self._describe_workflow_loaders(workflow)
                avail_hint = (
                    f" Loader nodes found in this workflow: {'; '.join(avail_loaders)}."
                    if avail_loaders
                    else " No standard loader nodes were detected in this workflow."
                )
                raise ValueError(
                    f"Configured Node #{node_id} for '{config_key}' in WORKFLOW_PROFILES[{wf_name!r}] "
                    f"does not exist in workflow JSON.{avail_hint}"
                )

            class_type = str(node.get("class_type") or "").strip()
            inputs = node["inputs"]
            updates: Dict[str, Any] = {}

            if spec["explicit_inputs"]:
                for k, v in spec["explicit_inputs"].items():
                    if k not in inputs:
                        raise ValueError(
                            f"Input field '{k}' in WORKFLOW_PROFILES[{wf_name!r}]['{config_key}'] "
                            f"does not exist on Node #{node_id} ({class_type}). Available inputs: {list(inputs.keys())}."
                        )
                    updates[k] = v

            if spec["multi_paths"]:
                clip_keys = [k for k in self._LOADER_MULTI_CLIP_KEYS if k in inputs]
                if not clip_keys and "clip_name" in inputs:
                    clip_keys = ["clip_name"]
                if len(spec["multi_paths"]) > len(clip_keys):
                    raise ValueError(
                        f"WORKFLOW_PROFILES[{wf_name!r}]['{config_key}'] provided {len(spec['multi_paths'])} paths "
                        f"for Node #{node_id} ({class_type}), but that node only exposes {clip_keys or list(inputs.keys())}."
                    )
                for idx, p_val in enumerate(spec["multi_paths"]):
                    if p_val:
                        updates[clip_keys[idx]] = p_val

            if spec["single_path"]:
                target_key = spec["input_key"]
                if target_key:
                    if target_key not in inputs:
                        raise ValueError(
                            f"Input field '{target_key}' in WORKFLOW_PROFILES[{wf_name!r}]['{config_key}'] "
                            f"does not exist on Node #{node_id} ({class_type}). Available inputs: {list(inputs.keys())}."
                        )
                else:
                    candidates = self._LOADER_DEFAULT_INPUT_KEYS.get(
                        role,
                        ("unet_name", "ckpt_name", "clip_name", "clip_name1", "vae_name", "model_name"),
                    )
                    target_key = next((c for c in candidates if c in inputs), "")
                    if not target_key:
                        raise ValueError(
                            f"Could not infer which input field holds the model path on Node #{node_id} ({class_type}) "
                            f"for WORKFLOW_PROFILES[{wf_name!r}]['{config_key}']. "
                            f"Available inputs: {list(inputs.keys())}. Set 'input_key' explicitly."
                        )
                updates[target_key] = spec["single_path"]

            node_info: Dict[str, Any] = {}
            if validate_with_comfyui and class_type:
                try:
                    node_info = self._get_comfy_object_info(class_type, object_info_cache)
                except Exception as e:
                    raise ValueError(
                        f"Could not query ComfyUI (/object_info/{class_type}) to validate '{config_key}' "
                        f"on Node #{node_id} in workflow [{wf_name}]: {e}"
                    ) from e

            final_applied: Dict[str, Any] = {}
            for inp_key, raw_val in updates.items():
                val_str = str(raw_val).strip() if isinstance(raw_val, str) else raw_val
                if validate_with_comfyui and node_info and isinstance(val_str, str):
                    valid_opts = self._extract_input_combo_options(node_info, inp_key)
                    if valid_opts is not None:
                        if (
                            inp_key.endswith("_name")
                            or inp_key.startswith("clip_name")
                            or inp_key in ("diffusion_model", "text_encoder", "model")
                        ):
                            val_str = self._match_or_diagnose_loader_path(
                                raw_path=val_str,
                                valid_options=valid_opts,
                                wf_name=wf_name,
                                config_key=config_key,
                                node_id=node_id,
                                class_type=class_type,
                                input_key=inp_key,
                            )
                        elif val_str not in valid_opts:
                            raise ValueError(
                                f"Invalid option {val_str!r} for '{inp_key}' on Node #{node_id} ({class_type}) "
                                f"in WORKFLOW_PROFILES[{wf_name!r}]['{config_key}']. Valid options: {valid_opts}."
                            )
                inputs[inp_key] = val_str
                final_applied[inp_key] = val_str

            applied_records.append(
                {
                    "role": role,
                    "config_key": config_key,
                    "node_id": node_id,
                    "class_type": class_type,
                    "applied": final_applied,
                }
            )

        return applied_records

    def _format_comfyui_execution_error(
        self,
        record: Dict[str, Any],
        wf_name: str,
        applied_loaders: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Turn ComfyUI /history execution_error status payloads into clear, actionable diagnostics."""
        status = record.get("status") if isinstance(record.get("status"), dict) else {}
        messages = status.get("messages") if isinstance(status.get("messages"), list) else []
        loader_by_node = {
            str(item.get("node_id")): item for item in (applied_loaders or []) if item.get("node_id")
        }

        for msg_item in messages:
            if (
                isinstance(msg_item, list)
                and len(msg_item) >= 2
                and msg_item[0] == "execution_error"
                and isinstance(msg_item[1], dict)
            ):
                err = msg_item[1]
                nid = str(err.get("node_id") or "").strip()
                ntype = str(err.get("node_type") or "").strip()
                exc_type = str(err.get("exception_type") or "").strip()
                exc_msg = str(err.get("exception_message") or "").strip()
                if len(exc_msg) > 600:
                    exc_msg = exc_msg[:597] + "..."
                cur_inputs = err.get("current_inputs") if isinstance(err.get("current_inputs"), dict) else {}

                input_parts = []
                for k in (
                    "unet_name",
                    "ckpt_name",
                    "clip_name",
                    "clip_name1",
                    "clip_name2",
                    "clip_name3",
                    "clip_name4",
                    "vae_name",
                    "lora_name",
                    "type",
                    "weight_dtype",
                ):
                    if k in cur_inputs:
                        input_parts.append(f"{k}={cur_inputs[k]!r}")

                loader_hint = ""
                if nid in loader_by_node:
                    cfg_key = loader_by_node[nid].get("config_key", "load_model")
                    loader_hint = f" (configured via WORKFLOW_PROFILES[{wf_name!r}][{cfg_key!r}])"

                advice = ""
                low_msg = f"{exc_type} {exc_msg}".lower()
                if "filenotfound" in low_msg or "no such file" in low_msg:
                    advice = " Check that the weight file exists at that relative path in ComfyUI and has no typo."
                elif "safetensor" in low_msg or "gguf" in low_msg or "invalid header" in low_msg:
                    advice = " The weight file may be corrupted, incomplete, or mismatched with this loader node type (e.g. GGUF vs safetensors)."
                elif "shape" in low_msg or "size mismatch" in low_msg or "mat1 and mat2" in low_msg or "clip" in low_msg:
                    advice = " The selected model/CLIP/VAE weights may be incompatible with each other or with this workflow's loader settings (e.g. CLIP `type` or base architecture)."
                elif "out of memory" in low_msg or "oom" in low_msg:
                    advice = " GPU ran out of VRAM; try freeing ComfyUI memory, using a quantized weight (e.g. fp8/GGUF), or lowering resolution."

                inputs_text = f", inputs: {', '.join(input_parts)}" if input_parts else ""
                return (
                    f"ComfyUI execution failed in workflow [{wf_name}] at Node #{nid} ({ntype}){loader_hint}: "
                    f"[{exc_type}] {exc_msg}{inputs_text}.{advice}"
                )

        return f"ComfyUI workflow [{wf_name}] execution failed: {status}"

    @staticmethod
    def _norm_base_name(name: str) -> str:
        normalized = re.sub(r"[\s\-_]+", "", str(name or "").strip().lower())
        if normalized in {"sdxl", "sdxl1.0"}:
            return "sdxl"
        return normalized

    @staticmethod
    def _extract_range_bounds(text: str) -> Optional[Tuple[float, float]]:
        """Parse two numeric range bounds from strings like '0.6-1.0', '-2.0 to 2.0', or '-1.5~1.5'."""
        m = re.search(
            r"(-?\d+(?:\.\d+)?)\s*(?:to|~|–|—|至|到|-|,)\s*(-?\d+(?:\.\d+)?)",
            text,
            flags=re.IGNORECASE,
        )
        if not m:
            return None
        return float(m.group(1)), float(m.group(2))

    @classmethod
    def _parse_recommended_weight(cls, raw_weight: Any, default: float = 0.75) -> float:
        """Parse '0.8' or range strings like '0.7-0.9' into a safe float strength."""
        if isinstance(raw_weight, (int, float)):
            return float(raw_weight)
        text = str(raw_weight or "").strip()
        if not text:
            return default
        bounds = cls._extract_range_bounds(text)
        if bounds is not None:
            avg = round((bounds[0] + bounds[1]) / 2.0, 2)
            # Avoid silently turning a symmetric slider range (e.g. '-2.0 to 2.0') into 0.0.
            return default if avg == 0.0 and bounds[0] != bounds[1] else avg
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]
        return nums[0] if nums else default

    @classmethod
    def _format_weight_range(cls, raw_range: Any) -> str:
        """Format a strength_range value into a concise string if it has two distinct bounds."""
        if raw_range is None:
            return ""
        if isinstance(raw_range, (list, tuple)) and len(raw_range) >= 2:
            try:
                lo, hi = float(raw_range[0]), float(raw_range[1])
                if lo != hi:
                    return f"{lo:g} to {hi:g}"
            except (TypeError, ValueError):
                return ""
            return ""
        if isinstance(raw_range, dict):
            lo_v = raw_range.get("min")
            hi_v = raw_range.get("max")
            if lo_v is not None and hi_v is not None:
                try:
                    lo, hi = float(lo_v), float(hi_v)
                    if lo != hi:
                        return f"{lo:g} to {hi:g}"
                except (TypeError, ValueError):
                    return ""
            return ""
        text = str(raw_range).strip()
        if not text:
            return ""
        bounds = cls._extract_range_bounds(text)
        if bounds is not None and bounds[0] != bounds[1]:
            return text
        return ""

    def _resolve_catalog_file(self) -> Optional[Path]:
        candidates: List[Path] = []
        explicit_cat = (self.valves.LORA_CATALOG_PATH or "").strip()
        if explicit_cat:
            candidates.append(Path(explicit_cat))
        lora_dir_str = (self.valves.LORA_DIR or "").strip()
        if lora_dir_str:
            lora_root = Path(lora_dir_str)
            candidates.append(lora_root / ".pairing_catalog.json")
            candidates.append(lora_root / "pairing_catalog.json")
        candidates.extend(
            [
                Path("/app/backend/data/loras/.pairing_catalog.json"),
                Path("/comfyui/models/loras/.pairing_catalog.json"),
            ]
        )
        for p in candidates:
            try:
                if p.is_file():
                    return p
            except Exception:
                continue
        return None

    def _resolve_categories_file(
        self, catalog_file: Optional[Path] = None
    ) -> Optional[Path]:
        candidates: List[Path] = []
        resolved_catalog = (
            catalog_file if catalog_file is not None else self._resolve_catalog_file()
        )
        if resolved_catalog is not None:
            candidates.append(resolved_catalog.parent / ".categories.json")
        lora_dir_str = (self.valves.LORA_DIR or "").strip()
        if lora_dir_str:
            candidates.append(Path(lora_dir_str) / ".categories.json")
        candidates.extend(
            [
                Path("/app/backend/data/loras/.categories.json"),
                Path("/comfyui/models/loras/.categories.json"),
            ]
        )
        for p in candidates:
            try:
                if p.is_file():
                    return p
            except Exception:
                continue
        return None

    def _load_categories_metadata(
        self, catalog_file: Optional[Path] = None
    ) -> Dict[str, str]:
        """Load category descriptions from .categories.json, returning {} on missing or invalid files."""
        cat_meta_file = self._resolve_categories_file(catalog_file)
        if not cat_meta_file:
            return {}
        try:
            raw = json.loads(cat_meta_file.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        raw_cats = raw.get("categories")
        if not isinstance(raw_cats, dict):
            return {}
        descriptions: Dict[str, str] = {}
        for k, v in raw_cats.items():
            key = str(k or "").strip()
            if not key:
                continue
            if isinstance(v, str):
                desc = v.strip()
            elif isinstance(v, dict):
                desc = str(
                    v.get("zh")
                    or v.get("en")
                    or v.get("description")
                    or v.get("desc")
                    or next(
                        (
                            item
                            for item in v.values()
                            if isinstance(item, str) and item.strip()
                        ),
                        "",
                    )
                ).strip()
            else:
                desc = str(v or "").strip()
            if desc:
                descriptions[key] = desc
        return descriptions

    def _load_pairing_catalog(self) -> Dict[str, Dict[str, Any]]:
        """
        Load pairing_catalog.json and return a lookup map keyed by normalized
        lowercase POSIX relative path.
        """
        cat_file = self._resolve_catalog_file()
        if not cat_file:
            return {}
        try:
            raw = json.loads(cat_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return {}
            normalized: Dict[str, Dict[str, Any]] = {}
            for rel_path, entry in raw.items():
                if not isinstance(entry, dict) or not isinstance(entry.get("card"), dict):
                    continue
                clean_rel = str(entry.get("rel_path") or rel_path).replace("\\", "/")
                nk = clean_rel.lower()
                item = dict(entry)
                item["rel_path"] = clean_rel
                normalized[nk] = item
            return normalized
        except Exception:
            return {}

    def _resolve_route_for_lora(
        self,
        norm_key: str,
        route_map: Dict[str, Dict[str, str]],
        card: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, str]]:
        """
        Resolve which workflow LoRA node should load a given LoRA.
        Match the longest relative-path folder prefix first, then indexed base_model,
        and finally the wildcard route.
        """
        if not route_map:
            return None

        # 1. Longest relative-path directory prefix match.
        lora_path = str(norm_key or "").replace("\\", "/").strip("/").lower()
        while lora_path.startswith("./"):
            lora_path = lora_path[2:]

        prefix_matches = []
        for route_key, route_cfg in route_map.items():
            prefix = str(route_key or "").replace("\\", "/").strip("/").lower()
            if prefix and prefix != "*" and lora_path.startswith(f"{prefix}/"):
                prefix_matches.append((len(prefix), route_cfg))
        if prefix_matches:
            return max(prefix_matches, key=lambda match: match[0])[1]

        # 2. Match distilled base_model against route_map keys
        card_base = str((card or {}).get("base_model") or "").strip()
        if card_base and card_base.lower() != "unknown":
            card_base_lower = card_base.lower()
            if card_base_lower in route_map:
                return route_map[card_base_lower]
            card_base_compact = self._norm_base_name(card_base)
            for r_key, r_cfg in route_map.items():
                if self._norm_base_name(r_key) == card_base_compact:
                    return r_cfg

        # 3. Wildcard catch-all.
        return route_map.get("*")

    # -------------------------------------------------------------------------
    # Workflow profile & node inspection helpers
    # -------------------------------------------------------------------------

    _INI_SIMPLE_KEY_ALIASES = {
        "desc": "desc",
        "description": "desc",
        "workflow_path": "workflow_path",
        "workflow": "workflow_path",
        "positive_node_id_and_key": "positive_node_id",
        "positive_node_id": "positive_node_id",
        "positive_node": "positive_node_id",
        "positive": "positive_node_id",
        "positive_input_key": "positive_input_key",
        "positive_key": "positive_input_key",
        "negative_node_id_and_key": "negative_node_id",
        "negative_node_id": "negative_node_id",
        "negative_node": "negative_node_id",
        "negative": "negative_node_id",
        "negative_input_key": "negative_input_key",
        "negative_key": "negative_input_key",
        "latent_node_id": "latent_node_id",
        "latent_node": "latent_node_id",
        "latent": "latent_node_id",
        "load_image_node_id": "load_image_node_id",
        "load_image_node": "load_image_node_id",
        "load_image": "load_image_node_id",
        "reference_node_id": "load_image_node_id",
        "output_node_whitelist": "output_node_whitelist",
        "output_node_ids": "output_node_whitelist",
        "output_node_id": "output_node_whitelist",
        "output": "output_node_whitelist",
    }
    _INI_KSAMPLER_KEYS = {"ksampler_nodes", "ksampler", "ksamplers", "sampler", "samplers"}
    _INI_LORA_KEYS = {"lora_node_map", "lora", "loras", "lora_map"}
    _INI_FIXED_LORA_KEYS = {"fixed_lora", "fixed_loras", "pinned_lora", "pinned_loras"}
    _INI_LOADER_KEY_ALIASES = {
        "load_model": "load_model",
        "model_loader": "load_model",
        "load_clip": "load_clip",
        "clip_loader": "load_clip",
        "load_vae": "load_vae",
        "vae_loader": "load_vae",
    }
    _INI_SWITCH_KEYS = {"switch", "switches", "switch_nodes"}

    _SAMPLER_PARAM_ALIASES = {
        "step": "steps",
        "steps": "steps",
        "cfg": "cfg",
        "cfg_scale": "cfg",
        "denoise": "denoise",
        "sampler": "sampler_name",
        "sampler_name": "sampler_name",
        "scheduler": "scheduler",
    }

    @classmethod
    def _split_top_level_commas(cls, raw_val: str) -> List[str]:
        """Split a string on commas that are outside parentheses."""
        parts: List[str] = []
        buf: List[str] = []
        depth = 0
        for ch in raw_val:
            if ch == "(":
                depth += 1
                buf.append(ch)
            elif ch == ")":
                if depth > 0:
                    depth -= 1
                buf.append(ch)
            elif ch == "," and depth == 0:
                item = "".join(buf).strip()
                if item:
                    parts.append(item)
                buf = []
            else:
                buf.append(ch)
        tail = "".join(buf).strip()
        if tail:
            parts.append(tail)
        return parts

    @classmethod
    def _normalize_sampler_params(
        cls, raw_params: Dict[str, Any], context: str = "ksampler"
    ) -> Dict[str, Any]:
        """Validate and normalize sampler parameter keys/types for a workflow profile stage."""
        normalized: Dict[str, Any] = {}
        for raw_k, raw_v in raw_params.items():
            if raw_v is None:
                continue
            key_norm = str(raw_k).strip().lower()
            if key_norm not in cls._SAMPLER_PARAM_ALIASES:
                raise ValueError(
                    f"Invalid sampler parameter '{raw_k}' in {context}. "
                    "Supported keys: steps, cfg, denoise, sampler_name, scheduler."
                )
            canon = cls._SAMPLER_PARAM_ALIASES[key_norm]
            text_v = cls._strip_wrapping_quotes(str(raw_v)).strip()
            if not text_v:
                continue
            if canon == "steps":
                try:
                    normalized[canon] = int(float(text_v))
                except ValueError as e:
                    raise ValueError(
                        f"Invalid 'steps' value '{raw_v}' in {context}: expected integer."
                    ) from e
            elif canon in ("cfg", "denoise"):
                try:
                    val_f = float(text_v)
                except ValueError as e:
                    raise ValueError(
                        f"Invalid '{canon}' value '{raw_v}' in {context}: expected number."
                    ) from e
                if not math.isfinite(val_f):
                    raise ValueError(
                        f"Invalid '{canon}' value '{raw_v}' in {context}: must be finite."
                    )
                normalized[canon] = val_f
            else:
                normalized[canon] = text_v
        return normalized

    @classmethod
    def _extract_stage_sampler_params(
        cls, stage_cfg: Any, context: str = "ksampler"
    ) -> Dict[str, Any]:
        """Extract normalized default sampler parameters from a profile ksampler_nodes entry."""
        if not isinstance(stage_cfg, dict):
            return {}
        raw_params: Dict[str, Any] = {}
        nested = stage_cfg.get("params")
        if isinstance(nested, dict):
            raw_params.update(nested)
        elif nested is not None and nested != "":
            raise ValueError(
                f"Invalid 'params' in {context}: expected an object/dict."
            )
        for k, v in stage_cfg.items():
            if str(k).strip().lower() in cls._SAMPLER_PARAM_ALIASES:
                raw_params[k] = v
        if not raw_params:
            return {}
        return cls._normalize_sampler_params(raw_params, context=context)

    @classmethod
    def _parse_ini_ksampler_entries(
        cls, raw_val: str, section_name: str, raw_key: str
    ) -> Dict[str, Dict[str, Any]]:
        entries: Dict[str, Dict[str, Any]] = {}
        for item in cls._split_top_level_commas(raw_val):
            main_part, _, desc = item.partition("|")
            main_part = main_part.strip()
            desc = desc.strip()

            params_raw = ""
            m_params = re.search(r"\(([^)]*)\)\s*$", main_part)
            if m_params:
                params_raw = m_params.group(1).strip()
                main_part = main_part[: m_params.start()].strip()

            if ":" in main_part:
                stage, _, node_id = main_part.rpartition(":")
                stage = stage.strip() or "base"
                node_id = node_id.strip()
                if not node_id:
                    continue
            else:
                stage = "base"
                node_id = main_part
                if not node_id:
                    continue

            node_cfg: Dict[str, Any] = {"node_id": node_id}
            if desc:
                node_cfg["desc"] = desc
            if params_raw:
                kv_dict: Dict[str, Any] = {}
                for pair in re.split(r"[,;]", params_raw):
                    tok = pair.strip()
                    if not tok:
                        continue
                    if "=" not in tok:
                        raise ValueError(
                            f"Invalid sampler parameter entry '{tok}' in WORKFLOW_PROFILES[{section_name}].{raw_key}: "
                            "expected 'key=value' (e.g. steps=25, cfg=4.0, denoise=1.0, sampler_name=euler, scheduler=simple)."
                        )
                    pk, _, pv = tok.partition("=")
                    kv_dict[pk.strip()] = pv.strip()
                parsed_params = cls._normalize_sampler_params(
                    kv_dict,
                    context=f"WORKFLOW_PROFILES[{section_name}].{raw_key}[{stage}]",
                )
                if parsed_params:
                    node_cfg["params"] = parsed_params
            entries[stage] = node_cfg
        return entries

    @staticmethod
    def _parse_ini_lora_entries(
        raw_val: str, section_name: str, raw_key: str
    ) -> Dict[str, Dict[str, str]]:
        entries: Dict[str, Dict[str, str]] = {}
        for chunk in raw_val.split(","):
            item = chunk.strip()
            if not item:
                continue
            main_part, _, desc = item.partition("|")
            main_part = main_part.strip()
            desc = desc.strip()
            if ":" not in main_part:
                raise ValueError(
                    f"Invalid '{raw_key}' entry {item!r} in WORKFLOW_PROFILES[{section_name}]: "
                    "missing routing key. Use '<folder_or_base_model>:<node_id>' "
                    "(for example 'Flux/:10' or 'SDXL:10') so the model does not pick the wrong LoRA folder. "
                    "Use '*:<node_id>' only if every LoRA in LORA_DIR shares the same base model."
                )
            route_key, _, node_id = main_part.rpartition(":")
            route_key = route_key.strip()
            node_id = node_id.strip()
            if not route_key:
                raise ValueError(
                    f"Invalid '{raw_key}' entry {item!r} in WORKFLOW_PROFILES[{section_name}]: "
                    "routing key before ':' is empty. Specify a folder prefix (e.g. 'Flux/'), "
                    "an indexed base_model name (e.g. 'SDXL'), or '*'."
                )
            if not node_id:
                continue
            node_cfg: Dict[str, str] = {"node_id": node_id}
            if desc:
                node_cfg["desc"] = desc
            entries[route_key] = node_cfg
        return entries

    @classmethod
    def _parse_ini_fixed_lora_entries(
        cls, raw_val: str, section_name: str, raw_key: str
    ) -> Dict[str, Any]:
        """Parse one INI 'fixed_lora = <node_id>:<relative_path>[:<strength>] | optional desc' line."""
        main_part, _, desc = raw_val.partition("|")
        main_part = main_part.strip()
        desc = desc.strip()
        if not main_part:
            return {}
        if ":" not in main_part:
            raise ValueError(
                f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                "expected '<node_id>:<relative_path>[:<strength>] | optional desc'."
            )
        node_id, _, rest = main_part.partition(":")
        node_id = cls._strip_wrapping_quotes(node_id)
        rest = rest.strip()
        if not node_id:
            raise ValueError(
                f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                "missing node ID before ':'."
            )
        if not rest:
            raise ValueError(
                f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                "missing LoRA relative path after ':'."
            )
        strength: Optional[float] = None
        if ":" in rest:
            path_part, _, raw_strength = rest.rpartition(":")
            path_part = cls._strip_wrapping_quotes(path_part)
            raw_strength = cls._strip_wrapping_quotes(raw_strength)
            if not path_part:
                raise ValueError(
                    f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                    "missing LoRA relative path."
                )
            if raw_strength != "":
                try:
                    parsed_str = float(raw_strength)
                except (TypeError, ValueError) as e:
                    raise ValueError(
                        f"Invalid strength {raw_strength!r} in '{raw_key}' for WORKFLOW_PROFILES[{section_name}]: "
                        "expected a finite number (e.g. '0.8')."
                    ) from e
                if not math.isfinite(parsed_str):
                    raise ValueError(
                        f"Invalid strength {raw_strength!r} in '{raw_key}' for WORKFLOW_PROFILES[{section_name}]: "
                        "value must be finite."
                    )
                strength = parsed_str
        else:
            path_part = cls._strip_wrapping_quotes(rest)
        if not path_part:
            raise ValueError(
                f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                "missing LoRA relative path."
            )
        entry: Dict[str, Any] = {
            "node_id": node_id,
            "lora_name": path_part,
        }
        if strength is not None:
            entry["strength"] = strength
        if desc:
            entry["desc"] = desc
        return entry

    @classmethod
    def _parse_fixed_loras(
        cls, raw_fixed: Any, wf_name: str = ""
    ) -> List[Dict[str, Any]]:
        """Normalize optional fixed_loras entries from either INI or legacy JSON profile schema."""
        if not raw_fixed:
            return []
        if isinstance(raw_fixed, str):
            text = raw_fixed.strip()
            if not text:
                return []
            try:
                raw_fixed = json.loads(text)
            except json.JSONDecodeError as e:
                raise ValueError(
                    f"Invalid fixed_loras configuration in workflow [{wf_name}]: {e}"
                )
        items: List[Any]
        if isinstance(raw_fixed, dict):
            items = [raw_fixed]
        elif isinstance(raw_fixed, list):
            items = raw_fixed
        else:
            raise ValueError(
                f"Invalid fixed_loras configuration in workflow [{wf_name}]: expected a list or object."
            )
        ctx_prefix = f"workflow [{wf_name}]" if wf_name else "workflow profile"
        normalized: List[Dict[str, Any]] = []
        seen_keys = set()
        for idx, raw_item in enumerate(items, start=1):
            if not isinstance(raw_item, dict):
                raise ValueError(
                    f"fixed_loras entry #{idx} in {ctx_prefix} must be a mapping with 'node_id' and 'lora_name'."
                )
            node_id = str(raw_item.get("node_id") or "").strip()
            lora_name = str(
                raw_item.get("lora_name")
                or raw_item.get("lora")
                or raw_item.get("path")
                or raw_item.get("model_path")
                or ""
            ).strip()
            if not node_id or not lora_name:
                raise ValueError(
                    f"fixed_loras entry #{idx} in {ctx_prefix} requires both 'node_id' and 'lora_name'."
                )
            strength: Optional[float] = None
            raw_strength = raw_item.get("strength")
            if raw_strength is not None and str(raw_strength).strip() != "":
                try:
                    parsed_str = float(raw_strength)
                except (TypeError, ValueError) as e:
                    raise ValueError(
                        f"Invalid strength {raw_strength!r} in {ctx_prefix} fixed_loras entry '{lora_name}'."
                    ) from e
                if not math.isfinite(parsed_str):
                    raise ValueError(
                        f"Invalid strength {raw_strength!r} in {ctx_prefix} fixed_loras entry '{lora_name}': must be finite."
                    )
                strength = parsed_str
            norm_key = lora_name.replace("\\", "/").lower()
            dedup_key = (node_id, norm_key)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            desc = str(raw_item.get("desc") or raw_item.get("description") or "").strip()
            normalized.append(
                {
                    "node_id": node_id,
                    "lora_name": lora_name,
                    "norm_key": norm_key,
                    "strength": strength,
                    "desc": desc,
                }
            )
        return normalized

    @staticmethod
    def _strip_wrapping_quotes(value: str) -> str:
        """Strip one matching pair of surrounding single or double quotes if present."""
        text = str(value or "").strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
            return text[1:-1].strip()
        return text

    @classmethod
    def _resolve_prompt_node_targets(
        cls,
        node_cfg: str,
        key_cfg: Optional[str],
        default_key: str = "text",
        label: str = "positive",
        wf_name: str = "",
        workflow: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[str, str]]:
        """
        Parse positive/negative node IDs and input key(s) into (node_id, input_key) pairs.
        Supports:
          - Single shared key: nodes='6, 7', keys='text' -> [('6','text'), ('7','text')]
          - Positional 1-to-1 keys: nodes='6, 7', keys='text, prompt' -> [('6','text'), ('7','prompt')]
          - Inline per-node keys: '6:text, 7:prompt' (recommended) or legacy '6.text, 7.prompt'
          - Node IDs (e.g. ComfyUI subgraph IDs like '28:15') and input keys containing ':'
            (resolved unambiguously against `workflow` keys when provided, otherwise via rightmost ':').
        """
        raw_nodes = [x.strip() for x in str(node_cfg or "").split(",") if x.strip()]
        if not raw_nodes:
            return []
        keys = [
            cls._strip_wrapping_quotes(k)
            for k in str(key_cfg or "").split(",")
            if k.strip()
        ]
        if len(keys) > 1 and len(keys) != len(raw_nodes):
            raise ValueError(
                f"Workflow [{wf_name}] {label}_input_key has {len(keys)} entries ({keys}), "
                f"which does not match the {len(raw_nodes)} {label}_node_id entries ({raw_nodes}). "
                f"Provide one shared key, matching comma-separated keys, or inline '<node_id>:<input_key>'."
            )

        def _fallback_key(idx: int) -> str:
            if len(keys) == len(raw_nodes) and keys:
                return keys[idx]
            if len(keys) == 1:
                return keys[0]
            return default_key

        targets: List[Tuple[str, str]] = []
        wf_dict = workflow if isinstance(workflow, dict) else None
        for idx, raw_node in enumerate(raw_nodes):
            clean_full = cls._strip_wrapping_quotes(raw_node)

            # 1) If the entire token is a literal node ID in the workflow (e.g. subgraph '28:15'), keep it intact.
            if wf_dict is not None and clean_full in wf_dict:
                targets.append((clean_full, _fallback_key(idx)))
                continue

            # 2) When workflow is available, try exact (node_id, input_key) matches across all ':' then '.' splits
            #    from right to left so colons inside node IDs (e.g. '28:15:text') or keys (e.g. '28:15:a:b') work cleanly.
            matched_pair: Optional[Tuple[str, str]] = None
            if wf_dict is not None:
                for sep in (":", "."):
                    pos = raw_node.rfind(sep)
                    while pos != -1:
                        nid_cand = cls._strip_wrapping_quotes(raw_node[:pos])
                        ikey_cand = cls._strip_wrapping_quotes(raw_node[pos + 1 :])
                        if nid_cand in wf_dict:
                            node_inputs = (
                                wf_dict[nid_cand].get("inputs")
                                if isinstance(wf_dict[nid_cand], dict)
                                else None
                            )
                            if isinstance(node_inputs, dict) and ikey_cand in node_inputs:
                                matched_pair = (nid_cand, ikey_cand)
                                break
                        pos = raw_node.rfind(sep, 0, pos)
                    if matched_pair is not None:
                        break
                if matched_pair is None:
                    # Second pass: match a known node ID even if input_key is missing (for accurate missing-field error).
                    for sep in (":", "."):
                        pos = raw_node.rfind(sep)
                        while pos != -1:
                            nid_cand = cls._strip_wrapping_quotes(raw_node[:pos])
                            ikey_cand = cls._strip_wrapping_quotes(raw_node[pos + 1 :])
                            if nid_cand in wf_dict and ikey_cand:
                                matched_pair = (nid_cand, ikey_cand)
                                break
                            pos = raw_node.rfind(sep, 0, pos)
                        if matched_pair is not None:
                            break
            if matched_pair is not None:
                targets.append(matched_pair)
                continue

            # 3) Fallback parsing without a matching workflow node:
            #    Prefer '.' when it appears after the last ':' (so legacy '28:15.text' splits cleanly as ('28:15','text')).
            last_colon = raw_node.rfind(":")
            last_dot = raw_node.rfind(".")
            if last_colon != -1 and (last_dot == -1 or last_colon > last_dot):
                nid = cls._strip_wrapping_quotes(raw_node[:last_colon])
                ikey = cls._strip_wrapping_quotes(raw_node[last_colon + 1 :])
                if not nid or not ikey:
                    raise ValueError(
                        f"Invalid {label}_node_id entry {raw_node!r} in workflow [{wf_name}]: "
                        "expected '<node_id>' or '<node_id>:<input_key>' (legacy '<node_id>.<input_key>' also works)."
                    )
                targets.append((nid, ikey))
            elif last_dot != -1:
                nid = cls._strip_wrapping_quotes(raw_node[:last_dot])
                ikey = cls._strip_wrapping_quotes(raw_node[last_dot + 1 :])
                if not nid or not ikey:
                    raise ValueError(
                        f"Invalid {label}_node_id entry {raw_node!r} in workflow [{wf_name}]: "
                        "expected '<node_id>' or '<node_id>:<input_key>' (legacy '<node_id>.<input_key>' also works)."
                    )
                targets.append((nid, ikey))
            else:
                targets.append((clean_full, _fallback_key(idx)))
        return targets

    @classmethod
    def _parse_ini_loader_entries(
        cls, raw_val: str, section_name: str, raw_key: str
    ) -> List[Dict[str, Any]]:
        specs: List[Dict[str, Any]] = []
        for chunk in raw_val.split(","):
            item = chunk.strip()
            if not item:
                continue
            if ":" not in item:
                raise ValueError(
                    f"Invalid '{raw_key}' entry {item!r} in WORKFLOW_PROFILES[{section_name}]: "
                    "expected '<node_id>:<relative_path>' (or '<node_id>.<input_key>:<relative_path>')."
                )
            left, _, right = item.partition(":")
            left = left.strip()
            right = cls._strip_wrapping_quotes(right)
            if not left:
                raise ValueError(
                    f"Invalid '{raw_key}' entry {item!r} in WORKFLOW_PROFILES[{section_name}]: missing node ID before ':'."
                )
            if not right:
                continue
            if "." in left:
                node_id, input_key = left.split(".", 1)
                node_id = cls._strip_wrapping_quotes(node_id)
                input_key = cls._strip_wrapping_quotes(input_key)
            else:
                node_id = cls._strip_wrapping_quotes(left)
                input_key = ""
            if not node_id:
                raise ValueError(
                    f"Invalid '{raw_key}' entry {item!r} in WORKFLOW_PROFILES[{section_name}]: missing node ID."
                )
            spec: Dict[str, Any] = {"node_id": node_id}
            if input_key:
                spec["input_key"] = input_key
            if "|" in right:
                paths = [
                    cls._strip_wrapping_quotes(p)
                    for p in right.split("|")
                    if cls._strip_wrapping_quotes(p)
                ]
                if not paths:
                    continue
                spec["paths"] = paths
            else:
                spec["model_path"] = right
            specs.append(spec)
        return specs

    @staticmethod
    def _parse_bool_value(raw_val: Any, context: str = "") -> bool:
        """Strictly parse a boolean value from bool, 0/1 int, or common true/false strings."""
        ctx_suffix = f" ({context})" if context else ""
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, int) and raw_val in (0, 1):
            return bool(raw_val)
        if isinstance(raw_val, str):
            low = raw_val.strip().lower()
            if low in ("true", "yes", "on", "1"):
                return True
            if low in ("false", "no", "off", "0"):
                return False
        raise ValueError(
            f"Invalid boolean value {raw_val!r}{ctx_suffix}. "
            "Use true/false (also accepts yes/no, on/off, 1/0)."
        )

    @classmethod
    def _parse_ini_switch_entries(
        cls, raw_val: str, section_name: str, raw_key: str
    ) -> Dict[str, Dict[str, Any]]:
        """Parse one INI 'switch = <name>:<node_id>.<input_key>[=<true|false>] | optional desc' line."""
        main_part, _, desc = raw_val.partition("|")
        main_part = main_part.strip()
        desc = desc.strip()
        if not main_part:
            return {}
        if ":" not in main_part:
            raise ValueError(
                f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                "expected '<name>:<node_id>.<input_key>[=<true|false>] | optional desc'."
            )
        switch_name, _, target_part = main_part.partition(":")
        switch_name = cls._strip_wrapping_quotes(switch_name)
        target_part = target_part.strip()
        if not switch_name:
            raise ValueError(
                f"Invalid '{raw_key}' entry {main_part!r} in WORKFLOW_PROFILES[{section_name}]: "
                "switch name before ':' is empty."
            )
        default_val: Optional[bool] = None
        if "=" in target_part:
            node_ref, _, raw_default = target_part.partition("=")
            node_ref = node_ref.strip()
            raw_default = cls._strip_wrapping_quotes(raw_default)
            if raw_default != "":
                default_val = cls._parse_bool_value(
                    raw_default,
                    context=f"WORKFLOW_PROFILES[{section_name}].{switch_name}",
                )
        else:
            node_ref = target_part
        if "." not in node_ref:
            raise ValueError(
                f"Invalid '{raw_key}' target {node_ref!r} in WORKFLOW_PROFILES[{section_name}]: "
                "expected '<node_id>.<input_key>' (e.g. '999.boolean')."
            )
        node_id, _, input_key = node_ref.partition(".")
        node_id = cls._strip_wrapping_quotes(node_id)
        input_key = cls._strip_wrapping_quotes(input_key)
        if not node_id or not input_key:
            raise ValueError(
                f"Invalid '{raw_key}' target {node_ref!r} in WORKFLOW_PROFILES[{section_name}]: "
                "both node_id and input_key are required (e.g. '999.boolean')."
            )
        entry: Dict[str, Any] = {
            "node_id": node_id,
            "input_key": input_key,
        }
        if default_val is not None:
            entry["default"] = default_val
        if desc:
            entry["desc"] = desc
        return {switch_name: entry}

    @classmethod
    def _parse_workflow_switches(
        cls, raw_switches: Any, wf_name: str = ""
    ) -> Dict[str, Dict[str, Any]]:
        """Normalize workflow switch definitions from either INI or legacy JSON profile schema."""
        if not raw_switches:
            return {}
        if isinstance(raw_switches, str):
            raw_switches = raw_switches.strip()
            if not raw_switches:
                return {}
            try:
                raw_switches = json.loads(raw_switches)
            except json.JSONDecodeError as e:
                raise ValueError(
                    f"Invalid switches configuration in workflow [{wf_name}]: {e}"
                )
        if not isinstance(raw_switches, dict):
            raise ValueError(
                f"Switches configuration in workflow [{wf_name}] must be a mapping."
            )
        ctx_prefix = f"workflow [{wf_name}]" if wf_name else "workflow profile"
        normalized: Dict[str, Dict[str, Any]] = {}
        seen_lower: Dict[str, str] = {}
        for raw_name, cfg in raw_switches.items():
            name = str(raw_name or "").strip()
            if not name:
                continue
            low = name.lower()
            if low in seen_lower:
                raise ValueError(
                    f"Duplicate switch name '{name}' (conflicts with '{seen_lower[low]}') in {ctx_prefix}."
                )
            seen_lower[low] = name
            if not isinstance(cfg, dict):
                raise ValueError(
                    f"Switch '{name}' in {ctx_prefix} must be a mapping with 'node_id' and 'input_key'."
                )
            node_id = str(cfg.get("node_id") or "").strip()
            input_key = str(cfg.get("input_key") or "").strip()
            if not node_id or not input_key:
                raise ValueError(
                    f"Switch '{name}' in {ctx_prefix} requires both 'node_id' and 'input_key'."
                )
            default_val: Optional[bool] = None
            if "default" in cfg and cfg.get("default") is not None and str(cfg.get("default")).strip() != "":
                default_val = cls._parse_bool_value(
                    cfg.get("default"),
                    context=f"{ctx_prefix} switch '{name}' default",
                )
            desc = str(cfg.get("desc") or cfg.get("description") or "").strip()
            normalized[name] = {
                "name": name,
                "node_id": node_id,
                "input_key": input_key,
                "default": default_val,
                "desc": desc,
            }
        return normalized

    @classmethod
    def _normalize_switch_overrides(
        cls, raw_overrides: Any, wf_name: str = ""
    ) -> Dict[str, bool]:
        """Parse and normalize caller-supplied switch overrides into a {name: bool} dict."""
        if raw_overrides is None:
            return {}
        if isinstance(raw_overrides, str):
            text = raw_overrides.strip()
            if not text:
                return {}
            try:
                raw_overrides = json.loads(text)
            except json.JSONDecodeError as e:
                raise ValueError(
                    f"Invalid 'switches' argument (expected JSON object): {e}"
                )
        if not isinstance(raw_overrides, dict):
            raise ValueError(
                "The 'switches' argument must be a mapping like {\"face_detailer\": true}."
            )
        normalized: Dict[str, bool] = {}
        seen_lower: Dict[str, str] = {}
        for raw_key, raw_val in raw_overrides.items():
            key = str(raw_key or "").strip()
            if not key:
                continue
            low = key.lower()
            if low in seen_lower:
                raise ValueError(
                    f"Duplicate switch override '{key}' (conflicts with '{seen_lower[low]}')."
                )
            seen_lower[low] = key
            if raw_val is None:
                continue
            normalized[key] = cls._parse_bool_value(
                raw_val,
                context=f"switches[{key!r}]" + (f" in workflow [{wf_name}]" if wf_name else ""),
            )
        return normalized

    @classmethod
    def _inspect_workflow_switches(
        cls, workflow: Optional[Dict[str, Any]], profile: Dict[str, Any], wf_name: str = ""
    ) -> List[Dict[str, Any]]:
        """Build a descriptive list of configured boolean switches for tool responses."""
        switches_cfg = cls._parse_workflow_switches(profile.get("switches"), wf_name=wf_name)
        if not switches_cfg:
            return []
        result: List[Dict[str, Any]] = []
        for name, cfg in switches_cfg.items():
            nid = cfg["node_id"]
            ikey = cfg["input_key"]
            entry: Dict[str, Any] = {
                "name": name,
                "node_id": nid,
                "input_key": ikey,
                "type": "bool",
                "default": cfg["default"],
            }
            if cfg["desc"]:
                entry["desc"] = cfg["desc"]
            wf_val: Any = None
            has_wf_val = False
            if isinstance(workflow, dict):
                node = workflow.get(nid)
                inputs = node.get("inputs") if isinstance(node, dict) else None
                if not isinstance(inputs, dict) or ikey not in inputs:
                    entry["warning"] = (
                        f"Node #{nid} input '{ikey}' was not found in the workflow JSON."
                    )
                else:
                    wf_val = inputs.get(ikey)
                    if isinstance(wf_val, bool):
                        has_wf_val = True
                        entry["workflow_value"] = wf_val
                    else:
                        entry["warning"] = (
                            f"Node #{nid}.{ikey} is not a literal boolean "
                            f"(found {type(wf_val).__name__}: {wf_val!r})."
                        )
            if cfg["default"] is not None:
                entry["effective_default"] = cfg["default"]
            elif has_wf_val:
                entry["effective_default"] = wf_val
            result.append(entry)
        return result

    @classmethod
    def _apply_workflow_switches(
        cls,
        workflow: Dict[str, Any],
        profile: Dict[str, Any],
        wf_name: str,
        overrides: Optional[Dict[str, bool]] = None,
    ) -> List[Dict[str, Any]]:
        """Apply profile default switch states and per-call boolean overrides to the workflow copy."""
        switches_cfg = cls._parse_workflow_switches(profile.get("switches"), wf_name=wf_name)
        clean_overrides = overrides or {}
        if not switches_cfg:
            if clean_overrides:
                raise ValueError(
                    f"Workflow [{wf_name}] has no 'switch' entries configured in WORKFLOW_PROFILES, "
                    f"cannot apply switches: {json.dumps(clean_overrides, ensure_ascii=False)}."
                )
            return []

        lower_to_canon = {name.lower(): name for name in switches_cfg.keys()}
        canon_overrides: Dict[str, bool] = {}
        unknown_keys: List[str] = []
        for req_name, req_val in clean_overrides.items():
            matched = lower_to_canon.get(req_name.lower())
            if not matched:
                unknown_keys.append(req_name)
            else:
                canon_overrides[matched] = req_val
        if unknown_keys:
            avail = list(switches_cfg.keys())
            raise ValueError(
                f"Unknown switch name(s) {unknown_keys} for workflow [{wf_name}]. "
                f"Available switches: {json.dumps(avail, ensure_ascii=False)}."
            )

        applied: List[Dict[str, Any]] = []
        for name, cfg in switches_cfg.items():
            nid = cfg["node_id"]
            ikey = cfg["input_key"]
            node = workflow.get(nid)
            inputs = node.get("inputs") if isinstance(node, dict) else None
            if not isinstance(inputs, dict):
                raise ValueError(
                    f"Switch '{name}' targets missing node ID {nid} in workflow [{wf_name}]."
                )
            if ikey not in inputs:
                avail_keys = list(inputs.keys())
                raise ValueError(
                    f"Switch '{name}' targets missing input '{ikey}' on node {nid} in workflow [{wf_name}]. "
                    f"Available fields: {avail_keys}."
                )
            orig_val = inputs[ikey]
            if isinstance(orig_val, list):
                raise ValueError(
                    f"Switch '{name}' targets node {nid}.{ikey}, which is linked to another node "
                    f"({orig_val!r}), not a literal boolean widget."
                )
            if not isinstance(orig_val, bool):
                raise ValueError(
                    f"Switch '{name}' targets node {nid}.{ikey}, expected a boolean value in workflow JSON, "
                    f"got {type(orig_val).__name__} ({orig_val!r})."
                )

            if name in canon_overrides:
                final_val = canon_overrides[name]
                source = "arg"
            elif cfg["default"] is not None:
                final_val = cfg["default"]
                source = "profile"
            else:
                final_val = orig_val
                source = "workflow"

            if source in ("arg", "profile"):
                inputs[ikey] = final_val

            applied.append(
                {
                    "name": name,
                    "node_id": nid,
                    "input_key": ikey,
                    "value": final_val,
                    "source": source,
                    "changed": final_val != orig_val,
                }
            )
        return applied

    @classmethod
    def _parse_ini_workflow_profiles(cls, raw_str: str) -> Dict[str, Dict[str, Any]]:
        """
        Parse simplified key=value INI workflow profiles wrapped in '=== start ===' / '=== end ==='
        into the same dict schema used by JSON WORKFLOW_PROFILES.
        """
        profiles: Dict[str, Dict[str, Any]] = {}
        loader_lists: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        current_section: Optional[str] = None
        in_block = False
        block_start_line = 0
        block_has_section = False
        valid_keys_hint = ", ".join(
            sorted(
                set(cls._INI_SIMPLE_KEY_ALIASES.keys())
                | {"ksampler", "lora", "fixed_lora", "load_model", "load_clip", "load_vae", "switch"}
            )
        )

        for line_no, raw_line in enumerate(raw_str.splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            if re.match(r"^===\s*start\s*===$", stripped, re.IGNORECASE):
                if in_block:
                    raise ValueError(
                        f"WORKFLOW_PROFILES line {line_no}: nested '=== start ===' found before closing "
                        f"the previous block (opened on line {block_start_line})."
                    )
                in_block = True
                block_start_line = line_no
                block_has_section = False
                current_section = None
                continue

            if re.match(r"^===\s*end\s*===$", stripped, re.IGNORECASE):
                if not in_block:
                    raise ValueError(
                        f"WORKFLOW_PROFILES line {line_no}: unexpected '=== end ===' without a matching '=== start ==='."
                    )
                if not block_has_section:
                    raise ValueError(
                        f"WORKFLOW_PROFILES block starting at line {block_start_line} has no [profile_name] "
                        "section before '=== end ==='."
                    )
                in_block = False
                current_section = None
                continue

            if not in_block:
                raise ValueError(
                    f"WORKFLOW_PROFILES line {line_no} is outside a '=== start ===' / '=== end ===' block: {stripped!r}. "
                    "Use standard JSON starting with '{', or wrap each workflow between '=== start ===' and '=== end ==='."
                )

            if stripped.startswith("["):
                m = re.match(r"^\[([^\[\]{}:\"',]+)\]$", stripped)
                if not m:
                    raise ValueError(
                        f"WORKFLOW_PROFILES line {line_no} is invalid: {stripped!r}. "
                        "Use '[profile_name]' for INI sections, or start with '{' for legacy JSON."
                    )
                if in_block and block_has_section:
                    raise ValueError(
                        f"WORKFLOW_PROFILES line {line_no}: close the previous workflow block with '=== end ===' "
                        "and open a new '=== start ===' before starting another [profile_name] section."
                    )
                sec_name = m.group(1).strip()
                if not sec_name:
                    raise ValueError(
                        f"WORKFLOW_PROFILES line {line_no} has an empty section name '[]'."
                    )
                if sec_name in profiles:
                    raise ValueError(
                        f"Duplicate workflow profile section [{sec_name}] in WORKFLOW_PROFILES (line {line_no})."
                    )
                current_section = sec_name
                block_has_section = True
                profiles[current_section] = {}
                loader_lists[current_section] = {}
                continue

            if "=" not in stripped:
                raise ValueError(
                    f"WORKFLOW_PROFILES line {line_no} is not a valid 'key = value' line: {stripped!r}. "
                    "Start with '{' if using legacy JSON format, or wrap profile names in [brackets]."
                )

            if current_section is None:
                raise ValueError(
                    f"WORKFLOW_PROFILES line {line_no} appears before any [profile_name] section header: {stripped!r}."
                )

            raw_key, raw_val = stripped.split("=", 1)
            norm_key = raw_key.strip().lower().replace("-", "_")
            val = raw_val.strip()
            if not norm_key:
                raise ValueError(
                    f"WORKFLOW_PROFILES line {line_no} has an empty field name before '='."
                )

            profile = profiles[current_section]
            if norm_key in cls._INI_SIMPLE_KEY_ALIASES:
                canon_key = cls._INI_SIMPLE_KEY_ALIASES[norm_key]
                if canon_key == "workflow_path":
                    val = cls._strip_wrapping_quotes(val)
                if val:
                    profile[canon_key] = val
            elif norm_key in cls._INI_KSAMPLER_KEYS:
                if val:
                    parsed = cls._parse_ini_ksampler_entries(val, current_section, raw_key.strip())
                    if parsed:
                        profile.setdefault("ksampler_nodes", {}).update(parsed)
            elif norm_key in cls._INI_LORA_KEYS:
                if val:
                    parsed = cls._parse_ini_lora_entries(val, current_section, raw_key.strip())
                    if parsed:
                        profile.setdefault("lora_node_map", {}).update(parsed)
            elif norm_key in cls._INI_FIXED_LORA_KEYS:
                if val:
                    parsed_fixed = cls._parse_ini_fixed_lora_entries(
                        val, current_section, raw_key.strip()
                    )
                    if parsed_fixed:
                        profile.setdefault("fixed_loras", []).append(parsed_fixed)
            elif norm_key in cls._INI_LOADER_KEY_ALIASES:
                canon_role = cls._INI_LOADER_KEY_ALIASES[norm_key]
                if val:
                    parsed_specs = cls._parse_ini_loader_entries(
                        val, current_section, raw_key.strip()
                    )
                    if parsed_specs:
                        loader_lists[current_section].setdefault(canon_role, []).extend(
                            parsed_specs
                        )
            elif norm_key in cls._INI_SWITCH_KEYS:
                if val:
                    parsed_switch = cls._parse_ini_switch_entries(
                        val, current_section, raw_key.strip()
                    )
                    if parsed_switch:
                        sw_map = profile.setdefault("switches", {})
                        existing_lower = {k.lower(): k for k in sw_map.keys()}
                        for sw_name, sw_cfg in parsed_switch.items():
                            if sw_name.lower() in existing_lower:
                                raise ValueError(
                                    f"Duplicate switch '{sw_name}' (conflicts with '{existing_lower[sw_name.lower()]}') "
                                    f"in WORKFLOW_PROFILES[{current_section}] (line {line_no})."
                                )
                            sw_map[sw_name] = sw_cfg
            else:
                raise ValueError(
                    f"Unknown field '{raw_key.strip()}' in WORKFLOW_PROFILES[{current_section}] (line {line_no}). "
                    f"Supported fields include: {valid_keys_hint}."
                )

        if in_block:
            raise ValueError(
                f"WORKFLOW_PROFILES block starting at line {block_start_line} is missing a closing '=== end ==='."
            )

        if not profiles:
            raise ValueError(
                "WORKFLOW_PROFILES has no valid workflow blocks. "
                "Wrap each workflow between '=== start ===' and '=== end ===', or provide standard JSON starting with '{'."
            )

        for sec_name, role_map in loader_lists.items():
            for canon_role, specs in role_map.items():
                if len(specs) == 1:
                    profiles[sec_name][canon_role] = specs[0]
                elif len(specs) > 1:
                    profiles[sec_name][canon_role] = specs

        return profiles

    def _get_all_profiles(self) -> Dict[str, Dict[str, Any]]:
        raw_str = (self.valves.WORKFLOW_PROFILES or "").strip()
        if not raw_str:
            raise ValueError("WORKFLOW_PROFILES is empty. Configure at least one workflow profile in the Valves.")
        if raw_str.startswith("{"):
            try:
                profiles = json.loads(raw_str)
            except json.JSONDecodeError as e:
                raise ValueError(f"WORKFLOW_PROFILES is not valid JSON: {e}")
            if not isinstance(profiles, dict) or not profiles:
                raise ValueError("WORKFLOW_PROFILES must be a non-empty JSON object.")
            return profiles
        return self._parse_ini_workflow_profiles(raw_str)

    def _resolve_workflow_path(self, raw_path: str) -> Optional[Path]:
        """Resolve a workflow_path value, treating relative paths as relative to Valves.WORKFLOW_DIR."""
        text = self._strip_wrapping_quotes(raw_path)
        if not text:
            return None
        if (
            text.startswith("/")
            or Path(text).is_absolute()
            or re.match(r"^[A-Za-z]:[\\/]", text)
        ):
            return Path(text)
        norm_rel = text.replace("\\", "/")
        while norm_rel.startswith("./"):
            norm_rel = norm_rel[2:]
        base_str = (
            str(getattr(self.valves, "WORKFLOW_DIR", "") or "/workflows").strip()
            or "/workflows"
        )
        base = Path(base_str)
        candidate = base / norm_rel
        # If the user included a leading 'workflows/' prefix under WORKFLOW_DIR=/workflows, fall back cleanly.
        if not candidate.exists() and norm_rel.lower().startswith("workflows/"):
            stripped_rel = norm_rel.split("/", 1)[1].lstrip("/")
            if stripped_rel:
                alt = base / stripped_rel
                if alt.exists():
                    return alt
        return candidate

    def _resolve_workflow_profile(
        self,
        requested_name: str = "",
        user_obj: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, Dict[str, Any], Dict[str, str]]:
        profiles = self._get_all_profiles()
        lower_lookup = {k.strip().lower(): k for k in profiles.keys()}
        available_summary = {
            k: str(v.get("desc", "")) if isinstance(v, dict) else ""
            for k, v in profiles.items()
        }

        chosen_key = ""
        req_clean = (requested_name or "").strip().lower()
        if req_clean:
            if req_clean not in lower_lookup:
                raise ValueError(
                    f"No workflow profile named '{requested_name}' was found. "
                    f"Available profiles: {json.dumps(available_summary, ensure_ascii=False)}"
                )
            chosen_key = lower_lookup[req_clean]

        if not chosen_key:
            user_pref = ""
            if isinstance(user_obj, dict):
                u_valves = user_obj.get("valves")
                if isinstance(u_valves, dict):
                    user_pref = str(u_valves.get("PREFERRED_WORKFLOW", "")).strip().lower()
                elif u_valves is not None:
                    user_pref = (
                        str(getattr(u_valves, "PREFERRED_WORKFLOW", "")).strip().lower()
                    )

            if user_pref and user_pref in lower_lookup:
                chosen_key = lower_lookup[user_pref]

        if not chosen_key:
            default_clean = (self.valves.DEFAULT_WORKFLOW or "").strip().lower()
            if default_clean:
                if default_clean not in lower_lookup:
                    raise ValueError(
                        f"Configured DEFAULT_WORKFLOW '{self.valves.DEFAULT_WORKFLOW}' was not found in WORKFLOW_PROFILES. "
                        f"Available profiles: {json.dumps(available_summary, ensure_ascii=False)}"
                    )
                chosen_key = lower_lookup[default_clean]
            else:
                chosen_key = next(iter(profiles.keys()))

        chosen_profile = profiles[chosen_key]
        if not isinstance(chosen_profile, dict):
            raise ValueError(f"Workflow profile [{chosen_key}] must be a configuration mapping.")
        if not str(chosen_profile.get("workflow_path") or "").strip():
            raise ValueError(
                f"Workflow profile [{chosen_key}] is missing 'workflow_path'. "
                "Open Tool Settings (Valves) -> WORKFLOW_PROFILES and fill in 'workflow_path' "
                "(e.g. OpenWebUI/txt2img_api.json or /workflows/txt2img_api.json) and 'positive_node_id_and_key' (e.g. 6:text)."
            )
        return chosen_key, chosen_profile, available_summary

    def _parse_lora_node_map(self, raw_map: Any) -> Dict[str, Dict[str, str]]:
        if not raw_map:
            return {}
        if isinstance(raw_map, str):
            raw_map = json.loads(raw_map)
        if not isinstance(raw_map, dict):
            raise ValueError("The workflow profile's lora_node_map must be a JSON object.")

        route_map: Dict[str, Dict[str, str]] = {}
        for folder_name, target in raw_map.items():
            clean_folder = str(folder_name).strip().strip("/\\")
            if not clean_folder:
                continue
            key_lower = clean_folder.lower()
            if isinstance(target, dict):
                node_id = str(target.get("node_id", "")).strip()
                desc = str(target.get("desc", "")).strip()
            else:
                node_id = str(target).strip()
                desc = ""

            if node_id:
                route_map[key_lower] = {
                    "folder": clean_folder,
                    "node_id": node_id,
                    "desc": desc,
                }
        return route_map

    def _inspect_workflow_loras(
        self, workflow: Dict[str, Any], route_map: Dict[str, Dict[str, str]]
    ) -> Dict[str, Dict[str, Any]]:
        wf_loras: Dict[str, Dict[str, Any]] = {}
        seen_node_ids = []
        for cfg in route_map.values():
            nid = cfg["node_id"]
            if nid and nid not in seen_node_ids:
                seen_node_ids.append(nid)

        for node_id in seen_node_ids:
            node = workflow.get(node_id)
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs", {})
            if not isinstance(inputs, dict):
                continue
            class_type = node.get("class_type", "")

            if (
                class_type in ("LoraLoader", "LoraLoaderModelOnly")
                and "lora_name" in inputs
            ):
                raw_lora = str(inputs.get("lora_name", "")).strip()
                if raw_lora and raw_lora.lower() != "none":
                    nk = raw_lora.replace("\\", "/").lower()
                    wf_loras[nk] = {
                        "norm_key": nk,
                        "raw_lora": raw_lora,
                        "node_id": node_id,
                        "slot_key": "lora_name",
                        "is_on": True,
                        "strength": float(inputs.get("strength_model", 0.75)),
                        "is_rgthree": False,
                    }
                continue

            for k, v in inputs.items():
                if isinstance(v, dict) and "lora" in v:
                    raw_lora = str(v.get("lora", "")).strip()
                    if not raw_lora or raw_lora.lower() == "none":
                        continue
                    nk = raw_lora.replace("\\", "/").lower()
                    wf_loras[nk] = {
                        "norm_key": nk,
                        "raw_lora": raw_lora,
                        "node_id": node_id,
                        "slot_key": k,
                        "is_on": bool(v.get("on", True)),
                        "strength": float(v.get("strength", 0.75)),
                        "is_rgthree": True,
                    }

        return wf_loras

    def _get_comfy_lora_map(self) -> Dict[str, str]:
        info = self._http_get_json(
            f"{self.valves.COMFYUI_URL}/object_info/LoraLoader", timeout=10
        )
        raw_list = info["LoraLoader"]["input"]["required"]["lora_name"][0]
        return {item.replace("\\", "/").lower(): item for item in raw_list}

    def _resolve_exact_lora(
        self, raw_input: str, lora_map: Dict[str, str]
    ) -> Optional[str]:
        nk = raw_input.strip().replace("\\", "/").lower()
        if nk in lora_map:
            return lora_map[nk]
        target_fname = Path(nk).name
        for k, v in lora_map.items():
            if Path(k).name == target_fname:
                return v
        target_stem = Path(nk).stem
        if target_stem:
            for k, v in lora_map.items():
                if Path(k).stem == target_stem:
                    return v
        return None

    @staticmethod
    def _suggest_similar_loras(
        raw_input: str, lora_map: Dict[str, str], limit: int = 3
    ) -> List[str]:
        """Return up to `limit` close real ComfyUI LoRA names for a missing/mistyped lookup."""
        if not raw_input or not lora_map:
            return []
        query_rel = raw_input.strip().replace("\\", "/").lower()
        query_no_ext = str(Path(query_rel).with_suffix("")).replace("\\", "/")
        query_stem = Path(query_rel).stem or query_rel
        scored: List[Tuple[float, str]] = []
        for norm_path, real_name in lora_map.items():
            cand_no_ext = str(Path(norm_path).with_suffix("")).replace("\\", "/")
            cand_stem = Path(norm_path).stem or norm_path
            score = max(
                difflib.SequenceMatcher(None, query_no_ext, cand_no_ext).ratio(),
                difflib.SequenceMatcher(None, query_stem, cand_stem).ratio(),
            )
            if score >= 0.55:
                scored.append((score, real_name))
        scored.sort(key=lambda item: (-item[0], item[1].lower()))
        return [name for _, name in scored[:limit]]

    @staticmethod
    def _list_same_folder_loras(
        raw_input: str, lora_map: Dict[str, str], limit: int = 20
    ) -> Tuple[List[str], int]:
        """Return (up to `limit` sorted real ComfyUI LoRA names in the same folder, total count in folder)."""
        if not raw_input or not lora_map:
            return [], 0
        query_rel = raw_input.strip().replace("\\", "/").lower()
        target_parent = str(Path(query_rel).parent).replace("\\", "/").strip("/")
        if not target_parent or target_parent == ".":
            return [], 0
        matches = [
            real_name
            for norm_path, real_name in lora_map.items()
            if str(Path(norm_path).parent).replace("\\", "/").strip("/") == target_parent
        ]
        matches.sort(key=lambda name: name.lower())
        return matches[:limit], len(matches)

    def _read_safetensors_meta(self, file_path: Path) -> Dict[str, Any]:
        try:
            with open(file_path, "rb") as f:
                header_len = struct.unpack("<Q", f.read(8))[0]
                if header_len > 10 * 1024 * 1024:
                    return {}
                header = json.loads(f.read(header_len).decode("utf-8"))
                return header.get("__metadata__", {})
        except Exception:
            return {}

    def _extract_lora_info(
        self,
        raw_name: str,
        catalog_map: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        clean_rel = raw_name.replace("\\", "/")
        nk = clean_rel.lower()

        # 1. Prefer distilled metadata from pairing_catalog.json when available
        if catalog_map is None:
            catalog_map = self._load_pairing_catalog()

        cat_entry = catalog_map.get(nk)
        if not cat_entry and catalog_map:
            target_fname = Path(nk).name
            for k, v in catalog_map.items():
                if Path(k).name == target_fname:
                    cat_entry = v
                    break

        if cat_entry and isinstance(cat_entry.get("card"), dict):
            card = cat_entry["card"]
            info: Dict[str, Any] = {
                "lora_name": raw_name,
                "clean_name": card.get("clean_name") or Path(clean_rel).stem,
                "stage": card.get("base_model") or "Unknown",
                "category": card.get("category") or "Concept_Other",
                "is_nsfw": bool(card.get("is_nsfw", False)),
                "trigger_words": list(card.get("trigger_words") or []),
            }
            if card.get("recommended_weight"):
                info["recommended_strength"] = card["recommended_weight"]
            weight_range = self._format_weight_range(card.get("weight_range"))
            if weight_range:
                info["weight_range"] = weight_range
            if card.get("summary"):
                info["notes"] = str(card["summary"])[:200]
            return info

        # 2. Fall back to folder hierarchy & local sidecar / safetensors header extraction
        parts = Path(clean_rel).parts
        stage = parts[0] if len(parts) >= 2 else "root"
        category = "/".join(parts[1:-1]) if len(parts) >= 3 else "General/Uncategorized"

        lora_path = Path(self.valves.LORA_DIR) / clean_rel
        stem_path = lora_path.with_suffix("")

        triggers: List[str] = []
        notes = ""
        tags: List[str] = []
        recommended_strength = None
        weight_range = ""

        meta_file = Path(f"{stem_path}.metadata.json")
        if meta_file.exists():
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                civitai_block = data.get("civitai") or {}
                triggers = (
                    data.get("trainedWords")
                    or data.get("trigger_words")
                    or civitai_block.get("trainedWords")
                    or []
                )
                tags = data.get("tags") or []

                raw_tips = data.get("usage_tips")
                tips_obj = None
                if isinstance(raw_tips, str) and raw_tips.strip():
                    tips_obj = json.loads(raw_tips)
                elif isinstance(raw_tips, dict):
                    tips_obj = raw_tips
                if isinstance(tips_obj, dict):
                    if tips_obj.get("strength") is not None and str(tips_obj.get("strength")).strip():
                        recommended_strength = tips_obj.get("strength")
                    weight_range = self._format_weight_range(tips_obj.get("strength_range"))

                raw_desc = (
                    data.get("notes")
                    or data.get("description")
                    or civitai_block.get("description")
                    or data.get("modelDescription")
                    or ""
                )
                if raw_desc:
                    notes = re.sub(r"<[^>]+>", " ", str(raw_desc))
                    notes = re.sub(r"\s+", " ", notes).strip()
            except Exception:
                pass

        if not triggers:
            for ext in (".civitai.info", ".json"):
                info_file = Path(f"{stem_path}{ext}")
                if info_file.exists():
                    try:
                        data = json.loads(info_file.read_text(encoding="utf-8"))
                        triggers = data.get("trainedWords") or []
                        if triggers:
                            break
                    except Exception:
                        pass

        if not triggers:
            txt_file = Path(f"{stem_path}.txt")
            if txt_file.exists():
                raw = txt_file.read_text(encoding="utf-8").strip()
                triggers = [t.strip() for t in raw.split(",") if t.strip()]

        if not triggers and lora_path.exists():
            st_meta = self._read_safetensors_meta(lora_path)
            if "modelspec.trigger_phrase" in st_meta:
                triggers = [st_meta["modelspec.trigger_phrase"]]
            elif "ss_tag_frequency" in st_meta:
                try:
                    freq = json.loads(st_meta["ss_tag_frequency"])
                    all_tags: Dict[str, int] = {}
                    for dataset_tags in freq.values():
                        for tag, count in dataset_tags.items():
                            all_tags[tag.strip()] = all_tags.get(tag.strip(), 0) + count
                    triggers = [
                        k for k, _ in sorted(all_tags.items(), key=lambda x: -x[1])[:8]
                    ]
                except Exception:
                    pass

        info = {
            "lora_name": raw_name,
            "stage": stage,
            "category": category,
            "trigger_words": triggers if triggers else [],
        }
        if recommended_strength is not None:
            info["recommended_strength"] = recommended_strength
        if weight_range:
            info["weight_range"] = weight_range
        if tags:
            info["tags"] = tags[:8]
        if notes:
            info["notes"] = notes[:200]
        return info

    # -------------------------------------------------------------------------
    # Helpers for importing and exporting ComfyUI-Lora-Manager recipes.
    # -------------------------------------------------------------------------

    def _compute_sha256(self, file_path: Path) -> str:
        try:
            h = hashlib.sha256()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            return h.hexdigest().lower()
        except Exception:
            return ""

    def _find_lora_metadata_for_recipe(self, lora_query: str) -> Dict[str, Any]:
        """
        Find the matching .safetensors, .metadata.json, or pairing_catalog entry
        by LoRA path or name, then assemble fields for ComfyUI-Lora-Manager recipes.
        """
        lora_root = Path(self.valves.LORA_DIR)
        norm_query = lora_query.strip().replace("\\", "/")
        clean_stem = Path(norm_query).stem.lower()

        result: Dict[str, Any] = {
            "rel_path": norm_query,
            "file_name": Path(norm_query).stem or norm_query,
            "hash": "",
            "base_model": "",
            "modelVersionId": None,
            "modelName": Path(norm_query).stem or norm_query,
            "modelVersionName": "",
            "trained_words": [],
        }
        if not clean_stem:
            return result

        # Check pairing_catalog.json first for fast metadata lookup
        catalog_map = self._load_pairing_catalog()
        cat_hit = catalog_map.get(norm_query.lower())
        if not cat_hit:
            for k, v in catalog_map.items():
                if Path(k).stem.lower() == clean_stem:
                    cat_hit = v
                    break
        if cat_hit:
            card = cat_hit.get("card") or {}
            result["rel_path"] = cat_hit.get("rel_path", norm_query)
            result["file_name"] = Path(result["rel_path"]).stem
            result["base_model"] = str(card.get("base_model") or "")
            result["modelName"] = str(card.get("clean_name") or result["file_name"])
            if isinstance(card.get("trigger_words"), list):
                result["trained_words"] = list(card["trigger_words"])

        if not lora_root.exists():
            return result

        matched_file: Optional[Path] = None
        direct_cand = lora_root / result["rel_path"]
        if direct_cand.is_file():
            matched_file = direct_cand
        elif direct_cand.with_suffix(".safetensors").is_file():
            matched_file = direct_cand.with_suffix(".safetensors")

        if not matched_file:
            for p in lora_root.rglob("*.safetensors"):
                if p.stem.lower() == clean_stem:
                    matched_file = p
                    break
        if not matched_file:
            for p in lora_root.rglob("*.safetensors"):
                if clean_stem in p.stem.lower():
                    matched_file = p
                    break

        if matched_file:
            rel_posix = matched_file.relative_to(lora_root).as_posix()
            result["rel_path"] = rel_posix
            result["file_name"] = matched_file.stem
            if not result["modelName"]:
                result["modelName"] = matched_file.stem

            meta_path = matched_file.with_suffix(".metadata.json")
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    result["hash"] = str(meta.get("sha256", "")).strip().lower()
                    if meta.get("base_model"):
                        result["base_model"] = str(meta["base_model"]).strip()
                    result["modelName"] = (
                        meta.get("model_name") or meta.get("file_name") or result["modelName"]
                    )
                    civitai = meta.get("civitai") or {}
                    if isinstance(civitai, dict):
                        result["modelVersionId"] = civitai.get("id")
                        result["modelVersionName"] = str(civitai.get("name", "")).strip()
                        words = civitai.get("trainedWords") or meta.get("trainedWords") or []
                        if isinstance(words, list) and words:
                            result["trained_words"] = words
                except Exception:
                    pass

            if not result["hash"] and matched_file.is_file():
                result["hash"] = self._compute_sha256(matched_file)

        return result

    def _find_lora_by_hash(self, target_hash: str) -> Optional[Dict[str, Any]]:
        """Prefer an exact local metadata match by SHA-256 when importing a recipe."""
        target_hash = target_hash.strip().lower()
        lora_root = Path(self.valves.LORA_DIR)
        if not target_hash or not lora_root.exists():
            return None

        for meta_path in lora_root.rglob("*.metadata.json"):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if str(meta.get("sha256", "")).strip().lower() == target_hash:
                    st_path = meta_path.with_suffix(".safetensors")
                    if st_path.exists():
                        civitai = meta.get("civitai") or {}
                        words = (
                            civitai.get("trainedWords")
                            if isinstance(civitai, dict)
                            else None
                        ) or meta.get("trainedWords") or []
                        return {
                            "rel_path": st_path.relative_to(lora_root).as_posix(),
                            "file_name": st_path.stem,
                            "hash": target_hash,
                            "trained_words": words if isinstance(words, list) else [],
                        }
            except Exception:
                continue
        return None

    def _save_downloadable_recipe_file(
        self, filename: str, content_bytes: bytes, user_id: str
    ) -> str:
        """
        Save the generated .recipe.json to Open WebUI storage and return a download URL.
        Prefer the built-in Files/Storage API, with a local uploads directory fallback.
        """
        file_id = str(uuid.uuid4())
        stored_filename = f"{file_id}_{filename}"

        if Storage is not None and Files is not None and FileForm is not None:
            _, file_path = Storage.upload_file(
                io.BytesIO(content_bytes), stored_filename
            )
            Files.insert_new_file(
                user_id or "system",
                FileForm(
                    id=file_id,
                    filename=filename,
                    path=file_path,
                    data={"size": len(content_bytes)},
                    meta={
                        "name": filename,
                        "content_type": "application/json",
                        "size": len(content_bytes),
                    },
                ),
            )
            return f"/api/v1/files/{file_id}/content"

        uploads_dir = Path(self.valves.OPEN_WEBUI_UPLOADS_DIR)
        uploads_dir.mkdir(parents=True, exist_ok=True)
        target = uploads_dir / stored_filename
        target.write_bytes(content_bytes)
        return f"/api/v1/files/{file_id}/content"

    def _parse_recipe_bytes(self, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
        """
        Parse recipe files, recipe cards, and standard ComfyUI images.
        1. .recipe.json or .json files.
        2. .webp, .png, or .jpg recipe cards with embedded metadata.
        3. ComfyUI PNG/WebP images, extracting LoRA nodes and the positive prompt when available.
        """
        ext = Path(filename).suffix.lower()

        if ext == ".json":
            data = json.loads(raw_bytes.decode("utf-8-sig"))
            if isinstance(data, dict):
                return data
            raise ValueError("The JSON root must be an object.")

        if ext in {".webp", ".png", ".jpg", ".jpeg"}:
            if Image is None:
                raise ValueError("Pillow (PIL) is not installed; image recipe metadata cannot be parsed.")

            with Image.open(io.BytesIO(raw_bytes)) as img:
                # 1. Check PNG text chunks (recipe, parameters, and comments).
                for key in ("recipe", "parameters", "Comment"):
                    raw_val = img.info.get(key)
                    if isinstance(raw_val, str) and raw_val.strip().startswith("{"):
                        try:
                            parsed = json.loads(raw_val)
                            if isinstance(parsed, dict) and "loras" in parsed:
                                return parsed
                        except Exception:
                            pass

                # 2. Check the EXIF UserComment field (0x9286 / 37510).
                exif = img.getexif()
                user_comment = exif.get(37510)
                if not user_comment:
                    try:
                        exif_ifd = exif.get_ifd(0x8769)
                        user_comment = exif_ifd.get(37510) if exif_ifd else None
                    except Exception:
                        user_comment = None

                if isinstance(user_comment, bytes):
                    for prefix in (
                        b"UNICODE\x00",
                        b"ASCII\x00\x00\x00",
                        b"JIS\x00\x00\x00\x00\x00",
                    ):
                        if user_comment.startswith(prefix):
                            user_comment = user_comment[len(prefix) :]
                            break
                    for enc in ("utf-8", "utf-16le", "utf-16be", "latin-1"):
                        try:
                            decoded = user_comment.decode(enc).strip("\x00").strip()
                            if decoded.startswith("{"):
                                parsed = json.loads(decoded)
                                if isinstance(parsed, dict) and "loras" in parsed:
                                    return parsed
                        except Exception:
                            continue
                elif isinstance(user_comment, str) and user_comment.strip().startswith("{"):
                    parsed = json.loads(user_comment.strip())
                    if isinstance(parsed, dict) and "loras" in parsed:
                        return parsed

                # 3. Fall back to extracting LoRAs from workflow metadata in a ComfyUI image.
                raw_prompt_wf = img.info.get("prompt")
                if isinstance(raw_prompt_wf, str) and raw_prompt_wf.strip().startswith("{"):
                    wf_graph = json.loads(raw_prompt_wf)
                    if isinstance(wf_graph, dict):
                        extracted_loras = []
                        extracted_prompt = ""
                        for node in wf_graph.values():
                            if not isinstance(node, dict):
                                continue
                            ctype = node.get("class_type", "")
                            inputs = node.get("inputs") or {}
                            if ctype in ("LoraLoader", "LoraLoaderModelOnly"):
                                lname = str(inputs.get("lora_name", "")).strip()
                                if lname and lname.lower() != "none":
                                    extracted_loras.append(
                                        {
                                            "name": Path(lname).stem,
                                            "file_name": Path(lname).stem,
                                            "strength": float(inputs.get("strength_model", 0.75)),
                                            "clip_strength": float(
                                                inputs.get(
                                                    "strength_clip",
                                                    inputs.get("strength_model", 0.75),
                                                )
                                            ),
                                        }
                                    )
                            else:
                                for k, v in inputs.items():
                                    if isinstance(v, dict) and "lora" in v and v.get("on", True):
                                        lname = str(v.get("lora", "")).strip()
                                        if lname and lname.lower() != "none":
                                            extracted_loras.append(
                                                {
                                                    "name": Path(lname).stem,
                                                    "file_name": Path(lname).stem,
                                                    "strength": float(v.get("strength", 0.75)),
                                                }
                                            )
                            if not extracted_prompt and ctype == "CLIPTextEncode":
                                txt = inputs.get("text")
                                if isinstance(txt, str) and txt.strip():
                                    extracted_prompt = txt.strip()
                        if extracted_loras:
                            return {
                                "title": Path(filename).stem,
                                "loras": extracted_loras,
                                "gen_params": {"prompt": extracted_prompt},
                            }

        raise ValueError(
            f"No valid ComfyUI-Lora-Manager recipe data was found in `{filename}`."
        )

    def _collect_attachment_candidates(
        self,
        files: Optional[List[Dict[str, Any]]] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Tuple[str, bytes]]:
        """Extract candidate file bytes from conversation attachments."""
        candidates: List[Tuple[str, bytes]] = []
        seen_ids = set()
        uploads_dir = Path(self.valves.OPEN_WEBUI_UPLOADS_DIR)
        valid_exts = {".json", ".webp", ".png", ".jpg", ".jpeg"}

        def _try_add_file_item(f_item: Any):
            if not isinstance(f_item, dict):
                return
            inner = f_item.get("file") if isinstance(f_item.get("file"), dict) else f_item
            f_id = str(inner.get("id") or f_item.get("id") or "").strip()
            if not f_id:
                url_str = str(inner.get("url") or f_item.get("url") or "")
                if "/files/" in url_str:
                    f_id = url_str.split("/files/")[1].split("/")[0]
            if not f_id or f_id in seen_ids:
                return
            seen_ids.add(f_id)

            f_name = str(
                inner.get("filename")
                or inner.get("name")
                or f_item.get("name")
                or f_item.get("filename")
                or ""
            ).strip()

            # 1. Try to resolve the path through the Open WebUI Files database.
            if Files is not None:
                try:
                    rec = Files.get_file_by_id(f_id)
                    if rec and rec.path:
                        p = Path(rec.path)
                        real_name = rec.filename or f_name or p.name
                        if p.is_file() and Path(real_name).suffix.lower() in valid_exts:
                            candidates.append((real_name, p.read_bytes()))
                            return
                except Exception:
                    pass

            # 2. Fall back to the standard Open WebUI uploads directory.
            if uploads_dir.exists():
                for match in uploads_dir.glob(f"{f_id}*"):
                    if match.is_file() and match.suffix.lower() in valid_exts:
                        real_name = f_name or match.name
                        candidates.append((real_name, match.read_bytes()))
                        return

        if isinstance(files, list):
            for item in files:
                _try_add_file_item(item)

        if not candidates and isinstance(messages, list):
            for msg in reversed(messages):
                if msg.get("role") != "user":
                    continue
                msg_files = msg.get("files") or []
                if isinstance(msg_files, list):
                    for item in msg_files:
                        _try_add_file_item(item)
                if candidates:
                    break

        return candidates

    def _extract_user_images(
        self,
        messages: Optional[List[Dict[str, Any]]] = None,
        files: Optional[List[Dict[str, Any]]] = None,
        max_images: int = 2,
    ) -> List[tuple]:
        extracted: List[tuple] = []
        uploads_dir = Path(self.valves.OPEN_WEBUI_UPLOADS_DIR)

        if files and uploads_dir.exists():
            for f_item in files:
                if not isinstance(f_item, dict):
                    continue
                f_type = str(f_item.get("type", "")).lower()
                f_name = str(f_item.get("name") or f_item.get("filename") or "")
                f_id = str(f_item.get("id") or "")
                if f_type == "image" or Path(f_name).suffix.lower() in {
                    ".png",
                    ".jpg",
                    ".jpeg",
                    ".webp",
                }:
                    if f_id:
                        matches = list(uploads_dir.glob(f"{f_id}*"))
                        if matches and matches[0].is_file():
                            extracted.append((matches[0].name, matches[0].read_bytes()))
                            if len(extracted) >= max_images:
                                return extracted

        if messages:
            for msg in reversed(messages):
                if msg.get("role") != "user":
                    continue
                msg_imgs: List[tuple] = []

                msg_files = msg.get("files") or []
                if isinstance(msg_files, list) and uploads_dir.exists():
                    for f_item in msg_files:
                        if not isinstance(f_item, dict):
                            continue
                        f_id = str(f_item.get("id") or "")
                        if not f_id and "/files/" in str(f_item.get("url", "")):
                            f_id = str(f_item["url"]).split("/files/")[1].split("/")[0]
                        if f_id:
                            matches = list(uploads_dir.glob(f"{f_id}*"))
                            if matches and matches[0].is_file():
                                msg_imgs.append(
                                    (matches[0].name, matches[0].read_bytes())
                                )
                if msg_imgs:
                    return msg_imgs[:max_images]

                content = msg.get("content")
                if isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "image_url":
                            url = (part.get("image_url") or {}).get("url", "")
                            if url.startswith("data:image/"):
                                header, b64_data = url.split(",", 1)
                                ext = (
                                    "jpg"
                                    if "jpeg" in header
                                    else header.split("/")[1].split(";")[0]
                                )
                                msg_imgs.append(
                                    (
                                        f"ref_{uuid.uuid4().hex[:8]}.{ext}",
                                        base64.b64decode(b64_data),
                                    )
                                )

                for raw_b64 in msg.get("images") or []:
                    if isinstance(raw_b64, str) and raw_b64:
                        b64_clean = (
                            raw_b64.split(",", 1)[1] if "," in raw_b64 else raw_b64
                        )
                        msg_imgs.append(
                            (
                                f"ref_{uuid.uuid4().hex[:8]}.png",
                                base64.b64decode(b64_clean),
                            )
                        )

                if msg_imgs:
                    return msg_imgs[:max_images]

        return extracted

    def _upload_image_to_comfyui(self, filename: str, img_bytes: bytes) -> str:
        boundary = f"----OWUIBoundary{uuid.uuid4().hex}"
        body = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n"
            ).encode("utf-8")
            + img_bytes
            + (
                f"\r\n--{boundary}\r\n"
                f'Content-Disposition: form-data; name="overwrite"\r\n\r\n'
                f"true\r\n"
                f"--{boundary}--\r\n"
            ).encode("utf-8")
        )

        req = urllib.request.Request(
            f"{self.valves.COMFYUI_URL}/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            return res["name"]

    def _get_ksampler_options(self) -> Dict[str, List[str]]:
        info = self._http_get_json(
            f"{self.valves.COMFYUI_URL}/object_info/KSampler", timeout=10
        )
        req = info["KSampler"]["input"]["required"]
        return {
            "samplers": list(req["sampler_name"][0]),
            "schedulers": list(req["scheduler"][0]),
        }

    def _inspect_workflow_samplers(
        self, workflow: Dict[str, Any], profile: Dict[str, Any]
    ) -> Dict[str, Dict[str, Any]]:
        raw_cfg = profile.get("ksampler_nodes")
        if not raw_cfg:
            return {}
        if isinstance(raw_cfg, str):
            raw_cfg = json.loads(raw_cfg)

        summary: Dict[str, Dict[str, Any]] = {}
        for stage_name, item in raw_cfg.items():
            nid = str(item.get("node_id", "") if isinstance(item, dict) else item).strip()
            desc = str(item.get("desc", "")) if isinstance(item, dict) else ""
            node = workflow.get(nid)
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs", {})
            effective_params = {
                k: inputs[k]
                for k in ("steps", "cfg", "sampler_name", "scheduler", "denoise")
                if k in inputs
            }
            profile_defaults: Dict[str, Any] = {}
            try:
                profile_defaults = self._extract_stage_sampler_params(
                    item, context=f"ksampler_nodes[{stage_name}]"
                )
            except ValueError:
                profile_defaults = {}
            for pk, pv in profile_defaults.items():
                if pk in inputs:
                    effective_params[pk] = pv
            stage_entry: Dict[str, Any] = {
                "node_id": nid,
                "desc": desc,
                "current_params": effective_params,
            }
            if profile_defaults:
                stage_entry["profile_defaults"] = profile_defaults
            summary[stage_name] = stage_entry
        return summary

    _DEFAULT_BASE_WIDTH = 832
    _DEFAULT_BASE_HEIGHT = 1216
    _MEGAPIXEL_BASE_PIXELS = 1024 * 1024
    _AUTO_LATENT_CLASS_TYPES = {
        "EmptyLatentImage",
        "EmptySD3LatentImage",
        "FluxEmptyLatent",
        "EmptyFlux2LatentImage",
    }

    @staticmethod
    def _align_dim_16(val: float, min_dim: int = 64) -> int:
        return max(min_dim, int(round(val / 16.0)) * 16)

    @classmethod
    def _parse_resolution_pair(
        cls, raw_val: str, label: str = "resolution"
    ) -> Tuple[int, int]:
        text = cls._strip_wrapping_quotes(raw_val).strip()
        m = re.fullmatch(r"(\d+)\s*[xX×*,]\s*(\d+)", text)
        if not m:
            raise ValueError(
                f"Invalid {label} '{raw_val}': expected 'WIDTHxHEIGHT' (e.g. '832x1216')."
            )
        w, h = int(m.group(1)), int(m.group(2))
        if w < 64 or h < 64 or w > 16384 or h > 16384:
            raise ValueError(
                f"Invalid {label} '{raw_val}': width and height must be between 64 and 16384 pixels."
            )
        return w, h

    @classmethod
    def _parse_resolution_valve(
        cls, raw_val: Any
    ) -> Tuple[Optional[Tuple[int, int]], Dict[str, Tuple[int, int]], bool]:
        """
        Parse Valves.RESOLUTION into (global_wh, per_node_wh_map, is_configured).
        Supports '832x1216', '832,1216', '5:832x1216, 18:1024x1024', or mixed '832x1216, 18:1024x1024'.
        """
        text = ("" if raw_val is None else str(raw_val)).strip()
        if not text:
            return None, {}, False

        # Bare '832,1216' (two integers separated by comma, no ':' or 'x')
        if ":" not in text and re.fullmatch(r"\d+\s*,\s*\d+", text):
            return cls._parse_resolution_pair(text, "Valves.RESOLUTION"), {}, True

        global_res: Optional[Tuple[int, int]] = None
        per_node: Dict[str, Tuple[int, int]] = {}
        for chunk in text.split(","):
            item = chunk.strip()
            if not item:
                continue
            if ":" in item:
                nid_raw, _, wh_raw = item.partition(":")
                nid = cls._strip_wrapping_quotes(nid_raw).strip()
                if not nid:
                    raise ValueError(
                        f"Invalid Valves.RESOLUTION entry '{item}': missing node ID before ':'."
                    )
                if nid in per_node:
                    raise ValueError(
                        f"Duplicate node ID '{nid}' in Valves.RESOLUTION."
                    )
                per_node[nid] = cls._parse_resolution_pair(
                    wh_raw, f"Valves.RESOLUTION[{nid}]"
                )
            else:
                if global_res is not None:
                    raise ValueError(
                        f"Multiple global resolutions in Valves.RESOLUTION ('{text}'): "
                        "provide at most one bare 'WxH' default and use 'node_id:WxH' for node-specific sizes."
                    )
                global_res = cls._parse_resolution_pair(item, "Valves.RESOLUTION")

        return global_res, per_node, (global_res is not None or bool(per_node))

    @classmethod
    def _parse_megapixel_valve(cls, raw_val: Any) -> Optional[float]:
        """Parse Valves.MEGAPIXEL into a positive float (1024x1024 = 1.0 MP base), or None when blank."""
        text = ("" if raw_val is None else str(raw_val)).strip()
        if not text:
            return None
        cleaned = re.sub(r"\s*mp\s*$", "", text, flags=re.IGNORECASE).strip()
        try:
            mp = float(cleaned)
        except ValueError as e:
            raise ValueError(
                f"Invalid Valves.MEGAPIXEL '{raw_val}': leave blank or enter a positive number (e.g. '1.0', '1.5')."
            ) from e
        if not math.isfinite(mp) or mp <= 0 or mp > 64.0:
            raise ValueError(
                f"Invalid Valves.MEGAPIXEL '{raw_val}': value must be > 0 and <= 64.0."
            )
        return mp

    @classmethod
    def _parse_aspect_ratio_valve(cls, raw_val: Any) -> Optional[Tuple[float, float, str]]:
        """
        Parse Valves.ASPECT_RATIO strictly as 'W:H' (e.g. '4:3', '16:9', '2.35:1').
        Returns (rw, rh, normalized_label) or None when blank.
        """
        text = ("" if raw_val is None else str(raw_val)).strip()
        if not text:
            return None
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[:：/]\s*(\d+(?:\.\d+)?)", text)
        if not m:
            raise ValueError(
                f"Invalid Valves.ASPECT_RATIO '{raw_val}': leave blank or use 'W:H' format (e.g. '4:3', '16:9')."
            )
        rw, rh = float(m.group(1)), float(m.group(2))
        if not (math.isfinite(rw) and math.isfinite(rh)) or rw <= 0 or rh <= 0:
            raise ValueError(
                f"Invalid Valves.ASPECT_RATIO '{raw_val}': both sides must be positive numbers."
            )
        ratio = rw / rh
        if ratio < 0.1 or ratio > 10.0:
            raise ValueError(
                f"Invalid Valves.ASPECT_RATIO '{raw_val}': ratio must be between 1:10 and 10:1."
            )
        return rw, rh, f"{m.group(1)}:{m.group(2)}"

    @classmethod
    def _rescale_to_megapixel(cls, req_w: float, req_h: float, mp: float) -> Tuple[int, int]:
        safe_req_w = max(1e-6, float(req_w))
        safe_req_h = max(1e-6, float(req_h))
        target_px = float(mp) * cls._MEGAPIXEL_BASE_PIXELS
        scale = math.sqrt(target_px / (safe_req_w * safe_req_h))
        return cls._align_dim_16(safe_req_w * scale, 64), cls._align_dim_16(
            safe_req_h * scale, 64
        )

    @classmethod
    def _parse_latent_node_config(
        cls, raw_cfg: Any, wf_name: str = ""
    ) -> List[Tuple[str, Optional[Tuple[int, int]]]]:
        """
        Parse profile['latent_node_id'] into [(node_id, pinned_wh_or_None), ...].
        Supports:
          - '5' or '5, 18'
          - '5:832x1216, 18:1024x1024'
          - mixed '5, 18:1024x1024'
          - legacy JSON dict {'5': '832x1216'} or list ['5', '18:1024x1024']
        """
        if not raw_cfg:
            return []
        label = f"WORKFLOW_PROFILES[{wf_name}].latent_node_id" if wf_name else "latent_node_id"
        items: List[Tuple[str, Optional[Tuple[int, int]]]] = []
        seen = set()

        def _add(nid_val: Any, wh_val: Any = None) -> None:
            nid = cls._strip_wrapping_quotes(str(nid_val or "")).strip()
            if not nid:
                return
            if nid in seen:
                raise ValueError(f"Duplicate node ID '{nid}' in {label}.")
            seen.add(nid)
            pinned: Optional[Tuple[int, int]] = None
            if wh_val is not None and str(wh_val).strip():
                pinned = cls._parse_resolution_pair(str(wh_val), f"{label}[{nid}]")
            items.append((nid, pinned))

        if isinstance(raw_cfg, dict):
            for k, v in raw_cfg.items():
                _add(k, v)
            return items
        if isinstance(raw_cfg, list):
            for elem in raw_cfg:
                s = str(elem or "").strip()
                if not s:
                    continue
                if ":" in s:
                    nid_part, _, wh_part = s.partition(":")
                    _add(nid_part, wh_part)
                else:
                    _add(s, None)
            return items

        raw_str = str(raw_cfg).strip()
        for chunk in raw_str.split(","):
            item = chunk.strip()
            if not item:
                continue
            if ":" in item:
                nid_part, _, wh_part = item.partition(":")
                _add(nid_part, wh_part)
            else:
                _add(item, None)
        return items

    _MEGAPIXEL_RATIO_HINT = (
        "choose the aspect ratio that best fits the composition instead of defaulting to one fixed size "
        "(e.g., 21:9 ultrawide/cinematic, 16:9 wide/landscape, 3:2 or 4:3 classic horizontal, "
        "1:1 centered/square, 3:4 or 2:3 portrait, 9:16 tall/full-body vertical). "
        "Pass any integers >=64 matching that ratio (e.g., ratio x100 such as 1600x900 or 900x1600); "
        "the tool rescales them to the target MP automatically."
    )

    @staticmethod
    def _parse_suggested_lora_count(raw: str) -> Optional[str]:
        """Parse `Valves.SUGGESTED_LORA_COUNT` ('0', '0-2', '3', '2-4'; blank/negative -> None)."""
        text = str(raw or "").strip()
        if not text:
            return None
        if re.match(r"^-\d+$", text):
            return None
        m_single = re.match(r"^(\d+)$", text)
        if m_single:
            return str(int(m_single.group(1)))
        m_range = re.match(r"^(\d+)\s*(?:[-–—~]|to)\s*(\d+)$", text, re.IGNORECASE)
        if m_range:
            lo, hi = int(m_range.group(1)), int(m_range.group(2))
            if lo > hi:
                lo, hi = hi, lo
            return str(lo) if lo == hi else f"{lo}-{hi}"
        logger.warning(
            "Invalid SUGGESTED_LORA_COUNT %r (expected e.g. '0', '0-2', '3', '2-4', or '-1'); ignoring.", raw
        )
        return None

    def _build_lora_selection_policy_info(self) -> Dict[str, Any]:
        """Describe active LORA_SELECTION_MODE and optional SUGGESTED_LORA_COUNT for list_local_loras."""
        raw_mode = str(getattr(self.valves, "LORA_SELECTION_MODE", "") or "").strip().lower()
        mode = raw_mode if raw_mode in ("auto", "always", "explicit_only") else "auto"
        suggested = (
            None
            if mode == "explicit_only"
            else self._parse_suggested_lora_count(getattr(self.valves, "SUGGESTED_LORA_COUNT", ""))
        )
        if mode == "explicit_only":
            instruction = (
                "Do NOT proactively pick or pass extra `selected_loras` unless the user explicitly asks "
                "to add/use specific LoRAs (keep existing ACTIVE_IN_WORKFLOW / FIXED_IN_PROFILE LoRAs unless disabled)."
            )
        elif mode == "always":
            instruction = (
                "You may proactively pick matching `selected_loras` when helpful, including for verbatim prompts "
                "(trigger words are automatically skipped when verbatim=True)."
            )
        else:
            instruction = (
                "For normal generation, you may proactively pick matching `selected_loras`. "
                "For verbatim/passthrough prompts (verbatim=True) where the user did NOT explicitly ask for extra LoRAs, "
                "leave `selected_loras` empty (keep ACTIVE_IN_WORKFLOW / FIXED_IN_PROFILE LoRAs unless disabled)."
            )
        if suggested == "0":
            instruction += (
                " Soft target when auto-selecting: prefer 0 extra LoRAs by default "
                "(skip extra `selected_loras` unless clearly beneficial or requested; "
                "keep existing ACTIVE_IN_WORKFLOW / FIXED_IN_PROFILE LoRAs unless disabled)."
            )
        elif suggested:
            instruction += (
                f" Soft target when auto-selecting: aim for roughly {suggested} total active LoRAs "
                "(counting ACTIVE_IN_WORKFLOW / FIXED_IN_PROFILE) by picking genuinely complementary categories "
                "(e.g., style + detail/lighting + pose/POV or character) rather than stacking similar LoRAs. "
                "Do NOT force unrelated LoRAs just to hit the number—fewer is better than conflicting LoRAs."
            )
        policy: Dict[str, Any] = {"mode": mode, "instruction": instruction}
        if suggested:
            policy["suggested_count"] = suggested
        return policy

    def _resolve_generation_timeout_sec(self) -> float:
        """Parse `Valves.GENERATION_TIMEOUT_SEC` (blank/invalid -> 1200.0, minimum 30.0s)."""
        raw = str(getattr(self.valves, "GENERATION_TIMEOUT_SEC", "") or "").strip()
        if not raw:
            return 1200.0
        try:
            val = float(raw)
        except (TypeError, ValueError):
            logger.warning(
                "Invalid GENERATION_TIMEOUT_SEC %r; falling back to 1200s.", raw
            )
            return 1200.0
        if not math.isfinite(val):
            return 1200.0
        return max(30.0, val)

    def _build_resolution_policy_info(self) -> Dict[str, Any]:
        """Describe active RESOLUTION / MEGAPIXEL / ASPECT_RATIO settings for list_local_loras and read_lora_recipe."""
        raw_res = getattr(self.valves, "RESOLUTION", "")
        raw_mp = getattr(self.valves, "MEGAPIXEL", "")
        raw_ar = getattr(self.valves, "ASPECT_RATIO", "")
        try:
            global_res, per_node_res, _ = self._parse_resolution_valve(raw_res)
        except ValueError as e:
            return {"mode": "invalid", "error": str(e)}
        try:
            mp_val = self._parse_megapixel_valve(raw_mp)
        except ValueError as e:
            return {"mode": "invalid", "error": str(e)}
        try:
            ar_val = self._parse_aspect_ratio_valve(raw_ar)
        except ValueError as e:
            return {"mode": "invalid", "error": str(e)}

        per_node_map = (
            {nid: f"{wh[0]}x{wh[1]}" for nid, wh in per_node_res.items()}
            if per_node_res
            else None
        )

        if global_res is not None:
            info: Dict[str, Any] = {
                "mode": "fixed_valve",
                "resolution": f"{global_res[0]}x{global_res[1]}",
                "megapixel_skipped": mp_val is not None,
                "aspect_ratio_skipped": ar_val is not None,
                "note": (
                    "Leave width and height omitted (None) by default so Valves.RESOLUTION applies. "
                    "Only pass BOTH width and height if the user explicitly asks to change the aspect ratio or resolution."
                ),
            }
            if per_node_map:
                info["per_node_resolutions"] = per_node_map
            return info

        if mp_val is not None and ar_val is not None:
            info = {
                "mode": "megapixel_with_ratio",
                "megapixel": mp_val,
                "aspect_ratio": ar_val[2],
                "base_pixels_per_mp": "1024x1024",
                "note": (
                    f"Leave width and height omitted (None) by default so Valves.MEGAPIXEL ({mp_val} MP) "
                    f"and Valves.ASPECT_RATIO ({ar_val[2]}) apply. Only pass BOTH width and height if the user explicitly asks to change the ratio or size."
                ),
            }
        elif mp_val is not None:
            info = {
                "mode": "megapixel",
                "megapixel": mp_val,
                "base_pixels_per_mp": "1024x1024",
                "note": (
                    f"Pass BOTH width and height to choose the best aspect ratio for the subject/scene (~{mp_val} MP, 1024x1024 base, aligned to 16); "
                    f"{self._MEGAPIXEL_RATIO_HINT}"
                ),
            }
        elif ar_val is not None:
            info = {
                "mode": "aspect_ratio",
                "aspect_ratio": ar_val[2],
                "megapixel": 1.0,
                "base_pixels_per_mp": "1024x1024",
                "note": (
                    f"Leave width and height omitted (None) by default so Valves.ASPECT_RATIO ({ar_val[2]}) "
                    f"applies at the default 1.0 MP (1024x1024 base). Only pass BOTH width and height if the user explicitly asks to change the ratio or size."
                ),
            }
        else:
            info = {
                "mode": "default",
                "note": (
                    "Leave width and height omitted (None) to preserve the workflow's existing latent node resolution, "
                    "or pass BOTH width and height to match a requested aspect ratio/size."
                ),
            }

        if per_node_map:
            info["per_node_resolutions"] = per_node_map
        return info

    @staticmethod
    def _has_negative_prompt_node(profile: Dict[str, Any]) -> bool:
        """Return True when the workflow profile configures a negative prompt node."""
        raw_neg = str(
            profile.get("negative_node_id_and_key")
            or profile.get("negative_node_id")
            or ""
        ).strip()
        return any(part.strip() for part in re.split(r"[,;]+", raw_neg))

    @staticmethod
    def _format_resolution_policy_summary(policy: Dict[str, Any]) -> str:
        """Compact one-line summary of the live resolution policy for generation responses."""
        mode = str(policy.get("mode") or "default")
        if mode == "fixed_valve":
            return (
                f"mode=fixed_valve ({policy.get('resolution')}); "
                "omit width/height unless user explicitly asks to change size or ratio"
            )
        if mode == "megapixel":
            mp = policy.get("megapixel")
            return (
                f"mode=megapixel (~{mp} MP); "
                "pass BOTH width and height matching the scene's natural aspect ratio on future calls (auto-rescaled)"
            )
        if mode == "megapixel_with_ratio":
            mp = policy.get("megapixel")
            ar = policy.get("aspect_ratio")
            return (
                f"mode=megapixel_with_ratio (~{mp} MP, {ar}); "
                "omit width/height unless user explicitly asks to change size or ratio"
            )
        if mode == "aspect_ratio":
            ar = policy.get("aspect_ratio")
            return (
                f"mode=aspect_ratio ({ar}, ~1.0 MP); "
                "omit width/height unless user explicitly asks to change size or ratio"
            )
        if mode == "invalid":
            return f"mode=invalid ({policy.get('error', '')})"
        return (
            "mode=default; "
            "omit width/height to keep workflow default, or pass both to match a requested aspect ratio/size"
        )

    @staticmethod
    def _is_blank_dim_arg(val: Any) -> bool:
        """Return True when an optional width/height tool argument was omitted or blank."""
        if val is None or isinstance(val, bool):
            return True
        if isinstance(val, str) and not val.strip():
            return True
        return False

    def _should_nudge_megapixel_dims(
        self,
        policy: Dict[str, Any],
        profile: Dict[str, Any],
        wf_name: str,
        width: Any,
        height: Any,
    ) -> bool:
        """Return True if mode='megapixel' has an unpinned latent target and caller omitted both dims."""
        if policy.get("mode") != "megapixel":
            return False
        if not (self._is_blank_dim_arg(width) and self._is_blank_dim_arg(height)):
            return False
        try:
            profile_latents = self._parse_latent_node_config(
                profile.get("latent_node_id"), wf_name=wf_name
            )
            _, valve_per_node_res, _ = self._parse_resolution_valve(
                getattr(self.valves, "RESOLUTION", "")
            )
        except ValueError:
            return False
        if not profile_latents:
            return True
        return any(wh is None and nid not in valve_per_node_res for nid, wh in profile_latents)

    def _apply_resolution_settings(
        self,
        workflow: Dict[str, Any],
        profile: Dict[str, Any],
        wf_name: str,
        width: Optional[int],
        height: Optional[int],
    ) -> Dict[str, Any]:
        """
        Validate and apply RESOLUTION / MEGAPIXEL / ASPECT_RATIO rules to workflow latent nodes.
        Raises ValueError (aborting generation) if inputs are invalid or required resolution nodes are missing.
        """
        raw_res = getattr(self.valves, "RESOLUTION", "")
        raw_mp = getattr(self.valves, "MEGAPIXEL", "")
        raw_ar = getattr(self.valves, "ASPECT_RATIO", "")
        valve_global_res, valve_per_node_res, res_valve_configured = (
            self._parse_resolution_valve(raw_res)
        )
        mp_valve = self._parse_megapixel_valve(raw_mp)
        ar_valve = self._parse_aspect_ratio_valve(raw_ar)
        profile_latents = self._parse_latent_node_config(
            profile.get("latent_node_id"), wf_name=wf_name
        )

        # Normalize optional LLM arguments.
        def _clean_opt_dim(val: Any, name: str) -> Optional[int]:
            if val is None or isinstance(val, bool):
                return None
            if isinstance(val, str) and not val.strip():
                return None
            try:
                parsed = int(val)
            except (TypeError, ValueError) as e:
                raise ValueError(
                    f"Invalid tool argument {name}='{val}': must be an integer or omitted."
                ) from e
            if parsed < 64 or parsed > 16384:
                raise ValueError(
                    f"Invalid tool argument {name}={parsed}: must be between 64 and 16384 pixels."
                )
            return parsed

        arg_w = _clean_opt_dim(width, "width")
        arg_h = _clean_opt_dim(height, "height")
        if (arg_w is None) != (arg_h is None):
            raise ValueError(
                "Invalid resolution arguments: pass BOTH 'width' and 'height' together, or omit both."
            )
        has_llm_size = (arg_w is not None) and (arg_h is not None)
        has_pinned_profile = any(wh is not None for _, wh in profile_latents)
        has_global_res = valve_global_res is not None
        mp_skipped = bool(has_global_res and mp_valve is not None)
        ar_skipped_reason = ""
        if ar_valve is not None and has_global_res:
            ar_skipped_reason = "ASPECT_RATIO skipped because global RESOLUTION is set"
        ar_active = bool(ar_valve is not None and not has_global_res)
        strict_require = bool(
            res_valve_configured
            or mp_valve is not None
            or ar_valve is not None
            or has_pinned_profile
            or has_llm_size
        )

        # Determine dynamic (unpinned) target width/height.
        keep_workflow_default = False
        if has_llm_size and arg_w is not None and arg_h is not None:
            if not has_global_res and mp_valve is not None:
                dyn_w, dyn_h = self._rescale_to_megapixel(arg_w, arg_h, mp_valve)
                dyn_source = f"megapixel:{mp_valve}MP(llm)"
            else:
                dyn_w = self._align_dim_16(arg_w, 64)
                dyn_h = self._align_dim_16(arg_h, 64)
                dyn_source = "llm_override" if has_global_res else "llm"
            if ar_active and ar_valve is not None:
                ar_skipped_reason = (
                    f"ASPECT_RATIO ({ar_valve[2]}) overridden by requested width/height"
                )
        elif has_global_res and valve_global_res is not None:
            dyn_w = self._align_dim_16(valve_global_res[0], 64)
            dyn_h = self._align_dim_16(valve_global_res[1], 64)
            dyn_source = "valve"
        elif ar_active and ar_valve is not None:
            target_mp = mp_valve if mp_valve is not None else 1.0
            dyn_w, dyn_h = self._rescale_to_megapixel(ar_valve[0], ar_valve[1], target_mp)
            dyn_source = (
                f"megapixel:{target_mp}MP@{ar_valve[2]}"
                if mp_valve is not None
                else f"aspect_ratio:{ar_valve[2]}@1.0MP"
            )
        elif not has_global_res and mp_valve is not None:
            dyn_w, dyn_h = self._rescale_to_megapixel(
                self._DEFAULT_BASE_WIDTH, self._DEFAULT_BASE_HEIGHT, mp_valve
            )
            dyn_source = (
                f"megapixel:{mp_valve}MP(fallback:{self._DEFAULT_BASE_WIDTH}x{self._DEFAULT_BASE_HEIGHT})"
            )
        else:
            keep_workflow_default = True
            dyn_w, dyn_h = self._DEFAULT_BASE_WIDTH, self._DEFAULT_BASE_HEIGHT
            dyn_source = "workflow_default"

        def _check_writable_wh_node(nid: str, context: str) -> Dict[str, Any]:
            node = workflow.get(nid)
            if not isinstance(node, dict):
                raise ValueError(
                    f"Resolution was NOT applied: {context} references node #{nid}, "
                    f"which does not exist in workflow [{wf_name}]. Generation aborted."
                )
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                raise ValueError(
                    f"Resolution was NOT applied: node #{nid} in workflow [{wf_name}] "
                    f"has no editable inputs mapping. Generation aborted."
                )
            has_w = "width" in inputs and isinstance(inputs["width"], (int, float))
            has_h = "height" in inputs and isinstance(inputs["height"], (int, float))
            if not (has_w and has_h):
                raise ValueError(
                    f"Resolution was NOT applied: node #{nid} ({node.get('class_type', 'unknown')}) "
                    f"in workflow [{wf_name}] does not have directly editable numeric 'width' and 'height' inputs "
                    f"(they may be missing or wired to another node). Generation aborted."
                )
            return inputs

        # Build target assignments: node_id -> (w, h, source_tag)
        applied_nodes: List[Dict[str, Any]] = []
        handled_ids = set()

        # 1) Explicit profile latent_node_id entries
        if profile_latents:
            for nid, prof_pinned_wh in profile_latents:
                node_override = True
                if nid in valve_per_node_res:
                    tw, th = self._align_dim_16(valve_per_node_res[nid][0], 64), self._align_dim_16(
                        valve_per_node_res[nid][1], 64
                    )
                    src = "valve_node"
                elif prof_pinned_wh is not None:
                    tw, th = self._align_dim_16(prof_pinned_wh[0], 64), self._align_dim_16(
                        prof_pinned_wh[1], 64
                    )
                    src = "profile_pinned"
                else:
                    tw, th = dyn_w, dyn_h
                    src = dyn_source
                    node_override = not keep_workflow_default

                try:
                    inputs = _check_writable_wh_node(
                        nid, f"WORKFLOW_PROFILES[{wf_name}].latent_node_id"
                    )
                except ValueError:
                    if strict_require and node_override:
                        raise
                    continue

                if node_override:
                    inputs["width"] = tw
                    inputs["height"] = th
                else:
                    tw = int(inputs["width"])
                    th = int(inputs["height"])
                if "batch_size" in inputs and isinstance(inputs["batch_size"], (int, float)):
                    inputs["batch_size"] = 1
                applied_nodes.append({"node_id": nid, "width": tw, "height": th, "source": src})
                handled_ids.add(nid)

        # 2) Any node IDs explicitly specified in Valves.RESOLUTION not already handled above
        for nid, valve_wh in valve_per_node_res.items():
            if nid in handled_ids:
                continue
            inputs = _check_writable_wh_node(nid, "Valves.RESOLUTION")
            tw = self._align_dim_16(valve_wh[0], 64)
            th = self._align_dim_16(valve_wh[1], 64)
            inputs["width"] = tw
            inputs["height"] = th
            if "batch_size" in inputs and isinstance(inputs["batch_size"], (int, float)):
                inputs["batch_size"] = 1
            applied_nodes.append({"node_id": nid, "width": tw, "height": th, "source": "valve_node"})
            handled_ids.add(nid)

        # 3) If profile latent_node_id is blank, auto-detect known empty latent nodes
        if not profile_latents:
            for nid, node in workflow.items():
                nid_str = str(nid)
                if nid_str in handled_ids or not isinstance(node, dict):
                    continue
                if node.get("class_type") in self._AUTO_LATENT_CLASS_TYPES:
                    inputs = node.get("inputs", {})
                    if (
                        isinstance(inputs, dict)
                        and isinstance(inputs.get("width"), (int, float))
                        and isinstance(inputs.get("height"), (int, float))
                    ):
                        if keep_workflow_default:
                            tw = int(inputs["width"])
                            th = int(inputs["height"])
                        else:
                            inputs["width"] = dyn_w
                            inputs["height"] = dyn_h
                            tw, th = dyn_w, dyn_h
                        if "batch_size" in inputs and isinstance(inputs["batch_size"], (int, float)):
                            inputs["batch_size"] = 1
                        applied_nodes.append(
                            {
                                "node_id": nid_str,
                                "width": tw,
                                "height": th,
                                "source": dyn_source,
                            }
                        )
                        handled_ids.add(nid_str)

        if strict_require and not applied_nodes:
            reason_bits = []
            if res_valve_configured:
                reason_bits.append(f"RESOLUTION='{str(raw_res).strip()}'")
            if mp_valve is not None and not mp_skipped:
                reason_bits.append(f"MEGAPIXEL='{mp_valve}'")
            if ar_active and ar_valve is not None and not has_llm_size:
                reason_bits.append(f"ASPECT_RATIO='{ar_valve[2]}'")
            if has_llm_size:
                reason_bits.append(f"requested {dyn_w}x{dyn_h}")
            req_desc = ", ".join(reason_bits) or "resolution override"
            raise ValueError(
                f"Resolution was NOT applied ({req_desc}): workflow [{wf_name}] has no matching writable "
                f"resolution node (configure 'latent_node_id' in WORKFLOW_PROFILES[{wf_name}] pointing to a node "
                f"with numeric 'width' and 'height' inputs). Generation aborted."
            )

        # Pick primary display size (prefer first dynamic/unpinned node).
        primary = next(
            (n for n in applied_nodes if n["source"] not in ("profile_pinned", "valve_node")),
            applied_nodes[0] if applied_nodes else None,
        )
        safe_w = primary["width"] if primary else dyn_w
        safe_h = primary["height"] if primary else dyn_h

        if len(applied_nodes) == 1:
            n0 = applied_nodes[0]
            summary = f"{n0['width']}x{n0['height']} (node #{n0['node_id']}, source: {n0['source']})"
        elif len(applied_nodes) > 1:
            parts = [
                f"node #{n['node_id']}={n['width']}x{n['height']} ({n['source']})"
                for n in applied_nodes
            ]
            summary = ", ".join(parts)
        else:
            summary = f"{safe_w}x{safe_h} (workflow default; no latent node matched)"

        if mp_skipped:
            summary = f"{summary}; MEGAPIXEL skipped because global RESOLUTION is set"
        if ar_skipped_reason:
            summary = f"{summary}; {ar_skipped_reason}"

        return {
            "width": safe_w,
            "height": safe_h,
            "source": primary["source"] if primary else dyn_source,
            "applied_nodes": applied_nodes,
            "megapixel_skipped": mp_skipped,
            "aspect_ratio_skipped": bool(ar_skipped_reason),
            "summary": summary,
        }

    def _resolve_seed(
        self, seed: Optional[int] = None, default_seed: Optional[str] = None
    ) -> Tuple[int, str]:
        """
        Resolve generation seed and its source ('arg', 'valve', or 'random') with 3-tier priority:
        1. Explicit call argument `seed`: >= 0 uses int(seed) ('arg'); < 0 forces random ('random').
        2. Valve `SEED`: blank/None or negative -> ('random'); non-negative int -> ('valve').
           Non-integer values raise ValueError instead of falling back silently.
        """
        if (
            seed is not None
            and not isinstance(seed, bool)
            and not (isinstance(seed, str) and not seed.strip())
        ):
            try:
                parsed_arg = int(seed)
            except (TypeError, ValueError) as e:
                raise ValueError(
                    f"Invalid tool argument seed '{seed}': must be an integer or omitted."
                ) from e
            if parsed_arg >= 0:
                return parsed_arg, "arg"
            return random.randint(0, 2**32 - 1), "random"

        raw_valve = (
            self.valves.SEED if default_seed is None else default_seed
        )
        valve_str = ("" if raw_valve is None else str(raw_valve)).strip()
        if not valve_str:
            return random.randint(0, 2**32 - 1), "random"

        if not re.fullmatch(r"[+-]?\d+", valve_str):
            raise ValueError(
                f"Invalid Valves.SEED '{raw_valve}': leave it blank or enter an integer "
                "(negative for random, non-negative for a fixed seed)."
            )
        parsed_valve = int(valve_str)
        if parsed_valve < 0:
            return random.randint(0, 2**32 - 1), "random"
        return parsed_valve, "valve"

    def _build_effective_sampler_overrides(
        self,
        profile: Dict[str, Any],
        overrides: Optional[Any],
    ) -> Optional[Dict[str, Dict[str, Any]]]:
        """Merge profile ksampler_nodes defaults with runtime sampler_overrides (call overrides win)."""
        if isinstance(overrides, str):
            overrides = overrides.strip()
            overrides = json.loads(overrides) if overrides else None

        raw_cfg = profile.get("ksampler_nodes")
        if not raw_cfg:
            return overrides if isinstance(overrides, dict) and overrides else None
        if isinstance(raw_cfg, str):
            raw_cfg = json.loads(raw_cfg)

        profile_stage_defaults: Dict[str, Dict[str, Any]] = {}
        for stage_name, item in raw_cfg.items():
            defaults = self._extract_stage_sampler_params(
                item, context=f"ksampler_nodes[{stage_name}]"
            )
            if defaults:
                profile_stage_defaults[stage_name] = defaults

        call_stage_overrides: Dict[str, Dict[str, Any]] = {}
        if isinstance(overrides, dict) and overrides:
            if any(k in raw_cfg for k in overrides.keys()):
                call_stage_overrides = {
                    k: v for k, v in overrides.items() if isinstance(v, dict)
                }
            else:
                first_stage = next(iter(raw_cfg.keys()))
                for st in raw_cfg.keys():
                    call_stage_overrides[st] = {
                        k: v
                        for k, v in overrides.items()
                        if not (st != first_stage and k == "denoise")
                    }

        merged: Dict[str, Dict[str, Any]] = {}
        for stage_name in raw_cfg.keys():
            stage_merged = dict(profile_stage_defaults.get(stage_name, {}))
            if stage_name in call_stage_overrides:
                stage_merged.update(call_stage_overrides[stage_name])
            if stage_merged:
                merged[stage_name] = stage_merged
        return merged or None

    def _apply_sampler_overrides(
        self,
        workflow: Dict[str, Any],
        profile: Dict[str, Any],
        overrides: Optional[Any],
        seed: Optional[int],
    ) -> List[str]:
        if isinstance(overrides, str):
            overrides = overrides.strip()
            overrides = json.loads(overrides) if overrides else None

        raw_cfg = profile.get("ksampler_nodes")
        if not raw_cfg:
            if seed is not None:
                safe_seed = int(seed)
                injected_nodes: List[str] = []
                for nid, node in workflow.items():
                    if not isinstance(node, dict):
                        continue
                    inputs = node.get("inputs")
                    if isinstance(inputs, dict):
                        if (
                            "seed" in inputs
                            and isinstance(inputs["seed"], int)
                            and not isinstance(inputs["seed"], bool)
                        ):
                            inputs["seed"] = safe_seed
                            injected_nodes.append(f"node {nid}.seed")
                        elif (
                            "noise_seed" in inputs
                            and isinstance(inputs["noise_seed"], int)
                            and not isinstance(inputs["noise_seed"], bool)
                        ):
                            inputs["noise_seed"] = safe_seed
                            injected_nodes.append(f"node {nid}.noise_seed")
                if injected_nodes:
                    return [f"seed={safe_seed} ({', '.join(injected_nodes)})"]
                return [f"seed={safe_seed} (no integer seed/noise_seed inputs found)"]
            return []

        if isinstance(raw_cfg, str):
            raw_cfg = json.loads(raw_cfg)

        stage_overrides = self._build_effective_sampler_overrides(profile, overrides) or {}
        if not stage_overrides and seed is None:
            return []

        needs_choice_lookup = any(
            ("sampler_name" in params or "scheduler" in params)
            for params in stage_overrides.values()
        )
        if needs_choice_lookup:
            valid_opts = self._get_ksampler_options()
            sampler_lookup = {s.lower(): s for s in valid_opts["samplers"]}
            scheduler_lookup = {s.lower(): s for s in valid_opts["schedulers"]}
        else:
            valid_opts = {"samplers": [], "schedulers": []}
            sampler_lookup = {}
            scheduler_lookup = {}

        applied_notes: List[str] = []
        for stage_name, item in raw_cfg.items():
            nid = str(item.get("node_id", "") if isinstance(item, dict) else item).strip()
            node = workflow.get(nid)
            if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
                continue
            inputs = node["inputs"]

            seed_field: Optional[str] = None
            if seed is not None:
                safe_seed = int(seed)
                if "seed" in inputs:
                    inputs["seed"] = safe_seed
                    seed_field = "seed"
                elif "noise_seed" in inputs:
                    inputs["noise_seed"] = safe_seed
                    seed_field = "noise_seed"

            params = stage_overrides.get(stage_name, {})
            changes: List[str] = []

            if "steps" in params and "steps" in inputs:
                val = max(1, min(60, int(params["steps"])))
                inputs["steps"] = val
                changes.append(f"steps={val}")

            if "cfg" in params and "cfg" in inputs:
                val = round(max(0.5, min(20.0, float(params["cfg"]))), 2)
                inputs["cfg"] = val
                changes.append(f"cfg={val}")

            if "denoise" in params and "denoise" in inputs:
                val = round(max(0.0, min(1.0, float(params["denoise"]))), 2)
                inputs["denoise"] = val
                changes.append(f"denoise={val}")

            if "sampler_name" in params and "sampler_name" in inputs:
                raw_s = str(params["sampler_name"]).strip().lower()
                if raw_s not in sampler_lookup:
                    raise ValueError(
                        f"Invalid sampler_name '{params['sampler_name']}'. Valid options: {valid_opts['samplers']}"
                    )
                inputs["sampler_name"] = sampler_lookup[raw_s]
                changes.append(f"sampler={sampler_lookup[raw_s]}")

            if "scheduler" in params and "scheduler" in inputs:
                raw_sch = str(params["scheduler"]).strip().lower()
                if raw_sch not in scheduler_lookup:
                    raise ValueError(
                        f"Invalid scheduler '{params['scheduler']}'. Valid options: {valid_opts['schedulers']}"
                    )
                inputs["scheduler"] = scheduler_lookup[raw_sch]
                changes.append(f"scheduler={scheduler_lookup[raw_sch]}")

            if seed_field is not None:
                changes.append(f"{seed_field}={int(seed)}")
            if changes:
                applied_notes.append(f"{stage_name} (node {nid}): {', '.join(changes)}")

        return applied_notes

    _XML_PARAM_TAG_RE = re.compile(r"</?parameter\b[^>]*>", re.IGNORECASE)
    _XML_PARAM_KV_RE = re.compile(
        r"<parameter(?:\s+name\s*=\s*[\"']?|\s*=\s*[\"']?|\s+)"
        r"(keyword|stage|category|workflow_name)"
        r"[\"']?\s*>\s*([^<]*)",
        re.IGNORECASE,
    )

    @classmethod
    def _sanitize_list_lora_args(
        cls,
        keyword: str,
        stage: str,
        category: str,
        workflow_name: str,
    ) -> Tuple[str, str, str, str, List[str]]:
        """
        Clean leaked XML tool-call tags (e.g. `</parameter>\\n<parameter=workflow_name>\\n...`)
        emitted by buggy LLM XML parsers on empty string arguments, and recover any swallowed
        parameter values when the destination argument is empty.
        """
        fields: Dict[str, str] = {
            "keyword": str(keyword or ""),
            "stage": str(stage or ""),
            "category": str(category or ""),
            "workflow_name": str(workflow_name or ""),
        }
        notes: List[str] = []
        recovered: Dict[str, str] = {}

        for fname, raw_val in list(fields.items()):
            if not cls._XML_PARAM_TAG_RE.search(raw_val):
                continue
            for m in cls._XML_PARAM_KV_RE.finditer(raw_val):
                target_k = m.group(1).lower()
                target_v = m.group(2).strip()
                if target_v and target_k not in recovered:
                    recovered[target_k] = target_v
            cleaned = cls._XML_PARAM_TAG_RE.split(raw_val, maxsplit=1)[0].strip()
            fields[fname] = cleaned
            notes.append(f"stripped leaked XML tags from '{fname}'")

        for target_k, target_v in recovered.items():
            if not fields.get(target_k, "").strip():
                fields[target_k] = target_v
                notes.append(f"recovered '{target_k}'={target_v!r} from leaked XML tags")

        return (
            fields["keyword"],
            fields["stage"],
            fields["category"],
            fields["workflow_name"],
            notes,
        )

    async def list_local_loras(
        self,
        keyword: str = "",
        stage: str = "",
        category: str = "",
        workflow_name: str = "",
        __user__: Optional[Dict[str, Any]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> str:
        """
        Step 1: Inspect available workflow profiles, priority LoRAs, and available LoRA candidates.
        Uses distilled pairing_catalog.json when present (filtering by base model and NSFW settings without requiring physical folder reorganization),
        or falls back to ComfyUI's raw directory tree when no index is found.

        :param keyword: Optional filter for filenames, clean names, summaries, or categories. Omit instead of passing "".
        :param stage: Optional filter for base model or first-level stage directory. Omit instead of passing "".
        :param category: Optional category filter. Omit on the first call (do not pass "" or guess/translate category names). Copy an exact key from available_categories (both bare category keys and NSFW/<category> are supported).
        :param workflow_name: Optional workflow profile key. Omit to use the default workflow.
        """
        keyword, stage, category, workflow_name, xml_fix_notes = self._sanitize_list_lora_args(
            keyword, stage, category, workflow_name
        )
        if xml_fix_notes:
            logger.warning(
                "Sanitized leaked XML tool arguments in list_local_loras: %s",
                "; ".join(xml_fix_notes),
            )
        try:
            wf_name, profile, available_workflows = self._resolve_workflow_profile(
                workflow_name, __user__
            )
            route_map = self._parse_lora_node_map(profile.get("lora_node_map"))
            configured_fixed_loras = self._parse_fixed_loras(
                profile.get("fixed_loras"), wf_name=wf_name
            )
            configured_loaders = self._parse_model_loader_overrides(profile, wf_name=wf_name)
            configured_switches_cfg = self._parse_workflow_switches(
                profile.get("switches"), wf_name=wf_name
            )
        except ValueError as e:
            return str(e)

        neg_bound = self._has_negative_prompt_node(profile)

        if not route_map:
            no_lora_msg = (
                "No dynamic LoRA loader routes are configured in this workflow; "
                "configured fixed_lora entries will still load automatically. Omit them from selected_loras."
                if configured_fixed_loras
                else "No LoRA loaders are enabled in this workflow. Call generate_image_with_loras to generate with the base model only."
            )
            if not neg_bound:
                no_lora_msg += (
                    " This workflow has no negative_node_id bound (negative_prompt_bound=false): "
                    "omit `negative_prompt` when calling `generate_image_with_loras`."
                )
            no_lora_payload: Dict[str, Any] = {
                "active_workflow": wf_name,
                "negative_prompt_bound": neg_bound,
                "available_workflows": available_workflows,
                "message": no_lora_msg,
            }
            if configured_fixed_loras:
                catalog_tmp = await asyncio.to_thread(self._load_pairing_catalog)
                fixed_summary = []
                for fx in configured_fixed_loras:
                    fx_meta = await asyncio.to_thread(
                        self._extract_lora_info, fx["lora_name"], catalog_tmp
                    )
                    fx_eff_str = (
                        fx["strength"]
                        if fx["strength"] is not None
                        else self._parse_recommended_weight(
                            fx_meta.get("recommended_strength") or fx_meta.get("weight_range"),
                            default=0.75,
                        )
                    )
                    fx_entry: Dict[str, Any] = {
                        "node_id": fx["node_id"],
                        "lora_name": fx["lora_name"],
                        "strength": fx_eff_str,
                        "strength_pinned": fx["strength"] is not None,
                        "workflow_status": "FIXED_IN_PROFILE",
                        "trigger_words": fx_meta.get("trigger_words") or [],
                        "usage_instruction": (
                            "Always loaded by WORKFLOW_PROFILES (fixed_lora) with pinned strength. "
                            "Do NOT pass in selected_loras; include its trigger_words in the prompt. "
                            "Pass it in disable_loras on generate_image_with_loras if the user wants it turned off (e.g. conflicting style)."
                            if fx["strength"] is not None
                            else f"Always loaded by WORKFLOW_PROFILES (fixed_lora) with blank strength (auto-defaults to {fx_eff_str}). "
                            "Include its trigger_words in the prompt; optionally pass it in selected_loras with an explicit strength to set a better strength, "
                            "or pass it in disable_loras on generate_image_with_loras if the user wants it turned off (e.g. conflicting style)."
                        ),
                    }
                    if fx_meta.get("weight_range"):
                        fx_entry["weight_range"] = fx_meta["weight_range"]
                    if fx["desc"]:
                        fx_entry["desc"] = fx["desc"]
                    fixed_summary.append(fx_entry)
                no_lora_payload["configured_fixed_loras"] = fixed_summary
            if configured_loaders:
                no_lora_payload["configured_model_loaders"] = configured_loaders
            if configured_switches_cfg:
                wf_json_tmp: Optional[Dict[str, Any]] = None
                wf_path_str_tmp = str(profile.get("workflow_path") or "").strip()
                wf_path_tmp = self._resolve_workflow_path(wf_path_str_tmp)
                if wf_path_tmp is not None and wf_path_tmp.is_file():
                    try:
                        wf_json_tmp = json.loads(wf_path_tmp.read_text(encoding="utf-8"))
                    except Exception:
                        wf_json_tmp = None
                no_lora_payload["workflow_switches"] = self._inspect_workflow_switches(
                    wf_json_tmp, profile, wf_name=wf_name
                )
            return json.dumps(no_lora_payload, ensure_ascii=False)

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"[{wf_name}] Checking priority LoRAs and loading LoRA index...",
                        "done": False,
                    },
                }
            )
        try:
            lora_map = await asyncio.to_thread(self._get_comfy_lora_map)
        except Exception as e:
            return f"Could not retrieve the LoRA list from ComfyUI: {e}"

        catalog_map = await asyncio.to_thread(self._load_pairing_catalog)

        wf_loras: Dict[str, Dict[str, Any]] = {}
        wf_path_str = str(profile.get("workflow_path") or "").strip()
        wf_path = self._resolve_workflow_path(wf_path_str)
        if wf_path is not None and wf_path.is_file():
            try:
                wf_json = json.loads(wf_path.read_text(encoding="utf-8"))
                wf_loras = self._inspect_workflow_loras(wf_json, route_map)
            except Exception:
                pass

        priority_list: List[Dict[str, Any]] = []
        for nk, wf_item in wf_loras.items():
            resolved_exact = self._resolve_exact_lora(wf_item["raw_lora"], lora_map)
            canonical_name = resolved_exact or lora_map.get(nk, wf_item["raw_lora"])
            meta = await asyncio.to_thread(
                self._extract_lora_info, canonical_name, catalog_map
            )
            if resolved_exact is None:
                meta["missing_in_comfyui"] = True
                meta["workflow_status"] = (
                    "ACTIVE_IN_WORKFLOW" if wf_item["is_on"] else "DISABLED_PRESET_IN_WORKFLOW"
                )
                if wf_item["is_on"]:
                    meta["workflow_strength"] = wf_item["strength"]
                else:
                    meta["preset_strength"] = wf_item["strength"]
                meta["usage_instruction"] = (
                    "Stale/missing in ComfyUI's live LoraLoader list (not found on disk or ComfyUI needs refresh). "
                    "Do NOT pass this path to get_lora_details or selected_loras; pick valid LoRAs from other_available_loras instead."
                )
            elif wf_item["is_on"]:
                meta["workflow_status"] = "ACTIVE_IN_WORKFLOW"
                meta["workflow_strength"] = wf_item["strength"]
                meta["usage_instruction"] = (
                    "Enabled by default in this workflow. Include its trigger_words in the prompt; do not add it again to selected_loras "
                    "unless the user explicitly asks to change its strength (pass {\"lora_name\": \"<exact_path>\", \"strength\": <number>}). "
                    "Pass it in disable_loras on generate_image_with_loras if the user wants it turned off (e.g. conflicting style)."
                )
            else:
                meta["workflow_status"] = "DISABLED_PRESET_IN_WORKFLOW"
                meta["preset_strength"] = wf_item["strength"]
                meta["usage_instruction"] = (
                    "Priority candidate in this workflow (currently disabled). If relevant, add it to selected_loras "
                    "(omit strength to preserve its configured strength, or pass an explicit `strength` if the user asks for a specific weight)."
                )
            priority_list.append(meta)

        fixed_payload_entries: List[Dict[str, Any]] = []
        if configured_fixed_loras:
            priority_by_nk: Dict[str, Dict[str, Any]] = {
                str(item.get("lora_name", "")).replace("\\", "/").lower(): item
                for item in priority_list
            }
            for fx in configured_fixed_loras:
                resolved_exact = self._resolve_exact_lora(fx["lora_name"], lora_map)
                canonical_name = resolved_exact or lora_map.get(fx["norm_key"], fx["lora_name"])
                fx_meta = await asyncio.to_thread(
                    self._extract_lora_info, canonical_name, catalog_map
                )
                fx_eff_str = (
                    fx["strength"]
                    if fx["strength"] is not None
                    else self._parse_recommended_weight(
                        fx_meta.get("recommended_strength") or fx_meta.get("weight_range"),
                        default=0.75,
                    )
                )
                fx_meta["workflow_status"] = "FIXED_IN_PROFILE"
                fx_meta["workflow_strength"] = fx_eff_str
                fx_meta["fixed_node_id"] = fx["node_id"]
                if fx["desc"]:
                    fx_meta["desc"] = fx["desc"]
                if resolved_exact is None:
                    fx_meta["missing_in_comfyui"] = True
                    fx_meta["usage_instruction"] = (
                        "Configured as fixed_lora in WORKFLOW_PROFILES, but NOT found in ComfyUI's live LoraLoader list. "
                        "Generation will abort until the path is fixed or ComfyUI refreshes."
                    )
                elif fx["strength"] is not None:
                    fx_meta["usage_instruction"] = (
                        "Always loaded by WORKFLOW_PROFILES (fixed_lora) with pinned strength. Do NOT add it again to selected_loras; "
                        "include its trigger_words in the prompt. Pass it in disable_loras on generate_image_with_loras if the user wants it turned off (e.g. conflicting style)."
                    )
                else:
                    fx_meta["strength_pinned"] = False
                    fx_meta["usage_instruction"] = (
                        f"Always loaded by WORKFLOW_PROFILES (fixed_lora) with blank strength (auto-defaults to {fx_eff_str}). "
                        "Include its trigger_words in the prompt; optionally pass it in selected_loras with an explicit strength to set a better strength, "
                        "or pass it in disable_loras on generate_image_with_loras if the user wants it turned off (e.g. conflicting style)."
                    )
                canon_nk = canonical_name.replace("\\", "/").lower()
                if canon_nk in priority_by_nk:
                    priority_by_nk[canon_nk].clear()
                    priority_by_nk[canon_nk].update(fx_meta)
                else:
                    priority_list.append(fx_meta)
                    priority_by_nk[canon_nk] = fx_meta
                fx_summary: Dict[str, Any] = {
                    "node_id": fx["node_id"],
                    "lora_name": canonical_name,
                    "strength": fx_eff_str,
                }
                if fx_meta.get("weight_range"):
                    fx_summary["weight_range"] = fx_meta["weight_range"]
                if fx["desc"]:
                    fx_summary["desc"] = fx["desc"]
                if resolved_exact is None:
                    fx_summary["missing_in_comfyui"] = True
                fixed_payload_entries.append(fx_summary)

        kw = keyword.strip().lower()
        stage_kw = stage.strip().lower()
        cat_kw = category.strip().lower()

        supported_stages = {
            cfg["folder"]: (cfg["desc"] or f"Mapped to workflow node {cfg['node_id']}")
            for cfg in route_map.values()
        }

        # ---------------------------------------------------------------------
        # Mode A: Indexed catalog mode (pairing_catalog.json available)
        # ---------------------------------------------------------------------
        if catalog_map:
            categories_meta = await asyncio.to_thread(self._load_categories_metadata)
            grouped_catalog: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
            other_count = 0
            available_categories: Dict[str, int] = {}
            skipped_missing_or_unrouted = 0

            for norm_key, entry in sorted(catalog_map.items()):
                if norm_key in wf_loras:
                    continue
                # Only list LoRAs that actually exist in ComfyUI's LoraLoader list
                if norm_key not in lora_map:
                    skipped_missing_or_unrouted += 1
                    continue

                card = entry.get("card") or {}
                is_nsfw = bool(card.get("is_nsfw", False))
                if not self.valves.ENABLE_NSFW_LORAS and is_nsfw:
                    continue

                route_cfg = self._resolve_route_for_lora(norm_key, route_map, card)
                if not route_cfg:
                    skipped_missing_or_unrouted += 1
                    continue

                base_model = str(card.get("base_model") or "Unknown")
                cat_name = str(card.get("category") or "Concept_Other")
                clean_name = str(card.get("clean_name") or Path(norm_key).stem)
                summary = str(card.get("summary") or "")
                weight = str(card.get("recommended_weight") or "0.8")
                weight_range = self._format_weight_range(card.get("weight_range"))
                triggers = card.get("trigger_words") or []
                real_rel_path = lora_map[norm_key]
                display_cat = f"NSFW/{cat_name}" if is_nsfw else cat_name
                available_categories[display_cat] = (
                    available_categories.get(display_cat, 0) + 1
                )

                if stage_kw and stage_kw not in base_model.lower() and stage_kw not in norm_key:
                    continue
                if cat_kw and cat_kw not in display_cat.lower():
                    continue
                if kw:
                    searchable = f"{norm_key} {clean_name} {display_cat} {summary} {' '.join(map(str, triggers))}".lower()
                    if kw not in searchable:
                        continue

                candidate_item: Dict[str, Any] = {
                    "lora_name": real_rel_path,
                    "name": clean_name,
                    "weight": weight,
                    "summary": summary,
                }
                if weight_range:
                    candidate_item["weight_range"] = weight_range
                grouped_catalog.setdefault(base_model, {}).setdefault(display_cat, []).append(
                    candidate_item
                )
                other_count += 1

            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": f"[{wf_name}] Index loaded ({len(priority_list)} priority LoRAs, {other_count} indexed candidates).",
                            "done": True,
                        },
                    }
                )

            sorted_categories = dict(sorted(available_categories.items()))
            res_policy = self._build_resolution_policy_info()
            lora_sel_policy = self._build_lora_selection_policy_info()
            next_step_text = (
                "1) Each item in other_available_loras already includes its exact `lora_name` (rel_path), `weight`, and `summary` (plus optional `weight_range` for slider/range LoRAs). "
                "2) You may optionally call `get_lora_details(lora_names=[...])` to inspect exact trigger words, or pass `selected_loras` directly to `generate_image_with_loras` "
                "(missing trigger words and recommended weights from the index are injected automatically; whenever the user specifies a LoRA weight or `weight_range` is present, "
                "pass `{\"lora_name\": \"<exact_path>\", \"strength\": <number>}`—use key `strength`, NOT `weight`—including 0 or negative values when appropriate). "
                f"Follow lora_selection_policy (mode='{lora_sel_policy['mode']}'): {lora_sel_policy['instruction']}"
            )
            if res_policy.get("mode") == "megapixel":
                mp_hint = res_policy.get("megapixel")
                next_step_text += (
                    f" 3) REQUIRED for resolution_policy.mode='megapixel' (~{mp_hint} MP): pass BOTH `width` and `height`; "
                    f"{self._MEGAPIXEL_RATIO_HINT}"
                )
            if not neg_bound:
                next_step_text += (
                    " This workflow has no negative_node_id bound (negative_prompt_bound=false): "
                    "omit `negative_prompt` when calling `generate_image_with_loras`."
                )
            payload: Dict[str, Any] = {
                "mode": "indexed_catalog",
                "active_workflow": wf_name,
                "negative_prompt_bound": neg_bound,
                "resolution_policy": res_policy,
                "lora_selection_policy": lora_sel_policy,
                "available_workflows": available_workflows,
                "supported_stages": supported_stages,
                "nsfw_enabled": bool(self.valves.ENABLE_NSFW_LORAS),
                "available_categories": sorted_categories,
                "priority_workflow_loras": priority_list,
                "other_available_count": other_count,
                "other_available_loras": grouped_catalog,
                "next_step": next_step_text,
            }
            if categories_meta:
                bare_cats = {
                    cat_key[5:] if cat_key.startswith("NSFW/") else cat_key
                    for cat_key in sorted_categories
                }
                category_descriptions = {
                    cat_key: categories_meta[cat_key]
                    for cat_key in sorted(bare_cats)
                    if cat_key in categories_meta
                }
                if category_descriptions:
                    payload["category_descriptions"] = category_descriptions

            if other_count == 0:
                has_filters = bool(kw or stage_kw or cat_kw)
                if has_filters:
                    payload["active_filters"] = {
                        "keyword": kw,
                        "stage": stage_kw,
                        "category": cat_kw,
                    }
                    if available_categories:
                        payload["filter_hint"] = (
                            "No LoRAs matched the active filters above "
                            "(note: `available_categories` already lists routed, valid LoRAs for this workflow). "
                            "Inspect `active_filters` for unexpected characters, then retry while omitting "
                            "`keyword`, `stage`, and `category` (do not pass empty strings) or copy an exact key from available_categories."
                        )
                    else:
                        payload["skipped_missing_or_unrouted"] = skipped_missing_or_unrouted
                        payload["filter_hint"] = (
                            "No LoRAs matched the current filters and no routed LoRAs were found for this workflow."
                        )
                else:
                    payload["skipped_missing_or_unrouted"] = skipped_missing_or_unrouted
                    payload["filter_hint"] = (
                        "No LoRAs matched the current filters. "
                        "Retry while omitting `keyword`, `stage`, and `category` (do not pass empty strings) to list all available LoRAs, "
                        "or copy an exact key from available_categories."
                    )
        # ---------------------------------------------------------------------
        # Mode B: Fallback raw directory tree mode (no pairing_catalog.json)
        # ---------------------------------------------------------------------
        else:
            grouped_tree: Dict[str, Dict[str, List[str]]] = {}
            other_count = 0

            for norm_key, raw_name in sorted(lora_map.items()):
                if norm_key in wf_loras:
                    continue

                route_cfg = self._resolve_route_for_lora(norm_key, route_map, None)
                if not route_cfg:
                    continue

                norm_parts = Path(norm_key).parts
                top_folder_lower = norm_parts[0] if len(norm_parts) >= 2 else "root"
                item_category = (
                    "/".join(norm_parts[1:-1]) if len(norm_parts) >= 3 else "General/Uncategorized"
                )

                if stage_kw and stage_kw not in top_folder_lower:
                    continue
                if cat_kw and cat_kw not in item_category.lower():
                    continue
                if kw and kw not in norm_key:
                    continue

                orig_parts = Path(raw_name.replace("\\", "/")).parts
                disp_stage = orig_parts[0] if len(orig_parts) >= 2 else "root"
                disp_cat = (
                    "/".join(orig_parts[1:-1]) if len(orig_parts) >= 3 else "General/Uncategorized"
                )

                grouped_tree.setdefault(disp_stage, {}).setdefault(disp_cat, []).append(
                    raw_name
                )
                other_count += 1

            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": f"[{wf_name}] Fallback scan complete ({len(priority_list)} priority LoRAs, {other_count} directory entries).",
                            "done": True,
                        },
                    }
                )

            res_policy = self._build_resolution_policy_info()
            lora_sel_policy = self._build_lora_selection_policy_info()
            next_step_text = (
                "1) If using only priority_workflow_loras, whose trigger words are included, call generate_image_with_loras directly. "
                "2) Before using additional LoRAs from other_available_directory_tree, call get_lora_details(lora_names=[...]) to retrieve their trigger words and recommended strengths. "
                "3) Pass the same workflow_name to generate_image_with_loras. "
                f"Follow lora_selection_policy (mode='{lora_sel_policy['mode']}'): {lora_sel_policy['instruction']}"
            )
            if res_policy.get("mode") == "megapixel":
                mp_hint = res_policy.get("megapixel")
                next_step_text += (
                    f" 4) REQUIRED for resolution_policy.mode='megapixel' (~{mp_hint} MP): pass BOTH `width` and `height`; "
                    f"{self._MEGAPIXEL_RATIO_HINT}"
                )
            if not neg_bound:
                next_step_text += (
                    " This workflow has no negative_node_id bound (negative_prompt_bound=false): "
                    "omit `negative_prompt` when calling `generate_image_with_loras`."
                )
            payload = {
                "mode": "fallback_raw_list",
                "note": "pairing_catalog.json was not found; showing raw ComfyUI directory entries. Run lora_organizer to unlock distilled summaries, NSFW filtering, and automatic trigger word injection.",
                "active_workflow": wf_name,
                "negative_prompt_bound": neg_bound,
                "resolution_policy": res_policy,
                "lora_selection_policy": lora_sel_policy,
                "available_workflows": available_workflows,
                "supported_stages": supported_stages,
                "priority_workflow_loras": priority_list,
                "other_available_count": other_count,
                "other_available_directory_tree": grouped_tree,
                "next_step": next_step_text,
            }

        sampler_info = {}
        wf_json_inspect: Optional[Dict[str, Any]] = None
        if wf_path.exists():
            try:
                wf_json_inspect = json.loads(wf_path.read_text(encoding="utf-8"))
                sampler_info["workflow_samplers"] = self._inspect_workflow_samplers(
                    wf_json_inspect, profile
                )
                sampler_info["valid_sampler_options"] = await asyncio.to_thread(
                    self._get_ksampler_options
                )
            except Exception:
                pass
        payload["sampler_tuning_info"] = sampler_info
        if fixed_payload_entries:
            payload["configured_fixed_loras"] = fixed_payload_entries
        if configured_loaders:
            payload["configured_model_loaders"] = configured_loaders
        if configured_switches_cfg:
            payload["workflow_switches"] = self._inspect_workflow_switches(
                wf_json_inspect, profile, wf_name=wf_name
            )

        return json.dumps(payload, ensure_ascii=False)

    async def get_lora_details(
        self,
        lora_names: List[str],
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> str:
        """
        Step 2: Read detailed metadata (trigger words, recommended strengths, and distilled summaries)
        for selected LoRAs.
        :param lora_names: Paths or names of selected LoRAs.
        """
        if not lora_names:
            return "Pass at least one lora_name to look up."

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"Reading metadata for {len(lora_names)} selected LoRAs...",
                        "done": False,
                    },
                }
            )

        try:
            lora_map = await asyncio.to_thread(self._get_comfy_lora_map)
        except Exception as e:
            return f"Could not retrieve the LoRA list from ComfyUI: {e}"

        catalog_map = await asyncio.to_thread(self._load_pairing_catalog)
        details: List[Dict[str, Any]] = []
        seen = set()

        for req in lora_names:
            exact = self._resolve_exact_lora(req, lora_map)
            if not exact:
                err_entry: Dict[str, Any] = {
                    "requested": req,
                    "error": (
                        "LoRA not found in ComfyUI's live /object_info/LoraLoader list. "
                        "Do NOT invent or reconstruct LoRA paths—copy exact `lora_name` values verbatim from the latest `list_local_loras` result "
                        "(or refresh/restart ComfyUI if files were recently moved)."
                    ),
                }
                suggestions = self._suggest_similar_loras(req, lora_map, limit=3)
                if suggestions:
                    err_entry["did_you_mean"] = suggestions
                details.append(err_entry)
                continue

            nk = exact.replace("\\", "/").lower()
            if nk not in seen:
                seen.add(nk)
                info = await asyncio.to_thread(
                    self._extract_lora_info, exact, catalog_map
                )
                details.append(info)

                if nk.endswith(".safetensors") and not nk.endswith("_face.safetensors"):
                    paired_face = nk.replace(".safetensors", "_face.safetensors")
                    if paired_face in lora_map and paired_face not in seen:
                        seen.add(paired_face)
                        face_info = await asyncio.to_thread(
                            self._extract_lora_info, lora_map[paired_face], catalog_map
                        )
                        face_info["auto_paired_note"] = (
                            "This companion face LoRA is mounted automatically during generation. Include its trigger_words in the prompt."
                        )
                        details.append(face_info)

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": "Selected LoRA metadata lookup complete.",
                        "done": True,
                    },
                }
            )

        payload = {
            "next_step": "Work all trigger_words from active LoRAs, including workflow and selected LoRAs, naturally into the English prompt, then call `generate_image_with_loras`.",
            "selected_loras_metadata": details,
        }
        return json.dumps(payload, ensure_ascii=False)

    async def export_lora_recipe(
        self,
        title: str = "",
        loras_json: str = "",
        prompt: str = "",
        negative_prompt: str = "",
        steps: int = 28,
        sampler: str = "euler",
        scheduler: str = "normal",
        cfg_scale: float = 5.0,
        seed: int = -1,
        width: int = 832,
        height: int = 1216,
        base_model: str = "",
        __user__: Optional[Dict[str, Any]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Export the selected LoRA combination and strengths as a downloadable .recipe.json file for ComfyUI-Lora-Manager.
        Leave loras_json blank to inherit the LoRAs, strengths, and generation settings from the latest successful image in this chat.

        :param title: Short, descriptive recipe title.
        :param loras_json: JSON array of objects containing lora_name (or name) and strength. Leave blank to use the latest generation snapshot.
        :param prompt: Positive prompt. Leave blank to inherit the latest prompt.
        :param negative_prompt: Optional negative prompt.
        :param steps: Sampling steps.
        :param sampler: Sampler name.
        :param scheduler: Scheduler name.
        :param cfg_scale: CFG scale.
        :param seed: Random seed.
        :param width: Image width.
        :param height: Image height.
        :param base_model: Base model architecture, inferred from local metadata when omitted.
        """
        snap = self._last_generation_snapshot or {}
        raw_loras: List[Dict[str, Any]] = []

        if loras_json and str(loras_json).strip():
            try:
                parsed = (
                    json.loads(loras_json)
                    if isinstance(loras_json, str)
                    else loras_json
                )
                if not isinstance(parsed, list):
                    return "Export failed: loras_json must be a JSON array."
                raw_loras = parsed
            except Exception as e:
                return f"Export failed: could not parse loras_json ({e})."
        elif snap.get("applied_loras"):
            raw_loras = list(snap["applied_loras"])

        if not raw_loras:
            return "Export failed: no LoRA list was provided and this chat has no recent generation snapshot to inherit."

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": "Matching local LoRA hashes and metadata, then creating the recipe file...",
                        "done": False,
                    },
                }
            )

        recipe_loras: List[Dict[str, Any]] = []
        inferred_base_model = base_model.strip()

        for item in raw_loras:
            if not isinstance(item, dict):
                continue
            raw_name = str(
                item.get("lora_name")
                or item.get("name")
                or item.get("file_name")
                or ""
            ).strip()
            if not raw_name:
                continue

            strength = float(item.get("strength", item.get("model_strength", 0.75)))
            meta = await asyncio.to_thread(
                self._find_lora_metadata_for_recipe, raw_name
            )

            if not inferred_base_model and meta.get("base_model"):
                inferred_base_model = meta["base_model"]

            recipe_loras.append(
                {
                    "name": meta["modelName"] or meta["file_name"],
                    "file_name": meta["file_name"],
                    "hash": meta["hash"],
                    "strength": round(strength, 4),
                    "modelVersionId": meta["modelVersionId"],
                    "modelName": meta["modelName"],
                    "modelVersionName": meta["modelVersionName"],
                    "isDeleted": False,
                    "exclude": False,
                }
            )

        if not recipe_loras:
            return "Export failed: no valid LoRA entries could be parsed."

        final_prompt = prompt.strip() or str(snap.get("prompt", ""))
        final_w = int(width) if width != 832 or not snap.get("width") else int(snap["width"])
        final_h = int(height) if height != 1216 or not snap.get("height") else int(snap["height"])
        snap_seed = snap.get("seed")
        final_seed = (
            int(seed)
            if seed != -1
            else (int(snap_seed) if snap_seed is not None else -1)
        )
        final_steps = int(steps)
        final_cfg = float(cfg_scale)
        final_sampler = sampler
        final_scheduler = scheduler

        # Apply sampler overrides from the generation snapshot when no explicit values were supplied.
        snap_overrides = snap.get("sampler_overrides")
        if isinstance(snap_overrides, dict) and snap_overrides:
            first_cfg = (
                next(iter(snap_overrides.values()))
                if any(isinstance(v, dict) for v in snap_overrides.values())
                else snap_overrides
            )
            if isinstance(first_cfg, dict):
                if steps == 28 and "steps" in first_cfg:
                    final_steps = int(first_cfg["steps"])
                if cfg_scale == 5.0 and "cfg" in first_cfg:
                    final_cfg = float(first_cfg["cfg"])
                if sampler == "euler" and "sampler_name" in first_cfg:
                    final_sampler = str(first_cfg["sampler_name"])
                if scheduler == "normal" and "scheduler" in first_cfg:
                    final_scheduler = str(first_cfg["scheduler"])

        final_title = (
            title.strip()
            or f"LoRA_Recipe_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        )
        safe_title = (
            "".join(c if c.isalnum() or c in "-_" else "_" for c in final_title).strip(
                "_"
            )
            or "exported_recipe"
        )
        recipe_id = str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        recipe_payload = {
            "id": recipe_id,
            "title": final_title,
            "folder": "",
            "base_model": inferred_base_model,
            "loras": recipe_loras,
            "gen_params": {
                "prompt": final_prompt,
                "negative_prompt": negative_prompt,
                "steps": final_steps,
                "sampler": final_sampler,
                "scheduler": final_scheduler,
                "cfg_scale": final_cfg,
                "seed": final_seed,
                "size": f"{final_w}x{final_h}",
            },
            "tags": [],
            "source_path": "",
            "created_date": now_iso,
            "modified": time.time(),
        }

        json_bytes = json.dumps(recipe_payload, ensure_ascii=False, indent=2).encode(
            "utf-8"
        )
        filename = f"{safe_title}.recipe.json"

        # 1. Also save to the configured ComfyUI-Lora-Manager recipes directory, when set.
        local_saved_msg = ""
        export_dir_str = (self.valves.RECIPE_EXPORT_DIR or "").strip()
        if export_dir_str:
            export_dir = Path(export_dir_str)
            if export_dir.exists() and export_dir.is_dir():
                local_target = export_dir / f"{recipe_id}.recipe.json"
                await asyncio.to_thread(local_target.write_bytes, json_bytes)
                local_saved_msg = f"\n- Also saved to the configured ComfyUI-Lora-Manager directory: `{local_target}`"

        # 2. Register the recipe with Open WebUI and attach only the newly generated file.
        user_id = (__user__ or {}).get("id", "system")
        download_url = await asyncio.to_thread(
            self._save_downloadable_recipe_file, filename, json_bytes, user_id
        )

        recipe_file_obj = {
            "type": "file",
            "url": download_url,
            "name": filename,
        }

        if __event_emitter__:
            turn_key, has_unique_turn_id = self._build_turn_key(
                __user__=__user__,
                __messages__=__messages__,
                __chat_id__=__chat_id__,
                __message_id__=__message_id__,
                __metadata__=__metadata__,
            )
            turn_state = self._get_turn_state(turn_key, has_unique_turn_id)
            await self._emit_turn_files(
                turn_key,
                turn_state,
                [recipe_file_obj],
                __event_emitter__,
                __chat_id__=__chat_id__,
                __message_id__=__message_id__,
                __metadata__=__metadata__,
            )
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"Recipe file {filename} is ready.",
                        "done": True,
                    },
                }
            )

        lines = [
            f"Created ComfyUI-Lora-Manager recipe: **[{filename}]({download_url})**{local_saved_msg}",
            "Included LoRAs:",
        ]
        for l_item in recipe_loras:
            hash_tip = (
                f"SHA256: `{l_item['hash'][:10]}...`"
                if l_item["hash"]
                else "No local SHA-256 was found; import will match by filename."
            )
            lines.append(
                f"- `{l_item['file_name']}` | strength: `{l_item['strength']}` ({hash_tip})"
            )

        return "\n".join(lines)

    async def read_lora_recipe(
        self,
        workflow_name: str = "",
        recipe_json_text: str = "",
        __user__: Optional[Dict[str, Any]] = None,
        __files__: Optional[List[Dict[str, Any]]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> str:
        """
        Parse an attached ComfyUI-Lora-Manager .recipe.json, .json file, or .webp/.png recipe card.
        Returns matching LoRA paths, strengths, trigger words, and the original prompt for image generation.

        :param workflow_name: Optional workflow profile key used to validate LoRA node routing.
        :param recipe_json_text: Optional recipe JSON pasted into the message instead of attached as a file.
        """
        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": "Parsing the recipe file and matching local LoRAs...",
                        "done": False,
                    },
                }
            )

        recipe_data: Optional[Dict[str, Any]] = None
        source_filename = "inline_recipe.json"

        # 1. Read conversation attachments first.
        candidates = await asyncio.to_thread(
            self._collect_attachment_candidates, __files__, __messages__
        )
        parse_errors: List[str] = []
        for fname, raw_bytes in candidates:
            try:
                parsed = await asyncio.to_thread(
                    self._parse_recipe_bytes, fname, raw_bytes
                )
                if isinstance(parsed, dict) and parsed.get("loras"):
                    recipe_data = parsed
                    source_filename = fname
                    break
            except Exception as e:
                parse_errors.append(f"{fname}: {e}")

        # 2. Fall back to JSON text pasted into the message.
        if recipe_data is None and recipe_json_text and recipe_json_text.strip():
            try:
                parsed = json.loads(recipe_json_text.strip())
                if isinstance(parsed, dict) and parsed.get("loras"):
                    recipe_data = parsed
            except Exception as e:
                parse_errors.append(f"recipe_json_text: {e}")

        if recipe_data is None:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "No valid recipe file was found.", "done": True},
                    }
                )
            detail = f" (details: {'; '.join(parse_errors)})" if parse_errors else ""
            return f"No valid ComfyUI-Lora-Manager recipe attachment was found. Supported formats: `.recipe.json`, `.json`, or `.webp`/`.png` images with embedded metadata.{detail}"

        # Get the current workflow routing and ComfyUI LoRA list to normalize paths.
        route_map: Dict[str, Dict[str, str]] = {}
        wf_name = ""
        try:
            wf_name, profile, _ = self._resolve_workflow_profile(
                workflow_name, __user__
            )
            route_map = self._parse_lora_node_map(profile.get("lora_node_map"))
        except Exception:
            pass

        lora_map: Dict[str, str] = {}
        try:
            lora_map = await asyncio.to_thread(self._get_comfy_lora_map)
        except Exception:
            pass

        catalog_map = await asyncio.to_thread(self._load_pairing_catalog)

        raw_loras = recipe_data.get("loras") or []
        selected_loras_for_gen: List[Dict[str, Any]] = []
        detailed_items: List[Dict[str, Any]] = []
        all_triggers: List[str] = []
        unmatched_items: List[str] = []

        for entry in raw_loras:
            if not isinstance(entry, dict):
                continue
            if entry.get("exclude") or entry.get("isDeleted"):
                continue

            lora_hash = str(entry.get("hash", "")).strip()
            file_name = str(
                entry.get("file_name") or entry.get("name") or ""
            ).strip()
            strength = float(entry.get("strength", entry.get("model_strength", 0.75)))

            # 1) Match the local file by SHA-256; 2) fall back to filename/catalog matching.
            local_match = (
                await asyncio.to_thread(self._find_lora_by_hash, lora_hash)
                if lora_hash
                else None
            )
            if not local_match and file_name:
                meta = await asyncio.to_thread(
                    self._find_lora_metadata_for_recipe, file_name
                )
                if meta.get("rel_path") and meta["rel_path"] != file_name:
                    local_match = meta

            cand_path = local_match["rel_path"] if local_match else file_name
            canonical_path = (
                self._resolve_exact_lora(cand_path, lora_map)
                if lora_map and cand_path
                else None
            ) or (
                self._resolve_exact_lora(file_name, lora_map)
                if lora_map and file_name
                else None
            )

            final_lora_path = canonical_path or cand_path
            triggers = (
                list(local_match.get("trained_words", []))
                if local_match
                else []
            )
            if not triggers and final_lora_path:
                extra_info = await asyncio.to_thread(
                    self._extract_lora_info, final_lora_path, catalog_map
                )
                triggers = extra_info.get("trigger_words", [])

            all_triggers.extend(triggers)

            # Validate the loader node in the current workflow.
            nk_final = final_lora_path.replace("\\", "/").lower()
            card_entry = catalog_map.get(nk_final, {}).get("card")
            route_cfg = self._resolve_route_for_lora(nk_final, route_map, card_entry)

            if not canonical_path and lora_map:
                unmatched_items.append(file_name or lora_hash)

            selected_loras_for_gen.append(
                {
                    "lora_name": final_lora_path,
                    "strength": round(strength, 4),
                }
            )
            detailed_items.append(
                {
                    "lora_name": final_lora_path,
                    "strength": round(strength, 4),
                    "matched_in_comfyui": bool(canonical_path) if lora_map else True,
                    "target_stage": route_cfg["folder"] if route_cfg else "Unmapped",
                    "target_node_id": route_cfg["node_id"] if route_cfg else None,
                    "trigger_words": triggers,
                }
            )

        gen_params = recipe_data.get("gen_params") or {}
        size_str = str(gen_params.get("size", "")).lower()
        parsed_w, parsed_h = 832, 1216
        if "x" in size_str:
            try:
                w_part, h_part = size_str.split("x", 1)
                parsed_w, parsed_h = int(w_part.strip()), int(h_part.strip())
            except Exception:
                pass

        neg_bound = self._has_negative_prompt_node(profile)
        res_policy = self._build_resolution_policy_info()
        recipe_next_step = (
            "Call `generate_image_with_loras` and pass `selected_loras_for_generate_image` unchanged as `selected_loras` "
            "(preserve each exact strength unless the user asks to change it). Include `all_trigger_words` in the English prompt."
        )
        if res_policy.get("mode") == "megapixel":
            mp_hint = res_policy.get("megapixel")
            recipe_next_step += (
                f" REQUIRED for resolution_policy.mode='megapixel' (~{mp_hint} MP): pass BOTH `width` and `height`; "
                f"{self._MEGAPIXEL_RATIO_HINT}"
            )
        if not neg_bound:
            recipe_next_step += (
                " This workflow has no negative_node_id bound (negative_prompt_bound=false): "
                "omit `negative_prompt` when calling `generate_image_with_loras`."
            )
        result_payload: Dict[str, Any] = {
            "source_file": source_filename,
            "recipe_title": recipe_data.get("title", source_filename),
            "base_model": recipe_data.get("base_model", ""),
            "active_workflow": wf_name,
            "negative_prompt_bound": neg_bound,
            "resolution_policy": res_policy,
            "selected_loras_for_generate_image": selected_loras_for_gen,
            "detailed_loras": detailed_items,
            "all_trigger_words": list(dict.fromkeys(all_triggers)),
            "recipe_gen_params": {
                "prompt": gen_params.get("prompt", ""),
                "negative_prompt": gen_params.get("negative_prompt", ""),
                "width": parsed_w,
                "height": parsed_h,
                "steps": gen_params.get("steps"),
                "sampler": gen_params.get("sampler"),
                "scheduler": gen_params.get("scheduler"),
                "cfg_scale": gen_params.get("cfg_scale"),
                "seed": gen_params.get("seed"),
            },
            "next_step": recipe_next_step,
        }
        if unmatched_items:
            result_payload["warning_unmatched_loras"] = unmatched_items

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"Recipe parsing complete: {len(selected_loras_for_gen)} LoRAs found.",
                        "done": True,
                    },
                }
            )

        return json.dumps(result_payload, ensure_ascii=False)

    async def generate_image_with_loras(
        self,
        prompt: str,
        width: Optional[int] = None,
        height: Optional[int] = None,
        count: int = 1,
        selected_loras: List[Any] = [],
        workflow_name: str = "",
        allow_regenerate: bool = False,
        seed: Optional[int] = None,
        sampler_overrides: Optional[Dict[str, Any]] = None,
        negative_prompt: Optional[str] = None,
        verbatim: bool = False,
        switches: Optional[Dict[str, Any]] = None,
        disable_loras: Optional[List[str]] = None,
        inject_triggers: bool = True,
        skip_triggers: Optional[List[str]] = None,
        __user__: Optional[Dict[str, Any]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
        __files__: Optional[List[Dict[str, Any]]] = None,
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Step 3: Generate images through ComfyUI using the selected workflow profile, prompt, and LoRAs.
        Automatically injects missing trigger words and recommended weights from pairing_catalog.json when available.
        :param prompt: Positive image prompt, including trigger words for all active LoRAs. When the user supplies a finished prompt or asks to use their prompt directly without rewriting, set verbatim=True and copy the positive prompt word-for-word (preserving exact English casing, punctuation, newlines, and weight syntax like (xxx:1.2) or [a:b:0.5]). When the user's input contains labeled positive/negative sections (e.g. Positive:/Negative:, 正向：/负向：, Prompt:/Neg:, Negative prompt:, or clearly separated prompt blocks), strip only the section labels and pass positive and negative parts separately into prompt and negative_prompt without mixing them.
        :param width: Optional aspect-ratio reference width (integer >= 64). Check `resolution_policy.mode` FIRST: when it is `'megapixel'`, pass BOTH `width` and `height` matching the composition's best aspect ratio (e.g., 21:9 ultrawide/cinematic, 16:9 wide, 3:2 or 4:3 classic horizontal, 1:1 square, 3:4 or 2:3 portrait, 9:16 tall vertical; any integers >=64 work such as ratio x100)—the tool rescales them to the target MP automatically (aligned to 16). In `'fixed_valve'`, `'megapixel_with_ratio'`, `'aspect_ratio'`, or `'default'` mode, omit both unless the user explicitly asks to change the ratio or size. Never pass only one of `width` or `height`.
        :param height: Optional aspect-ratio reference height (integer >= 64). Check `resolution_policy.mode` FIRST: when it is `'megapixel'`, pass BOTH `width` and `height` matching the composition's best aspect ratio (e.g., 21:9 ultrawide/cinematic, 16:9 wide, 3:2 or 4:3 classic horizontal, 1:1 square, 3:4 or 2:3 portrait, 9:16 tall vertical; any integers >=64 work such as ratio x100)—the tool rescales them to the target MP automatically (aligned to 16). In `'fixed_valve'`, `'megapixel_with_ratio'`, `'aspect_ratio'`, or `'default'` mode, omit both unless the user explicitly asks to change the ratio or size. Never pass only one of `width` or `height`.
        :param count: Number of images to generate serially (1–4). Each image is queued separately to reduce peak memory use.
        :param selected_loras: LoRAs to enable or load, as `{"lora_name": "<exact_path>", "strength": <number>}` objects (or a list of LoRA paths / JSON string). Omit `strength` to use the catalog's recommended weight; pass explicit `strength` (use key `strength`, NOT `weight`) whenever the user specifies a weight, including 0 or negative values.
        :param workflow_name: Optional workflow profile key; leave blank to use the configured default.
        :param allow_regenerate: Keep False for normal generation. Set True only for an inspection retry or parameter comparison with the same prompt and LoRAs.
        :param seed: Optional seed. Leave empty (None) by default so it follows Valves.SEED (and automatically generates a random seed when the Valve is blank or negative); do NOT invent random numbers. Only pass 0 or a positive integer when temporarily specifying or reproducing a specific image, or pass -1 to force a random seed. When count is greater than one with a fixed seed, each image uses seed + its index.
        :param sampler_overrides: Optional sampler settings, either grouped by stage or supplied as a flat dictionary.
        :param negative_prompt: Optional negative prompt. NEVER invent or auto-fill generic negative tags (e.g., extra limbs, deformed hands, bad anatomy, watermark); omit (None) unless the user explicitly provides negative prompt text AND the active workflow reports negative_prompt_bound=true. Leave None to keep the workflow JSON's default negative prompt untouched; pass "" only when explicitly clearing bound negative prompt nodes; pass a non-empty string to overwrite bound negative prompt nodes (preserving exact text when verbatim=True). Never mix negative tags into prompt; ignored safely if the workflow has no negative_node_id configured.
        :param verbatim: Keep False for normal prompt composition/refinement. Set True when the user supplies a finished prompt or explicitly asks not to rewrite it—preserves exact casing, punctuation, newlines, and weight syntax verbatim without auto-injecting LoRA trigger words.
        :param switches: Optional boolean switch overrides mapped by switch name from workflow_switches in list_local_loras (e.g. {"sd_upscale": false, "face_detailer": true}). Leave omitted (None) to use the defaults configured in WORKFLOW_PROFILES / workflow JSON.
        :param disable_loras: Optional list of LoRA names, relative paths, or stems to disable/bypass from the embedded workflow JSON or `WORKFLOW_PROFILES` `fixed_lora` entries (e.g. when a default photorealistic style LoRA conflicts with an anime request). Disables Power Lora Loader slots (`on=false`) or bypasses `LoraLoader`/`LoraLoaderModelOnly` nodes and skips their trigger word injection.
        :param inject_triggers: Keep True by default to auto-inject missing LoRA trigger words from the catalog/metadata. Set False to disable all trigger word auto-injection (e.g., when a trigger word gets rendered as text/watermark).
        :param skip_triggers: Optional list of specific trigger words (or comma-separated string) to exclude from auto-injection (e.g. ["w3t-pu55y"] when a specific trigger renders as a watermark while keeping other LoRA triggers).
        """
        if isinstance(negative_prompt, str) and negative_prompt.strip().lower() in ("none", "null"):
            negative_prompt = None

        if self._is_generating:
            return (
                "TASK_STATE: BUSY. Image generation is currently running. "
                "Do NOT call any tools. Reply in the user's language with a brief request to wait."
            )

        try:
            wf_name, profile, _ = self._resolve_workflow_profile(
                workflow_name, __user__
            )
            route_map = self._parse_lora_node_map(profile.get("lora_node_map"))
            configured_fixed_loras = self._parse_fixed_loras(
                profile.get("fixed_loras"), wf_name=wf_name
            )
            normalized_switches = self._normalize_switch_overrides(switches, wf_name=wf_name)
            parsed_skip_triggers = {
                s.strip().lower()
                for s in self._parse_string_list(skip_triggers)
                if s.strip()
            }
        except ValueError as e:
            return str(e)

        turn_key, has_unique_turn_id = self._build_turn_key(
            __user__=__user__,
            __messages__=__messages__,
            __chat_id__=__chat_id__,
            __message_id__=__message_id__,
            __metadata__=__metadata__,
        )
        turn_state = self._get_turn_state(turn_key, has_unique_turn_id)

        loras_sig = json.dumps(selected_loras or [], sort_keys=True, ensure_ascii=False)
        prompt_sig = prompt if verbatim else prompt.strip()
        switches_sig = json.dumps(
            {k.lower(): v for k, v in normalized_switches.items()},
            sort_keys=True,
            ensure_ascii=False,
        )
        req_sig = (
            turn_key,
            wf_name,
            prompt_sig,
            negative_prompt,
            bool(verbatim),
            bool(inject_triggers),
            tuple(sorted(parsed_skip_triggers)),
            loras_sig,
            switches_sig,
        )

        if not allow_regenerate:
            if req_sig == turn_state["last_served_sig"] and (
                turn_key is not None
                or time.time() - float(turn_state["last_finish_ts"] or 0.0) < 20
            ):
                turn_state["consecutive_blocks"] += 1
                return (
                    f"TASK_STATE: 100% COMPLETED (Blocked duplicate attempt #{turn_state['consecutive_blocks']}). "
                    "An image with THIS exact prompt and LoRA set has ALREADY been generated in this turn. "
                    "If you still need to generate a DIFFERENT LoRA set or prompt for the user, change selected_loras/prompt; "
                    "otherwise reply briefly in the user's language now with ZERO tool calls."
                )
            if turn_state["gen_count"] >= 5:
                return (
                    "TASK_STATE: LIMIT REACHED. Maximum 5 sequential generations per user message reached. "
                    "Stop calling any tools and reply directly to the user in the user's language."
                )

        live_res_policy = self._build_resolution_policy_info()
        if self._should_nudge_megapixel_dims(
            live_res_policy, profile, wf_name, width, height
        ):
            mp_val = live_res_policy.get("megapixel")
            nudge_key = (turn_key, wf_name, mp_val)
            if nudge_key != turn_state["megapixel_nudged_key"]:
                turn_state["megapixel_nudged_key"] = nudge_key
                return (
                    f"ACTION_REQUIRED: The active resolution_policy is now mode='megapixel' (~{mp_val} MP, 1024x1024 base). "
                    "No image was queued yet because both width and height were omitted. "
                    "Re-call generate_image_with_loras right now with the same arguments plus BOTH `width` and `height`; "
                    f"{self._MEGAPIXEL_RATIO_HINT}"
                )

        turn_state["consecutive_blocks"] = 0
        self._is_generating = True
        submitted = False

        try:
            wf_path_str = str(profile.get("workflow_path") or "").strip()
            wf_path = self._resolve_workflow_path(wf_path_str)
            if wf_path is None:
                return f"Workflow [{wf_name}] has no workflow_path configured."
            if not wf_path.exists():
                return f"The JSON file for workflow [{wf_name}] does not exist: {wf_path}"

            base_workflow = json.loads(wf_path.read_text(encoding="utf-8"))
            try:
                applied_loaders = await asyncio.to_thread(
                    self._apply_model_loader_overrides,
                    base_workflow,
                    profile,
                    wf_name,
                    True,
                )
            except ValueError as e:
                return self._format_workflow_profile_draft(
                    base_workflow,
                    wf_name=wf_name,
                    wf_path_str=wf_path_str,
                    reason=str(e),
                )
            try:
                applied_switches = self._apply_workflow_switches(
                    base_workflow,
                    profile,
                    wf_name,
                    normalized_switches,
                )
            except ValueError as e:
                return str(e)
            catalog_map = await asyncio.to_thread(self._load_pairing_catalog)

            # 0.9 Disable any embedded workflow / fixed_lora entries requested via disable_loras
            # before inspecting active LoRAs or injecting trigger words.
            try:
                parsed_disable_loras = self._parse_string_list(disable_loras)
            except Exception as e:
                return f"Could not parse disable_loras: {e}"

            disabled_lora_notes: List[str] = []
            disabled_fixed_keys = set()
            if parsed_disable_loras:
                kept_fixed_loras = []
                for fx in configured_fixed_loras:
                    if any(
                        self._lora_entry_matches(fx["lora_name"], target)
                        for target in parsed_disable_loras
                    ):
                        disabled_fixed_keys.add(fx["norm_key"])
                        disabled_lora_notes.append(f"fixed_lora:{fx['lora_name']}")
                    else:
                        kept_fixed_loras.append(fx)
                configured_fixed_loras = kept_fixed_loras

                raw_rm_notes = self._apply_remove_loras_to_workflow(
                    base_workflow, parsed_disable_loras
                )
                for rm_note in raw_rm_notes:
                    if "not found in embedded workflow" in rm_note and disabled_fixed_keys:
                        # Suppress misleading warning when the target matched a skipped fixed_lora.
                        matched_fixed = any(
                            f"'{t}'" in rm_note
                            and any(self._lora_entry_matches(fk, t) for fk in disabled_fixed_keys)
                            for t in parsed_disable_loras
                        )
                        if matched_fixed:
                            continue
                    disabled_lora_notes.append(rm_note)

            # 1. Inspect existing workflow LoRA slots and apply the selected LoRAs.
            wf_loras = (
                self._inspect_workflow_loras(base_workflow, route_map)
                if route_map
                else {}
            )
            occupied_single_nodes: set = set()
            single_node_chain_tail: Dict[str, str] = {}
            for _nid, _node in base_workflow.items():
                if not isinstance(_node, dict):
                    continue
                if str(_node.get("class_type", "")) not in ("LoraLoader", "LoraLoaderModelOnly"):
                    continue
                _inp = _node.get("inputs") or {}
                _lname = str(_inp.get("lora_name", "") or "").strip()
                if not _lname or _lname.lower() == "none":
                    continue
                _sm = _inp.get("strength_model", 1.0)
                _sc = _inp.get("strength_clip", 0.0) if "strength_clip" in _inp else 0.0
                try:
                    _is_active_single = float(_sm) != 0.0 or float(_sc) != 0.0
                except (TypeError, ValueError):
                    _is_active_single = True
                if _is_active_single:
                    occupied_single_nodes.add(_nid)
            lora_summary: List[str] = []
            handled_wf_keys = set()
            snapshot_loras_map: Dict[str, Dict[str, Any]] = {}
            active_lora_keys_for_triggers: List[str] = []

            active_wf_notes: Dict[str, str] = {}
            for nk, wf_item in wf_loras.items():
                if wf_item["is_on"]:
                    parts = Path(nk).parts
                    folder_label = parts[0] if len(parts) >= 2 else "Active"
                    active_wf_notes[nk] = (
                        f"[{folder_label}-active] {wf_item['raw_lora']} ({wf_item['strength']})"
                    )
                    snapshot_loras_map[nk] = {
                        "lora_name": wf_item["raw_lora"],
                        "strength": wf_item["strength"],
                    }
                    active_lora_keys_for_triggers.append(wf_item["raw_lora"])

            try:
                parsed_selected_loras = self._parse_lora_edit_list(selected_loras)
            except Exception as e:
                return f"Could not parse selected_loras: {e}"
            requested_lora_entries: List[Dict[str, Any]] = [
                {
                    "raw_req": entry["lora_name"],
                    "has_explicit_strength": entry["strength"] is not None,
                    "raw_strength": entry["strength"],
                }
                for entry in parsed_selected_loras
            ]

            lora_map: Dict[str, str] = {}
            fixed_lora_keys = set()
            if configured_fixed_loras or (requested_lora_entries and route_map):
                try:
                    lora_map = await asyncio.to_thread(self._get_comfy_lora_map)
                except Exception as e:
                    return f"Could not connect to ComfyUI to validate the LoRA list: {e}"

            # 1.1 Apply fixed_lora entries from WORKFLOW_PROFILES (always enabled).
            if configured_fixed_loras:
                # Allow LLM explicit strength in selected_loras to fill blank (unpinned) fixed_lora entries.
                llm_explicit_strengths: Dict[str, float] = {}
                for req_entry in requested_lora_entries:
                    if not req_entry["has_explicit_strength"]:
                        continue
                    try:
                        parsed_llm_str = float(req_entry["raw_strength"])
                    except (TypeError, ValueError):
                        continue
                    if not math.isfinite(parsed_llm_str):
                        continue
                    req_nk = (
                        (self._resolve_exact_lora(req_entry["raw_req"], lora_map) or req_entry["raw_req"])
                        .replace("\\", "/")
                        .lower()
                    )
                    llm_explicit_strengths[req_nk] = parsed_llm_str

                missing_fixed_loras: List[Dict[str, Any]] = []
                resolved_fixed: List[Dict[str, Any]] = []
                for fx in configured_fixed_loras:
                    exact = self._resolve_exact_lora(fx["lora_name"], lora_map)
                    if not exact:
                        miss_item: Dict[str, Any] = {
                            "node_id": fx["node_id"],
                            "requested": fx["lora_name"],
                        }
                        suggestions = self._suggest_similar_loras(fx["lora_name"], lora_map, limit=3)
                        if suggestions:
                            miss_item["did_you_mean"] = suggestions
                        folder_loras, folder_total = self._list_same_folder_loras(
                            fx["lora_name"], lora_map, limit=20
                        )
                        if folder_loras:
                            miss_item["same_folder_loras"] = folder_loras
                            if folder_total > len(folder_loras):
                                miss_item["same_folder_total"] = folder_total
                        missing_fixed_loras.append(miss_item)
                        continue
                    nk = exact.replace("\\", "/").lower()
                    card_entry = catalog_map.get(nk, {}).get("card") or {}
                    pinned_ignored_strength: Optional[float] = None
                    if fx["strength"] is not None:
                        final_str = fx["strength"]
                        if (
                            nk in llm_explicit_strengths
                            and not math.isclose(
                                llm_explicit_strengths[nk],
                                fx["strength"],
                                abs_tol=1e-6,
                            )
                        ):
                            pinned_ignored_strength = llm_explicit_strengths[nk]
                    elif nk in llm_explicit_strengths:
                        final_str = llm_explicit_strengths[nk]
                    else:
                        final_str = self._parse_recommended_weight(
                            card_entry.get("recommended_weight"), default=0.75
                        )
                    resolved_fx_entry: Dict[str, Any] = {
                        "node_id": fx["node_id"],
                        "exact_name": exact,
                        "norm_key": nk,
                        "strength": final_str,
                    }
                    if pinned_ignored_strength is not None:
                        resolved_fx_entry["pinned_ignored_strength"] = (
                            pinned_ignored_strength
                        )
                    resolved_fixed.append(resolved_fx_entry)

                if missing_fixed_loras:
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"Generation aborted: {len(missing_fixed_loras)} fixed_lora entry/entries not found in ComfyUI.",
                                    "done": True,
                                },
                            }
                        )
                    return json.dumps(
                        {
                            "error": (
                                f"Generation aborted before queuing ComfyUI because one or more fixed_lora entries "
                                f"in WORKFLOW_PROFILES[{wf_name}] do not exist in ComfyUI's live /object_info/LoraLoader list."
                            ),
                            "missing_fixed_loras": missing_fixed_loras,
                            "next_step": (
                                "Update the fixed_lora path in Tool Settings (Valves) -> WORKFLOW_PROFILES to match a real "
                                "ComfyUI LoRA path (or refresh ComfyUI), then retry."
                            ),
                        },
                        ensure_ascii=False,
                    )

                for fx_item in resolved_fixed:
                    target_node_id = fx_item["node_id"]
                    exact_name = fx_item["exact_name"]
                    nk = fx_item["norm_key"]
                    final_str = fx_item["strength"]
                    target_node = base_workflow.get(target_node_id)
                    if not isinstance(target_node, dict):
                        return f"fixed_lora node ID {target_node_id} is missing from workflow [{wf_name}]."
                    inputs = target_node.setdefault("inputs", {})
                    if not isinstance(inputs, dict):
                        return f"fixed_lora node ID {target_node_id} in workflow [{wf_name}] has no editable inputs mapping."
                    class_type = target_node.get("class_type", "")

                    fixed_note = f"[fixed] {exact_name} ({final_str})"
                    if fx_item.get("pinned_ignored_strength") is not None:
                        fixed_note += f" [pinned; ignored requested strength {fx_item['pinned_ignored_strength']}]"
                    if class_type in ("LoraLoader", "LoraLoaderModelOnly"):
                        eff_nid, was_spliced = self._apply_single_slot_lora_to_workflow(
                            base_workflow,
                            target_node_id,
                            exact_name,
                            final_str,
                            occupied_single_nodes,
                            single_node_chain_tail,
                        )
                        if was_spliced:
                            fixed_note += f" [spliced #{eff_nid}]"
                    else:
                        existing_slot = None
                        for sk, sv in inputs.items():
                            if isinstance(sv, dict) and "lora" in sv:
                                existing_raw = str(sv.get("lora") or "").strip()
                                if existing_raw and existing_raw.replace("\\", "/").lower() == nk:
                                    existing_slot = sv
                                    break
                        if existing_slot is not None:
                            existing_slot["on"] = True
                            existing_slot["lora"] = exact_name
                            existing_slot["strength"] = final_str
                        else:
                            cnt = 1
                            while f"lora_{cnt}" in inputs:
                                cnt += 1
                            inputs[f"lora_{cnt}"] = {
                                "on": True,
                                "lora": exact_name,
                                "strength": final_str,
                            }

                    active_wf_notes[nk] = fixed_note
                    snapshot_loras_map[nk] = {
                        "lora_name": exact_name,
                        "strength": final_str,
                    }
                    if exact_name not in active_lora_keys_for_triggers:
                        active_lora_keys_for_triggers.append(exact_name)
                    handled_wf_keys.add(nk)
                    fixed_lora_keys.add(nk)

            if fixed_lora_keys and requested_lora_entries:
                requested_lora_entries = [
                    e
                    for e in requested_lora_entries
                    if (
                        (self._resolve_exact_lora(e["raw_req"], lora_map) or e["raw_req"])
                        .replace("\\", "/")
                        .lower()
                        not in fixed_lora_keys
                    )
                ]

            if requested_lora_entries and not route_map:
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                "description": f"Generation aborted: workflow [{wf_name}] has no LoRA loader routes configured.",
                                "done": True,
                            },
                        }
                    )
                return json.dumps(
                    {
                        "error": (
                            f"LoRA loading aborted: workflow [{wf_name}] has no LoRA loader routes configured "
                            "(lora_node_map), so the requested selected_loras cannot be injected."
                        ),
                        "requested_loras": [e["raw_req"] for e in requested_lora_entries],
                        "next_step": (
                            "Do NOT generate silently without LoRAs. Report this workflow configuration issue to the user "
                            "or omit selected_loras only if the user explicitly wants no extra LoRAs."
                        ),
                    },
                    ensure_ascii=False,
                )

            if requested_lora_entries and route_map:
                expanded_requests: List[Dict[str, Any]] = []
                resolved_keys = set()
                missing_loras: List[Dict[str, Any]] = []

                for entry in requested_lora_entries:
                    raw_req = entry["raw_req"]
                    has_explicit_strength = entry["has_explicit_strength"]
                    raw_strength = entry["raw_strength"]
                    exact = self._resolve_exact_lora(raw_req, lora_map)
                    if not exact:
                        miss_item: Dict[str, Any] = {"requested": raw_req}
                        suggestions = self._suggest_similar_loras(raw_req, lora_map, limit=3)
                        if suggestions:
                            miss_item["did_you_mean"] = suggestions
                        folder_loras, folder_total = self._list_same_folder_loras(
                            raw_req, lora_map, limit=20
                        )
                        if folder_loras:
                            miss_item["same_folder_loras"] = folder_loras
                            if folder_total > len(folder_loras):
                                miss_item["same_folder_total"] = folder_total
                        missing_loras.append(miss_item)
                        continue
                    nk = exact.replace("\\", "/").lower()
                    if nk not in resolved_keys:
                        card_entry = catalog_map.get(nk, {}).get("card") or {}
                        default_str = self._parse_recommended_weight(
                            card_entry.get("recommended_weight"), default=0.75
                        )
                        expanded_requests.append(
                            {
                                "exact_name": exact,
                                "norm_key": nk,
                                "strength": (
                                    float(raw_strength)
                                    if has_explicit_strength
                                    else default_str
                                ),
                                "explicit_strength": has_explicit_strength,
                                "is_auto_paired": False,
                            }
                        )
                        resolved_keys.add(nk)

                if missing_loras:
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"Generation aborted: {len(missing_loras)} LoRA(s) not found in ComfyUI.",
                                    "done": True,
                                },
                            }
                        )
                    return json.dumps(
                        {
                            "error": (
                                "Generation aborted before queuing ComfyUI because one or more requested LoRAs "
                                "do not exist in ComfyUI's live /object_info/LoraLoader list."
                            ),
                            "missing_loras": missing_loras,
                            "next_step": (
                                "Do NOT invent or reconstruct LoRA names. Pick exact `lora_name` strings verbatim from "
                                "`same_folder_loras` / `did_you_mean` if a real match is listed above, or call "
                                "`list_local_loras(keyword=\"\", stage=\"\", category=\"\")` to inspect all real available LoRAs, "
                                "then retry `generate_image_with_loras`."
                            ),
                        },
                        ensure_ascii=False,
                    )

                for req_item in list(expanded_requests):
                    nk = req_item["norm_key"]
                    if nk.endswith(".safetensors") and not nk.endswith(
                        "_face.safetensors"
                    ):
                        paired_face = nk.replace(".safetensors", "_face.safetensors")
                        if paired_face in lora_map and paired_face not in resolved_keys:
                            face_card = catalog_map.get(paired_face, {}).get("card") or {}
                            face_str = self._parse_recommended_weight(
                                face_card.get("recommended_weight"), default=0.75
                            )
                            expanded_requests.append(
                                {
                                    "exact_name": lora_map[paired_face],
                                    "norm_key": paired_face,
                                    "strength": face_str,
                                    "explicit_strength": False,
                                    "is_auto_paired": True,
                                }
                            )
                            resolved_keys.add(paired_face)

                node_counters: Dict[str, int] = {}
                unrouted_loras: List[str] = []

                for req_item in expanded_requests:
                    exact_name = req_item["exact_name"]
                    norm_key = req_item["norm_key"]
                    req_strength = req_item["strength"]
                    explicit_strength = req_item["explicit_strength"]
                    is_auto_paired = bool(req_item.get("is_auto_paired"))
                    card_entry = catalog_map.get(norm_key, {}).get("card")

                    if norm_key in fixed_lora_keys:
                        continue

                    if norm_key in wf_loras:
                        if norm_key in handled_wf_keys:
                            continue
                        handled_wf_keys.add(norm_key)

                        wf_item = wf_loras[norm_key]
                        target_node = base_workflow.get(wf_item["node_id"])
                        if not target_node:
                            continue
                        inputs = target_node.setdefault("inputs", {})
                        parts = Path(norm_key).parts
                        folder_label = parts[0] if len(parts) >= 2 else "Preset"

                        if wf_item["is_rgthree"]:
                            slot = inputs[wf_item["slot_key"]]
                            slot["on"] = True
                            if explicit_strength:
                                slot["strength"] = req_strength
                            final_str = slot.get("strength", req_strength)
                        else:
                            final_str = (
                                req_strength
                                if explicit_strength
                                else wf_item["strength"]
                            )
                            if "strength_model" in inputs:
                                inputs["strength_model"] = final_str
                            if "strength_clip" in inputs:
                                inputs["strength_clip"] = final_str

                        snapshot_loras_map[norm_key] = {
                            "lora_name": exact_name,
                            "strength": final_str,
                        }
                        if exact_name not in active_lora_keys_for_triggers:
                            active_lora_keys_for_triggers.append(exact_name)

                        if wf_item["is_on"]:
                            active_wf_notes[norm_key] = (
                                f"[{folder_label}-active] {exact_name} ({final_str})"
                            )
                        else:
                            lora_summary.append(
                                f"[{folder_label}-preset] {exact_name} ({final_str})"
                            )
                        continue

                    route_cfg = self._resolve_route_for_lora(
                        norm_key, route_map, card_entry
                    )
                    if not route_cfg:
                        if not is_auto_paired:
                            unrouted_loras.append(exact_name)
                        continue

                    target_node_id = route_cfg["node_id"]
                    target_node = base_workflow.get(target_node_id)
                    if not target_node:
                        return f"LoRA node ID {target_node_id} is missing from workflow [{wf_name}]."

                    inputs = target_node.setdefault("inputs", {})
                    class_type = target_node.get("class_type", "")

                    if class_type in ("LoraLoader", "LoraLoaderModelOnly"):
                        eff_nid, was_spliced = self._apply_single_slot_lora_to_workflow(
                            base_workflow,
                            target_node_id,
                            exact_name,
                            req_strength,
                            occupied_single_nodes,
                            single_node_chain_tail,
                        )
                        suffix = f" [spliced #{eff_nid}]" if was_spliced else ""
                        lora_summary.append(
                            f"[{route_cfg['folder']}] {exact_name} ({req_strength}){suffix}"
                        )
                    else:
                        cnt = node_counters.get(target_node_id, 1)
                        while f"lora_{cnt}" in inputs:
                            cnt += 1
                        inputs[f"lora_{cnt}"] = {
                            "on": True,
                            "lora": exact_name,
                            "strength": req_strength,
                        }
                        node_counters[target_node_id] = cnt + 1
                        lora_summary.append(
                            f"[{route_cfg['folder']}] {exact_name} ({req_strength})"
                        )

                    snapshot_loras_map[norm_key] = {
                        "lora_name": exact_name,
                        "strength": req_strength,
                    }
                    if exact_name not in active_lora_keys_for_triggers:
                        active_lora_keys_for_triggers.append(exact_name)

                if unrouted_loras:
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"Generation aborted: {len(unrouted_loras)} LoRA(s) have no matching loader route in [{wf_name}].",
                                    "done": True,
                                },
                            }
                        )
                    return json.dumps(
                        {
                            "error": (
                                f"Generation aborted before queuing ComfyUI because one or more requested LoRAs "
                                f"have no matching LoRA loader route in workflow [{wf_name}]."
                            ),
                            "unrouted_loras": unrouted_loras,
                            "available_routes": sorted(route_map.keys()),
                            "next_step": (
                                "Switch to a compatible workflow or check `WORKFLOW_PROFILES` lora_node_map for this workflow; "
                                "do NOT retry silently without resolving the route."
                            ),
                        },
                        ensure_ascii=False,
                    )

            # 1.2 Auto-inject missing trigger words from pairing_catalog.json / local metadata
            base_prompt = prompt if verbatim else prompt.strip()
            prompt_lower = base_prompt.lower()
            injected_triggers: List[str] = []

            if inject_triggers and not verbatim:
                for active_lora_name in active_lora_keys_for_triggers:
                    l_info = await asyncio.to_thread(
                        self._extract_lora_info, active_lora_name, catalog_map
                    )
                    for tw in l_info.get("trigger_words") or []:
                        tw_clean = str(tw).strip()
                        tw_low = tw_clean.lower()
                        if (
                            tw_clean
                            and tw_low not in parsed_skip_triggers
                            and tw_low not in prompt_lower
                        ):
                            injected_triggers.append(tw_clean)
                            prompt_lower += f" {tw_low}"

            if injected_triggers:
                prefix = ", ".join(injected_triggers)
                final_prompt = f"{prefix}, {base_prompt}" if base_prompt else prefix
            else:
                final_prompt = base_prompt

            # 1.5 Set the positive prompt on configured nodes.
            try:
                pos_targets = self._resolve_prompt_node_targets(
                    str(
                        profile.get("positive_node_id_and_key")
                        or profile.get("positive_node_id")
                        or ""
                    ),
                    profile.get("positive_input_key", "text"),
                    default_key="text",
                    label="positive",
                    wf_name=wf_name,
                    workflow=base_workflow,
                )
            except ValueError as e:
                return self._format_workflow_profile_draft(
                    base_workflow,
                    wf_name=wf_name,
                    wf_path_str=wf_path_str,
                    reason=str(e),
                )
            if not pos_targets:
                return self._format_workflow_profile_draft(
                    base_workflow,
                    wf_name=wf_name,
                    wf_path_str=wf_path_str,
                    reason=f"Workflow [{wf_name}] has no positive_node_id_and_key (or positive_node_id) configured.",
                )

            for pid, pos_key in pos_targets:
                pos_node = base_workflow.get(pid)
                if not pos_node or not isinstance(pos_node.get("inputs"), dict):
                    return self._format_workflow_profile_draft(
                        base_workflow,
                        wf_name=wf_name,
                        wf_path_str=wf_path_str,
                        reason=f"Positive prompt node ID {pid} is missing from workflow [{wf_name}].",
                    )
                if pos_key not in pos_node["inputs"]:
                    avail_keys = list(pos_node["inputs"].keys())
                    return self._format_workflow_profile_draft(
                        base_workflow,
                        wf_name=wf_name,
                        wf_path_str=wf_path_str,
                        reason=(
                            f"Input field '{pos_key}' is missing from node {pid} in workflow [{wf_name}]. "
                            f"Available fields: {avail_keys}"
                        ),
                    )
                pos_node["inputs"][pos_key] = final_prompt

            # 1.6 Set the negative prompt on configured nodes when negative_prompt is provided.
            try:
                neg_targets = self._resolve_prompt_node_targets(
                    str(
                        profile.get("negative_node_id_and_key")
                        or profile.get("negative_node_id")
                        or ""
                    ),
                    profile.get("negative_input_key"),
                    default_key="text",
                    label="negative",
                    wf_name=wf_name,
                    workflow=base_workflow,
                )
            except ValueError as e:
                return self._format_workflow_profile_draft(
                    base_workflow,
                    wf_name=wf_name,
                    wf_path_str=wf_path_str,
                    reason=str(e),
                )
            used_negative_prompt: Optional[str] = None
            neg_ignored_notice = ""

            if neg_targets:
                existing_neg_values: List[str] = []
                for nid, neg_key in neg_targets:
                    neg_node = base_workflow.get(nid)
                    if not neg_node or not isinstance(neg_node.get("inputs"), dict):
                        return self._format_workflow_profile_draft(
                            base_workflow,
                            wf_name=wf_name,
                            wf_path_str=wf_path_str,
                            reason=f"Negative prompt node ID {nid} is missing from workflow [{wf_name}].",
                        )
                    if neg_key not in neg_node["inputs"]:
                        avail_keys = list(neg_node["inputs"].keys())
                        return self._format_workflow_profile_draft(
                            base_workflow,
                            wf_name=wf_name,
                            wf_path_str=wf_path_str,
                            reason=(
                                f"Input field '{neg_key}' is missing from negative node {nid} in workflow [{wf_name}]. "
                                f"Available fields: {avail_keys}"
                            ),
                        )
                    if negative_prompt is not None:
                        neg_node["inputs"][neg_key] = negative_prompt
                        used_negative_prompt = negative_prompt
                    else:
                        raw_existing = neg_node["inputs"].get(neg_key)
                        if isinstance(raw_existing, str):
                            existing_neg_values.append(raw_existing)
                        elif raw_existing is not None:
                            existing_neg_values.append(str(raw_existing))
                if negative_prompt is None:
                    used_negative_prompt = (
                        existing_neg_values[0] if existing_neg_values else ""
                    )
            elif negative_prompt is not None:
                neg_ignored_notice = (
                    f"当前工作流未绑定负面提示词节点，已忽略 negative_prompt "
                    f"(workflow [{wf_name}] has no negative_node_id configured)."
                )

            # 1.8 Resolve and apply initial latent dimensions (and force batch_size=1).
            safe_count = max(1, min(4, int(count)))
            try:
                res_info = self._apply_resolution_settings(
                    base_workflow, profile, wf_name, width, height
                )
            except ValueError as e:
                return str(e)
            safe_w = res_info["width"]
            safe_h = res_info["height"]
            resolution_summary = res_info["summary"]

            all_applied_loras = list(active_wf_notes.values()) + lora_summary

            # Check whether the workflow defines a reference image node (load_image_node_id).
            ref_node_cfg = str(profile.get("load_image_node_id", "")).strip()
            ref_node_ids = [x.strip() for x in ref_node_cfg.split(",") if x.strip()]

            if ref_node_ids:
                user_imgs = self._extract_user_images(
                    __messages__, __files__, max_images=len(ref_node_ids)
                )
                if not user_imgs:
                    return f"Workflow [{wf_name}] requires a reference image. Upload an image in the chat and try again."

                for idx, nid in enumerate(ref_node_ids):
                    if idx >= len(user_imgs):
                        break
                    load_node = base_workflow.get(nid)
                    if not load_node or "image" not in load_node.get("inputs", {}):
                        return self._format_workflow_profile_draft(
                            base_workflow,
                            wf_name=wf_name,
                            wf_path_str=wf_path_str,
                            reason=f"No valid LoadImage node ID {nid} was found in workflow [{wf_name}].",
                        )
                    fname, img_bytes = user_imgs[idx]
                    comfy_input_name = await asyncio.to_thread(
                        self._upload_image_to_comfyui, fname, img_bytes
                    )
                    load_node["inputs"]["image"] = comfy_input_name

            # 3. Queue each ComfyUI job serially and collect its generated images.
            try:
                base_seed, seed_source = self._resolve_seed(seed)
            except (TypeError, ValueError) as e:
                return str(e)
            is_fixed_seed = seed_source in ("arg", "valve")

            all_native_files: List[Dict[str, str]] = []
            all_saved_paths: List[str] = []
            all_node_notes: List[str] = []
            sampler_notes: List[str] = []
            used_seeds: List[int] = []
            last_used_seed: Optional[int] = None
            total_start_ts = time.time()

            whitelist_cfg = str(profile.get("output_node_whitelist", "")).strip()
            whitelist = [x.strip() for x in whitelist_cfg.split(",") if x.strip()]
            out_root = Path(self.valves.OUTPUT_DIR)
            cache_dir = Path(self.valves.GENERATED_IMAGE_CACHE_DIR)
            cache_dir.mkdir(parents=True, exist_ok=True)

            for run_idx in range(safe_count):
                iter_workflow = copy.deepcopy(base_workflow)
                if is_fixed_seed:
                    iter_seed = base_seed + run_idx
                elif run_idx == 0:
                    iter_seed = base_seed
                else:
                    iter_seed = random.randint(0, 2**32 - 1)

                used_seeds.append(iter_seed)
                last_used_seed = iter_seed

                try:
                    iter_sampler_notes = await asyncio.to_thread(
                        self._apply_sampler_overrides,
                        iter_workflow,
                        profile,
                        sampler_overrides,
                        iter_seed,
                    )
                    if run_idx == 0:
                        sampler_notes = iter_sampler_notes
                except Exception as e:
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    return f"Could not parse or validate sampler settings: {e}"

                progress_prefix = (
                    f"[{wf_name}] image {run_idx + 1}/{safe_count}"
                    if safe_count > 1
                    else f"[{wf_name}]"
                )

                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                "description": f"{progress_prefix} submitted to ComfyUI ({safe_w}x{safe_h}, serial queue); generating...",
                                "done": False,
                            },
                        }
                    )

                submit_ts = time.time()
                node_err_summary = ""
                client_id = str(uuid.uuid4())
                tracker = _ComfyUIProgressTracker(iter_workflow, whitelist=whitelist)
                ws_client: Optional[_ComfyUIWsClient] = None
                ws_task: Optional[asyncio.Task] = None

                async def _ws_pump(
                    _client: _ComfyUIWsClient, _tracker: _ComfyUIProgressTracker
                ) -> None:
                    try:
                        while True:
                            raw_msg = await _client.recv_text(timeout=30.0)
                            if raw_msg is None:
                                break
                            _tracker.handle_message(raw_msg)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass

                base_http = str(self.valves.COMFYUI_URL or "").strip().rstrip("/")
                if base_http.startswith("https://"):
                    ws_url = f"wss://{base_http[8:]}/ws?clientId={client_id}"
                elif base_http.startswith("http://"):
                    ws_url = f"ws://{base_http[7:]}/ws?clientId={client_id}"
                else:
                    ws_url = ""
                if ws_url:
                    try:
                        ws_client = _ComfyUIWsClient(ws_url, connect_timeout=4.0)
                        await ws_client.connect()
                        tracker.ws_connected = True
                        ws_task = asyncio.create_task(_ws_pump(ws_client, tracker))
                    except Exception as ws_err:
                        logger.debug(
                            "ComfyUI WebSocket progress connection unavailable (falling back to elapsed time): %s",
                            ws_err,
                        )
                        if ws_client:
                            await ws_client.close()
                            ws_client = None

                try:
                    self._refresh_workflow_save_paths(iter_workflow)
                    prompt_payload: Dict[str, Any] = {"prompt": iter_workflow}
                    if ws_client is not None:
                        prompt_payload["client_id"] = client_id
                    res = await asyncio.to_thread(
                        self._http_post_json,
                        f"{self.valves.COMFYUI_URL}/prompt",
                        prompt_payload,
                        15,
                    )
                    submitted = True
                    prompt_id = res["prompt_id"]
                    tracker.set_prompt_id(prompt_id)
                    node_err_summary, failed_outputs = (
                        self._extract_comfyui_node_errors(res.get("node_errors"))
                    )
                    if (
                        node_err_summary
                        and whitelist
                        and all(w in failed_outputs for w in whitelist)
                    ):
                        if all_native_files and __event_emitter__:
                            await self._emit_turn_files(
                                turn_key,
                                turn_state,
                                all_native_files,
                                __event_emitter__,
                                __chat_id__=__chat_id__,
                                __message_id__=__message_id__,
                                __metadata__=__metadata__,
                            )
                        if __event_emitter__:
                            await __event_emitter__(
                                {
                                    "type": "status",
                                    "data": {
                                        "description": f"{progress_prefix} ComfyUI ignored the allowlisted output node(s) due to validation errors.",
                                        "done": True,
                                    },
                                }
                            )
                        return (
                            f"ComfyUI ignored the allowlisted output node(s) ({whitelist_cfg}) in workflow [{wf_name}] "
                            f"due to node validation errors: {node_err_summary}. "
                            f"Please check the model/file paths and node settings in ComfyUI, then re-export the workflow (Export API)."
                        )
                except urllib.error.HTTPError as e:
                    if ws_task:
                        ws_task.cancel()
                    if ws_client:
                        await ws_client.close()
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    err_detail = e.read().decode("utf-8", errors="ignore")
                    http_node_summary = ""
                    try:
                        parsed_err = json.loads(err_detail)
                        if isinstance(parsed_err, dict):
                            http_node_summary, _ = self._extract_comfyui_node_errors(
                                parsed_err.get("node_errors")
                            )
                    except Exception:
                        http_node_summary = ""
                    if http_node_summary:
                        return (
                            f"ComfyUI rejected the job ({e.code}): {http_node_summary}. "
                            f"Please check the model/file paths and node settings in ComfyUI, then re-export the workflow (Export API) if needed."
                        )
                    return f"ComfyUI rejected the job ({e.code}): {err_detail[:400]}"
                except Exception as e:
                    if ws_task:
                        ws_task.cancel()
                    if ws_client:
                        await ws_client.close()
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    return f"Could not submit the ComfyUI job: {e}"

                iter_completed = False
                gen_timeout_sec = self._resolve_generation_timeout_sec()
                deadline_ts = submit_ts + gen_timeout_sec
                try:
                    while time.time() < deadline_ts:
                        tracker.wake_event.clear()
                        try:
                            await asyncio.wait_for(tracker.wake_event.wait(), timeout=2.0)
                        except asyncio.TimeoutError:
                            pass

                        now_ts = time.time()
                        elapsed = int(now_ts - submit_ts)
                        if __event_emitter__ and not tracker.execution_done and tracker.should_emit(now_ts):
                            tracker.mark_emitted(now_ts)
                            await __event_emitter__(
                                {
                                    "type": "status",
                                    "data": {
                                        "description": tracker.format_status(progress_prefix, elapsed),
                                        "done": False,
                                    },
                                }
                            )

                        try:
                            history = await asyncio.to_thread(
                                self._http_get_json,
                                f"{self.valves.COMFYUI_URL}/history/{prompt_id}",
                                10,
                            )
                        except Exception:
                            continue

                        if prompt_id in history:
                            record = history[prompt_id]
                            if record.get("status", {}).get("status_str") == "error":
                                if all_native_files and __event_emitter__:
                                    await self._emit_turn_files(
                                        turn_key,
                                        turn_state,
                                        all_native_files,
                                        __event_emitter__,
                                        __chat_id__=__chat_id__,
                                        __message_id__=__message_id__,
                                        __metadata__=__metadata__,
                                    )
                                if __event_emitter__:
                                    await __event_emitter__(
                                        {
                                            "type": "status",
                                            "data": {
                                                "description": f"{progress_prefix} ComfyUI reported an execution error.",
                                                "done": True,
                                            },
                                        }
                                    )
                                err_msg = self._format_comfyui_execution_error(
                                    record, wf_name, applied_loaders
                                )
                                if all_native_files:
                                    return f"{err_msg} Kept {len(all_native_files)} previously generated image(s)."
                                return err_msg

                            outputs = record.get("outputs", {})
                            target_node_ids = (
                                whitelist if whitelist else list(outputs.keys())
                            )

                            collected_imgs: List[Dict[str, Any]] = []
                            seen_keys = set()

                            for node_id in target_node_ids:
                                out = outputs.get(node_id)
                                if not isinstance(out, dict):
                                    continue
                                for val in out.values():
                                    if not isinstance(val, list):
                                        continue
                                    for item in val:
                                        if not (
                                            isinstance(item, dict) and "filename" in item
                                        ):
                                            continue
                                        img_type = item.get("type", "output")
                                        sub = (
                                            item.get("subfolder", "")
                                            .replace("\\", "/")
                                            .strip("/")
                                        )
                                        dedup_key = (
                                            node_id,
                                            sub,
                                            item["filename"],
                                            img_type,
                                        )
                                        if dedup_key in seen_keys:
                                            continue
                                        seen_keys.add(dedup_key)

                                        source_file: Optional[Path] = None
                                        if img_type == "output" and out_root.exists():
                                            cand = (
                                                out_root / sub / item["filename"]
                                                if sub
                                                else out_root / item["filename"]
                                            )
                                            if cand.exists():
                                                source_file = cand

                                        collected_imgs.append(
                                            {
                                                "node_id": node_id,
                                                "filename": item["filename"],
                                                "subfolder": sub,
                                                "type": img_type,
                                                "source_file": source_file,
                                            }
                                        )

                            if not collected_imgs and not whitelist and out_root.exists():
                                recent = sorted(
                                    [
                                        p
                                        for p in out_root.rglob("*")
                                        if p.is_file()
                                        and p.suffix.lower()
                                        in {".png", ".jpg", ".jpeg", ".webp"}
                                        and p.stat().st_mtime >= submit_ts - 2
                                    ],
                                    key=lambda p: p.stat().st_mtime,
                                )
                                for p in recent:
                                    rel_sub = str(p.parent.relative_to(out_root)).replace(
                                        "\\", "/"
                                    )
                                    if rel_sub == ".":
                                        rel_sub = ""
                                    collected_imgs.append(
                                        {
                                            "node_id": "scan",
                                            "filename": p.name,
                                            "subfolder": rel_sub,
                                            "type": "output",
                                            "source_file": p,
                                        }
                                    )

                            if not collected_imgs:
                                if all_native_files and __event_emitter__:
                                    await self._emit_turn_files(
                                        turn_key,
                                        turn_state,
                                        all_native_files,
                                        __event_emitter__,
                                        __chat_id__=__chat_id__,
                                        __message_id__=__message_id__,
                                        __metadata__=__metadata__,
                                    )
                                if __event_emitter__:
                                    await __event_emitter__(
                                        {
                                            "type": "status",
                                            "data": {
                                                "description": f"{progress_prefix} completed, but the output node allowlist produced no images.",
                                                "done": True,
                                            },
                                        }
                                    )
                                if node_err_summary:
                                    return (
                                        f"The job completed, but no output images were found from the allowlisted nodes ({whitelist_cfg}) in workflow [{wf_name}]. "
                                        f"ComfyUI reported validation errors that likely caused these outputs to be ignored: {node_err_summary}. "
                                        f"Please check the model/file paths and node settings in ComfyUI, re-export the workflow (Export API), and verify output_node_whitelist."
                                    )
                                return (
                                    f"The job completed, but no output images were found from the allowlisted nodes ({whitelist_cfg}) in workflow [{wf_name}]. "
                                    f"Please verify that output_node_whitelist matches an active Save/Preview node and check ComfyUI for missing models, "
                                    f"mismatched file paths (re-export the workflow via Export API if folders/filenames changed), or server-side validation errors."
                                )

                            batch_id = f"{int(time.time() * 1000) % 65536:04x}_{run_idx + 1}"
                            for idx, entry in enumerate(collected_imgs, start=1):
                                fname = entry["filename"]
                                sub = entry["subfolder"]
                                img_type = entry["type"]
                                src_file: Optional[Path] = entry["source_file"]

                                ext = Path(fname).suffix or ".png"
                                local_name = f"{batch_id}_{idx}{ext}"
                                local_file = cache_dir / local_name

                                def _fetch_to_local(
                                    _src: Optional[Path] = src_file,
                                    _fname: str = fname,
                                    _sub: str = sub,
                                    _itype: str = img_type,
                                    _dst: Path = local_file,
                                ):
                                    if _src and _src.exists():
                                        _dst.write_bytes(_src.read_bytes())
                                        return
                                    q = urllib.parse.urlencode(
                                        {
                                            "filename": _fname,
                                            "subfolder": _sub,
                                            "type": _itype,
                                        }
                                    )
                                    view_url = f"{self.valves.COMFYUI_URL}/view?{q}"
                                    with urllib.request.urlopen(view_url, timeout=30) as r:
                                        _dst.write_bytes(r.read())

                                try:
                                    await asyncio.to_thread(_fetch_to_local)
                                except Exception:
                                    continue

                                all_native_files.append(
                                    {
                                        "type": "image",
                                        "url": f"/cache/image/generations/{local_name}",
                                    }
                                )
                                all_saved_paths.append(str(local_file))
                                tag_label = "Save" if img_type == "output" else "Preview"
                                note_str = f"Node {entry['node_id']} ({tag_label})"
                                if note_str not in all_node_notes:
                                    all_node_notes.append(note_str)

                            iter_completed = True
                            break
                finally:
                    if ws_task:
                        ws_task.cancel()
                        try:
                            await ws_task
                        except (asyncio.CancelledError, Exception):
                            pass
                    if ws_client:
                        await ws_client.close()

                if not iter_completed:
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"{progress_prefix} timed out while waiting for ComfyUI.",
                                    "done": True,
                                },
                            }
                        )
                    return f"Timed out after {int(gen_timeout_sec)}s while waiting for ComfyUI. Kept {len(all_native_files)} successfully generated image(s)."

            # 4. Send the images from this call once all serial jobs finish.
            if all_native_files:
                total_elapsed = int(time.time() - total_start_ts)
                turn_state["last_served_sig"] = req_sig
                turn_state["gen_count"] += 1
                turn_state["last_finish_ts"] = time.time()
                self._turn_states.pop(turn_key, None)
                self._turn_states[turn_key] = turn_state
                while len(self._turn_states) > self._MAX_TRACKED_TURNS:
                    self._turn_states.pop(next(iter(self._turn_states)))

                # Cache this generation snapshot for a later export_lora_recipe call.
                primary_seed = used_seeds[0] if used_seeds else last_used_seed
                try:
                    effective_sampler_snapshot = self._build_effective_sampler_overrides(
                        profile, sampler_overrides
                    )
                except Exception:
                    effective_sampler_snapshot = sampler_overrides
                self._last_generation_snapshot = {
                    "workflow_name": wf_name,
                    "prompt": final_prompt,
                    "negative_prompt": used_negative_prompt or "",
                    "width": safe_w,
                    "height": safe_h,
                    "seed": primary_seed,
                    "sampler_overrides": effective_sampler_snapshot,
                    "applied_loras": list(snapshot_loras_map.values()),
                }

                seed_text = (
                    f"seed: {used_seeds[0]} (source: {seed_source})"
                    if len(used_seeds) == 1
                    else f"seed: {used_seeds[0]} (source: {seed_source}), seeds: {json.dumps(used_seeds)}"
                )

                lora_text = (
                    ", ".join(all_applied_loras)
                    if all_applied_loras
                    else "None (no additional LoRAs loaded)"
                )
                sampler_text = (
                    "; ".join(sampler_notes)
                    if sampler_notes
                    else "Default workflow sampler settings"
                )
                trigger_note = (
                    f", Auto-injected triggers: {', '.join(injected_triggers)}"
                    if injected_triggers
                    else ""
                )
                used_prompt_text = self._format_prompt_preview(final_prompt)
                if neg_targets:
                    used_neg_text = self._format_prompt_preview(
                        used_negative_prompt if used_negative_prompt is not None else ""
                    )
                else:
                    used_neg_text = "(unbound: no negative_node_id in workflow)"
                neg_ignore_suffix = f", {neg_ignored_notice}" if neg_ignored_notice else ""

                if __event_emitter__:
                    await self._emit_turn_files(
                        turn_key,
                        turn_state,
                        all_native_files,
                        __event_emitter__,
                        __chat_id__=__chat_id__,
                        __message_id__=__message_id__,
                        __metadata__=__metadata__,
                    )
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                "description": f"[{wf_name}] Serial generation complete: {len(all_native_files)} image(s) in {total_elapsed}s.",
                                "done": True,
                            },
                        }
                    )

                loader_notes = []
                for ldr in applied_loaders:
                    applied_str = ", ".join(
                        f"{k}={v}" for k, v in ldr.get("applied", {}).items()
                    )
                    loader_notes.append(
                        f"{ldr.get('config_key')}#{ldr.get('node_id')}({applied_str})"
                    )
                model_loader_suffix = (
                    f", Models: {'; '.join(loader_notes)}" if loader_notes else ""
                )
                switch_notes = [
                    f"{sw['name']}={'true' if sw['value'] else 'false'} ({sw['source']})"
                    for sw in applied_switches
                ]
                switches_suffix = (
                    f", Switches: {', '.join(switch_notes)}" if switch_notes else ""
                )
                disabled_loras_suffix = (
                    f", Disabled LoRAs: {'; '.join(disabled_lora_notes)}"
                    if disabled_lora_notes
                    else ""
                )

                live_res_policy_text = self._format_resolution_policy_summary(
                    self._build_resolution_policy_info()
                )
                return (
                    f"TASK_STATE: 100% COMPLETED. {len(all_native_files)} image(s) generated serially and displayed directly in the chat UI "
                    f"(workflow: {wf_name}, count: {safe_count}, {seed_text}, total_time: {total_elapsed}s, size: {safe_w}x{safe_h}, resolution: {resolution_summary}, resolution_policy: {live_res_policy_text}, pipeline: {' -> '.join(all_node_notes)}, "
                    f"verbatim: {bool(verbatim)}, used_prompt: {used_prompt_text}, used_negative_prompt: {used_neg_text}{neg_ignore_suffix}, "
                    f"LoRAs: {lora_text}{trigger_note}{disabled_loras_suffix}{model_loader_suffix}{switches_suffix}, Sampler: {sampler_text}, image_paths: {json.dumps(all_saved_paths, ensure_ascii=False)}). "
                    f"If the user's request still has remaining LoRA sets/images to generate or requires visual inspection, proceed to the next tool call; "
                    f"otherwise do NOT call any more tools and reply directly to the user in the user's language to confirm completion."
                )

            return f"The job ended without saving any output images (workflow: {wf_name})."
        finally:
            try:
                if submitted:
                    await self._free_comfyui_memory()
            finally:
                self._is_generating = False

    # -------------------------------------------------------------------------
    # Embedded ComfyUI image workflow inspection & semantic edit/rerun
    # -------------------------------------------------------------------------

    _EMBEDDED_IMAGE_EXTS = {".png", ".webp", ".jpg", ".jpeg"}
    _SAMPLER_INPUT_KEYS = (
        "seed",
        "noise_seed",
        "steps",
        "cfg",
        "sampler_name",
        "scheduler",
        "denoise",
        "start_at_step",
        "end_at_step",
    )
    _DIM_INPUT_KEYS = ("width", "height", "batch_size", "length")
    _LOADER_INPUT_KEYS = (
        "unet_name",
        "ckpt_name",
        "clip_name",
        "clip_name1",
        "clip_name2",
        "clip_name3",
        "clip_name4",
        "vae_name",
        "model_name",
        "text_encoder",
    )
    _CHECKPOINT_LOADER_CLASSES = {"CheckpointLoaderSimple", "CheckpointLoader"}
    _MODEL_ONLY_LOADER_CLASSES = {"UNETLoader", "UnetLoaderGGUF", "ModelLoader"}

    @staticmethod
    def _is_comfyui_link(val: Any) -> bool:
        """Return True when an input value represents a ComfyUI node link [node_id, output_index]."""
        return (
            isinstance(val, list)
            and len(val) == 2
            and isinstance(val[0], str)
            and isinstance(val[1], int)
        )

    @staticmethod
    def _allocate_node_id(workflow: Dict[str, Any]) -> str:
        """Return a fresh numeric node ID string unused in `workflow`."""
        numeric = [int(k) for k in workflow.keys() if str(k).isdigit()]
        next_id = (max(numeric) + 1) if numeric else 1
        while str(next_id) in workflow:
            next_id += 1
        return str(next_id)

    @classmethod
    def _rewire_node_output(
        cls,
        workflow: Dict[str, Any],
        src_node_id: str,
        src_slot: int,
        new_node_id: str,
        new_slot: int,
        exclude_ids: Optional[set] = None,
    ) -> int:
        """Replace downstream references to `[src_node_id, src_slot]` with `[new_node_id, new_slot]`."""
        skip = exclude_ids or set()
        replaced = 0
        for nid, node in workflow.items():
            if nid in skip or not isinstance(node, dict):
                continue
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            for k, v in inputs.items():
                if cls._is_comfyui_link(v) and v[0] == src_node_id and v[1] == src_slot:
                    inputs[k] = [new_node_id, new_slot]
                    replaced += 1
        return replaced

    def _get_allowed_image_roots(self, include_cache: bool = False) -> List[Path]:
        """Return existing allowed roots for local original-image lookup (OUTPUT_DIR + optional LOCAL_IMAGE_DIR)."""
        raw_roots: List[str] = []
        out_dir = str(getattr(self.valves, "OUTPUT_DIR", "") or "").strip()
        if out_dir:
            raw_roots.append(out_dir)
        extra_raw = str(getattr(self.valves, "LOCAL_IMAGE_DIR", "") or "").strip()
        if extra_raw:
            for item in re.split(r"[,;\n]+", extra_raw):
                cleaned = item.strip().strip('"').strip("'")
                if cleaned:
                    raw_roots.append(cleaned)
        if include_cache:
            cache_dir = str(getattr(self.valves, "GENERATED_IMAGE_CACHE_DIR", "") or "").strip()
            if cache_dir:
                raw_roots.append(cache_dir)

        roots: List[Path] = []
        seen = set()
        for r in raw_roots:
            p = Path(r)
            if p.exists() and p.is_dir():
                resolved = p.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    roots.append(resolved)
        return roots

    def _is_within_root(self, candidate: Path, root: Path) -> bool:
        try:
            return candidate.is_relative_to(root)
        except AttributeError:
            return str(candidate).startswith(str(root))

    def _resolve_comfyui_image_source(
        self,
        image_path: str = "",
        files: Optional[List[Dict[str, Any]]] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[str, bytes, str]:
        """
        Resolve an original ComfyUI image from allowed local folders (OUTPUT_DIR + optional LOCAL_IMAGE_DIR)
        when `image_path` is provided (supports relative path, container path, host path suffix mapping,
        bare filename/keyword search, or `"latest"`), or fall back to the latest uncompressed chat attachment
        when `image_path` is empty.
        """
        raw_path = str(image_path or "").strip().strip('"').strip("'")
        if raw_path:
            roots = self._get_allowed_image_roots()
            if not roots:
                raise ValueError(
                    f"No local image directory is mounted or accessible (OUTPUT_DIR={self.valves.OUTPUT_DIR!r}, "
                    f"LOCAL_IMAGE_DIR={getattr(self.valves, 'LOCAL_IMAGE_DIR', '')!r}). "
                    "Mount ComfyUI's output folder or attach the original uncompressed PNG in chat."
                )

            norm_raw = raw_path.replace("\\", "/")

            # Shortcut: pick newest image carrying embedded ComfyUI prompt metadata.
            if norm_raw.lower() in ("latest", "newest", "last"):
                all_imgs: List[Tuple[float, Path, Path]] = []
                for root in roots:
                    for p in root.rglob("*"):
                        if p.is_file() and p.suffix.lower() in self._EMBEDDED_IMAGE_EXTS:
                            try:
                                all_imgs.append((p.stat().st_mtime, p, root))
                            except OSError:
                                continue
                all_imgs.sort(key=lambda item: item[0], reverse=True)
                for _, p, root in all_imgs[:500]:
                    try:
                        data = p.read_bytes()
                        self._extract_embedded_comfyui_workflow(p.name, data)
                        rel_label = p.relative_to(root).as_posix()
                        return (f"{root.name}/{rel_label}", data, "local_dir")
                    except Exception:
                        continue
                raise ValueError(
                    "No image with embedded ComfyUI 'prompt' metadata was found in the mounted local folders."
                )

            candidate_pairs: List[Tuple[Path, Path]] = []

            # 1. Direct absolute path strictly inside an allowed root (including GENERATED_IMAGE_CACHE_DIR for retries).
            direct_roots = self._get_allowed_image_roots(include_cache=True)
            try:
                p_direct = Path(raw_path)
                if p_direct.is_absolute():
                    resolved_direct = p_direct.resolve()
                    for root in direct_roots:
                        if self._is_within_root(resolved_direct, root):
                            candidate_pairs.append((resolved_direct, root))
            except Exception:
                pass

            # 2. Relative path under each allowed root.
            rel_clean = norm_raw.lstrip("/")
            if rel_clean and not re.match(r"^[A-Za-z]:/", rel_clean):
                for root in roots:
                    try:
                        cand = (root / rel_clean).resolve()
                        if self._is_within_root(cand, root):
                            candidate_pairs.append((cand, root))
                    except Exception:
                        continue

            # 3. Host-path suffix mapping (e.g. D:\ComfyUI\output\sub\img.png -> /outputs/sub/img.png).
            parts = [pt for pt in norm_raw.split("/") if pt and pt != "."]
            for root in roots:
                anchor_names = {"output", "outputs", root.name.lower()}
                for idx in range(len(parts) - 1, -1, -1):
                    if parts[idx].lower() in anchor_names and idx + 1 < len(parts):
                        tail = parts[idx + 1 :]
                        try:
                            cand = root.joinpath(*tail).resolve()
                            if self._is_within_root(cand, root):
                                candidate_pairs.append((cand, root))
                        except Exception:
                            pass
                        break

            seen_cands = set()
            for cand, root in candidate_pairs:
                if cand in seen_cands:
                    continue
                seen_cands.add(cand)
                if cand.is_file():
                    if cand.suffix.lower() not in self._EMBEDDED_IMAGE_EXTS:
                        raise ValueError(
                            f"Unsupported image format: {cand.name}. Supported formats: PNG, WebP, JPG."
                        )
                    rel_label = cand.relative_to(root).as_posix()
                    return (f"{root.name}/{rel_label}", cand.read_bytes(), "local_dir")

            # 4. Bare filename / substring lookup across allowed roots (when no path traversal is attempted).
            if ".." not in parts and "/" not in norm_raw and "\\" not in raw_path:
                query_low = raw_path.lower()
                query_stem = Path(raw_path).stem.lower()
                exact_matches: List[Tuple[float, Path, Path]] = []
                fuzzy_matches: List[Tuple[float, Path, Path]] = []
                for root in roots:
                    for p in root.rglob("*"):
                        if not (p.is_file() and p.suffix.lower() in self._EMBEDDED_IMAGE_EXTS):
                            continue
                        pname = p.name.lower()
                        try:
                            mt = p.stat().st_mtime
                        except OSError:
                            continue
                        if pname == query_low or p.stem.lower() == query_stem:
                            exact_matches.append((mt, p, root))
                        elif query_low in pname:
                            fuzzy_matches.append((mt, p, root))

                chosen_pool = exact_matches or fuzzy_matches
                if chosen_pool:
                    chosen_pool.sort(key=lambda item: item[0], reverse=True)
                    if len(chosen_pool) == 1 or exact_matches:
                        _, p, root = chosen_pool[0]
                        rel_label = p.relative_to(root).as_posix()
                        return (f"{root.name}/{rel_label}", p.read_bytes(), "local_dir")
                    match_list = [
                        f"{rt.name}/{pt.relative_to(rt).as_posix()}"
                        for _, pt, rt in chosen_pool[:10]
                    ]
                    raise ValueError(
                        f"Multiple images matched '{raw_path}': {', '.join(match_list)}. "
                        "Specify a more exact relative path."
                    )

            roots_text = ", ".join(str(r) for r in roots)
            raise ValueError(
                f"Image '{raw_path}' was not found inside allowed local directories ({roots_text}). "
                "When Open WebUI runs in Docker, pass a path relative to OUTPUT_DIR / LOCAL_IMAGE_DIR "
                "(or a host path containing '/output/' or '/outputs/', or 'latest'), "
                "or leave image_path empty and upload the uncompressed original PNG attachment in chat."
            )

        # Fallback: inspect conversation attachments for the latest image carrying ComfyUI prompt metadata.
        candidates = self._collect_attachment_candidates(files, messages)
        img_candidates = [
            (fname, data)
            for fname, data in candidates
            if Path(fname).suffix.lower() in self._EMBEDDED_IMAGE_EXTS
        ]
        if not img_candidates:
            roots_hint = ", ".join(str(r) for r in self._get_allowed_image_roots()) or self.valves.OUTPUT_DIR
            raise ValueError(
                "No image path was provided and no image attachment was found in the conversation. "
                f"Provide a filename/relative path (or 'latest') inside {roots_hint}, "
                "or upload the original uncompressed ComfyUI PNG."
            )

        parse_errors: List[str] = []
        for fname, raw_bytes in img_candidates:
            try:
                self._extract_embedded_comfyui_workflow(fname, raw_bytes)
                return (fname, raw_bytes, "attachment")
            except Exception as e:
                parse_errors.append(f"{fname}: {e}")

        raise ValueError(
            "Found image attachment(s), but none contained embedded ComfyUI 'prompt' workflow metadata "
            f"({'; '.join(parse_errors)}). Make sure the image is an original uncompressed ComfyUI SaveImage export."
        )

    def _extract_embedded_comfyui_workflow(
        self, filename: str, raw_bytes: bytes
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Extract the embedded ComfyUI API `prompt` graph from a PNG/WebP image without returning UI layout data."""
        if Image is None:
            raise ValueError("Pillow (PIL) is not installed; image metadata cannot be parsed.")

        with Image.open(io.BytesIO(raw_bytes)) as img:
            image_meta = {
                "format": str(img.format or ""),
                "width": int(img.size[0]),
                "height": int(img.size[1]),
            }
            raw_prompt = img.info.get("prompt")

            # Support WebP EXIF Model/Make tags written by some ComfyUI saver nodes.
            if not (isinstance(raw_prompt, str) and raw_prompt.strip().startswith("{")):
                try:
                    exif = img.getexif()
                    for tag_id in (272, 271):
                        tag_val = exif.get(tag_id)
                        if isinstance(tag_val, str) and tag_val.lstrip().lower().startswith("prompt:"):
                            candidate = tag_val.split(":", 1)[1].strip()
                            if candidate.startswith("{"):
                                raw_prompt = candidate
                                break
                except Exception:
                    pass

        if not isinstance(raw_prompt, str) or not raw_prompt.strip().startswith("{"):
            raise ValueError(
                f"No embedded ComfyUI 'prompt' workflow metadata was found in '{filename}'. "
                "The image may have been re-encoded/compressed or exported without SaveImage metadata."
            )

        parsed = json.loads(raw_prompt)
        if not isinstance(parsed, dict) or not parsed:
            raise ValueError(f"Embedded ComfyUI workflow in '{filename}' is empty or not a JSON object.")

        workflow: Dict[str, Any] = {}
        for nid, node in parsed.items():
            if (
                isinstance(node, dict)
                and isinstance(node.get("class_type"), str)
                and isinstance(node.get("inputs"), dict)
            ):
                workflow[str(nid)] = node

        if not workflow:
            raise ValueError(
                f"Embedded metadata in '{filename}' did not contain valid ComfyUI API nodes."
            )

        return (workflow, image_meta)

    _PREFERRED_PROMPT_KEYS = (
        "text",
        "prompt",
        "text_a",
        "string",
        "value",
        "text_g",
        "t5xxl",
        "clip_l",
        "text_positive",
        "positive",
        "string_a",
        "text_1",
    )
    _NON_PROMPT_STRING_KEYS = {
        "action",
        "tidy_tags",
        "mode",
        "strip",
        "delimiter",
        "separator",
        "find",
        "replace",
        "regex",
        "case_sensitive",
        "multiline",
        "control_after_generate",
        "weight_interpretation",
        "token_normalization",
        "speak_and_recognation",
    }

    def _resolve_prompt_target_leaves(
        self,
        workflow: Dict[str, Any],
        start_nid: str,
        max_depth: int = 8,
    ) -> List[Tuple[str, str]]:
        """
        Resolve editable `(node_id, input_key)` prompt leaves starting at a prompt-encoding node.
        Follows ComfyUI links upstream into helper string nodes (e.g. `StringFunction|pysssss`,
        `Text Multiline`, `PrimitiveNode`) while skipping non-text config fields like `action`/`tidy_tags`.
        """
        leaves: List[Tuple[str, str]] = []
        seen_nodes = set()
        seen_leaves = set()

        def _walk(nid: str, depth: int) -> None:
            if nid in seen_nodes or depth > max_depth:
                return
            seen_nodes.add(nid)
            node = workflow.get(nid)
            if not isinstance(node, dict):
                return
            inputs = node.get("inputs") or {}
            if not isinstance(inputs, dict):
                return

            # First follow any linked prompt/string input upstream.
            linked_prompt_keys = [
                k for k in self._PREFERRED_PROMPT_KEYS
                if k in inputs and self._is_comfyui_link(inputs[k])
            ]
            if linked_prompt_keys:
                for lk in linked_prompt_keys:
                    _walk(inputs[lk][0], depth + 1)
                return

            # Check scalar string fields, prioritizing known prompt keys and skipping config dropdowns.
            scalar_keys = [
                k
                for k, v in inputs.items()
                if isinstance(v, str) and k.lower() not in self._NON_PROMPT_STRING_KEYS
            ]
            if not scalar_keys:
                return

            preferred_hits = [k for k in self._PREFERRED_PROMPT_KEYS if k in scalar_keys]
            if depth == 0 and preferred_hits:
                # Direct prompt encoder node (e.g. CLIPTextEncode.text or CLIPTextEncodeSDXL.text_g).
                chosen = preferred_hits
            else:
                # Upstream helper node (e.g. StringFunction|pysssss): pick preferred keys or the longest text field.
                # If multiple preferred keys exist and at least one is non-empty, keep non-empty ones.
                if preferred_hits:
                    non_empty = [k for k in preferred_hits if inputs[k].strip()]
                    chosen = non_empty if non_empty else [preferred_hits[0]]
                else:
                    chosen = [max(scalar_keys, key=lambda k: len(inputs[k]))]

            for k in chosen:
                pair = (nid, k)
                if pair not in seen_leaves:
                    seen_leaves.add(pair)
                    leaves.append(pair)

        _walk(start_nid, 0)
        return leaves

    def _infer_prompt_node_roles(self, workflow: Dict[str, Any]) -> Dict[str, str]:
        """Trace sampler/guider positive & negative links backward to label upstream prompt nodes."""
        roles: Dict[str, set] = {}

        def _walk(start_id: str, role: str) -> None:
            queue = [(start_id, 0)]
            visited = set()
            while queue:
                cur_id, depth = queue.pop(0)
                if cur_id in visited or depth > 8:
                    continue
                visited.add(cur_id)
                node = workflow.get(cur_id)
                if not isinstance(node, dict):
                    continue
                ctype = str(node.get("class_type", "")).lower()
                if "zeroout" in ctype:
                    # ConditioningZeroOut discards text semantics (commonly wired to CFG=1 negative input).
                    continue
                if "textencode" in ctype or "prompt" in ctype:
                    roles.setdefault(cur_id, set()).add(role)
                for val in (node.get("inputs") or {}).values():
                    if self._is_comfyui_link(val):
                        queue.append((val[0], depth + 1))

        for node in workflow.values():
            inputs = node.get("inputs") or {}
            pos_link = inputs.get("positive")
            neg_link = inputs.get("negative")
            if self._is_comfyui_link(pos_link):
                _walk(pos_link[0], "positive")
            if self._is_comfyui_link(neg_link):
                _walk(neg_link[0], "negative")

        return {nid: "+".join(sorted(rset)) for nid, rset in roles.items()}

    def _summarize_embedded_workflow(
        self,
        workflow: Dict[str, Any],
        image_meta: Dict[str, Any],
        source_label: str,
        source_kind: str,
    ) -> Dict[str, Any]:
        """Produce a compact, context-saving summary of an embedded ComfyUI API workflow."""
        prompt_roles = self._infer_prompt_node_roles(workflow)
        # Resolve upstream editable leaf text nodes (e.g. StringFunction|pysssss feeding CLIPTextEncode).
        leaf_prompt_info: Dict[str, Dict[str, Any]] = {}
        indirect_prompt_encoders: set = set()
        for p_nid, p_role in prompt_roles.items():
            leaves = self._resolve_prompt_target_leaves(workflow, p_nid)
            for l_nid, l_key in leaves:
                info = leaf_prompt_info.setdefault(
                    l_nid, {"keys": [], "roles": set(), "via": set()}
                )
                if l_key not in info["keys"]:
                    info["keys"].append(l_key)
                info["roles"].update(p_role.split("+"))
                if l_nid != p_nid:
                    info["via"].add(p_nid)
                    indirect_prompt_encoders.add(p_nid)

        text_prompts: List[Dict[str, Any]] = []
        samplers: List[Dict[str, Any]] = []
        dimensions: List[Dict[str, Any]] = []
        loras: List[Dict[str, Any]] = []
        loaders: List[Dict[str, Any]] = []
        load_images: List[Dict[str, Any]] = []
        outputs: List[Dict[str, Any]] = []
        other_nodes: List[Dict[str, Any]] = []

        def _node_title(node: Dict[str, Any]) -> str:
            meta = node.get("_meta")
            if isinstance(meta, dict):
                return str(meta.get("title") or "").strip()
            return ""

        def _truncate_text(val: str, limit: int = 1500) -> Tuple[str, Optional[int]]:
            if len(val) <= limit:
                return (val, None)
            return (val[:limit], len(val))

        for nid, node in workflow.items():
            ctype = str(node.get("class_type", ""))
            ctype_low = ctype.lower()
            inputs = node.get("inputs") or {}
            title = _node_title(node)
            categorized = False

            base_entry: Dict[str, Any] = {"node_id": nid, "class_type": ctype}
            if title and title != ctype:
                base_entry["title"] = title

            # 1. Text prompt / CLIP encode nodes (including resolved upstream string nodes).
            if nid in leaf_prompt_info:
                linfo = leaf_prompt_info[nid]
                scalar_texts: Dict[str, Any] = {}
                truncated_fields: Dict[str, int] = {}
                for k in linfo["keys"]:
                    v = inputs.get(k)
                    if isinstance(v, str):
                        shown, total_len = _truncate_text(v)
                        scalar_texts[k] = shown
                        if total_len is not None:
                            truncated_fields[k] = total_len
                if scalar_texts:
                    entry = dict(base_entry)
                    if linfo["roles"]:
                        entry["role_hint"] = "+".join(sorted(linfo["roles"]))
                    if linfo["via"]:
                        entry["via_downstream"] = sorted(linfo["via"])
                    entry["inputs"] = scalar_texts
                    if truncated_fields:
                        entry["truncated_total_chars"] = truncated_fields
                    text_prompts.append(entry)
                    categorized = True
            elif nid in indirect_prompt_encoders:
                # Encoder delegates its text input to an upstream node already listed above.
                categorized = True
            elif "textencode" in ctype_low or "prompt" in ctype_low or nid in prompt_roles:
                scalar_texts = {}
                truncated_fields = {}
                for k, v in inputs.items():
                    if isinstance(v, str) and k.lower() not in self._NON_PROMPT_STRING_KEYS:
                        shown, total_len = _truncate_text(v)
                        scalar_texts[k] = shown
                        if total_len is not None:
                            truncated_fields[k] = total_len
                if scalar_texts:
                    entry = dict(base_entry)
                    if nid in prompt_roles:
                        entry["role_hint"] = prompt_roles[nid]
                    entry["inputs"] = scalar_texts
                    if truncated_fields:
                        entry["truncated_total_chars"] = truncated_fields
                    text_prompts.append(entry)
                    categorized = True

            # 2. Sampler / noise seed nodes.
            sampler_fields = {
                k: v
                for k, v in inputs.items()
                if k in self._SAMPLER_INPUT_KEYS and not self._is_comfyui_link(v)
            }
            if sampler_fields and (
                "sampler" in ctype_low
                or "seed" in ctype_low
                or "noise" in ctype_low
                or len(sampler_fields) >= 2
                or "steps" in sampler_fields
                or "cfg" in sampler_fields
            ):
                entry = dict(base_entry)
                entry["inputs"] = sampler_fields
                samplers.append(entry)
                categorized = True

            # 3. Latent / image dimension nodes.
            dim_fields = {
                k: v
                for k, v in inputs.items()
                if k in self._DIM_INPUT_KEYS
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
            }
            if dim_fields and ("width" in dim_fields and "height" in dim_fields):
                entry = dict(base_entry)
                entry["inputs"] = dim_fields
                dimensions.append(entry)
                categorized = True

            # 4. LoRA loader nodes (standard & Power Lora Loader style dicts).
            if ctype in ("LoraLoader", "LoraLoaderModelOnly"):
                entry = dict(base_entry)
                entry["inputs"] = {
                    k: inputs[k]
                    for k in ("lora_name", "strength_model", "strength_clip")
                    if k in inputs and not self._is_comfyui_link(inputs[k])
                }
                loras.append(entry)
                categorized = True
            else:
                power_slots: Dict[str, Any] = {}
                for k, v in inputs.items():
                    if isinstance(v, dict) and "lora" in v:
                        power_slots[k] = {
                            sk: v[sk]
                            for sk in ("on", "lora", "strength", "strengthTwo")
                            if sk in v
                        }
                if power_slots:
                    entry = dict(base_entry)
                    entry["inputs"] = power_slots
                    loras.append(entry)
                    categorized = True

            # 5. Model / CLIP / VAE loaders.
            loader_fields = {
                k: v
                for k, v in inputs.items()
                if k in self._LOADER_INPUT_KEYS and isinstance(v, str)
            }
            if loader_fields and (
                "loader" in ctype_low
                or ctype in self._COMMON_LOADER_CLASS_TYPES
                or any(k != "model_name" for k in loader_fields)
            ):
                entry = dict(base_entry)
                entry["inputs"] = loader_fields
                loaders.append(entry)
                categorized = True

            # 6. LoadImage nodes.
            if "loadimage" in ctype_low and isinstance(inputs.get("image"), str):
                entry = dict(base_entry)
                entry["inputs"] = {"image": inputs["image"]}
                load_images.append(entry)
                categorized = True

            # 7. Save / Preview output nodes.
            if "saveimage" in ctype_low or "previewimage" in ctype_low:
                entry = dict(base_entry)
                if isinstance(inputs.get("filename_prefix"), str):
                    entry["inputs"] = {"filename_prefix": inputs["filename_prefix"]}
                outputs.append(entry)
                categorized = True

            if not categorized:
                other_nodes.append(base_entry)

        summary: Dict[str, Any] = {
            "source": source_label,
            "source_kind": source_kind,
            "image_info": image_meta,
            "total_nodes": len(workflow),
            "text_prompts": text_prompts,
            "samplers": samplers,
            "dimensions": dimensions,
            "loras": loras,
            "loaders": loaders,
            "load_images": load_images,
            "outputs": outputs,
        }
        if other_nodes:
            max_other = 40
            summary["other_nodes"] = other_nodes[:max_other]
            if len(other_nodes) > max_other:
                summary["other_nodes_omitted"] = len(other_nodes) - max_other

        summary["next_step"] = (
            "Call `edit_and_rerun_image_workflow` with the same `image_path` (or empty `image_path` for an attachment) "
            "and high-level edits: `prompt`, `negative_prompt`, `add_loras` (auto-injects trigger words and splices a loader node if needed; "
            "call `list_local_loras` first when picking a local LoRA), `remove_loras`, `seed` / `randomize_seed`, "
            "`steps`, `cfg`, `sampler_name`, `scheduler`, `denoise`, `width`, `height`, or low-level `overrides` "
            '(`{"<node_id>": {"<input_key>": <new_value>}}`). By default the original graph and seed are preserved.'
        )
        return summary

    @staticmethod
    def _parse_workflow_overrides(overrides: Any) -> Dict[str, Dict[str, Any]]:
        """Normalize `overrides` passed as either a dict or JSON string."""
        if overrides is None:
            return {}
        raw = overrides
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                return {}
            raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError(
                "`overrides` must be an object mapping node_id -> {input_key: new_value}."
            )
        normalized: Dict[str, Dict[str, Any]] = {}
        for nid, patch in raw.items():
            nid_str = str(nid).strip()
            if not nid_str:
                continue
            if not isinstance(patch, dict):
                raise ValueError(
                    f"`overrides[{nid_str!r}]` must be an object mapping input_key -> new_value."
                )
            normalized[nid_str] = patch
        return normalized

    _LORA_STRENGTH_KEYS = (
        "strength",
        "weight",
        "strength_model",
        "model_strength",
        "lora_strength",
    )

    @classmethod
    def _extract_lora_strength_from_dict(
        cls, entry: Dict[str, Any]
    ) -> Tuple[bool, Optional[float]]:
        """Extract an explicit finite float strength from a LoRA dict entry, accepting common LLM key aliases."""
        label = str(
            entry.get("lora_name")
            or entry.get("name")
            or entry.get("file_name")
            or entry.get("path")
            or entry.get("lora")
            or ""
        ).strip()
        for key in cls._LORA_STRENGTH_KEYS:
            if key not in entry:
                continue
            raw_val = entry.get(key)
            if raw_val is None or isinstance(raw_val, bool):
                continue
            if isinstance(raw_val, (int, float)):
                val = float(raw_val)
                if math.isfinite(val):
                    return True, val
                if key == "strength":
                    raise ValueError(
                        f"Invalid non-finite LoRA strength {raw_val!r} for '{label}'."
                    )
                continue
            text = str(raw_val).strip()
            if not text:
                continue
            try:
                val = float(text)
            except ValueError as e:
                # Raise on invalid explicit 'strength'; skip range strings (e.g. '0.7-0.9') on 'weight' aliases.
                if key == "strength":
                    raise ValueError(
                        f"Invalid LoRA strength {raw_val!r} for '{label}'."
                    ) from e
                continue
            if not math.isfinite(val):
                if key == "strength":
                    raise ValueError(
                        f"Invalid non-finite LoRA strength {raw_val!r} for '{label}'."
                    )
                continue
            return True, val
        return False, None

    @staticmethod
    def _json_loads_lora_arg(text: str) -> Any:
        """Parse a JSON string for LoRA list/object arguments, tolerating unescaped Windows backslashes."""
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            repaired = re.sub(
                r'\\(?!(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))', r"\\\\", text
            )
            return json.loads(repaired)

    @classmethod
    def _parse_lora_edit_list(cls, items: Any, _depth: int = 0) -> List[Dict[str, Any]]:
        """Normalize `selected_loras` / `add_loras` passed as lists, single dicts, or JSON strings (including stringified elements)."""
        if items is None or _depth > 3:
            return []
        raw = items
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                return []
            if text.startswith("[") or text.startswith("{"):
                parsed = cls._json_loads_lora_arg(text)
                raw = [parsed] if isinstance(parsed, dict) else parsed
            else:
                raw = [x.strip() for x in text.split(",") if x.strip()]
        elif isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, list):
            raise ValueError(
                "LoRA list must be a list of LoRA paths or {lora_name, strength} objects."
            )

        result: List[Dict[str, Any]] = []
        for entry in raw:
            if isinstance(entry, str):
                name = entry.strip()
                if not name:
                    continue
                if name.startswith("{") or name.startswith("["):
                    try:
                        parsed_entry = cls._json_loads_lora_arg(name)
                    except json.JSONDecodeError as e:
                        raise ValueError(
                            f"Invalid JSON object in LoRA list entry {name!r}: {e}"
                        ) from e
                    result.extend(
                        cls._parse_lora_edit_list(parsed_entry, _depth=_depth + 1)
                    )
                    continue
                result.append({"lora_name": name, "strength": None})
            elif isinstance(entry, list):
                result.extend(cls._parse_lora_edit_list(entry, _depth=_depth + 1))
            elif isinstance(entry, dict):
                name = str(
                    entry.get("lora_name")
                    or entry.get("name")
                    or entry.get("file_name")
                    or entry.get("path")
                    or entry.get("lora")
                    or ""
                ).strip()
                if not name:
                    continue
                _, strength_val = cls._extract_lora_strength_from_dict(entry)
                result.append({"lora_name": name, "strength": strength_val})
        return result

    @staticmethod
    def _parse_string_list(items: Any) -> List[str]:
        """Normalize `remove_loras` passed as a list of strings, comma-separated string, or JSON list."""
        if items is None:
            return []
        raw = items
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                return []
            if text.startswith("["):
                raw = json.loads(text)
            else:
                raw = [x.strip() for x in text.split(",") if x.strip()]
        if not isinstance(raw, list):
            raise ValueError("`remove_loras` must be a list of LoRA names or paths.")
        return [str(x).strip() for x in raw if str(x).strip()]

    @staticmethod
    def _lora_entry_matches(candidate: str, target: str) -> bool:
        c_norm = candidate.strip().replace("\\", "/").lower()
        t_norm = target.strip().replace("\\", "/").lower()
        if not c_norm or not t_norm:
            return False
        if c_norm == t_norm:
            return True
        if Path(c_norm).name == Path(t_norm).name:
            return True
        t_stem = Path(t_norm).stem
        return bool(t_stem) and Path(c_norm).stem == t_stem

    def _find_prompt_targets(
        self, workflow: Dict[str, Any], role: str
    ) -> List[Tuple[str, str]]:
        """Find editable `(node_id, input_key)` prompt leaves matching `role` (`positive` or `negative`), following upstream links."""
        roles = self._infer_prompt_node_roles(workflow)
        targets: List[Tuple[str, str]] = []
        seen = set()
        for nid, rlabel in roles.items():
            if role not in rlabel.split("+"):
                continue
            for leaf in self._resolve_prompt_target_leaves(workflow, nid):
                if leaf not in seen:
                    seen.add(leaf)
                    targets.append(leaf)
        return targets

    def _apply_remove_loras_to_workflow(
        self, workflow: Dict[str, Any], remove_list: List[str]
    ) -> List[str]:
        """Disable matching Power Lora Loader slots or bypass matching LoraLoader nodes."""
        notes: List[str] = []
        for target in remove_list:
            matched_any = False
            for nid in list(workflow.keys()):
                node = workflow.get(nid)
                if not isinstance(node, dict):
                    continue
                ctype = str(node.get("class_type", ""))
                inputs = node.get("inputs") or {}

                if ctype in ("LoraLoader", "LoraLoaderModelOnly"):
                    lname = str(inputs.get("lora_name", "")).strip()
                    if self._lora_entry_matches(lname, target):
                        model_in = inputs.get("model")
                        clip_in = inputs.get("clip")
                        if self._is_comfyui_link(model_in):
                            self._rewire_node_output(
                                workflow, nid, 0, model_in[0], model_in[1], exclude_ids={nid}
                            )
                            if ctype == "LoraLoader" and self._is_comfyui_link(clip_in):
                                self._rewire_node_output(
                                    workflow, nid, 1, clip_in[0], clip_in[1], exclude_ids={nid}
                                )
                            del workflow[nid]
                            notes.append(f"removed LoRA node #{nid} ({lname})")
                        else:
                            if "strength_model" in inputs:
                                inputs["strength_model"] = 0.0
                            if "strength_clip" in inputs:
                                inputs["strength_clip"] = 0.0
                            notes.append(f"zeroed LoRA node #{nid} ({lname})")
                        matched_any = True
                else:
                    for k, v in inputs.items():
                        if isinstance(v, dict) and "lora" in v:
                            lname = str(v.get("lora", "")).strip()
                            if self._lora_entry_matches(lname, target) and v.get("on", True):
                                v["on"] = False
                                notes.append(f"disabled LoRA slot {nid}.{k} ({lname})")
                                matched_any = True
            if not matched_any:
                notes.append(f"remove_loras: '{target}' not found in embedded workflow")
        return notes

    def _trace_upstream_model_names(
        self, workflow: Dict[str, Any], start_nid: str, max_depth: int = 8
    ) -> List[str]:
        """Trace `model` links upstream to collect diffusion/checkpoint model names for branch matching."""
        found: List[str] = []
        queue = [(start_nid, 0)]
        visited = set()
        while queue:
            cur_id, depth = queue.pop(0)
            if cur_id in visited or depth > max_depth:
                continue
            visited.add(cur_id)
            node = workflow.get(cur_id)
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs") or {}
            for k in ("unet_name", "ckpt_name", "model_name"):
                v = inputs.get(k)
                if isinstance(v, str) and v.strip():
                    found.append(v.strip())
            model_in = inputs.get("model")
            if self._is_comfyui_link(model_in):
                queue.append((model_in[0], depth + 1))
        return found

    def _score_lora_target_node(
        self,
        workflow: Dict[str, Any],
        node_id: str,
        target_lora: str,
        base_model_hint: str = "",
    ) -> int:
        """Score how well a candidate loader/anchor node matches `target_lora` (multi-branch workflows like MOSS+Krea2)."""
        norm_target = target_lora.replace("\\", "/").lower()
        target_parts = [p for p in Path(norm_target).parts[:-1] if p and p != "."]
        target_top = target_parts[0] if target_parts else ""
        target_tokens = {
            tok for tok in re.split(r"[^a-z0-9]+", f"{norm_target} {base_model_hint.lower()}")
            if len(tok) >= 3 and tok not in {"nsfw", "style", "safetensors", "lora", "loras", "model", "models"}
        }

        score = 0
        node = workflow.get(node_id) or {}
        inputs = node.get("inputs") or {}

        # 1. Match against LoRAs already loaded inside this node (highest confidence).
        existing_loras: List[str] = []
        if node.get("class_type") in ("LoraLoader", "LoraLoaderModelOnly"):
            raw = str(inputs.get("lora_name", "")).strip()
            if raw and raw.lower() != "none":
                existing_loras.append(raw)
        else:
            for v in inputs.values():
                if isinstance(v, dict) and "lora" in v:
                    raw = str(v.get("lora", "")).strip()
                    if raw and raw.lower() != "none":
                        existing_loras.append(raw)

        for ex in existing_loras:
            ex_norm = ex.replace("\\", "/").lower()
            ex_parts = [p for p in Path(ex_norm).parts[:-1] if p and p != "."]
            if target_top and ex_parts and ex_parts[0] == target_top:
                score += 100
            common_prefix = 0
            for a, b in zip(target_parts, ex_parts):
                if a == b:
                    common_prefix += 1
                else:
                    break
            score += common_prefix * 25

        # 2. Match against upstream UNETLoader / CheckpointLoaderSimple model path & folder.
        upstream_models = self._trace_upstream_model_names(workflow, node_id)
        for um in upstream_models:
            um_norm = um.replace("\\", "/").lower()
            um_parts = [p for p in Path(um_norm).parts[:-1] if p and p != "."]
            if target_top and um_parts and um_parts[0] == target_top:
                score += 80
            um_tokens = {
                tok for tok in re.split(r"[^a-z0-9]+", um_norm)
                if len(tok) >= 3 and tok not in {"safetensors", "int8", "fp8", "bf16", "fp16", "convrot", "model", "models"}
            }
            if target_top and target_top in um_norm:
                score += 60
            score += len(target_tokens & um_tokens) * 15
            if base_model_hint:
                bm_norm = re.sub(r"[^a-z0-9]+", "", base_model_hint.lower())
                if bm_norm and bm_norm in re.sub(r"[^a-z0-9]+", "", um_norm):
                    score += 50

        return score

    def _apply_single_slot_lora_to_workflow(
        self,
        workflow: Dict[str, Any],
        target_node_id: str,
        exact_name: str,
        strength: float,
        occupied_nodes: set,
        chain_tail: Dict[str, str],
    ) -> Tuple[str, bool]:
        """
        Write `exact_name` into a single-slot `LoraLoader` / `LoraLoaderModelOnly`.
        If the target node (or current chain tail) is already occupied by another active LoRA,
        splice a new same-class node downstream and rewire consumers cleanly.
        Returns `(effective_node_id, was_spliced)`.
        """
        anchor_id = chain_tail.get(target_node_id, target_node_id)
        anchor_node = workflow[anchor_id]
        class_type = str(anchor_node.get("class_type", ""))
        inputs = anchor_node.setdefault("inputs", {})

        if anchor_id not in occupied_nodes:
            inputs["lora_name"] = exact_name
            if "strength_model" in inputs:
                inputs["strength_model"] = strength
            if "strength_clip" in inputs:
                inputs["strength_clip"] = strength
            occupied_nodes.add(anchor_id)
            chain_tail[target_node_id] = anchor_id
            return (anchor_id, False)

        new_id = self._allocate_node_id(workflow)
        stem = Path(exact_name).stem
        if class_type == "LoraLoader":
            new_node: Dict[str, Any] = {
                "class_type": "LoraLoader",
                "inputs": {
                    "model": [anchor_id, 0],
                    "clip": [anchor_id, 1],
                    "lora_name": exact_name,
                    "strength_model": strength,
                    "strength_clip": strength,
                },
                "_meta": {"title": f"Added LoRA ({stem})"},
            }
            self._rewire_node_output(workflow, anchor_id, 0, new_id, 0, exclude_ids={new_id})
            self._rewire_node_output(workflow, anchor_id, 1, new_id, 1, exclude_ids={new_id})
        else:
            new_node = {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": [anchor_id, 0],
                    "lora_name": exact_name,
                    "strength_model": strength,
                },
                "_meta": {"title": f"Added LoRA ({stem})"},
            }
            self._rewire_node_output(workflow, anchor_id, 0, new_id, 0, exclude_ids={new_id})

        workflow[new_id] = new_node
        occupied_nodes.add(new_id)
        chain_tail[target_node_id] = new_id
        return (new_id, True)

    def _add_lora_to_embedded_workflow(
        self,
        workflow: Dict[str, Any],
        exact_name: str,
        strength: float,
        catalog_map: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> str:
        """
        Add or enable `exact_name` inside an embedded ComfyUI API workflow:
        1. Reuse/enable existing slot in Power Lora Loader or matching LoraLoader if already present.
        2. Pick the best-matching Power Lora Loader (matching folder / upstream model branch for multi-model workflows).
        3. Reuse an empty/'None' LoraLoader if present.
        4. Otherwise splice a fresh LoraLoader / LoraLoaderModelOnly downstream of the best-matching
           LoRA loader or model loader node and rewire downstream consumers cleanly.
        """
        norm_target = exact_name.replace("\\", "/").lower()
        base_model_hint = ""
        if catalog_map:
            card = catalog_map.get(norm_target, {}).get("card") or {}
            base_model_hint = str(card.get("base_model") or "").strip()

        power_node_ids: List[str] = []
        lora_node_ids: List[str] = []
        empty_lora_node_ids: List[str] = []

        for nid, node in workflow.items():
            if not isinstance(node, dict):
                continue
            ctype = str(node.get("class_type", ""))
            inputs = node.get("inputs") or {}

            if ctype in ("LoraLoader", "LoraLoaderModelOnly"):
                lora_node_ids.append(nid)
                lname = str(inputs.get("lora_name", "")).strip()
                if not lname or lname.lower() == "none":
                    empty_lora_node_ids.append(nid)
                    continue
                if lname.replace("\\", "/").lower() == norm_target:
                    if "strength_model" in inputs:
                        inputs["strength_model"] = strength
                    if "strength_clip" in inputs:
                        inputs["strength_clip"] = strength
                    return f"updated LoRA {exact_name} ({strength}) on Node #{nid}"
                continue

            has_power_slot = False
            for k, v in inputs.items():
                if isinstance(v, dict) and "lora" in v:
                    has_power_slot = True
                    lname = str(v.get("lora", "")).strip()
                    if lname.replace("\\", "/").lower() == norm_target:
                        v["on"] = True
                        v["strength"] = strength
                        return f"enabled LoRA {exact_name} ({strength}) at {nid}.{k}"
            if has_power_slot:
                power_node_ids.append(nid)

        def _pick_best(cands: List[str]) -> str:
            if len(cands) == 1:
                return cands[0]
            return max(
                cands,
                key=lambda cid: self._score_lora_target_node(
                    workflow, cid, exact_name, base_model_hint
                ),
            )

        # 2. Append slot to the best-matching Power Lora Loader node.
        if power_node_ids:
            chosen_power_id = _pick_best(power_node_ids)
            inputs = workflow[chosen_power_id].setdefault("inputs", {})
            idx = 1
            while f"lora_{idx}" in inputs:
                idx += 1
            slot_key = f"lora_{idx}"
            inputs[slot_key] = {
                "on": True,
                "lora": exact_name,
                "strength": strength,
            }
            return f"added LoRA {exact_name} ({strength}) at {chosen_power_id}.{slot_key}"

        # 3. Reuse the best-matching empty / 'None' LoraLoader slot if one exists.
        if empty_lora_node_ids:
            chosen_empty_id = _pick_best(empty_lora_node_ids)
            inputs = workflow[chosen_empty_id].setdefault("inputs", {})
            inputs["lora_name"] = exact_name
            if "strength_model" in inputs:
                inputs["strength_model"] = strength
            if "strength_clip" in inputs:
                inputs["strength_clip"] = strength
            return f"added LoRA {exact_name} ({strength}) on empty Node #{chosen_empty_id}"

        # 4. Splice a new LoRA node after the best-matching LoRA loader or model loader.
        anchor_id: Optional[str] = None
        anchor_has_clip = False
        if lora_node_ids:
            anchor_id = _pick_best(lora_node_ids)
            anchor_ctype = str(workflow[anchor_id].get("class_type", ""))
            anchor_has_clip = anchor_ctype == "LoraLoader"
        else:
            ckpt_cands = [
                nid for nid, node in workflow.items()
                if str(node.get("class_type", "")) in self._CHECKPOINT_LOADER_CLASSES
            ]
            model_cands = [
                nid for nid, node in workflow.items()
                if str(node.get("class_type", "")) in self._MODEL_ONLY_LOADER_CLASSES
            ]
            if ckpt_cands:
                anchor_id = _pick_best(ckpt_cands)
                anchor_has_clip = True
            elif model_cands:
                anchor_id = _pick_best(model_cands)
                anchor_has_clip = False

        if anchor_id is None:
            raise ValueError(
                "Could not find a Power Lora Loader, LoraLoader, CheckpointLoader, or UNETLoader node "
                f"to attach LoRA '{exact_name}'."
            )

        new_id = self._allocate_node_id(workflow)
        stem = Path(exact_name).stem
        if anchor_has_clip:
            new_node: Dict[str, Any] = {
                "class_type": "LoraLoader",
                "inputs": {
                    "model": [anchor_id, 0],
                    "clip": [anchor_id, 1],
                    "lora_name": exact_name,
                    "strength_model": strength,
                    "strength_clip": strength,
                },
                "_meta": {"title": f"Added LoRA ({stem})"},
            }
            self._rewire_node_output(workflow, anchor_id, 0, new_id, 0, exclude_ids={new_id})
            self._rewire_node_output(workflow, anchor_id, 1, new_id, 1, exclude_ids={new_id})
            workflow[new_id] = new_node
            return f"added LoRA {exact_name} ({strength}) via spliced LoraLoader #{new_id} after #{anchor_id}"

        new_node = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": [anchor_id, 0],
                "lora_name": exact_name,
                "strength_model": strength,
            },
            "_meta": {"title": f"Added LoRA ({stem})"},
        }
        self._rewire_node_output(workflow, anchor_id, 0, new_id, 0, exclude_ids={new_id})
        workflow[new_id] = new_node
        return f"added LoRA {exact_name} ({strength}) via spliced LoraLoaderModelOnly #{new_id} after #{anchor_id}"

    def _apply_workflow_overrides(
        self,
        workflow: Dict[str, Any],
        overrides: Dict[str, Dict[str, Any]],
    ) -> Tuple[List[str], set]:
        """Apply targeted input overrides directly onto an embedded ComfyUI API workflow."""
        notes: List[str] = []
        overridden_keys = set()
        for nid, patch in overrides.items():
            node = workflow.get(nid)
            if not isinstance(node, dict):
                available = ", ".join(list(workflow.keys())[:25])
                suffix = "..." if len(workflow) > 25 else ""
                raise ValueError(
                    f"Override target Node #{nid} does not exist in the embedded workflow. "
                    f"Available node IDs: {available}{suffix}"
                )
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                raise ValueError(f"Node #{nid} does not have an editable `inputs` dictionary.")
            for k, new_val in patch.items():
                cur_val = inputs.get(k)
                if self._is_comfyui_link(cur_val) and not self._is_comfyui_link(new_val):
                    raise ValueError(
                        f"Node #{nid}.{k} is wired to upstream Node #{cur_val[0]} (output {cur_val[1]}) "
                        "and cannot be replaced with a scalar value. Inspect and override that upstream node instead."
                    )
                if isinstance(cur_val, dict) and isinstance(new_val, dict):
                    merged = dict(cur_val)
                    merged.update(new_val)
                    inputs[k] = merged
                    notes.append(f"Node {nid}.{k} (merged {list(new_val.keys())})")
                else:
                    inputs[k] = new_val
                    if isinstance(new_val, str) and len(new_val) > 60:
                        notes.append(f"Node {nid}.{k} ({len(new_val)} chars)")
                    else:
                        notes.append(f"Node {nid}.{k}={new_val!r}")
                overridden_keys.add((nid, k))
        return (notes, overridden_keys)

    def _apply_embedded_seed_policy(
        self,
        workflow: Dict[str, Any],
        seed_arg: Optional[int],
        randomize_seed: bool,
        run_idx: int,
        overridden_keys: set,
    ) -> Tuple[List[int], str]:
        """Apply seed policy across scalar `seed`/`noise_seed` inputs in an embedded workflow."""
        seed_targets: List[Tuple[str, str, int]] = []
        for nid, node in workflow.items():
            inputs = node.get("inputs") or {}
            for k in ("seed", "noise_seed"):
                if (nid, k) in overridden_keys:
                    continue
                val = inputs.get(k)
                if isinstance(val, int) and not isinstance(val, bool):
                    seed_targets.append((nid, k, val))

        if not seed_targets:
            return ([], "none")

        if randomize_seed or (seed_arg is not None and int(seed_arg) < 0):
            chosen = random.randint(0, 2**32 - 1)
            for nid, k, _ in seed_targets:
                workflow[nid]["inputs"][k] = chosen
            return ([chosen], "random")

        if seed_arg is not None:
            chosen = int(seed_arg) + run_idx
            for nid, k, _ in seed_targets:
                workflow[nid]["inputs"][k] = chosen
            return ([chosen], "arg")

        # Default: preserve original embedded seed (increment on serial batch runs).
        used: List[int] = []
        for nid, k, orig_val in seed_targets:
            target_val = orig_val + run_idx
            workflow[nid]["inputs"][k] = target_val
            if target_val not in used:
                used.append(target_val)
        return (used, "original")

    _COMFY_DATE_PLACEHOLDER_RE = re.compile(r"%date:([^%]+)%", re.IGNORECASE)
    _COMFY_DATE_TOKEN_RE = re.compile(r"yyyy|yy|MM|M|dd|d|HH|H|hh|h|mm|m|ss|s")
    _FROZEN_DATE_TIME_RE = re.compile(
        r"(?<![0-9])"
        r"(?P<yyyy>20\d{2})"
        r"(?P<dsep>[-_/\\]?)"
        r"(?P<month>0[1-9]|1[0-2])"
        r"(?P=dsep)"
        r"(?P<day>0[1-9]|[12]\d|3[01])"
        r"(?:"
        r"(?P<dtsep>[/\\_T-])"
        r"(?P<hh>[01]\d|2[0-3])"
        r"(?P<tsep>[-_]?)"
        r"(?P<mm>[0-5]\d)"
        r"(?P=tsep)"
        r"(?P<ss>[0-5]\d)"
        r")?"
        r"(?![0-9])"
    )
    _UTC_OFFSET_RE = re.compile(
        r"^(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$",
        re.IGNORECASE,
    )

    def _get_save_date_now(self) -> datetime:
        """Return current datetime in `Valves.SAVE_DATE_TIMEZONE`, falling back to local time."""
        tz_raw = str(getattr(self.valves, "SAVE_DATE_TIMEZONE", "") or "").strip()
        if not tz_raw:
            return datetime.now()
        tz_upper = tz_raw.upper()
        if tz_upper in ("UTC", "GMT", "Z"):
            return datetime.now(timezone.utc)
        offset_match = self._UTC_OFFSET_RE.match(tz_raw)
        if offset_match:
            sign = 1 if offset_match.group(1) == "+" else -1
            hours = int(offset_match.group(2))
            minutes = int(offset_match.group(3) or "0")
            if hours <= 23 and minutes <= 59:
                return datetime.now(timezone(timedelta(hours=sign * hours, minutes=sign * minutes)))
            logger.warning(
                "Invalid SAVE_DATE_TIMEZONE offset %r; falling back to local time.",
                tz_raw,
            )
            return datetime.now()
        try:
            from zoneinfo import ZoneInfo

            return datetime.now(ZoneInfo(tz_raw))
        except Exception as e:
            logger.warning(
                "Could not load SAVE_DATE_TIMEZONE %r (%s); falling back to local time.",
                tz_raw,
                e,
            )
            return datetime.now()

    @classmethod
    def _format_comfy_date_pattern(cls, fmt: str, now: datetime) -> str:
        """Expand ComfyUI `%date:...%` tokens (single-pass, `hh`/`HH` = 24-hour clock)."""

        def _repl_token(match: re.Match) -> str:
            tok = match.group(0)
            if tok == "yyyy":
                return f"{now.year:04d}"
            if tok == "yy":
                return f"{now.year % 100:02d}"
            if tok == "MM":
                return f"{now.month:02d}"
            if tok == "M":
                return str(now.month)
            if tok == "dd":
                return f"{now.day:02d}"
            if tok == "d":
                return str(now.day)
            if tok in ("HH", "hh"):
                return f"{now.hour:02d}"
            if tok in ("H", "h"):
                return str(now.hour)
            if tok == "mm":
                return f"{now.minute:02d}"
            if tok == "m":
                return str(now.minute)
            if tok == "ss":
                return f"{now.second:02d}"
            if tok == "s":
                return str(now.second)
            return tok

        return cls._COMFY_DATE_TOKEN_RE.sub(_repl_token, fmt)

    @classmethod
    def _refresh_filename_prefix_dates(cls, prefix: str, now: datetime) -> str:
        """Refresh frozen date/time path segments and expand `%date:...%` placeholders."""
        if not prefix:
            return prefix

        def _repl_frozen(match: re.Match) -> str:
            year = int(match.group("yyyy"))
            month = int(match.group("month"))
            day = int(match.group("day"))
            try:
                datetime(year, month, day)
            except ValueError:
                return match.group(0)
            dsep = match.group("dsep")
            out = f"{now.year:04d}{dsep}{now.month:02d}{dsep}{now.day:02d}"
            dtsep = match.group("dtsep")
            if dtsep is not None:
                tsep = match.group("tsep")
                out += f"{dtsep}{now.hour:02d}{tsep}{now.minute:02d}{tsep}{now.second:02d}"
            return out

        # Refresh already-frozen segments first, then expand `%date:...%` tokens
        # so mixed strings like `%date:yyyy-MM-dd%/123456` keep literal suffixes untouched.
        updated = cls._FROZEN_DATE_TIME_RE.sub(_repl_frozen, prefix)
        updated = cls._COMFY_DATE_PLACEHOLDER_RE.sub(
            lambda m: cls._format_comfy_date_pattern(m.group(1), now),
            updated,
        )
        return updated

    def _refresh_workflow_save_paths(
        self,
        workflow: Dict[str, Any],
        overridden_keys: Optional[set] = None,
    ) -> List[str]:
        """Update `filename_prefix` on SaveImage-like nodes when `AUTO_REFRESH_SAVE_DATE` is enabled."""
        if not bool(getattr(self.valves, "AUTO_REFRESH_SAVE_DATE", True)):
            return []
        skip_keys = overridden_keys or set()
        now = self._get_save_date_now()
        notes: List[str] = []
        for nid, node in workflow.items():
            if not isinstance(node, dict):
                continue
            ctype_low = str(node.get("class_type", "")).lower()
            if not (("save" in ctype_low and "image" in ctype_low) or "saveanimated" in ctype_low):
                continue
            if (nid, "filename_prefix") in skip_keys:
                continue
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            prefix = inputs.get("filename_prefix")
            if not isinstance(prefix, str) or not prefix:
                continue
            new_prefix = self._refresh_filename_prefix_dates(prefix, now)
            if new_prefix != prefix:
                inputs["filename_prefix"] = new_prefix
                notes.append(f"refreshed save path Node {nid}: {prefix!r} -> {new_prefix!r}")
                logger.debug(
                    "Refreshed filename_prefix on Node %s: %r -> %r",
                    nid,
                    prefix,
                    new_prefix,
                )
        return notes

    async def inspect_comfyui_image_workflow(
        self,
        image_path: str = "",
        __files__: Optional[List[Dict[str, Any]]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> str:
        """
        Inspect the embedded ComfyUI API (`prompt`) workflow from an original SaveImage PNG/WebP without loading the image into chat vision context.
        Reads from `Valves.OUTPUT_DIR` (and optional `Valves.LOCAL_IMAGE_DIR`) when `image_path` is provided (accepts relative paths, container paths, host paths containing `/output/` or `/outputs/`, bare filenames/keywords, or `"latest"`).
        Falls back to the latest uncompressed image attachment in chat when `image_path` is empty.
        Returns a compact structured summary (prompts with inferred positive/negative roles, samplers, seeds, dimensions, LoRAs, loaders, LoadImage nodes, and outputs) so you can call `edit_and_rerun_image_workflow`.

        :param image_path: Optional image path, filename, keyword, or `"latest"` inside `OUTPUT_DIR` / `LOCAL_IMAGE_DIR`. Leave blank to inspect the latest uncompressed image attachment.
        """
        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": "Reading embedded ComfyUI workflow metadata...",
                        "done": False,
                    },
                }
            )

        try:
            source_label, raw_bytes, source_kind = await asyncio.to_thread(
                self._resolve_comfyui_image_source, image_path, __files__, __messages__
            )
            workflow, image_meta = await asyncio.to_thread(
                self._extract_embedded_comfyui_workflow, source_label, raw_bytes
            )
            summary = self._summarize_embedded_workflow(
                workflow, image_meta, source_label, source_kind
            )
        except Exception as e:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "Failed to read embedded ComfyUI workflow.", "done": True},
                    }
                )
            return f"Could not inspect embedded ComfyUI workflow: {e}"

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"Parsed embedded workflow from {source_label} ({len(workflow)} nodes).",
                        "done": True,
                    },
                }
            )

        return json.dumps(summary, ensure_ascii=False)

    async def edit_and_rerun_image_workflow(
        self,
        image_path: str = "",
        prompt: Optional[str] = None,
        negative_prompt: Optional[str] = None,
        add_loras: Optional[List[Any]] = None,
        remove_loras: Optional[List[str]] = None,
        seed: Optional[int] = None,
        randomize_seed: bool = False,
        steps: Optional[int] = None,
        cfg: Optional[float] = None,
        sampler_name: Optional[str] = None,
        scheduler: Optional[str] = None,
        denoise: Optional[float] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        overrides: Optional[Dict[str, Any]] = None,
        count: int = 1,
        inject_triggers: bool = True,
        skip_triggers: Optional[List[str]] = None,
        __files__: Optional[List[Dict[str, Any]]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
        __user__: Optional[Dict[str, Any]] = None,
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Modify and rerun an original ComfyUI SaveImage PNG/WebP using its own embedded API (`prompt`) workflow.
        Reads from `Valves.OUTPUT_DIR` / `Valves.LOCAL_IMAGE_DIR` when `image_path` is provided (or `"latest"` / filename / host path with `/output/`), or falls back to the latest uncompressed chat attachment when `image_path` is empty.
        Generation Valves (`SEED`, `RESOLUTION`, `MEGAPIXEL`, `ASPECT_RATIO`, `WORKFLOW_PROFILES`) do NOT override the original image; only the edits passed here apply.
        When `add_loras` is provided, LoRAs are resolved against ComfyUI and `.pairing_catalog.json` (with recommended weights and trigger words auto-injected into the positive prompt), and a loader node is spliced in automatically if the original graph lacks a Power Lora Loader or any LoRA node.

        :param image_path: Optional path, filename, keyword, or `"latest"` inside `OUTPUT_DIR` / `LOCAL_IMAGE_DIR`. Leave blank to use the latest uncompressed image attachment.
        :param prompt: Optional new positive prompt replacing the inferred positive text node(s). Leave None to keep the original prompt.
        :param negative_prompt: Optional new negative prompt replacing the inferred negative text node(s). Pass "" to clear. Leave None to keep the original.
        :param add_loras: Optional LoRAs to add/enable, as strings or `{"lora_name": "...", "strength": optional}` objects (use key `strength`, NOT `weight`; omit to use recommended weight; accepts dict/list or JSON string).
        :param remove_loras: Optional LoRA names/paths/stems to disable (Power Lora Loader) or remove/bypass (`LoraLoader` / `LoraLoaderModelOnly`).
        :param seed: Optional fixed seed applied to sampler `seed`/`noise_seed` inputs (pass -1 to randomize). Leave None to keep the original seed.
        :param randomize_seed: Set True to generate a fresh random seed for each run.
        :param steps: Optional sampler steps override.
        :param cfg: Optional sampler CFG override.
        :param sampler_name: Optional sampler algorithm override.
        :param scheduler: Optional scheduler override.
        :param denoise: Optional denoise override.
        :param width: Optional latent width override (integer >= 64).
        :param height: Optional latent height override (integer >= 64).
        :param overrides: Optional raw node input patch `{"<node_id>": {"<input_key>": <new_value>}}` for any other node edits.
        :param count: Number of images to generate serially (1–4).
        :param inject_triggers: Keep True by default to auto-inject missing trigger words for newly added LoRAs. Set False to skip auto-injection.
        :param skip_triggers: Optional list (or comma-separated string) of trigger words to skip during auto-injection (e.g. ["w3t-pu55y"]).
        """
        if isinstance(negative_prompt, str) and negative_prompt.strip().lower() in ("none", "null"):
            negative_prompt = None

        if self._is_generating:
            return (
                "TASK_STATE: BUSY. Image generation is currently running. "
                "Do NOT call any tools. Reply in the user's language with a brief request to wait."
            )

        try:
            source_label, raw_bytes, source_kind = await asyncio.to_thread(
                self._resolve_comfyui_image_source, image_path, __files__, __messages__
            )
            base_workflow, _ = await asyncio.to_thread(
                self._extract_embedded_comfyui_workflow, source_label, raw_bytes
            )
            parsed_add_loras = self._parse_lora_edit_list(add_loras)
            parsed_remove_loras = self._parse_string_list(remove_loras)
            parsed_skip_triggers = {
                s.strip().lower()
                for s in self._parse_string_list(skip_triggers)
                if s.strip()
            }
            parsed_overrides = self._parse_workflow_overrides(overrides)
            if seed is not None:
                seed = int(seed)
            if width is not None and int(width) < 64:
                raise ValueError("`width` must be an integer >= 64.")
            if height is not None and int(height) < 64:
                raise ValueError("`height` must be an integer >= 64.")
            safe_count = max(1, min(4, int(count)))
        except Exception as e:
            return f"Could not prepare embedded workflow edit: {e}"

        edit_notes: List[str] = []
        overridden_keys = set()
        added_exact_loras: List[str] = []

        try:
            # 1. Remove / disable requested LoRAs first.
            if parsed_remove_loras:
                edit_notes.extend(
                    self._apply_remove_loras_to_workflow(base_workflow, parsed_remove_loras)
                )

            # 2. Resolve and add/enable requested LoRAs (with catalog weights + trigger injection).
            catalog_map: Dict[str, Dict[str, Any]] = {}
            if parsed_add_loras:
                catalog_map = await asyncio.to_thread(self._load_pairing_catalog)
                lora_map = await asyncio.to_thread(self._get_comfy_lora_map)
                missing_reports: List[Dict[str, Any]] = []
                resolved_adds: List[Tuple[str, float]] = []

                for entry in parsed_add_loras:
                    raw_name = entry["lora_name"]
                    exact = self._resolve_exact_lora(raw_name, lora_map)
                    if not exact:
                        same_folder, same_total = self._list_same_folder_loras(raw_name, lora_map)
                        missing_reports.append(
                            {
                                "requested": raw_name,
                                "did_you_mean": self._suggest_similar_loras(raw_name, lora_map),
                                "same_folder_loras": same_folder,
                                "same_folder_total": same_total,
                            }
                        )
                        continue
                    norm_key = exact.replace("\\", "/").lower()
                    if entry["strength"] is not None:
                        final_strength = float(entry["strength"])
                    else:
                        card = catalog_map.get(norm_key, {}).get("card") or {}
                        final_strength = self._parse_recommended_weight(
                            card.get("recommended_weight"), default=0.75
                        )
                    resolved_adds.append((exact, final_strength))

                if missing_reports:
                    return json.dumps(
                        {
                            "error": (
                                "Edit aborted before queuing ComfyUI because one or more requested "
                                "`add_loras` entries do not exist in ComfyUI's available LoRA list."
                            ),
                            "missing_loras": missing_reports,
                            "next_step": (
                                "Copy an exact LoRA path from `did_you_mean` / `same_folder_loras`, or call "
                                "`list_local_loras(keyword=\"\", stage=\"\", category=\"\")` to browse real LoRAs, "
                                "then retry `edit_and_rerun_image_workflow`."
                            ),
                        },
                        ensure_ascii=False,
                    )

                for exact_name, final_strength in resolved_adds:
                    note = self._add_lora_to_embedded_workflow(
                        base_workflow, exact_name, final_strength, catalog_map=catalog_map
                    )
                    edit_notes.append(note)
                    if exact_name not in added_exact_loras:
                        added_exact_loras.append(exact_name)

            # 3. Apply semantic positive / negative prompt replacements.
            pos_targets = self._find_prompt_targets(base_workflow, "positive")
            neg_targets = self._find_prompt_targets(base_workflow, "negative")
            if prompt is not None:
                if not pos_targets:
                    raise ValueError(
                        "Could not infer a positive prompt node in the embedded workflow. "
                        "Use `inspect_comfyui_image_workflow` and pass `overrides` for the exact node ID."
                    )
                for nid, key in pos_targets:
                    base_workflow[nid]["inputs"][key] = str(prompt)
                    overridden_keys.add((nid, key))
                    edit_notes.append(f"updated positive prompt Node {nid}.{key} ({len(str(prompt))} chars)")

            if negative_prompt is not None:
                if not neg_targets:
                    raise ValueError(
                        "Could not infer a negative prompt node in the embedded workflow. "
                        "Use `inspect_comfyui_image_workflow` and pass `overrides` for the exact node ID."
                    )
                for nid, key in neg_targets:
                    base_workflow[nid]["inputs"][key] = str(negative_prompt)
                    overridden_keys.add((nid, key))
                    edit_notes.append(
                        f"updated negative prompt Node {nid}.{key} ({len(str(negative_prompt))} chars)"
                    )

            # 4. Auto-inject missing trigger words for newly added/enabled LoRAs into positive prompt(s).
            if inject_triggers and added_exact_loras and pos_targets:
                injected_triggers: List[str] = []
                for exact_name in added_exact_loras:
                    l_info = await asyncio.to_thread(
                        self._extract_lora_info, exact_name, catalog_map
                    )
                    for tw in l_info.get("trigger_words") or []:
                        tw_clean = str(tw).strip()
                        if not tw_clean or tw_clean.lower() in parsed_skip_triggers:
                            continue
                        already_in_all = all(
                            tw_clean.lower() in str(base_workflow[nid]["inputs"].get(key, "")).lower()
                            for nid, key in pos_targets
                        )
                        if not already_in_all:
                            for nid, key in pos_targets:
                                cur_txt = str(base_workflow[nid]["inputs"].get(key, ""))
                                if tw_clean.lower() not in cur_txt.lower():
                                    sep = ", " if cur_txt.strip() and not cur_txt.rstrip().endswith(",") else (" " if cur_txt.strip() else "")
                                    base_workflow[nid]["inputs"][key] = f"{cur_txt.rstrip()}{sep}{tw_clean}"
                            if tw_clean not in injected_triggers:
                                injected_triggers.append(tw_clean)
                if injected_triggers:
                    edit_notes.append(f"injected triggers: {', '.join(injected_triggers)}")

            # 5. Apply semantic sampler overrides.
            semantic_sampler = {
                k: v
                for k, v in (
                    ("steps", int(steps) if steps is not None else None),
                    ("cfg", float(cfg) if cfg is not None else None),
                    ("sampler_name", str(sampler_name).strip() if sampler_name is not None and str(sampler_name).strip() else None),
                    ("scheduler", str(scheduler).strip() if scheduler is not None and str(scheduler).strip() else None),
                    ("denoise", float(denoise) if denoise is not None else None),
                )
                if v is not None
            }
            if semantic_sampler:
                applied_s = 0
                for nid, node in base_workflow.items():
                    inputs = node.get("inputs") or {}
                    for sk, sv in semantic_sampler.items():
                        if sk in inputs and not self._is_comfyui_link(inputs[sk]):
                            inputs[sk] = sv
                            overridden_keys.add((nid, sk))
                            applied_s += 1
                if applied_s == 0:
                    raise ValueError(
                        f"None of the requested sampler parameters ({list(semantic_sampler.keys())}) "
                        "were found as editable scalar inputs in the embedded workflow."
                    )
                edit_notes.append(
                    "sampler: " + ", ".join(f"{k}={v!r}" for k, v in semantic_sampler.items())
                )

            # 6. Apply semantic width/height overrides.
            if width is not None or height is not None:
                dim_updates = 0
                for nid, node in base_workflow.items():
                    inputs = node.get("inputs") or {}
                    if (
                        "width" in inputs
                        and "height" in inputs
                        and isinstance(inputs["width"], (int, float))
                        and not isinstance(inputs["width"], bool)
                        and isinstance(inputs["height"], (int, float))
                        and not isinstance(inputs["height"], bool)
                    ):
                        if width is not None:
                            inputs["width"] = int(width)
                            overridden_keys.add((nid, "width"))
                        if height is not None:
                            inputs["height"] = int(height)
                            overridden_keys.add((nid, "height"))
                        dim_updates += 1
                        edit_notes.append(
                            f"size Node {nid}={inputs['width']}x{inputs['height']}"
                        )
                if dim_updates == 0:
                    raise ValueError(
                        "No editable latent width/height node was found in the embedded workflow. "
                        "Use `inspect_comfyui_image_workflow` and pass `overrides` for the exact node ID."
                    )

            # 7. Apply raw node overrides last (highest precedence).
            if parsed_overrides:
                ov_notes, ov_keys = self._apply_workflow_overrides(base_workflow, parsed_overrides)
                edit_notes.extend(ov_notes)
                overridden_keys.update(ov_keys)
        except Exception as e:
            return f"Could not apply edits to embedded workflow: {e}"

        self._is_generating = True
        submitted = False
        wf_tag = f"edit:{Path(source_label).name}"
        turn_key, has_unique_turn_id = self._build_turn_key(
            __user__=__user__,
            __messages__=__messages__,
            __chat_id__=__chat_id__,
            __message_id__=__message_id__,
            __metadata__=__metadata__,
        )
        turn_state = self._get_turn_state(turn_key, has_unique_turn_id)
        try:
            all_native_files: List[Dict[str, str]] = []
            all_saved_paths: List[str] = []
            all_node_notes: List[str] = []
            used_seeds: List[int] = []
            seed_source = "original"
            total_start_ts = time.time()

            out_root = Path(self.valves.OUTPUT_DIR)
            cache_dir = Path(self.valves.GENERATED_IMAGE_CACHE_DIR)
            cache_dir.mkdir(parents=True, exist_ok=True)

            for run_idx in range(safe_count):
                iter_workflow = copy.deepcopy(base_workflow)
                iter_seeds, iter_seed_src = self._apply_embedded_seed_policy(
                    iter_workflow, seed, bool(randomize_seed), run_idx, overridden_keys
                )
                if run_idx == 0:
                    seed_source = iter_seed_src
                used_seeds.extend(iter_seeds)

                progress_prefix = (
                    f"[{wf_tag}] image {run_idx + 1}/{safe_count}"
                    if safe_count > 1
                    else f"[{wf_tag}]"
                )
                if __event_emitter__:
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                "description": f"{progress_prefix} submitted edited workflow to ComfyUI; generating...",
                                "done": False,
                            },
                        }
                    )

                submit_ts = time.time()
                node_err_summary = ""
                client_id = str(uuid.uuid4())
                tracker = _ComfyUIProgressTracker(iter_workflow, whitelist=None)
                ws_client: Optional[_ComfyUIWsClient] = None
                ws_task: Optional[asyncio.Task] = None

                async def _ws_pump(
                    _client: _ComfyUIWsClient, _tracker: _ComfyUIProgressTracker
                ) -> None:
                    try:
                        while True:
                            raw_msg = await _client.recv_text(timeout=30.0)
                            if raw_msg is None:
                                break
                            _tracker.handle_message(raw_msg)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass

                base_http = str(self.valves.COMFYUI_URL or "").strip().rstrip("/")
                if base_http.startswith("https://"):
                    ws_url = f"wss://{base_http[8:]}/ws?clientId={client_id}"
                elif base_http.startswith("http://"):
                    ws_url = f"ws://{base_http[7:]}/ws?clientId={client_id}"
                else:
                    ws_url = ""
                if ws_url:
                    try:
                        ws_client = _ComfyUIWsClient(ws_url, connect_timeout=4.0)
                        await ws_client.connect()
                        tracker.ws_connected = True
                        ws_task = asyncio.create_task(_ws_pump(ws_client, tracker))
                    except Exception as ws_err:
                        logger.debug(
                            "ComfyUI WebSocket progress connection unavailable (falling back to elapsed time): %s",
                            ws_err,
                        )
                        if ws_client:
                            await ws_client.close()
                            ws_client = None

                try:
                    refresh_notes = self._refresh_workflow_save_paths(
                        iter_workflow, overridden_keys=overridden_keys
                    )
                    if run_idx == 0 and refresh_notes:
                        edit_notes.extend(refresh_notes)
                    prompt_payload: Dict[str, Any] = {"prompt": iter_workflow}
                    if ws_client is not None:
                        prompt_payload["client_id"] = client_id
                    res = await asyncio.to_thread(
                        self._http_post_json,
                        f"{self.valves.COMFYUI_URL}/prompt",
                        prompt_payload,
                        15,
                    )
                    submitted = True
                    prompt_id = res["prompt_id"]
                    tracker.set_prompt_id(prompt_id)
                    node_err_summary, _ = self._extract_comfyui_node_errors(
                        res.get("node_errors")
                    )
                except urllib.error.HTTPError as e:
                    if ws_task:
                        ws_task.cancel()
                    if ws_client:
                        await ws_client.close()
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    err_detail = e.read().decode("utf-8", errors="ignore")
                    http_node_summary = ""
                    try:
                        parsed_err = json.loads(err_detail)
                        if isinstance(parsed_err, dict):
                            http_node_summary, _ = self._extract_comfyui_node_errors(
                                parsed_err.get("node_errors")
                            )
                    except Exception:
                        http_node_summary = ""
                    if http_node_summary:
                        return f"ComfyUI rejected the edited workflow ({e.code}): {http_node_summary}."
                    return f"ComfyUI rejected the edited workflow ({e.code}): {err_detail[:400]}"
                except Exception as e:
                    if ws_task:
                        ws_task.cancel()
                    if ws_client:
                        await ws_client.close()
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    return f"Could not submit the edited workflow to ComfyUI: {e}"

                iter_completed = False
                gen_timeout_sec = self._resolve_generation_timeout_sec()
                deadline_ts = submit_ts + gen_timeout_sec
                try:
                    while time.time() < deadline_ts:
                        tracker.wake_event.clear()
                        try:
                            await asyncio.wait_for(tracker.wake_event.wait(), timeout=2.0)
                        except asyncio.TimeoutError:
                            pass

                        now_ts = time.time()
                        elapsed = int(now_ts - submit_ts)
                        if __event_emitter__ and not tracker.execution_done and tracker.should_emit(now_ts):
                            tracker.mark_emitted(now_ts)
                            await __event_emitter__(
                                {
                                    "type": "status",
                                    "data": {
                                        "description": tracker.format_status(progress_prefix, elapsed),
                                        "done": False,
                                    },
                                }
                            )

                        try:
                            history = await asyncio.to_thread(
                                self._http_get_json,
                                f"{self.valves.COMFYUI_URL}/history/{prompt_id}",
                                10,
                            )
                        except Exception:
                            continue

                        if prompt_id in history:
                            record = history[prompt_id]
                            if record.get("status", {}).get("status_str") == "error":
                                if all_native_files and __event_emitter__:
                                    await self._emit_turn_files(
                                        turn_key,
                                        turn_state,
                                        all_native_files,
                                        __event_emitter__,
                                        __chat_id__=__chat_id__,
                                        __message_id__=__message_id__,
                                        __metadata__=__metadata__,
                                    )
                                if __event_emitter__:
                                    await __event_emitter__(
                                        {
                                            "type": "status",
                                            "data": {
                                                "description": f"{progress_prefix} ComfyUI reported an execution error.",
                                                "done": True,
                                            },
                                        }
                                    )
                                err_msg = self._format_comfyui_execution_error(
                                    record, wf_tag, []
                                )
                                if all_native_files:
                                    return f"{err_msg} Kept {len(all_native_files)} previously generated image(s)."
                                return err_msg

                            outputs = record.get("outputs", {})
                            collected_imgs: List[Dict[str, Any]] = []
                            seen_keys = set()

                            for node_id, out in outputs.items():
                                if not isinstance(out, dict):
                                    continue
                                for val in out.values():
                                    if not isinstance(val, list):
                                        continue
                                    for item in val:
                                        if not (isinstance(item, dict) and "filename" in item):
                                            continue
                                        img_type = item.get("type", "output")
                                        sub = (
                                            item.get("subfolder", "")
                                            .replace("\\", "/")
                                            .strip("/")
                                        )
                                        dedup_key = (
                                            node_id,
                                            sub,
                                            item["filename"],
                                            img_type,
                                        )
                                        if dedup_key in seen_keys:
                                            continue
                                        seen_keys.add(dedup_key)

                                        source_file: Optional[Path] = None
                                        if img_type == "output" and out_root.exists():
                                            cand = (
                                                out_root / sub / item["filename"]
                                                if sub
                                                else out_root / item["filename"]
                                            )
                                            if cand.exists():
                                                source_file = cand

                                        collected_imgs.append(
                                            {
                                                "node_id": node_id,
                                                "filename": item["filename"],
                                                "subfolder": sub,
                                                "type": img_type,
                                                "source_file": source_file,
                                            }
                                        )

                            # Prefer SaveImage / output-type images so intermediate Preview/Comparer nodes do not flood chat.
                            save_class_ids = {
                                nid
                                for nid, node in iter_workflow.items()
                                if "saveimage" in str(node.get("class_type", "")).lower()
                            }
                            save_only = [
                                item for item in collected_imgs if item["node_id"] in save_class_ids
                            ]
                            if not save_only:
                                save_only = [
                                    item for item in collected_imgs if item["type"] == "output"
                                ]
                            if save_only:
                                collected_imgs = save_only

                            if not collected_imgs:
                                if all_native_files and __event_emitter__:
                                    await self._emit_turn_files(
                                        turn_key,
                                        turn_state,
                                        all_native_files,
                                        __event_emitter__,
                                        __chat_id__=__chat_id__,
                                        __message_id__=__message_id__,
                                        __metadata__=__metadata__,
                                    )
                                if __event_emitter__:
                                    await __event_emitter__(
                                        {
                                            "type": "status",
                                            "data": {
                                                "description": f"{progress_prefix} completed, but produced no output images.",
                                                "done": True,
                                            },
                                        }
                                    )
                                if node_err_summary:
                                    return (
                                        f"The edited workflow completed, but produced no output images. "
                                        f"ComfyUI reported node errors: {node_err_summary}."
                                    )
                                return "The edited workflow completed, but produced no output images."

                            batch_id = f"{int(time.time() * 1000) % 65536:04x}_e{run_idx + 1}"
                            for idx, entry in enumerate(collected_imgs, start=1):
                                fname = entry["filename"]
                                sub = entry["subfolder"]
                                img_type = entry["type"]
                                src_file: Optional[Path] = entry["source_file"]

                                ext = Path(fname).suffix or ".png"
                                local_name = f"{batch_id}_{idx}{ext}"
                                local_file = cache_dir / local_name

                                def _fetch_to_local(
                                    _src: Optional[Path] = src_file,
                                    _fname: str = fname,
                                    _sub: str = sub,
                                    _itype: str = img_type,
                                    _dst: Path = local_file,
                                ):
                                    if _src and _src.exists():
                                        _dst.write_bytes(_src.read_bytes())
                                        return
                                    q = urllib.parse.urlencode(
                                        {
                                            "filename": _fname,
                                            "subfolder": _sub,
                                            "type": _itype,
                                        }
                                    )
                                    view_url = f"{self.valves.COMFYUI_URL}/view?{q}"
                                    with urllib.request.urlopen(view_url, timeout=30) as r:
                                        _dst.write_bytes(r.read())

                                try:
                                    await asyncio.to_thread(_fetch_to_local)
                                except Exception:
                                    continue

                                all_native_files.append(
                                    {
                                        "type": "image",
                                        "url": f"/cache/image/generations/{local_name}",
                                    }
                                )
                                all_saved_paths.append(str(local_file))
                                tag_label = "Save" if img_type == "output" else "Preview"
                                note_str = f"Node {entry['node_id']} ({tag_label})"
                                if note_str not in all_node_notes:
                                    all_node_notes.append(note_str)

                            iter_completed = True
                            break
                finally:
                    if ws_task:
                        ws_task.cancel()
                        try:
                            await ws_task
                        except (asyncio.CancelledError, Exception):
                            pass
                    if ws_client:
                        await ws_client.close()

                if not iter_completed:
                    if all_native_files and __event_emitter__:
                        await self._emit_turn_files(
                            turn_key,
                            turn_state,
                            all_native_files,
                            __event_emitter__,
                            __chat_id__=__chat_id__,
                            __message_id__=__message_id__,
                            __metadata__=__metadata__,
                        )
                    if __event_emitter__:
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"{progress_prefix} timed out while waiting for ComfyUI.",
                                    "done": True,
                                },
                            }
                        )
                    return f"Timed out after {int(gen_timeout_sec)}s while waiting for ComfyUI. Kept {len(all_native_files)} previously generated image(s)."

            if all_native_files:
                total_elapsed = int(time.time() - total_start_ts)
                if __event_emitter__:
                    await self._emit_turn_files(
                        turn_key,
                        turn_state,
                        all_native_files,
                        __event_emitter__,
                        __chat_id__=__chat_id__,
                        __message_id__=__message_id__,
                        __metadata__=__metadata__,
                    )
                    await __event_emitter__(
                        {
                            "type": "status",
                            "data": {
                                "description": f"[{wf_tag}] Complete: {len(all_native_files)} image(s) in {total_elapsed}s.",
                                "done": True,
                            },
                        }
                    )

                seed_text = (
                    f"seeds: {json.dumps(used_seeds)} (source: {seed_source})"
                    if used_seeds
                    else "seed: unchanged / none"
                )
                edits_text = "; ".join(edit_notes) if edit_notes else "None (exact rerun)"
                return (
                    f"TASK_STATE: 100% COMPLETED. {len(all_native_files)} image(s) generated from edited embedded workflow "
                    f"(source: {source_label} [{source_kind}], count: {safe_count}, {seed_text}, total_time: {total_elapsed}s, "
                    f"edits: {edits_text}, pipeline: {' -> '.join(all_node_notes)}, "
                    f"image_paths: {json.dumps(all_saved_paths, ensure_ascii=False)}). "
                    "If visual inspection or further edits are requested, proceed to the next tool call; "
                    "otherwise stop calling tools and reply directly to the user in the user's language."
                )

            return f"The edited workflow ended without saving any output images (source: {source_label})."
        finally:
            try:
                if submitted:
                    await self._free_comfyui_memory()
            finally:
                self._is_generating = False
