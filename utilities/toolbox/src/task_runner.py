"""
Thread-safe background task runner with per-thread stdout/stderr capture.
Allows running multiple tool tasks independently while switching UI tabs.
"""

import io
import sys

sys.dont_write_bytecode = True

import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List


class _ThreadRoutedStream(io.TextIOBase):
    """Routes stdout/stderr writes from registered worker threads to task log buffers."""

    def __init__(self, fallback: Any, runner: "TaskRunner") -> None:
        self._fallback = fallback
        self._runner = runner

    def write(self, s: str) -> int:
        if not s:
            return 0
        task_id = self._runner._get_thread_task_id()
        if task_id is None:
            if self._fallback is not None:
                try:
                    return self._fallback.write(s)
                except Exception:
                    return len(s)
            return len(s)
        self._runner.append_output(task_id, s)
        return len(s)

    def flush(self) -> None:
        if self._fallback is not None:
            try:
                self._fallback.flush()
            except Exception:
                pass


@dataclass
class TaskState:
    id: str
    tool: str  # "lora" | "model" | "wizard"
    action: str
    status: str = "running"  # "running" | "done" | "stopped" | "error"
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    lines: List[str] = field(default_factory=list)
    partial: str = ""
    result: Any = None
    error: str = ""
    progress: Dict[str, Any] = field(default_factory=dict)
    stop_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)


class TaskRunner:
    def __init__(self) -> None:
        self._tasks: Dict[str, TaskState] = {}
        self._tool_active: Dict[str, str] = {}
        self._thread_to_task: Dict[int, str] = {}
        self._lock = threading.Lock()
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._stream_installed = False

    def _ensure_streams_installed(self) -> None:
        if self._stream_installed:
            return
        sys.stdout = _ThreadRoutedStream(self._orig_stdout, self)  # type: ignore[assignment]
        sys.stderr = _ThreadRoutedStream(self._orig_stderr, self)  # type: ignore[assignment]
        self._stream_installed = True

    def _get_thread_task_id(self) -> str | None:
        ident = threading.get_ident()
        with self._lock:
            return self._thread_to_task.get(ident)

    def append_output(self, task_id: str, text: str) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            return
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        with task.lock:
            combined = task.partial + normalized
            parts = combined.split("\n")
            task.partial = parts.pop()
            for line in parts:
                task.lines.append(line)
            if len(task.lines) > 5000:
                del task.lines[: len(task.lines) - 5000]

    def _flush_partial(self, task: TaskState) -> None:
        with task.lock:
            if task.partial:
                task.lines.append(task.partial)
                task.partial = ""

    def is_tool_running(self, tool: str) -> bool:
        with self._lock:
            tid = self._tool_active.get(tool)
            if not tid:
                return False
            task = self._tasks.get(tid)
            return task is not None and task.status == "running"

    def has_running_tasks(self) -> bool:
        with self._lock:
            return any(t.status == "running" for t in self._tasks.values())

    def set_progress(self, task_id: str, data: Dict[str, Any]) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            return
        with task.lock:
            task.progress = dict(data)

    def start_task(
        self,
        tool: str,
        action: str,
        fn: Callable[..., Any],
    ) -> Dict[str, Any]:
        with self._lock:
            existing_id = self._tool_active.get(tool)
            if existing_id:
                existing = self._tasks.get(existing_id)
                if existing and existing.status == "running":
                    return {
                        "ok": False,
                        "error": f"A task ({existing.action}) is already running for {tool}.",
                        "task_id": existing.id,
                    }
            self._ensure_streams_installed()
            task_id = uuid.uuid4().hex[:12]
            task = TaskState(id=task_id, tool=tool, action=action)
            self._tasks[task_id] = task
            self._tool_active[tool] = task_id

        def _worker() -> None:
            ident = threading.get_ident()
            with self._lock:
                self._thread_to_task[ident] = task_id
            try:
                def _progress_cb(payload: Dict[str, Any]) -> None:
                    self.set_progress(task_id, payload)
                try:
                    res = fn(task.stop_event, _progress_cb)
                except TypeError:
                    res = fn(task.stop_event)
                self._flush_partial(task)
                with task.lock:
                    task.result = res
                    task.status = "stopped" if task.stop_event.is_set() else "done"
                    task.ended_at = time.time()
            except Exception as exc:
                self._flush_partial(task)
                self.append_output(task_id, f"\n[Error] {exc}\n{traceback.format_exc()}")
                self._flush_partial(task)
                with task.lock:
                    task.error = str(exc)
                    task.status = "error"
                    task.ended_at = time.time()
            finally:
                with self._lock:
                    self._thread_to_task.pop(ident, None)

        thread = threading.Thread(target=_worker, daemon=True, name=f"toolbox-{tool}-{action}")
        thread.start()
        return {"ok": True, "task_id": task_id, "tool": tool, "action": action}

    def stop_task(self, task_id: str) -> Dict[str, Any]:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            return {"ok": False, "error": "Task not found"}
        if task.status != "running":
            return {"ok": True, "status": task.status}
        task.stop_event.set()
        self.append_output(task_id, "\n[Stop Requested] Waiting for the current item to finish...\n")
        return {"ok": True, "status": "stopping"}

    def poll_task(self, task_id: str, cursor: int = 0) -> Dict[str, Any]:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            return {"ok": False, "error": "Task not found"}
        with task.lock:
            safe_cursor = max(0, min(int(cursor), len(task.lines)))
            new_lines = task.lines[safe_cursor:]
            next_cursor = len(task.lines)
            return {
                "ok": True,
                "task_id": task.id,
                "tool": task.tool,
                "action": task.action,
                "status": task.status,
                "stopping": task.stop_event.is_set() and task.status == "running",
                "lines": new_lines,
                "partial": task.partial,
                "cursor": next_cursor,
                "elapsed": round((task.ended_at or time.time()) - task.started_at, 1),
                "progress": dict(task.progress),
                "result": task.result,
                "error": task.error,
            }

    def get_active_summary(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        with self._lock:
            items = list(self._tool_active.items())
        for tool, tid in items:
            task = self._tasks.get(tid)
            if task is None:
                continue
            out[tool] = {
                "task_id": task.id,
                "action": task.action,
                "status": task.status,
                "stopping": task.stop_event.is_set() and task.status == "running",
            }
        return out
