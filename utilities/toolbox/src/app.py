"""
Alchemist Toolbox - Unified desktop GUI for LoRA Organizer, Model Organizer,
and ComfyUI Workflow Profile Wizard (pywebview + HTML/CSS/JS).
"""

import sys

sys.dont_write_bytecode = True

import webview

from api import ToolboxAPI
from paths import resolve_paths


def main() -> int:
    paths = resolve_paths()
    index_html = paths.web_dir / "index.html"
    if not index_html.is_file():
        raise FileNotFoundError(f"UI entrypoint not found: {index_html}")

    api = ToolboxAPI()
    window = webview.create_window(
        title="Alchemist Toolbox",
        url=index_html.as_uri(),
        js_api=api,
        width=1260,
        height=820,
        min_size=(980, 640),
        background_color="#0e1117",
        text_select=True,
    )
    api.bind_window(window)
    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
