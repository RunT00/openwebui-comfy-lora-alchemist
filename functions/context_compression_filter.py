"""
title: Context Compression Filter
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Prune old tool output and summarize earlier turns, automatically detecting the chat context window and triggering compression at a configurable percentage.
required_open_webui_version: 0.4.0
requirements: pydantic
version: 1.1.0
license: MIT
"""

import asyncio
import hashlib
import json
import os
import re
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Awaitable, Callable, Dict, List, Optional
from pydantic import BaseModel, Field


class Filter:
    class Valves(BaseModel):
        priority: int = Field(
            default=0,
            description="Filter execution priority. Lower values run first.",
        )
        ENABLE_TOOL_PRUNING: bool = Field(
            default=True,
            description="First-stage compression: fold verbose JSON returned by older tool calls without a model request.",
        )
        KEEP_RECENT_TOOL_TURNS: int = Field(
            default=3,
            description="Number of recent user turns whose tool results remain complete. Older results are folded.",
        )
        ENABLE_AUTO_SUMMARY: bool = Field(
            default=True,
            description="Second-stage compression: summarize earlier conversation when the estimated context reaches the configured ratio.",
        )
        TRIGGER_RATIO: float = Field(
            default=0.75,
            ge=0.0,
            le=1.0,
            description="Trigger compression when estimated tokens reach this ratio of the context window (e.g., 0.75 = 75%).",
        )
        TARGET_RATIO: float = Field(
            default=0.45,
            ge=0.0,
            le=1.0,
            description="Target token ratio to retain after compression (e.g., 0.45 = 45% of the context window).",
        )
        CONTEXT_WINDOW_OVERRIDE: int = Field(
            default=0,
            description="Manual context window size in tokens. Set to 0 to auto-detect from the active chat/model settings.",
        )
        FALLBACK_CONTEXT_WINDOW: int = Field(
            default=65536,
            description="Fallback context window size in tokens when auto-detection is unavailable.",
        )
        KEEP_RECENT_TURNS: int = Field(
            default=4,
            description="Number of recent complete turns to keep after summarization, including user, assistant, and tool messages.",
        )
        SUMMARY_API_URL: str = Field(
            default="http://host.docker.internal:11434/v1/chat/completions",
            description="OpenAI-compatible endpoint used to generate summaries.",
        )
        SUMMARY_MODEL_NAME: str = Field(
            default="",
            description="Summary model ID. Leave blank to use the model selected for the current chat.",
        )
        SUMMARY_API_KEY: str = Field(
            default="",
            description="API key for the summary endpoint, if authentication is enabled.",
        )
        SUMMARY_MAX_TOKENS: int = Field(
            default=1500,
            description="Maximum number of tokens allowed in a single summary response.",
        )
        SUMMARY_MAX_CHARS: int = Field(
            default=20000,
            ge=2000,
            le=200000,
            description="Maximum transcript characters sent to the summary endpoint per pass. Lower values reduce prefill memory spikes on local servers.",
        )
        DEBUG_LOG: bool = Field(
            default=False,
            description="Log token estimates and summary checkpoint details to the Open WebUI server log.",
        )

    _CJK_RE = re.compile(r"[\u4e00-\u9fff]")
    _THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL)
    _MAX_CACHE_ENTRIES = 100

    def __init__(self):
        self.valves = self.Valves()
        self._memory_cache: Dict[str, Dict[str, Any]] = {}
        self._cache_file = os.path.join(
            tempfile.gettempdir(), "openwebui_context_compression_summary_cache.json"
        )

    def _resolve_context_window(
        self, body: dict, __model__: Optional[dict]
    ) -> int:
        """Resolve the active model's context window, preferring explicit settings."""
        if self.valves.CONTEXT_WINDOW_OVERRIDE > 0:
            return self.valves.CONTEXT_WINDOW_OVERRIDE

        model = __model__ if isinstance(__model__, dict) else {}
        options = body.get("options")
        options = options if isinstance(options, dict) else {}
        model_params = model.get("params")
        model_params = model_params if isinstance(model_params, dict) else {}
        info = model.get("info")
        info = info if isinstance(info, dict) else {}
        info_params = info.get("params")
        info_params = info_params if isinstance(info_params, dict) else {}
        ollama = model.get("ollama")
        ollama = ollama if isinstance(ollama, dict) else {}
        details = ollama.get("details")
        details = details if isinstance(details, dict) else {}

        candidates = (
            options.get("num_ctx"),
            body.get("num_ctx"),
            model_params.get("num_ctx"),
            info_params.get("num_ctx"),
            details.get("context_length"),
        )
        for value in candidates:
            if isinstance(value, bool):
                continue
            try:
                context_window = int(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if isinstance(value, float) and not value.is_integer():
                continue
            if isinstance(value, str) and str(context_window) != value.strip():
                continue
            if context_window > 0:
                return context_window

        fallback = self.valves.FALLBACK_CONTEXT_WINDOW
        return fallback if fallback > 0 else 65536

    def _load_disk_cache(self) -> Dict[str, Dict[str, Any]]:
        if not os.path.exists(self._cache_file):
            return {}
        try:
            with open(self._cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _prune_cache(self, cache_data: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Keep only the most recently updated checkpoint entries."""
        if len(cache_data) <= self._MAX_CACHE_ENTRIES:
            return cache_data
        sorted_items = sorted(
            cache_data.items(),
            key=lambda item: item[1].get("updated_at", 0),
            reverse=True,
        )[: self._MAX_CACHE_ENTRIES]
        return dict(sorted_items)

    def _save_disk_cache(self, cache_data: Dict[str, Dict[str, Any]]) -> None:
        try:
            cache_data = self._prune_cache(cache_data)

            tmp_path = f"{self._cache_file}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(cache_data, f, ensure_ascii=False)
            os.replace(tmp_path, self._cache_file)
        except Exception:
            pass

    def _get_chat_key(
        self,
        body: dict,
        metadata: Optional[dict],
        non_system: List[Dict[str, Any]],
    ) -> str:
        """Prefer the Open WebUI chat ID, falling back to a hash of the first user message."""
        chat_id = None
        if isinstance(metadata, dict):
            chat_id = metadata.get("chat_id")
        if not chat_id and isinstance(body.get("metadata"), dict):
            chat_id = body["metadata"].get("chat_id")
        if chat_id:
            return f"chat_{chat_id}"

        for msg in non_system:
            if msg.get("role") == "user":
                first_text = self._extract_plain_text(msg.get("content")).strip()
                if first_text:
                    digest = hashlib.sha256(first_text.encode("utf-8")).hexdigest()[:16]
                    return f"hash_{digest}"
        return "default_chat"

    def _get_cached_checkpoint(self, chat_key: str) -> Optional[Dict[str, Any]]:
        if chat_key in self._memory_cache:
            return self._memory_cache[chat_key]
        disk_cache = self._load_disk_cache()
        if chat_key in disk_cache:
            self._memory_cache[chat_key] = disk_cache[chat_key]
            self._memory_cache = self._prune_cache(self._memory_cache)
            return disk_cache[chat_key]
        return None

    def _set_cached_checkpoint(
        self, chat_key: str, covered_user_turns: int, summary_text: str
    ) -> None:
        entry = {
            "covered_user_turns": covered_user_turns,
            "summary_text": summary_text,
            "updated_at": time.time(),
        }
        self._memory_cache[chat_key] = entry
        self._memory_cache = self._prune_cache(self._memory_cache)
        disk_cache = self._load_disk_cache()
        disk_cache[chat_key] = entry
        self._save_disk_cache(disk_cache)

    def _estimate_text_tokens(self, text: str) -> int:
        """Estimate token count conservatively for mixed CJK and other text without list allocations."""
        if not text:
            return 0
        cjk_chars = sum(1 for _ in self._CJK_RE.finditer(text))
        other_chars = len(text) - cjk_chars
        return int(cjk_chars * 1.8 + other_chars * 0.35)

    def _estimate_single_message_tokens(self, msg: Dict[str, Any]) -> int:
        """Estimate the token count for a single message."""
        total = 8  # Per-message role and template overhead.
        content = msg.get("content")
        if isinstance(content, str):
            total += self._estimate_text_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    if part.get("type") == "text":
                        total += self._estimate_text_tokens(
                            str(part.get("text", ""))
                        )
                    elif part.get("type") == "image_url":
                        total += 1024  # Estimated token cost for one image.

        tool_calls = msg.get("tool_calls")
        if tool_calls:
            try:
                total += self._estimate_text_tokens(
                    json.dumps(tool_calls, ensure_ascii=False)
                )
            except Exception:
                total += 200
        return total

    def _estimate_messages_tokens(self, messages: List[Dict[str, Any]]) -> int:
        """Estimate the token count for a list of messages."""
        return sum(self._estimate_single_message_tokens(msg) for msg in messages)

    def _extract_plain_text(self, content: Any) -> str:
        """Extract message text while excluding base64 image data."""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
                elif item.get("type") == "image_url":
                    parts.append("[Reference image attached]")
            return "\n".join(parts)
        return str(content or "")

    def _apply_tool_pruning(
        self, messages: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """First-stage compression: fold old tool payloads while preserving tool call IDs."""
        if not self.valves.ENABLE_TOOL_PRUNING:
            return messages

        user_indices = [i for i, m in enumerate(messages) if m.get("role") == "user"]
        if len(user_indices) <= self.valves.KEEP_RECENT_TOOL_TURNS:
            return messages

        tool_cutoff = user_indices[-self.valves.KEEP_RECENT_TOOL_TURNS]
        result = []
        for i, msg in enumerate(messages):
            if i < tool_cutoff and msg.get("role") == "tool":
                old_content = str(msg.get("content", ""))
                if len(old_content) > 120 and not old_content.startswith(
                    "[Archived tool output"
                ):
                    t_name = msg.get("name", "tool")
                    new_msg = dict(msg)
                    new_msg[
                        "content"
                    ] = f"[Archived tool output: {t_name} ({len(old_content)} original characters; folded to save context)]"
                    result.append(new_msg)
                    continue
            result.append(msg)
        return result

    def _build_summary_block(
        self, summary_text: str, covered_turns: int
    ) -> List[Dict[str, Any]]:
        """Wrap the summary in alternating user and assistant messages for chat template compatibility."""
        return [
            {
                "role": "user",
                "content": f"[Automatic context compression: {covered_turns} earlier turns archived] Continue using the summary below.",
            },
            {
                "role": "assistant",
                "content": f"Summary loaded for {covered_turns} earlier turns. Continue with these details and parameters:\n\n{summary_text}",
            },
        ]

    def _choose_summary_coverage(
        self,
        system_msgs: List[Dict[str, Any]],
        raw_non_system: List[Dict[str, Any]],
        raw_user_indices: List[int],
        previous_covered_turns: int,
        target_tokens: int,
    ) -> int:
        """Choose how much history to archive while keeping the configured recent turns."""
        max_covered_turns = max(
            0, len(raw_user_indices) - self.valves.KEEP_RECENT_TURNS
        )
        if max_covered_turns <= previous_covered_turns:
            return previous_covered_turns

        # Precompute suffix token counts once (O(N)) to avoid repeated list copies and JSON dumps.
        sys_tokens = self._estimate_messages_tokens(system_msgs)
        n_msgs = len(raw_non_system)
        suffix_tokens = [0] * (n_msgs + 1)
        for idx in range(n_msgs - 1, -1, -1):
            suffix_tokens[idx] = suffix_tokens[idx + 1] + self._estimate_single_message_tokens(
                raw_non_system[idx]
            )

        for covered_turns in range(previous_covered_turns + 1, max_covered_turns + 1):
            suffix_start = (
                raw_user_indices[covered_turns]
                if covered_turns < len(raw_user_indices)
                else n_msgs
            )
            summary_template_tokens = self._estimate_messages_tokens(
                self._build_summary_block("", covered_turns)
            )
            # Reserve the configured maximum summary length when aiming for the target.
            estimated_tokens = (
                sys_tokens
                + summary_template_tokens
                + suffix_tokens[suffix_start]
                + self.valves.SUMMARY_MAX_TOKENS
            )
            if estimated_tokens <= target_tokens:
                return covered_turns

        # Preserve KEEP_RECENT_TURNS even when those turns alone exceed the target.
        return max_covered_turns

    def _format_transcript_for_summary(
        self, messages: List[Dict[str, Any]], max_chars: Optional[int] = None
    ) -> str:
        """Format older messages as a concise transcript for summarization."""
        if max_chars is None:
            max_chars = max(2000, int(self.valves.SUMMARY_MAX_CHARS))
        lines: List[str] = []
        for msg in messages:
            role = msg.get("role", "unknown")
            text = self._extract_plain_text(msg.get("content")).strip()

            if role == "user":
                if text:
                    lines.append(f"User: {text}")
            elif role == "assistant":
                clean_text = self._THINK_RE.sub("", text).strip()
                if clean_text:
                    lines.append(f"Assistant: {clean_text}")
                elif msg.get("tool_calls"):
                    called = [
                        tc.get("function", {}).get("name", "tool")
                        for tc in msg.get("tool_calls", [])
                        if isinstance(tc, dict)
                    ]
                    lines.append(f"Assistant called tools: {', '.join(called)}")
            elif role == "tool":
                tool_name = msg.get("name", "tool")
                if text.startswith("[Archived tool output"):
                    continue
                snippet = text[:400] + ("..." if len(text) > 400 else "")
                lines.append(f"Tool result ({tool_name}): {snippet}")

        transcript = "\n\n".join(lines)
        if len(transcript) > max_chars:
            transcript = "...(earlier transcript truncated)...\n\n" + transcript[-max_chars:]
        return transcript

    def _sanitize_endpoint_url(self, raw_url: str) -> str:
        """Return the summary endpoint URL without credentials, query strings, or fragments."""
        url = (raw_url or "").strip()
        if not url:
            return "(empty SUMMARY_API_URL)"
        try:
            parts = urllib.parse.urlsplit(url)
            if not parts.scheme or not parts.netloc:
                return "(invalid SUMMARY_API_URL)"
            host = parts.hostname or ""
            if ":" in host:
                host = f"[{host}]"
            netloc = f"{host}:{parts.port}" if parts.port is not None else host
            return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, "", ""))
        except Exception:
            return "(invalid SUMMARY_API_URL)"

    def _format_summary_error(
        self, error: Exception, raw_url: str, model_id: str
    ) -> str:
        """Format summary request failures into a concise, actionable status message."""
        endpoint = self._sanitize_endpoint_url(raw_url)
        target = f"{endpoint} (model: {model_id})" if model_id else endpoint

        if isinstance(error, urllib.error.HTTPError):
            http_reason = f" {error.reason}" if error.reason else ""
            return (
                f"HTTP {error.code}{http_reason} from {target}. "
                "Check SUMMARY_API_URL, SUMMARY_MODEL_NAME, and SUMMARY_API_KEY."
            )
        if isinstance(error, urllib.error.URLError):
            reason = error.reason
            if isinstance(reason, ConnectionRefusedError) or getattr(
                reason, "errno", None
            ) in (61, 111, 10061):
                return (
                    f"connection refused at {target}. "
                    "Check SUMMARY_API_URL or set ENABLE_AUTO_SUMMARY=false."
                )
            if isinstance(reason, (TimeoutError, socket.timeout)):
                return f"request timed out at {target}."
            return f"unable to reach {target}: {reason}."
        if isinstance(error, (TimeoutError, socket.timeout)):
            return f"request timed out at {target}."
        if isinstance(error, json.JSONDecodeError):
            return f"invalid JSON response from {target}."
        if isinstance(error, ValueError):
            return (
                f"invalid endpoint configuration ({endpoint}). "
                "Check SUMMARY_API_URL or set ENABLE_AUTO_SUMMARY=false."
            )
        if isinstance(error, (KeyError, IndexError, TypeError)):
            return f"unexpected response format from {target}: {error}."
        return f"{type(error).__name__} from {target}: {error}."

    def _call_summary_llm(
        self, model_id: str, transcript: str, previous_summary: str = ""
    ) -> str:
        """Call an OpenAI-compatible endpoint to generate or update a structured summary."""
        system_instruction = (
            "You are a precise conversation summarization assistant. Condense the earlier chat into a structured summary of at most 600 words so work can continue smoothly.\n"
            "Preserve these details when present:\n"
            "1. The core task and confirmed requirements or decisions;\n"
            "2. For image generation or ComfyUI: workflow name, selected LoRA paths and strengths, trigger words, the latest complete English prompt, aspect ratio, and rejected directions;\n"
            "3. For coding or technical debugging: file paths, key settings, investigated causes, and conclusions.\n"
            "Return only the summary. Avoid greetings and retain exact parameters and technical terms."
        )

        if previous_summary:
            user_prompt = (
                f"Existing summary:\n{previous_summary}\n\n"
                f"New earlier transcript:\n{transcript}\n\n"
                "Merge the existing summary and new transcript into one complete, up-to-date summary."
            )
        else:
            user_prompt = f"Summarize this earlier conversation:\n\n{transcript}"

        payload = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": self.valves.SUMMARY_MAX_TOKENS,
            "temperature": 0.2,
            "stream": False,
        }

        headers = {"Content-Type": "application/json"}
        api_key = (self.valves.SUMMARY_API_KEY or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = urllib.request.Request(
            self.valves.SUMMARY_API_URL.strip(),
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            raw_reply = res["choices"][0]["message"]["content"].strip()
            clean_reply = self._THINK_RE.sub("", raw_reply).strip()
            # Remove an unclosed reasoning tag if the response was cut off.
            if "<think>" in clean_reply:
                clean_reply = clean_reply.split("<think>")[0].strip()
            return clean_reply

    async def inlet(
        self,
        body: dict,
        __user__: Optional[dict] = None,
        __metadata__: Optional[dict] = None,
        __model__: Optional[dict] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> dict:
        context_window = self._resolve_context_window(body, __model__)
        trigger_tokens = int(context_window * self.valves.TRIGGER_RATIO)
        target_tokens = int(context_window * self.valves.TARGET_RATIO)

        messages = body.get("messages")
        if not isinstance(messages, list) or len(messages) < 3:
            return body

        # 1. Keep leading system messages unchanged.
        first_non_sys = 0
        while (
            first_non_sys < len(messages)
            and messages[first_non_sys].get("role") == "system"
        ):
            first_non_sys += 1

        system_msgs = messages[:first_non_sys]
        raw_non_system = messages[first_non_sys:]

        raw_user_indices = [
            i for i, m in enumerate(raw_non_system) if m.get("role") == "user"
        ]
        if not raw_user_indices:
            return body

        chat_key = self._get_chat_key(body, __metadata__, raw_non_system)
        prev_covered_turns = 0
        prev_summary = ""

        # 2. Reuse a cached checkpoint to avoid replaying the full history on the next turn.
        if self.valves.ENABLE_AUTO_SUMMARY:
            cached = self._get_cached_checkpoint(chat_key)
            if cached:
                c_turns = int(cached.get("covered_user_turns", 0))
                c_text = str(cached.get("summary_text", "")).strip()
                # Invalidate the checkpoint if the chat was shortened or rolled back.
                if 0 < c_turns < len(raw_user_indices) and c_text:
                    prev_covered_turns = c_turns
                    prev_summary = c_text

        if prev_covered_turns > 0:
            cutoff_msg_idx = raw_user_indices[prev_covered_turns]
            working_non_system = self._build_summary_block(
                prev_summary, prev_covered_turns
            ) + [dict(m) for m in raw_non_system[cutoff_msg_idx:]]
        else:
            working_non_system = [dict(m) for m in raw_non_system]

        # 3. First-stage compression: fold tool results outside the recent-turn window.
        working_non_system = self._apply_tool_pruning(working_non_system)
        current_tokens = self._estimate_messages_tokens(
            system_msgs + working_non_system
        )

        if self.valves.DEBUG_LOG:
            sys_tk = self._estimate_messages_tokens(system_msgs)
            tool_tk = self._estimate_messages_tokens(
                [m for m in working_non_system if m.get("role") == "tool"]
            )
            print(
                f"[ContextCompression] key={chat_key} | context_window={context_window} | "
                f"trigger_tokens={trigger_tokens} | target_tokens={target_tokens} | "
                f"total_turns={len(raw_user_indices)} | "
                f"cached_turns={prev_covered_turns} | est_tokens={current_tokens} "
                f"(sys={sys_tk}, tool={tool_tk})"
            )

        # 4. Second-stage compression: advance the summary checkpoint if the context remains over the threshold.
        if (
            self.valves.ENABLE_AUTO_SUMMARY
            and current_tokens >= trigger_tokens
            and len(raw_user_indices) > self.valves.KEEP_RECENT_TURNS
        ):
            new_covered_turns = self._choose_summary_coverage(
                system_msgs,
                raw_non_system,
                raw_user_indices,
                prev_covered_turns,
                target_tokens,
            )
            if new_covered_turns > prev_covered_turns:
                start_msg_idx = (
                    raw_user_indices[prev_covered_turns]
                    if prev_covered_turns > 0
                    else 0
                )
                end_msg_idx = (
                    raw_user_indices[new_covered_turns]
                    if new_covered_turns < len(raw_user_indices)
                    else len(raw_non_system)
                )
                to_summarize = raw_non_system[start_msg_idx:end_msg_idx]

                target_model = (
                    self.valves.SUMMARY_MODEL_NAME.strip()
                    or str(body.get("model", "")).strip()
                )
                if to_summarize and target_model:
                    if __event_emitter__:
                        context_percent = current_tokens / context_window * 100
                        await __event_emitter__(
                            {
                                "type": "status",
                                "data": {
                                    "description": f"Context reached {context_percent:.0f}% ({current_tokens / 1000:.1f}k / {context_window / 1000:.1f}k), compressing history. Updating the summary for turns {prev_covered_turns + 1}–{new_covered_turns}...",
                                    "done": False,
                                },
                            }
                        )

                    try:
                        transcript = self._format_transcript_for_summary(to_summarize)
                        del to_summarize
                        summary_text = await asyncio.to_thread(
                            self._call_summary_llm,
                            target_model,
                            transcript,
                            prev_summary,
                        )
                        del transcript

                        if summary_text:
                            self._set_cached_checkpoint(
                                chat_key, new_covered_turns, summary_text
                            )
                            working_non_system = self._build_summary_block(
                                summary_text, new_covered_turns
                            ) + [dict(m) for m in raw_non_system[end_msg_idx:]]
                            working_non_system = self._apply_tool_pruning(
                                working_non_system
                            )
                            new_tokens = self._estimate_messages_tokens(
                                system_msgs + working_non_system
                            )

                            if __event_emitter__:
                                await __event_emitter__(
                                    {
                                        "type": "status",
                                        "data": {
                                            "description": f"Context compressed ({current_tokens / 1000:.1f}K → {new_tokens / 1000:.1f}K tokens); archived {new_covered_turns} earlier turns.",
                                            "done": True,
                                        },
                                    }
                                )
                        else:
                            if __event_emitter__:
                                await __event_emitter__(
                                    {
                                        "type": "status",
                                        "data": {
                                            "description": "The summary response was empty. Increase SUMMARY_MAX_TOKENS or select a non-reasoning model.",
                                            "done": True,
                                        },
                                    }
                                )
                    except Exception as e:
                        if __event_emitter__:
                            detail = self._format_summary_error(
                                e, self.valves.SUMMARY_API_URL, target_model
                            )
                            await __event_emitter__(
                                {
                                    "type": "status",
                                    "data": {
                                        "description": f"Summarization skipped: {detail} Basic pruning was kept.",
                                        "done": True,
                                    },
                                }
                            )

        body["messages"] = system_msgs + working_non_system
        return body
