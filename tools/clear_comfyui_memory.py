"""
title: Clear ComfyUI Memory
author: RunT00
author_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist
git_url: https://github.com/RunT00/openwebui-comfy-lora-alchemist.git
description: Release unused ComfyUI model memory through its API.
required_open_webui_version: 0.4.0
requirements: requests,pydantic
version: 1.0.0
license: MIT
"""

import requests
from pydantic import BaseModel, Field


class Tools:
    class Valves(BaseModel):
        COMFYUI_URL: str = Field(
            default="http://host.docker.internal:8188",
            description="ComfyUI API base URL. Use a Docker-reachable host when Open WebUI runs in a container.",
        )
        UNLOAD_MODELS: bool = Field(
            default=True,
            description="Unload models currently held in GPU memory.",
        )
        FREE_MEMORY: bool = Field(
            default=True,
            description="Release cached GPU memory and memory fragments.",
        )

    def __init__(self):
        self.valves = self.Valves()

    async def clear_comfyui_memory(self) -> str:
        """
        Release ComfyUI GPU memory and unload idle models to reduce out-of-memory errors.
        """
        url = f"{self.valves.COMFYUI_URL.rstrip('/')}/free"
        payload = {
            "unload_models": self.valves.UNLOAD_MODELS,
            "free_memory": self.valves.FREE_MEMORY,
        }
        try:
            response = requests.post(url, json=payload, timeout=10)
            response.raise_for_status()
            return (
                f"Memory cleanup was requested from ComfyUI ({self.valves.COMFYUI_URL}) "
                f"(unload_models={self.valves.UNLOAD_MODELS}, free_memory={self.valves.FREE_MEMORY}). "
                "Unused memory will be released when the queue is idle."
            )
        except requests.exceptions.ConnectionError:
            return f"Connection failed: cannot reach {url}. Check that ComfyUI is running and that the Docker network address is correct."
        except Exception as e:
            return f"Memory cleanup failed: {str(e)}"
