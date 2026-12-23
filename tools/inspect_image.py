"""
title: Image Self-Inspector
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Review generated images for anatomy, cross-limb grafting, disconnected hands, POV contradictions, melting, and prop defects using original-resolution topology tracing.
required_open_webui_version: 0.4.0
requirements: requests,Pillow,pydantic
version: 1.5.1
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
        max_retries: int = Field(
            default=1,
            ge=0,
            description="Maximum number of automatic regeneration retries allowed per user turn when inspection fails (0 = inspect only without regenerating; 1 = default).",
        )

    _FALLBACK_TURN_IDLE_SEC = 300
    _NONE_TURN_IDLE_SEC = 120
    _MAX_TRACKED_TURNS = 64

    def __init__(self):
        self.valves = self.Valves()
        self._turn_states: Dict[Optional[tuple], Dict[str, Any]] = {}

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
        """Fetch or initialize per-turn inspection tracking state with bounded LRU storage."""
        now = time.time()
        state = self._turn_states.pop(turn_key, None)
        should_reset = state is None
        if state is not None and not has_unique_id:
            idle_limit = (
                self._NONE_TURN_IDLE_SEC
                if turn_key is None
                else self._FALLBACK_TURN_IDLE_SEC
            )
            last_ts = float(state.get("last_inspect_ts") or 0.0)
            if last_ts > 0.0 and now - last_ts > idle_limit:
                should_reset = True

        if should_reset:
            state = {"count": 0, "last_inspect_ts": 0.0}

        self._turn_states[turn_key] = state
        while len(self._turn_states) > self._MAX_TRACKED_TURNS:
            self._turn_states.pop(next(iter(self._turn_states)))
        return state

    def _normalize_strictness(self) -> str:
        raw = str(getattr(self.valves, "strictness", "balanced") or "").strip().lower()
        if raw in ("lenient", "balanced", "strict"):
            return raw
        return "balanced"

    def _normalize_max_retries(self) -> int:
        raw = getattr(self.valves, "max_retries", 1)
        if raw is None or isinstance(raw, bool):
            return 1
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 1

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
        topology_rules = (
            "Topology & POV checks (CRITICAL across all modes — never assume continuity, and never stop at the first defect):\n"
            "- Cross-limb grafting / limb-type swap `(c)`: a thigh or knee transitioning continuously into a wrist, forearm, or hand without a clear background gap, clothing edge, or shadow boundary; a hand growing from a leg; a foot attached to an arm; or a lower leg/shin ending as a hand. ALWAYS check for `(c)` against adjacent legs/knees BEFORE concluding a wrist merely exits the frame `(b)`.\n"
            "- Disconnected / phantom off-frame hands `(b)`: a hand entering directly from a frame edge when the subject's own shoulders are visible inside the frame yet unconnected, OR entering from an implausible side/height contradicting the subject's pose. (Exception: in a true downward self-POV where shoulders are naturally behind the camera/out of frame, forearms entering cleanly from the bottom or lower-side edges with clear separation from the legs are NOT disconnected defects.)\n"
            "- Lower-limb direction / attachment mismatch: a visible foot or toes that do not align with the direction of the shin entering from above, an ambiguous/swapped foot, or extra overlapping toe-like stubs fused near a foot or hand boundary.\n"
            "- POV / camera-orientation contradiction: when `criteria` requests a first-person self-POV (looking down at one's own body), a front-facing third-person chest/neck/shoulders view combined with foreground hands entering from the bottom or side edges as if belonging to the viewer is a critical failure.\n"
        )

        if strictness == "strict":
            policy_block = (
                "Strictness mode: STRICT (prioritize anatomical cleanliness, valid topology, and sharp limb boundaries over keeping a flawed image).\n"
                "1. Add every clearly noticeable defect below to `critical_defects`:\n"
                "   - Missing/extra limbs, heads, or wrong/malformed finger counts;\n"
                "   - Cross-limb grafting (e.g., leg/knee morphing into wrist/hand), disconnected/off-frame phantom hands, shin-to-foot mismatch, or POV contradiction against `criteria`;\n"
                "   - Any visible limb/joint twisting, awkward bend, unnatural length, or joint reversal;\n"
                "   - Any visible blurring, smearing, melting, or fusion on hands, fingers, wrists, elbows, knees, ankles, feet, or limb-to-clothing/background boundaries;\n"
                "   - Noticeable facial asymmetry, warped eyes/pupils/mouth, or distorted body proportions;\n"
                "   - Any broken key interaction prop, finger clipping through an object, or contradictory mirror reflection;\n"
                "   - Subject mismatch against the user's core request.\n"
                "2. Use `minor_flaws` ONLY for barely perceptible micro-artifacts that do not affect anatomy, limb topology, hands, or face (e.g., tiny distant background inconsistency).\n"
            )
        elif strictness == "lenient":
            policy_block = (
                "Strictness mode: LENIENT (preserve attractive images with strong lighting and composition; reject only severe failures).\n"
                "1. Add an item to `critical_defects` only for a severe structural, topology, or essential prop defect:\n"
                "   - Missing or extra full arm, leg, or head;\n"
                "   - Obvious cross-limb grafting (e.g., hand attached to a leg/knee), disconnected phantom hands contradicting single-person criteria, or severe limb/body/object fusion, melting, truncation, or joint reversal;\n"
                "   - Major facial distortion (e.g., extra eyes or severely misaligned features) or extreme body proportions;\n"
                "   - Major failure in an essential interaction prop, reflection, or core POV requirement;\n"
                "   - Subject completely conflicts with the user's core request.\n"
                "2. Put smaller local issues in `minor_flaws` (e.g., slightly blurred/merged fingers when overall pose and topology are valid, tiny local skin creases, minor distant perspective errors).\n"
            )
        else:
            policy_block = (
                "Strictness mode: BALANCED (do not excuse clearly visible anatomy distortion, limb grafting, or limb melting just because lighting, skin, or finger count looks good).\n"
                "1. Add an item to `critical_defects` for any clearly visible structural, topology, limb, hand, melting, POV, or prop defect:\n"
                "   - Missing or extra full arm, leg, or head;\n"
                "   - Cross-limb grafting / limb-type swap (e.g., thigh/knee morphing into wrist/forearm/hand, or hand attached to a leg);\n"
                "   - Disconnected or off-frame phantom hands whose wrists enter straight from a frame edge without a plausible path to the subject's visible shoulders;\n"
                "   - Shin-to-foot direction/attachment mismatch, swapped feet, or extra overlapping toe-like fusion stubs;\n"
                "   - POV / camera-orientation contradiction against `criteria` (e.g., front-facing third-person chest/shoulders paired with foreground viewer hands when first-person self-POV is requested);\n"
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
            "You are a skeptical, exhaustive AI art quality inspector. NEVER assume anatomical continuity from human priors — verify every limb connection strictly from visible pixels.\n"
            "Do NOT rationalize away wrong limb attachment, off-frame hands, or wrong camera POV just because skin texture, lighting, or finger counts look convincing.\n"
            "Exhaustive scan rule: NEVER stop inspecting after finding the first defect. Complete EVERY check in `region_checks` thoroughly and report ALL distinct issues you notice — including multiple co-occurring defects on the same limb (e.g., BOTH `(b)` and `(c)`). Put any borderline, low-confidence, or questionable anomaly you notice into `suspected_issues` instead of silently dropping it.\n"
            "Distinguish intentional photographic shallow depth-of-field (bokeh) on the background from abnormal generative blur, smearing, or melting on the main subject's limbs, joints, hands, or face.\n"
            "Normal muscle shadows, natural joint creases, and clothing seams are not defects.\n\n"
            f"{topology_rules}\n"
            f"{policy_block}"
            "3. Consistency rule: If `camera_pov_check` reports a POV mismatch against `criteria`, OR `limb_origin_trace` classifies ANY hand with `(c)` (cross-limb grafting such as leg→hand) or invalid `(b)` (disconnected off-frame/phantom hand per the rule above), OR `lower_limb_check` finds a shin-to-foot mismatch / extra toe stub / leg→hand transition, OR ANY other `region_checks` entry notes a defect meeting the `critical_defects` criteria above, you MUST list EVERY such defect separately in `critical_defects`. Never collapse multiple defects into one or stop early, and never downgrade a clearly grafted, disconnected, twisted, fused, melted, or abnormally blurred limb into `minor_flaws`.\n"
            "4. For `prompt_suggestion`, give a minimal English edit addressing the critical defects (camera/POV, pose, limb, or prop phrase only). Do not add generic filler such as `clear anatomy`, `natural limbs`, `anatomically correct`, `detailed hands`, or `slim`.\n"
            "5. For `aspect_ratio_suggestion`, ONLY when a critical defect is specifically caused by tight framing, clipping, or required limbs/body parts being cut off at the frame edge against `criteria` (e.g., a vertical full-body pose cropped in a wide frame or outstretched arms clipped in a narrow portrait frame), provide a brief recommended aspect-ratio adjustment (e.g., `Switch to a taller ratio such as 2:3 or 9:16 so the full body fits.`). Otherwise leave `aspect_ratio_suggestion` empty (`\"\"`)."
        )

        user_prompt = (
            f"Inspect the image against these criteria: {criteria}\n\n"
            "Follow these steps strictly in order (pixel evidence first, exhaustive list of ALL defects and doubts before finishing — do NOT stop at the first problem found):\n"
            "1. Summarize subject match, framing, lighting, and overall proportions in `overall_check`.\n"
            "2. Fill ALL fields in `region_checks` using concrete pixel observations:\n"
            "   - `camera_pov_check`: Is the torso/neck/shoulders seen looking DOWN from the subject's own eye level (self-POV), or facing straight toward a third-person camera? Compare explicitly against `criteria`.\n"
            "   - `limb_origin_trace`: For EACH visible hand separately, trace backward from hand -> wrist -> forearm. FIRST check whether the wrist/forearm shares continuous skin or silhouette with an adjacent thigh/knee without a clear gap/shadow seam (`(c)` cross-limb grafting). THEN check whether it connects to a visible shoulder (`(a)`) or exits a frame edge without a valid visible shoulder path (`(b)`). Combined labels such as `(b)+(c)` are explicitly allowed and encouraged when both apply — do NOT stop at `(b)` before ruling out `(c)`!\n"
            "   - `lower_limb_check`: Trace EACH thigh -> knee -> shin -> ankle -> foot path explicitly. Check whether a thigh/knee folds back into a forearm/hand near any frame edge instead of continuing as a shin/foot, whether a visible foot/toes align with the shin entering above, and whether any extra overlapping toe-like stubs appear.\n"
            "   - Check the remaining fields (`head_and_face`, `hands_and_fingers`, `torso_and_hips`, `props_reflections_and_fusion`), explicitly noting twisting, fusion, smearing, or abnormal blur.\n"
            "3. List EVERY confirmed defect separately in `critical_defects` or `minor_flaws` following the active strictness mode and consistency rule. Put ALL uncertain/borderline doubts or extra suspicions (anything that feels 'off' even if you are not 100% certain) in `suspected_issues` so nothing is left unsaid. Use `[]` only when a list is truly empty.\n"
            "4. Provide a minimal English edit in `prompt_suggestion` only when `critical_defects` is non-empty, and fill `aspect_ratio_suggestion` only when tight framing/cropping cuts off required limbs or body parts against `criteria`.\n\n"
            "Return valid JSON only, with no Markdown fences or extra text outside the JSON object:\n"
            "{\n"
            '  "person_count": 1,\n'
            '  "overall_check": "Brief assessment of subject match, framing, lighting, and overall proportions",\n'
            '  "region_checks": {\n'
            '    "camera_pov_check": "Objective description of torso/neck/shoulder camera angle (downward self-POV vs front-facing third-person) and whether it matches criteria",\n'
            '    "limb_origin_trace": "Per-hand backward trace: FIRST check (c) shared-skin/contour leg/knee/torso graft, THEN (a) visible shoulder or (b) disconnected frame edge; allow combined tags like (b)+(c)",\n'
            '    "lower_limb_check": "Per-leg path (thigh -> knee -> shin -> ankle -> foot), edge fold-back/leg-to-hand check, shin-to-foot alignment, and extra/overlapping toes",\n'
            '    "head_and_face": "Eyes, pupils, mouth, symmetry, facial blur or distortion",\n'
            '    "hands_and_fingers": "Left and right hand visibility, finger count, handedness/thumb side, merging, blur, wrist joints",\n'
            '    "torso_and_hips": "Waist/hip/ribcage proportions, spine twist, body-clothing boundaries",\n'
            '    "props_reflections_and_fusion": "Key props, mirrors, contact points, limb/clothing/background fusion or melted patches"\n'
            "  },\n"
            '  "critical_defects": [],\n'
            '  "minor_flaws": [],\n'
            '  "suspected_issues": [],\n'
            '  "prompt_suggestion": "",\n'
            '  "aspect_ratio_suggestion": ""\n'
            "}"
        )
        return system_prompt, user_prompt

    async def inspect_image(
        self,
        image_path: str,
        criteria: str,
        is_retry: bool = False,
        __user__: Optional[Dict[str, Any]] = None,
        __messages__: Optional[List[Dict[str, Any]]] = None,
        __event_emitter__: Optional[Callable[[dict], Awaitable[None]]] = None,
        __chat_id__: Optional[str] = None,
        __message_id__: Optional[str] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Inspect a generated image with backward limb-origin tracing and POV verification for anatomy distortion, cross-limb grafting, disconnected off-frame hands, limb/hand fusion or melting, abnormal blur, and prop/reflection defects.
        Triggers up to `Valves.max_retries` seed-locked regenerations per turn when critical defects are found under the configured strictness Valve.
        :param image_path: Path to the image available to the Open WebUI process.
        :param criteria: Description of the inspection criteria.
        :param is_retry: Optional hint indicating this image came from a retry attempt. The actual retry cap is enforced by `Valves.max_retries`.
        """
        strictness = self._normalize_strictness()
        max_retries = self._normalize_max_retries()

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
        turn_key, has_unique_turn_id = self._build_turn_key(
            __user__=__user__,
            __messages__=__messages__,
            __chat_id__=__chat_id__,
            __message_id__=__message_id__,
            __metadata__=__metadata__,
        )
        turn_state = self._get_turn_state(turn_key, has_unique_turn_id)

        turn_state["count"] += 1
        turn_state["last_inspect_ts"] = time.time()
        inspect_count = turn_state["count"]
        retries_used = max(0, inspect_count - 1)
        retry_limit_reached = inspect_count > max_retries
        retries_remaining = 0 if retry_limit_reached else max(0, max_retries - retries_used)

        if __event_emitter__:
            await __event_emitter__(
                {
                    "type": "status",
                    "data": {
                        "description": f"Running region-by-region visual inspection {inspect_count} ({strictness})...",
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
        suspected = self._clean_list(parsed.get("suspected_issues"))
        suggestion = str(parsed.get("prompt_suggestion", "")).strip()
        aspect_suggestion = str(parsed.get("aspect_ratio_suggestion", "")).strip()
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
            next_retry_num = retries_used + 1
            if aspect_suggestion:
                framing_clause = (
                    f" Because framing/cropping may be involved (`aspect_ratio_suggestion`: {aspect_suggestion}), "
                    "judge whether changing BOTH `width` and `height` would help fit the cut-off limbs/body—if the active `resolution_policy` allows dynamic sizing (e.g., `megapixel` or `default`) and the user did not lock a specific ratio, pass updated `width`/`height` on this retry."
                )
            else:
                framing_clause = (
                    " If a critical defect is specifically caused by tight framing cutting off required limbs/body parts, "
                    "you may also adjust BOTH `width` and `height` when the active `resolution_policy` allows dynamic sizing (e.g., `megapixel` or `default`)."
                )
            action_msg = (
                f"A critical anatomy, cross-limb grafting, disconnected hand, POV contradiction, limb/hand fusion, melting, abnormal blur, or essential prop defect was found. "
                f"Allow retry {next_retry_num} of {max_retries} (minimal edit only): "
                "call `generate_image_with_loras` with `allow_regenerate=True`, "
                "keep the original `seed` and LoRA strengths exactly, and edit only the conflicting phrase per `prompt_suggestion`."
                f"{framing_clause} "
                "Do not add generic filler such as anatomically correct, clear anatomy, or slim. "
                "After the retry completes, call `inspect_image(..., is_retry=True)` so the tool can enforce `Valves.max_retries`."
            )
        elif retry_limit_reached and len(critical) > 0:
            action_msg = (
                f"The retry limit for this turn has been reached (max_retries={max_retries}, retries_used={retries_used}). Do not call any more image generation or inspection tools. "
                "Stop tool calls and briefly tell the user that the current image is ready; summarize the reported critical defects and any `suspected_issues` briefly."
            )
        else:
            action_msg = (
                "Inspection passed: no critical anatomy, distortion, melting, or prop defects were found under the active strictness mode. Do not regenerate. "
                "Stop tool calls and briefly confirm completion to the user; mention any `minor_flaws` or `suspected_issues` in passing."
            )

        result = {
            "severity": severity,
            "strictness": strictness,
            "pass": is_pass,
            "should_regenerate": should_regen,
            "retry_count": retries_used,
            "max_retries": max_retries,
            "retries_remaining": retries_remaining,
            "person_count": parsed.get("person_count", 1),
            "overall_check": parsed.get("overall_check", ""),
            "region_checks": region_checks,
            "critical_defects": critical,
            "minor_flaws": minor,
            "suspected_issues": suspected,
            "prompt_suggestion": suggestion if should_regen else "",
            "aspect_ratio_suggestion": aspect_suggestion if should_regen else "",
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
