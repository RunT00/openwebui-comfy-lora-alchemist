"""
title: Image Self-Inspector
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Review generated images for severe anatomy or prop defects while preserving visual quality.
required_open_webui_version: 0.4.0
requirements: requests,Pillow,pydantic
version: 1.0.0
license: MIT
"""

import asyncio
import base64
import io
import json
import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional
import requests
from PIL import Image
from pydantic import BaseModel, Field


class Tools:
    class Valves(BaseModel):
        api_url: str = Field(
            default="http://host.docker.internal:11434/v1/chat/completions",
            description="OpenAI-compatible vision API endpoint.",
        )
        model_name: str = Field(
            default="",
            description="Vision model ID exposed by the configured API endpoint.",
        )
        api_key: str = Field(
            default="EMPTY",
            description="API key for the vision endpoint, if authentication is enabled.",
        )
        max_image_side: int = Field(
            default=1280,
            description="Maximum image side in pixels before inspection. Larger values preserve detail but use more memory.",
        )

    def __init__(self):
        self.valves = self.Valves()
        self._current_turn_key: Optional[tuple] = None
        self._turn_inspect_count: int = 0
        self._last_inspect_ts: float = 0.0

    def _encode_image_for_vlm(self, image_path: str) -> str:
        with Image.open(image_path) as img:
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGB")
            if max(img.size) > self.valves.max_image_side:
                img.thumbnail(
                    (self.valves.max_image_side, self.valves.max_image_side),
                    Image.Resampling.LANCZOS,
                )
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=90, optimize=True)
            b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")
            return f"data:image/jpeg;base64,{b64_img}"

    def _clean_list(self, items: Any) -> List[str]:
        if not isinstance(items, list):
            return []
        ignore = {"", "none", "n/a", "no flaws", "no obvious defects", "normal"}
        return [
            str(x).strip()
            for x in items
            if str(x).strip().lower() not in ignore
        ]

    async def inspect_image(
        self,
        image_path: str,
        criteria: str,
        is_retry: bool = False,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> str:
        """
        Inspect an image with visual quality as the priority and reject only severe structural or prop defects.
        Regeneration is allowed only for severe anatomy issues or major interaction prop/reflection errors. Minor local flaws are reported without blocking the image.
        :param image_path: Path to the image available to the Open WebUI process.
        :param criteria: Description of the inspection criteria.
        :param is_retry: Set to True for an image from the single allowed retry to prevent another regeneration loop.
        """
        if not os.path.exists(image_path):
            return json.dumps(
                {
                    "severity": "ERROR",
                    "pass": False,
                    "should_regenerate": False,
                    "critical_defects": [f"Image file not found: {image_path}"],
                    "minor_flaws": [],
                    "prompt_suggestion": "",
                    "action_instruction": "The image path does not exist. Do not regenerate blindly; explain the issue to the user.",
                },
                ensure_ascii=False,
            )

        # Track inspections per turn to prevent repeated regeneration.
        turn_key = None
        if __messages__:
            user_msgs = [
                m.get("content", "") for m in __messages__ if m.get("role") == "user"
            ]
            if user_msgs:
                turn_key = (len(user_msgs), str(user_msgs[-1]))

        if turn_key != self._current_turn_key or (
            turn_key is None and time.time() - self._last_inspect_ts > 120
        ):
            self._current_turn_key = turn_key
            self._turn_inspect_count = 0

        self._turn_inspect_count += 1
        self._last_inspect_ts = time.time()
        retry_limit_reached = bool(is_retry) or (self._turn_inspect_count >= 2)

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"Running visual quality and structure inspection {self._turn_inspect_count}...",
                        "done": False,
                    },
                }
            )

        data_url = await asyncio.to_thread(self._encode_image_for_vlm, image_path)

        system_prompt = (
            "You are an experienced AI art director who balances visual quality with basic anatomy, not a nitpicking machine.\n"
            "Core principle: Preserve attractive images with strong lighting and composition. Distinguish severe structural or prop defects from acceptable minor flaws.\n"
            "1. Add an item to `critical_defects` only for a severe structural or essential prop defect:\n"
            "   - A missing or extra full arm, leg, or head;\n"
            "   - Severe limb/body/object fusion, melting, truncation, or unnatural joint reversal;\n"
            "   - Major facial distortion (for example, three eyes or severely misaligned features) or extreme body proportions;\n"
            "   - A major failure in an essential interaction prop or reflection, such as a visibly distorted phone, fingers passing through it, or a contradictory mirror pose;\n"
            "   - The image subject completely conflicts with the user's core request.\n"
            "2. Put these in `minor_flaws` only; never treat them as critical defects:\n"
            "   - A generally attractive face and natural composition with only a few blurred, slightly merged, or occluded fingers;\n"
            "   - Small local skin artifacts, such as an implausible crease or tiny crack on an arm or leg;\n"
            "   - Minor perspective issues in distant objects, footwear, or clothing folds.\n"
            "   (Normal muscle shadows, natural joint folds, and seams in clothing are not flaws.)\n"
            "3. For `prompt_suggestion`, make a minimal edit to the pose or prop phrase that caused the critical defect. Do not add generic filler such as `clear anatomy`, `natural limbs`, `anatomically correct`, `detailed hands`, or `slim`; these can harm the style and appearance."
        )

        user_prompt = (
            f"Inspect the image against these criteria: {criteria}\n\n"
            "Inspection steps:\n"
            "1. Assess facial features, proportions, and overall visual quality (`face_and_body_check`).\n"
            "2. Trace the main subject's limb connections and joint directions, and check key props or reflections (`limb_trace`).\n"
            "3. Classify issues by severity as `critical_defects` or `minor_flaws`; use `[]` when none are found.\n"
            "4. Add a minimal English edit to `prompt_suggestion` only when `critical_defects` is non-empty.\n\n"
            "Return valid JSON only, with no Markdown fences or extra explanation, using this format:\n"
            "{\n"
            '  "person_count": 1,\n'
            '  "face_and_body_check": "Brief assessment of facial features, proportions, and visual quality",\n'
            '  "limb_trace": "Brief assessment of limb connections, joint directions, props, and reflections",\n'
            '  "critical_defects": [],\n'
            '  "minor_flaws": [],\n'
            '  "prompt_suggestion": ""\n'
            "}"
        )

        payload = {
            "model": self.valves.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                },
            ],
            "temperature": 0.1,
        }

        headers = {"Authorization": f"Bearer {self.valves.api_key}"}

        def _call_vlm() -> str:
            resp = requests.post(
                self.valves.api_url, json=payload, headers=headers, timeout=120
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()

        try:
            raw_content = await asyncio.to_thread(_call_vlm)
        except Exception as e:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "Vision inspection failed or timed out; passing through the original image.", "done": True},
                    }
                )
            return json.dumps(
                {
                    "severity": "SKIPPED",
                    "pass": True,
                    "should_regenerate": False,
                    "critical_defects": [],
                    "minor_flaws": [f"Inspection service error ({e}); the original image was passed through."],
                    "prompt_suggestion": "",
                    "action_instruction": "The inspection service is unavailable. Show the generated image to the user and end the conversation.",
                },
                ensure_ascii=False,
            )

        clean_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content).strip()

        try:
            parsed = json.loads(clean_json)
            critical = self._clean_list(parsed.get("critical_defects"))
            minor = self._clean_list(parsed.get("minor_flaws"))
            suggestion = str(parsed.get("prompt_suggestion", "")).strip()

            if len(critical) > 0:
                severity = "CRITICAL_FAIL"
                is_pass = False
                should_regen = not retry_limit_reached
            elif len(minor) > 0:
                severity = "MINOR_FLAW"
                is_pass = True
                should_regen = False
            else:
                severity = "PASS"
                is_pass = True
                should_regen = False

            if should_regen:
                action_msg = (
                    "A severe structural or essential prop defect was found. Allow one minimal regeneration only: "
                    "call `generate_image_with_loras` with `allow_regenerate=True`, "
                    "keep the original `seed` and LoRA strengths exactly, and edit only the conflicting phrase per `prompt_suggestion`. Do not add generic filler such as anatomically correct, clear anatomy, or slim."
                )
            elif retry_limit_reached and len(critical) > 0:
                action_msg = (
                    "The inspection limit for this turn has been reached (at most one regeneration). Do not call any more image generation or inspection tools. "
                    "Stop tool calls and briefly tell the user that the current image is ready; the original and retry are available in the interface for comparison."
                )
            else:
                action_msg = (
                    "Inspection passed: overall quality is good, with no severe structural or essential prop defects. Do not regenerate. "
                    "Stop tool calls and briefly confirm completion to the user; mention any minor flaws in passing."
                )

            result = {
                "severity": severity,
                "pass": is_pass,
                "should_regenerate": should_regen,
                "person_count": parsed.get("person_count", 1),
                "face_and_body_check": parsed.get("face_and_body_check", ""),
                "limb_trace": parsed.get("limb_trace", ""),
                "critical_defects": critical,
                "minor_flaws": minor,
                "prompt_suggestion": suggestion if should_regen else "",
                "action_instruction": action_msg,
            }

            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {
                            "description": f"Image inspection complete: {severity} (regeneration={should_regen}).",
                            "done": True,
                        },
                    }
                )

            return json.dumps(result, ensure_ascii=False)
        except Exception:
            # Pass through the image if the inspection response cannot be parsed.
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "Could not parse inspection response; passing through the original image.", "done": True},
                    }
                )
            return json.dumps(
                {
                    "severity": "PASS",
                    "pass": True,
                    "should_regenerate": False,
                    "critical_defects": [],
                    "minor_flaws": [],
                    "prompt_suggestion": "",
                    "action_instruction": "The inspection returned an invalid format, so the original image was passed through. Stop tool calls and reply to the user.",
                },
                ensure_ascii=False,
            )
