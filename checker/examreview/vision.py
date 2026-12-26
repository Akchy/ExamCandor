"""Per-frame vision analysis via a local Ollama vision model."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

import cv2
import httpx
import numpy as np
import ollama

from examreview import engine
from examreview.cache import AnalysisCache
from examreview.config import AppConfig
from examreview.errors import OllamaUnavailableError, ProcessingCancelled, is_repetition_abort

logger = logging.getLogger(__name__)

PROMPT_VERSION = "v3-screen-schema"

# The recordings are screen captures of the candidate's computer, so the prompt asks
# what is on screen (windows, tabs, URLs) rather than about the physical room.
PROMPT = """
This is one frame of a screen recording of a student's computer during a
practical exam. Report what is on the screen.

Return ONLY JSON. Do not decide whether anything is cheating; only describe
what is visible. Copy titles, tab names and URLs exactly as written on screen.

{
"windows": [{"app": "", "title": ""}],
"browser_tabs": [],
"urls": [],
"communication_app": {"visible": false, "name": "", "evidence": ""},
"ai_tool": {"visible": false, "name": "", "evidence": ""},
"online_doc_sharing": {"visible": false, "name": "", "evidence": ""},
"google_ai_overview": false,
"description": ""
}

- windows: every open window you can see (including inside a virtual
  machine), with its application and title bar text. Not taskbar or dock icons.
- browser_tabs: the title of every browser tab you can read.
- urls: every web address visible in an address bar.
- communication_app: a chat, messaging, email, call or meeting app or website
  is open (for example WhatsApp, Telegram, Discord, Slack, Teams, Messenger,
  Gmail, Zoom, Google Meet) or a remote-control app (AnyDesk, TeamViewer).
- ai_tool: an AI assistant, chatbot or AI feature is open or in use (for
  example ChatGPT, Claude, Gemini, Copilot chat, Perplexity, DeepSeek,
  Google AI Mode, Obsidian). An icon or button that is not open does not count.
- online_doc_sharing: a shared or collaborative online document or paste site
  is open (for example Google Docs, Sheets, Slides, Notion, HackMD, Pastebin,
  Office 365 online). Local PDFs, files and ordinary web pages do not count.
- google_ai_overview: true if a Google search results page shows an
  "AI Overview" box (AI-generated summary, usually at the top of the results)
  or Google "AI Mode" answers. Ordinary search results are false.
- description: one sentence on what the student is doing.
"""

NESTED_FIELDS = ("communication_app", "ai_tool", "online_doc_sharing")
LIST_FIELDS = ("windows", "browser_tabs", "urls")

DEFAULT_OBSERVATION: dict[str, Any] = {
    "windows": [],
    "browser_tabs": [],
    "urls": [],
    "communication_app": {"visible": False, "name": "", "evidence": ""},
    "ai_tool": {"visible": False, "name": "", "evidence": ""},
    "online_doc_sharing": {"visible": False, "name": "", "evidence": ""},
    "google_ai_overview": False,
    "description": "",
}


def _found() -> dict:
    return {"type": "object", "required": ["visible", "name", "evidence"],
            "properties": {"visible": {"type": "boolean"}, "name": {"type": "string"}, "evidence": {"type": "string"}}}


# The answer's exact shape. With only format="json", 156 of 3,927 answers on the test videos were
# broken JSON. Limits on list length stop a model listing tabs until it runs out of room.
VISION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": list(DEFAULT_OBSERVATION),
    "properties": {
        "windows": {"type": "array", "maxItems": 20, "items": {
            "type": "object", "required": ["app", "title"],
            "properties": {"app": {"type": "string"}, "title": {"type": "string"}}}},
        "browser_tabs": {"type": "array", "maxItems": 30, "items": {"type": "string"}},
        "urls": {"type": "array", "maxItems": 10, "items": {"type": "string"}},
        "communication_app": _found(),
        "ai_tool": _found(),
        "online_doc_sharing": _found(),
        "google_ai_overview": {"type": "boolean"},
        "description": {"type": "string"},
    },
}


class HostPool:
    """Spreads requests over several Ollama servers (e.g. one per GPU), thread-safe.

    Picks the server with the fewest requests in flight, rotating on ties. A server
    that just failed to connect is avoided for a while if another one is available.
    """

    COOL_DOWN_SECONDS = 30.0

    def __init__(self, hosts: list[str | None]):
        self.hosts = list(hosts) or [None]
        self._busy = [0] * len(self.hosts)
        self._down_until = [0.0] * len(self.hosts)
        self._next = 0
        self._lock = threading.Lock()

    def acquire(self) -> int:
        with self._lock:
            n = len(self.hosts)
            now = time.monotonic()
            order = [(self._next + k) % n for k in range(n)]
            up = [i for i in order if self._down_until[i] <= now] or order
            i = min(up, key=lambda j: self._busy[j])  # min keeps the first in rotation order on ties
            self._busy[i] += 1
            self._next = (i + 1) % n
            return i

    def release(self, i: int) -> None:
        with self._lock:
            self._busy[i] -= 1

    def mark_down(self, i: int) -> None:
        with self._lock:
            self._down_until[i] = time.monotonic() + self.COOL_DOWN_SECONDS


class VisionAnalyzer:
    def __init__(self, config: AppConfig, cache: AnalysisCache):
        self.config = config
        self.cache = cache
        self.hosts = HostPool(config.vision_hosts or [config.ollama_host])

    def _client(self, host: str | None = None) -> ollama.Client:
        return engine.client(host, self.config.request_timeout)

    def analyze_frame(self, path: str | Path) -> dict[str, Any]:
        """Analyze a single frame, using the cache when available.

        Retries on connection failures. On a persistent connection failure raises
        OllamaUnavailableError. On a malformed model response (bad JSON), logs a
        warning and returns a defaulted observation carrying an "error" field
        rather than raising, so one bad frame does not abort the whole batch.
        """
        path = Path(path)
        key = self.cache.key_for(path, self.config.model, PROMPT_VERSION)

        cached = self.cache.get(key)
        if cached is not None:
            return self._normalize(cached)

        last_error: Exception | None = None
        result: dict[str, Any] | None = None
        max_tokens = self.config.vision_max_tokens
        for attempt in range(1, self.config.max_retries + 1):
            slot = self.hosts.acquire()
            try:
                options = {"num_predict": max_tokens, "temperature": 0}
                if self.config.vision_num_ctx:
                    options["num_ctx"] = self.config.vision_num_ctx
                extra = {} if self.config.vision_think is None else {"think": self.config.vision_think}
                response = self._client(self.hosts.hosts[slot]).chat(
                    model=self.config.model,
                    keep_alive=self.config.ollama_keep_alive,
                    messages=[{"role": "user", "content": PROMPT, "images": [str(path)]}],
                    format=VISION_SCHEMA,
                    options=options,
                    **extra,
                )
                content = response["message"]["content"]
                result = self._normalize(self._parse_json(content, path))
                if result.get("error"):
                    # Cut off at the token cap (busy screens with many tabs) or otherwise
                    # unparseable. One more try, with room for a longer answer.
                    if attempt < min(2, self.config.max_retries):
                        max_tokens = self.config.vision_max_tokens * 2
                        continue
                    return result  # not cached, so a later run tries this frame again
                self.cache.set(key, result)
                return result
            except (ollama.RequestError, ConnectionError, TimeoutError, httpx.TransportError) as exc:
                last_error = exc
                self.hosts.mark_down(slot)
                logger.warning(
                    "Ollama request to %s failed for %s (attempt %d/%d): %s",
                    self.hosts.hosts[slot] or "default host",
                    path.name,
                    attempt,
                    self.config.max_retries,
                    exc,
                )
                if attempt < self.config.max_retries:
                    time.sleep(self.config.retry_backoff_seconds * attempt)
            except ollama.ResponseError as exc:
                if is_repetition_abort(exc):
                    # Ollama cut off a looping answer. Treat it like broken JSON: one more
                    # try, then keep the frame with an error mark (not cached) and move on.
                    logger.warning("Model looped on %s (attempt %d): %s", path.name, attempt, exc)
                    if attempt < min(2, self.config.max_retries):
                        continue
                    result = dict(DEFAULT_OBSERVATION)
                    result["error"] = "model_repetition_loop"
                    return self._normalize(result)
                last_error = exc
                logger.warning(
                    "Ollama returned an error for %s (attempt %d/%d): %s",
                    path.name,
                    attempt,
                    self.config.max_retries,
                    exc,
                )
                if attempt < self.config.max_retries:
                    time.sleep(self.config.retry_backoff_seconds * attempt)
            finally:
                self.hosts.release(slot)

        raise OllamaUnavailableError(
            f"Could not reach Ollama model '{self.config.model}' after "
            f"{self.config.max_retries} attempts: {last_error}. "
            "Is `ollama serve` running and is the model pulled (`ollama pull "
            f"{self.config.model}`)?"
        )

    @staticmethod
    def _normalize(result: dict[str, Any]) -> dict[str, Any]:
        """Coerce nested fields the model flattened (e.g. "phone": true) back into
        the {"visible": ...} shape the rest of the pipeline expects. Ollama's
        format="json" only guarantees valid JSON, not conformance to the prompted
        structure, so the model occasionally simplifies a nested object to a bare bool.
        """
        for field in NESTED_FIELDS:
            if field not in result:
                continue
            value = result.get(field)
            if not isinstance(value, dict):
                result[field] = {"visible": bool(value)}
        for field in LIST_FIELDS:
            if field not in result:
                continue
            value = result.get(field)
            if value is None or value == "":
                result[field] = []
            elif not isinstance(value, list):
                result[field] = [value]
        return result

    def _parse_json(self, content: str, path: Path) -> dict[str, Any]:
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            logger.warning(
                "Model returned malformed JSON for %s; using defaults with an error flag. Raw: %.200s",
                path.name,
                content,
            )
            result = dict(DEFAULT_OBSERVATION)
            result["error"] = "malformed_model_response"
            return result

    @staticmethod
    def frame_difference(a: str | Path, b: str | Path) -> float:
        """Mean absolute pixel difference between two frames, downscaled for speed."""
        x = cv2.imread(str(a), 0)
        y = cv2.imread(str(b), 0)
        if x is None or y is None:
            return 999.0
        x = cv2.resize(x, (320, 180))
        y = cv2.resize(y, (320, 180))
        return float(np.mean(cv2.absdiff(x, y)))

    def analyze_batch(
        self,
        frames: list[dict[str, Any]],
        on_progress: Callable[[int, int], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        done: dict[float, dict[str, Any]] | None = None,
        on_result: Callable[[float, dict[str, Any]], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Analyze a list of extracted frames, skipping near-duplicate scenes.

        `done` maps a frame time (seconds, 2 dp) to a result saved by an earlier,
        interrupted run ({"skipped", "analysis"}); those frames are reused as-is with
        no model call. `on_result(t, result)` is called after each newly analysed
        frame so the caller can checkpoint it.

        Raises ProcessingCancelled if `should_stop()` becomes true between frames.
        """
        done = done or {}
        results = []
        previous_path: str | None = None
        previous_result: dict[str, Any] | None = None
        total = len(frames)

        for i, frame in enumerate(frames):
            if should_stop and should_stop():
                raise ProcessingCancelled("Stopped by user")
            path = frame["path"]
            name = frame["frame"]
            t = round(float(frame["timestamp_seconds"]), 2)

            saved = done.get(t)
            if saved is not None and (saved.get("analysis") or {}).get("error"):
                saved = None  # a broken answer is tried again, never reused
            if saved is not None:
                results.append({"frame": name, "skipped": bool(saved.get("skipped")),
                                "analysis": saved.get("analysis") or {}, "resumed": True})
                if not saved.get("skipped"):
                    previous_path = path  # later frames are compared with this one, as before
                previous_result = saved.get("analysis") or {}
                if on_progress:
                    on_progress(i + 1, total)
                continue

            if previous_path is not None:
                diff = self.frame_difference(path, previous_path)
                if diff < self.config.scene_diff_threshold:
                    logger.debug("Skipping near-duplicate scene: %s (diff=%.2f)", name, diff)
                    results.append({"frame": name, "skipped": True, "analysis": previous_result})
                    if on_result:
                        on_result(t, {"skipped": True, "analysis": previous_result})
                    if on_progress:
                        on_progress(i + 1, total)
                    continue

            logger.debug("Analyzing %s (%d/%d)", name, i + 1, total)
            result = self.analyze_frame(path)
            results.append({"frame": name, "skipped": False, "analysis": result})
            if on_result:
                on_result(t, {"skipped": False, "analysis": result})

            previous_path = path
            previous_result = result
            if on_progress:
                on_progress(i + 1, total)

        return results
