"""
Alchemist Toolbox - Unified desktop GUI for LoRA Organizer, Model Organizer,
and ComfyUI Workflow Profile Wizard (pywebview + HTML/CSS/JS).
"""

import json
import sys

sys.dont_write_bytecode = True

import webview
from webview.dom import DOMEventHandler

from api import ToolboxAPI
from paths import resolve_paths


def _bind_drop_handlers(window: webview.Window) -> None:
    """Register native pywebview DOM drag/drop handlers to prevent WebView2 from opening dropped JSON in VS Code."""

    def _on_drag(e: dict) -> None:
        return None

    def _on_drop(e: dict) -> None:
        dt = e.get("dataTransfer") if isinstance(e, dict) else None
        files = dt.get("files") if isinstance(dt, dict) else None
        if not isinstance(files, list) or not files:
            return
        paths = [
            str(f.get("pywebviewFullPath") or "").strip()
            for f in files
            if isinstance(f, dict) and str(f.get("pywebviewFullPath") or "").strip()
        ]
        if not paths:
            return
        payload = json.dumps(paths, ensure_ascii=False)
        try:
            window.evaluate_js(
                f"if (window.__handleNativeDrop) window.__handleNativeDrop({payload});"
            )
        except Exception:
            pass

    try:
        doc = window.dom.document
        doc.events.dragenter += DOMEventHandler(_on_drag, prevent_default=True, stop_propagation=False)
        doc.events.dragover += DOMEventHandler(_on_drag, prevent_default=True, stop_propagation=False)
        doc.events.drop += DOMEventHandler(_on_drop, prevent_default=True, stop_propagation=False)
    except Exception:
        pass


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
    window.events.loaded += lambda: _bind_drop_handlers(window)
    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
