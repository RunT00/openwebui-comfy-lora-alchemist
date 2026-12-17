"""
title: Periodic ComfyUI Memory Cleanup
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Periodically request ComfyUI to release unused GPU memory.
required_open_webui_version: 0.4.0
requirements: requests,pydantic
version: 1.0.0
license: MIT
"""

import threading
import requests
from pydantic import BaseModel, Field


class Filter:
    class Valves(BaseModel):
        COMFYUI_URL: str = Field(
            default="http://host.docker.internal:8188",
            description="ComfyUI API base URL. Use a Docker-reachable host when Open WebUI runs in a container.",
        )
        CLEAN_EVERY_N_TURNS: int = Field(
            default=10,
            description="Request ComfyUI memory cleanup after this many completed turns across chats.",
        )

    def __init__(self):
        self.valves = self.Valves()
        self.global_turns = 0
        self._lock = threading.Lock()

    async def outlet(self, body: dict, __user__: dict = None) -> dict:
        should_clean = False
        with self._lock:
            self.global_turns += 1
            if (
                self.valves.CLEAN_EVERY_N_TURNS > 0
                and self.global_turns % self.valves.CLEAN_EVERY_N_TURNS == 0
            ):
                should_clean = True

        if should_clean:
            try:
                requests.post(
                    f"{self.valves.COMFYUI_URL.rstrip('/')}/free",
                    json={"unload_models": True, "free_memory": True},
                    timeout=5,
                )
            except Exception:
                pass

        return body
