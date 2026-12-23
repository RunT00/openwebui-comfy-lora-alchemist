"""
Alchemist Toolbox - Unified desktop GUI for LoRA Organizer, Model Organizer,
and ComfyUI Workflow Profile Wizard (pywebview + HTML/CSS/JS).
"""

import ctypes
import json
import sys

sys.dont_write_bytecode = True

import webview
from webview.dom import DOMEventHandler

from api import ToolboxAPI
from paths import resolve_paths


def _bind_drop_handlers(window: webview.Window) -> None:
    """Register only the native pywebview 'drop' event (never dragover/dragenter,
    which fire dozens of times per second and saturate the JS<->Python bridge)."""

    def _on_drop(e: dict) -> None:
        dt = e.get("dataTransfer") if isinstance(e, dict) else None
        files = dt.get("files") if isinstance(dt, dict) else None
        paths = [
            str(f.get("pywebviewFullPath") or "").strip()
            for f in (files if isinstance(files, list) else [])
            if isinstance(f, dict) and str(f.get("pywebviewFullPath") or "").strip()
        ]
        if not paths:
            return
        payload = json.dumps(paths, ensure_ascii=False)
        try:
            # Use non-blocking run_js to avoid re-entrant evaluate_js deadlocks inside the event callback.
            window.run_js(
                f"if (window.__handleNativeDrop) window.__handleNativeDrop({payload});"
            )
        except Exception:
            pass

    try:
        doc = window.dom.document
        doc.events.drop += DOMEventHandler(_on_drop, prevent_default=True, stop_propagation=False)
    except Exception:
        pass


def _confirm_close_if_busy(api: ToolboxAPI) -> bool:
    """Return True to allow closing, False to keep the window open."""
    if not api.has_running_tasks():
        return True
    lang = "zh"
    try:
        lang = str(api._load_prefs_raw().get("ui_lang") or "zh")
    except Exception:
        pass
    if sys.platform == "win32":
        if lang == "zh":
            title = "任务正在运行"
            msg = "后台仍有正在执行的任务（索引 / 校验 / 文件移动）。\n确定要退出程序吗？"
        else:
            title = "Task Running"
            msg = "A background task is still running (index / verify / organize).\nExit Alchemist Toolbox anyway?"
        MB_YESNO = 0x00000004
        MB_ICONWARNING = 0x00000030
        MB_DEFBUTTON2 = 0x00000100
        IDYES = 6
        try:
            res = ctypes.windll.user32.MessageBoxW(0, msg, title, MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2)
            return res == IDYES
        except Exception:
            return True
    return True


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
    window.events.closing += lambda: _confirm_close_if_busy(api)
    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
