"""Bound one main-thread event. No nested dispatch, file I/O tools or document switches."""

import re
import time
from pathlib import Path

ALLOWED = frozenset(
    "parameters sketch sketch_geometry constraints dimensions construction feature modify "
    "hole thread boolean pattern transform split component occurrence joint motion "
    "geometry measure properties validate inspect analyze interference appearance view".split()
)


def cancel_marker(task, home=None):
    if task is None:
        return None
    if not isinstance(task, str) or not re.fullmatch("[0-9a-f]{32}", task):
        raise ValueError("Invalid task id")
    return (home or Path.home() / ".fusion-design") / "cancel" / f"{task}.json"


def run(params, document_id, execute, home=None, clock=time.monotonic):
    rows = params["rows"]
    if not document_id or not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise ValueError("Expected document_id and 1–8 operations")
    marker = cancel_marker(params.get("task_id"), home)
    for t, a, p in rows:
        if t not in ALLOWED or a == "delete" or not isinstance(p, dict):
            raise ValueError("Unsafe segment operation")
    start = clock()
    out = []
    for t, a, p in rows:
        if marker is not None and marker.is_file():
            return {"items": out, "cancelled": True}
        if out and clock() - start >= 0.060:
            break
        try:
            value = execute(t, a, p, document_id)
            if isinstance(value, dict) and value.get("health") == 2:
                raise ValueError(value.get("message") or "Feature failed")
            out.append(value)
        except Exception as exc:
            return {"items": out, "error": str(exc)[:900] or type(exc).__name__}
    return {"items": out}
