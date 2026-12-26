"""Disk cache for per-frame vision analysis results.

The cache key includes the model name and a prompt version string, not just the
image bytes, so changing the model or the prompt automatically invalidates stale
cached results instead of silently returning them forever.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class AnalysisCache:
    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def key_for(self, image_path: Path, model: str, prompt_version: str) -> str:
        hasher = hashlib.sha256()
        with open(image_path, "rb") as f:
            hasher.update(f.read())
        hasher.update(model.encode("utf-8"))
        hasher.update(prompt_version.encode("utf-8"))
        return hasher.hexdigest()

    @staticmethod
    def key_for_text(*parts: str) -> str:
        hasher = hashlib.sha256()
        for part in parts:
            hasher.update(part.encode("utf-8"))
            hasher.update(b"\0")
        return hasher.hexdigest()

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            with open(path) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            logger.warning("Discarding unreadable cache entry: %s", path)
            return None

    def set(self, key: str, value: dict[str, Any]) -> None:
        path = self._path(key)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(value, f, indent=2)
        tmp.replace(path)  # atomic, so concurrent workers never read a half-written entry
