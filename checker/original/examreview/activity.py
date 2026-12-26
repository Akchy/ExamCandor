"""Activity log: what was done in ExamLens and when (one JSON object per line, only ever appended)."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.Lock()


class ActivityLog:
    def __init__(self, path: Path):
        self.path = path

    def add(self, action: str, *, exam_id: str | None = None, exam_name: str | None = None,
            student: str | None = None, detail: str = "", note: str = "", old_note: str = "") -> None:
        """Record an action. Never raises on a write failure: logging must not block a reviewer."""
        entry = {"at": datetime.now(timezone.utc).isoformat(), "action": action, "exam_id": exam_id,
                 "exam_name": exam_name, "student": student, "detail": detail, "note": note, "old_note": old_note}
        try:
            with _lock, open(self.path, "a+b") as f:
                line = json.dumps(entry).encode() + b"\n"
                # A crash may have left half a line; start on a fresh one so this entry stays readable.
                if f.tell():
                    f.seek(-1, 2)
                    if f.read(1) != b"\n":
                        line = b"\n" + line
                f.write(line)
        except OSError:
            logger.exception("Could not write the activity log: %s", action)

    def entries(self, exam_id: str | None = None) -> list[dict[str, Any]]:
        """Newest first; damaged lines are skipped."""
        try:
            lines = self.path.read_bytes().splitlines()
        except FileNotFoundError:
            return []
        except OSError:
            logger.exception("Could not read the activity log")
            return []
        out = []
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not (isinstance(e, dict) and isinstance(e.get("at"), str) and isinstance(e.get("action"), str)):
                continue
            if exam_id is None or e.get("exam_id") == exam_id:
                out.append(e)
        return out
