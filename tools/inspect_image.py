"""
title: Image Self-Inspector
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Review generated images for anatomy, distortion, melting, and prop defects using original-resolution region-by-region inspection.
required_open_webui_version: 0.4.0
requirements: requests,Pillow,pydantic
version: 1.1.0
license: MIT
"""

import asyncio
import base64
import io
import json
import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
import requests
from PIL import Image, ImageOps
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
            default=0,
            description="Maximum image side in pixels before inspection. Set to 0 to send the original image without downscaling or lossy re-compression.",
        )
        strictness: str = Field(
            default="balanced",
            description="Inspection strictness: 'lenient' (legacy preserve-image mode), 'balanced' (default; catches visible limb distortion, melting, and blurred fusion), or 'strict' (high sensitivity to hand/limb defects and local blur).",
        )

    def __init__(self):
        self.valves = self.Valves()
        self._current_turn_key: Optional[tuple] = None
        self._turn_inspect_count: int = 0
        self._last_inspect_ts: float = 0.0

    def _normalize_strictness(self) -> str:
        raw = str(getattr(self.valves, "strictness", "balanced") or "").strip().lower()
        if raw in ("lenient", "balanced", "strict"):
            return raw
        return "balanced"

    def _encode_image_for_vlm(self, image_path: str) -> str:
        max_side = int(getattr(self.valves, "max_image_side", 0) or 0)
        with Image.open(image_path) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            exif_orientation = img.getexif().get(274, 1) if fmt == "JPEG" else 1
            needs_resize = max_side > 0 and max(width, height) > max_side

            if not needs_resize and fmt in ("PNG", "JPEG") and exif_orientation in (None, 1):
                mime = "image/png" if fmt == "PNG" else "image/jpeg"
                with open(image_path, "rb") as f:
                    b64_img = base64.b64encode(f.read()).decode("utf-8")
                return f"data:{mime};base64,{b64_img}"

            if fmt == "JPEG" and exif_orientation not in (None, 1):
                img = ImageOps.exif_transpose(img)
            if img.mode in ("P", "LA", "CMYK"):
                img = img.convert("RGB")
            elif img.mode == "RGBA":
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[3])
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")

            if needs_resize:
                img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")
            return f"data:image/png;base64,{b64_img}"

    def _clean_list(self, items: Any) -> List[str]:
        if not isinstance(items, list):
            return []
        ignore = {
            "",
            "none",
            "none found",
            "n/a",
            "no flaws",
            "no issues",
            "no defects",
            "no critical defects",
            "no minor flaws",
            "no obvious defects",
            "normal",
            "无",
            "无明显缺陷",
            "正常",
        }
        cleaned: List[str] = []
        seen = set()
        for x in items:
            text = str(x).strip()
            key = text.lower()
            if key not in ignore and key not in seen:
                seen.add(key)
                cleaned.append(text)
        return cleaned

    def _extract_message_content(self, resp_json: Dict[str, Any]) -> str:
        content = resp_json["choices"][0]["message"].get("content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts: List[str] = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
                elif isinstance(item, str):
                    parts.append(item)
            return "\n".join(parts).strip()
        return str(content or "").strip()

    def _extract_json_object(self, raw_content: str) -> Optional[Dict[str, Any]]:
        if not raw_content:
            return None
        text = re.sub(
            r"<think>.*?</think>", "", raw_content, flags=re.DOTALL | re.IGNORECASE
        ).strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()

        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

        decoder = json.JSONDecoder()
        for match in re.finditer(r"\{", text):
            try:
                obj, _ = decoder.raw_decode(text[match.start() :])
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
        return None

    def _build_prompts(self, criteria: str, strictness: str) -> Tuple[str, str]:
        if strictness == "strict":
            policy_block = (
                "Strictness mode: STRICT (prioritize anatomical cleanliness and sharp limb boundaries over keeping a flawed image).\n"
                "1. Add every clearly noticeable defect below to `critical_defects`:\n"
                "   - Missing/extra limbs, heads, or wrong/malformed finger counts;\n"
                "   - Any visible limb/joint twisting, awkward bend, unnatural length, or joint reversal;\n"
                "   - Any visible blurring, smearing, melting, or fusion on hands, fingers, wrists, elbows, knees, ankles, feet, or limb-to-clothing/background boundaries;\n"
                "   - Noticeable facial asymmetry, warped eyes/pupils/mouth, or distorted body proportions;\n"
                "   - Any broken key interaction prop, finger clipping through an object, or contradictory mirror reflection;\n"
                "   - Subject mismatch against the user's core request.\n"
                "2. Use `minor_flaws` ONLY for barely perceptible micro-artifacts that do not affect anatomy, limbs, hands, or face (e.g., tiny distant background inconsistency).\n"
            )
        elif strictness == "lenient":
            policy_block = (
                "Strictness mode: LENIENT (preserve attractive images with strong lighting and composition; reject only severe failures).\n"
                "1. Add an item to `critical_defects` only for a severe structural or essential prop defect:\n"
                "   - Missing or extra full arm, leg, or head;\n"
                "   - Severe limb/body/object fusion, melting, truncation, or unnatural joint reversal;\n"
                "   - Major facial distortion (e.g., extra eyes or severely misaligned features) or extreme body proportions;\n"
                "   - Major failure in an essential interaction prop or reflection (e.g., visibly distorted phone, fingers passing through it, or contradictory mirror pose);\n"
                "   - Subject completely conflicts with the user's core request.\n"
                "2. Put smaller local issues in `minor_flaws` (e.g., slightly blurred/merged fingers when overall pose is strong, tiny local skin creases, minor distant perspective errors).\n"
            )
        else:
            policy_block = (
                "Strictness mode: BALANCED (do not excuse clearly visible anatomy distortion or limb melting just because lighting or composition looks good).\n"
                "1. Add an item to `critical_defects` for any clearly visible structural, limb, hand, melting, or prop defect:\n"
                "   - Missing or extra full arm, leg, or head;\n"
                "   - Clearly visible limb twisting, bent/warped bone, unnatural joint angle, reversed joint, or mismatched limb lengths;\n"
                "   - Clearly visible limb/hand/finger melting, smearing, abnormal blur, or fusion with another limb, torso, clothing, or background;\n"
                "   - Noticeably malformed, extra, missing, or fused fingers when the hand is clearly in view (not tiny/heavily occluded);\n"
                "   - Noticeable facial distortion (misaligned eyes/pupils/mouth, melted features) or broken body proportions;\n"
                "   - Broken key interaction prop, fingers clipping through it, or contradictory mirror reflection;\n"
                "   - Subject conflicts with the user's core request.\n"
                "2. Put only genuinely minor, non-distracting issues in `minor_flaws`:\n"
                "   - Very tiny, distant, or heavily occluded details where slight softness is hard to notice at normal viewing;\n"
                "   - Minor texture/fold/perspective imperfections in background objects, footwear, or clothing seams.\n"
            )

        system_prompt = (
            "You are a careful AI art quality inspector. Inspect the image objectively region by region before judging severity.\n"
            "Do NOT rationalize away visible defects because the overall lighting, face, or vibe looks appealing.\n"
            "Distinguish intentional photographic shallow depth-of-field (bokeh) on the background from abnormal generative blur, smearing, or melting on the main subject's limbs, joints, hands, or face.\n"
            "Normal muscle shadows, natural joint creases, and clothing seams are not defects.\n\n"
            f"{policy_block}"
            "3. Consistency rule: If ANY entry in `region_checks` notes a defect that meets the `critical_defects` criteria above, you MUST list that specific defect in `critical_defects`. Never describe a clearly twisted, fused, melted, or abnormally blurred limb/hand in `region_checks` and then leave `critical_defects` empty or downgrade it to `minor_flaws`.\n"
            "4. For `prompt_suggestion`, give a minimal English edit to only the pose, limb, or prop phrase that likely caused the critical defect. Do not add generic filler such as `clear anatomy`, `natural limbs`, `anatomically correct`, `detailed hands`, or `slim`."
        )

        user_prompt = (
            f"Inspect the image against these criteria: {criteria}\n\n"
            "Follow these steps strictly in order (evidence first, verdict last):\n"
            "1. Summarize subject match, framing, lighting, and overall proportions in `overall_check`.\n"
            "2. Carefully inspect every anatomical region and boundary in `region_checks`, explicitly noting any twisting, unnatural angle, fusion, smearing, or abnormal blur (write 'ok' if genuinely clean, 'occluded/not visible' if hidden).\n"
            "3. Map every defect found in `region_checks` into `critical_defects` or `minor_flaws` following the active strictness mode and consistency rule. Use `[]` only when no defects exist.\n"
            "4. Provide a minimal English edit in `prompt_suggestion` only when `critical_defects` is non-empty.\n\n"
            "Return valid JSON only, with no Markdown fences or extra text outside the JSON object:\n"
            "{\n"
            '  "person_count": 1,\n'
            '  "overall_check": "Brief assessment of subject match, framing, lighting, and overall proportions",\n'
            '  "region_checks": {\n'
            '    "head_and_face": "Eyes, pupils, mouth, symmetry, facial blur or distortion",\n'
            '    "arms_and_shoulders": "Shoulder-elbow-wrist continuity, lengths, joint angles, twisting, smearing",\n'
            '    "hands_and_fingers": "Left and right hand visibility, finger count, merging, blur, wrist joints",\n'
            '    "torso_and_hips": "Waist/hip/ribcage proportions, spine twist, body-clothing boundaries",\n'
            '    "legs_and_feet": "Hip-knee-ankle-foot continuity, perspective, lengths, joint reversal, fusion",\n'
            '    "props_reflections_and_fusion": "Key props, mirrors, contact points, limb/clothing/background fusion or melted patches"\n'
            "  },\n"
            '  "critical_defects": [],\n'
            '  "minor_flaws": [],\n'
            '  "prompt_suggestion": ""\n'
            "}"
        )
        return system_prompt, user_prompt

    async def inspect_image(
        self,
        image_path: str,
        criteria: str,
        is_retry: bool = False,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
    ) -> str:
        """
        Inspect a generated image region by region for anatomy distortion, limb/hand fusion or melting, abnormal blur, and prop/reflection defects.
        Triggers at most one seed-locked regeneration when critical defects are found under the configured strictness Valve.
        :param image_path: Path to the image available to the Open WebUI process.
        :param criteria: Description of the inspection criteria.
        :param is_retry: Set to True for an image from the single allowed retry to prevent another regeneration loop.
        """
        strictness = self._normalize_strictness()

        if not os.path.exists(image_path):
            return json.dumps(
                {
                    "severity": "ERROR",
                    "strictness": strictness,
                    "pass": False,
                    "should_regenerate": False,
                    "critical_defects": [f"Image file not found: {image_path}"],
                    "minor_flaws": [],
                    "prompt_suggestion": "",
                    "action_instruction": "The image path does not exist. Do not regenerate blindly; explain the issue to the user.",
                },
                ensure_ascii=False,
            )

        if not str(getattr(self.valves, "model_name", "") or "").strip():
            return json.dumps(
                {
                    "severity": "SKIPPED",
                    "strictness": strictness,
                    "pass": True,
                    "should_regenerate": False,
                    "critical_defects": [],
                    "minor_flaws": ["Inspection skipped: `model_name` Valve is not configured."],
                    "prompt_suggestion": "",
                    "action_instruction": "The vision model is not configured. Show the generated image to the user and briefly mention that self-inspection was skipped.",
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
                        "description": f"Running region-by-region visual inspection {self._turn_inspect_count} ({strictness})...",
                        "done": False,
                    },
                }
            )

        data_url = await asyncio.to_thread(self._encode_image_for_vlm, image_path)
        system_prompt, user_prompt = self._build_prompts(criteria, strictness)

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
            return self._extract_message_content(resp.json())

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
                    "strictness": strictness,
                    "pass": True,
                    "should_regenerate": False,
                    "critical_defects": [],
                    "minor_flaws": [f"Inspection service error ({e}); the original image was passed through."],
                    "prompt_suggestion": "",
                    "action_instruction": "The inspection service is unavailable. Show the generated image to the user and end the conversation.",
                },
                ensure_ascii=False,
            )

        parsed = self._extract_json_object(raw_content)
        if parsed is None:
            if __event_emitter__:
                await __event_emitter__(
                    {
                        "type": "status",
                        "data": {"description": "Inspection response was not valid JSON; inspection skipped.", "done": True},
                    }
                )
            return json.dumps(
                {
                    "severity": "SKIPPED",
                    "strictness": strictness,
                    "pass": True,
                    "should_regenerate": False,
                    "critical_defects": [],
                    "minor_flaws": ["Inspection response could not be parsed as valid JSON; the original image was passed through without a verdict."],
                    "prompt_suggestion": "",
                    "action_instruction": "The inspection response format was invalid, so self-inspection was skipped. Stop tool calls and briefly tell the user the image is ready (note that automatic inspection could not be parsed).",
                },
                ensure_ascii=False,
            )

        critical = self._clean_list(parsed.get("critical_defects"))
        minor = self._clean_list(parsed.get("minor_flaws"))
        suggestion = str(parsed.get("prompt_suggestion", "")).strip()
        region_checks = parsed.get("region_checks")
        if not isinstance(region_checks, dict):
            region_checks = {}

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
                "A critical anatomy, limb/hand fusion, melting, abnormal blur, or essential prop defect was found. Allow one minimal regeneration only: "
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
                "Inspection passed: no critical anatomy, distortion, melting, or prop defects were found under the active strictness mode. Do not regenerate. "
                "Stop tool calls and briefly confirm completion to the user; mention any minor flaws in passing."
            )

        result = {
            "severity": severity,
            "strictness": strictness,
            "pass": is_pass,
            "should_regenerate": should_regen,
            "person_count": parsed.get("person_count", 1),
            "overall_check": parsed.get("overall_check", ""),
            "region_checks": region_checks,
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
                        "description": f"Image inspection complete ({strictness}): {severity} (regeneration={should_regen}).",
                        "done": True,
                    },
                }
            )

        return json.dumps(result, ensure_ascii=False)
