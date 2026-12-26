"""Runtime configuration, loaded from environment variables with sensible local defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass
class AppConfig:
    # Vision model used for per-frame analysis and rule classification.
    model: str = field(default_factory=lambda: os.environ.get("EXAMREVIEW_MODEL", "qwen2.5vl:7b"))
    # Text model for the rule judgement on frames the blocklist and clean-frame checks
    # can't settle. A stronger text model reasons about the rules better than the 7B vision model.
    rule_model: str = field(default_factory=lambda: os.environ.get("EXAMREVIEW_RULE_MODEL", "qwen2.5:14b"))
    ollama_host: str | None = field(default_factory=lambda: os.environ.get("OLLAMA_HOST"))
    # Ollama servers for the vision model, comma-separated, e.g. one server per GPU.
    # Each frame goes to the server with the fewest requests in flight. Empty: use
    # ollama_host. Rule judgements always use ollama_host.
    vision_hosts: list[str] = field(
        default_factory=lambda: [
            h.strip() for h in os.environ.get("EXAMREVIEW_VISION_HOSTS", "").split(",") if h.strip()
        ]
    )

    # Frame extraction defaults.
    frame_interval: int = field(default_factory=lambda: _env_int("EXAMREVIEW_FRAME_INTERVAL", 5))
    frame_width: int = field(default_factory=lambda: _env_int("EXAMREVIEW_FRAME_WIDTH", 1280))

    # Scene-dedup: frames with a mean pixel difference below this are treated as
    # the same scene and reuse the previous frame's analysis instead of re-querying the model.
    scene_diff_threshold: float = field(
        default_factory=lambda: _env_float("EXAMREVIEW_SCENE_DIFF_THRESHOLD", 3.0)
    )

    # Retry behaviour for Ollama calls (both vision analysis and rule classification).
    max_retries: int = field(default_factory=lambda: _env_int("EXAMREVIEW_MAX_RETRIES", 3))
    retry_backoff_seconds: float = field(
        default_factory=lambda: _env_float("EXAMREVIEW_RETRY_BACKOFF", 2.0)
    )
    # Caps on one model answer. Without them a model that falls into a repetition loop
    # can generate for tens of minutes, and since Ollama serves requests one at a time,
    # every worker stalls behind it. The JSON answers need a few hundred tokens.
    vision_max_tokens: int = field(default_factory=lambda: _env_int("EXAMREVIEW_VISION_MAX_TOKENS", 1024))
    # For a thinking vision model such as qwen3.6:27b: "false" turns thinking off. Unset sends nothing,
    # since a model without thinking (qwen2.5vl:7b) rejects the option.
    vision_think: bool | None = field(default_factory=lambda: {"true": True, "false": False}.get(
        os.environ.get("EXAMREVIEW_VISION_THINK", "").strip().lower()))
    # Working memory for one vision answer; 0 keeps Ollama's default. A large model needs it set to fit.
    vision_num_ctx: int = field(default_factory=lambda: _env_int("EXAMREVIEW_VISION_NUM_CTX", 0))
    rule_max_tokens: int = field(default_factory=lambda: _env_int("EXAMREVIEW_RULE_MAX_TOKENS", 512))
    # Context per rules request. The largest real rules prompt is ~2,000 tokens. Ollama's
    # server default (8192 per slot) made the 14B too big to load beside the vision model
    # on one GPU, and Ollama then waited forever to unload the busy vision model.
    rule_num_ctx: int = field(default_factory=lambda: _env_int("EXAMREVIEW_RULE_NUM_CTX", 4096))
    # Seconds to wait for one answer, including time queued behind other workers.
    request_timeout: float = field(default_factory=lambda: _env_float("EXAMREVIEW_REQUEST_TIMEOUT", 300.0))
    ollama_keep_alive: str = field(
        default_factory=lambda: os.environ.get("EXAMREVIEW_KEEP_ALIVE", "30m")
    )

    # Filesystem layout.
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("EXAMREVIEW_DATA_DIR", REPO_ROOT / "data"))
    )
    rules_path: Path = field(
        default_factory=lambda: Path(os.environ.get("EXAMREVIEW_RULES_PATH", REPO_ROOT / "rules.txt"))
    )
    # Apps/sites that are an immediate violation when seen in a window title, tab or URL.
    blocklist_path: Path = field(
        default_factory=lambda: Path(os.environ.get("EXAMREVIEW_BLOCKLIST_PATH", REPO_ROOT / "blocklist.txt"))
    )

    # Batch (whole-class) processing.
    # Students processed in parallel. Ollama on Apple silicon gains ~1.75x from 2
    # concurrent requests and nothing beyond that, so 2 is the default.
    workers: int = field(default_factory=lambda: _env_int("EXAMREVIEW_WORKERS", 2))
    # Frames whose observation shows nothing at all (no items, no other people, not
    # looking away, no screen content) are classified normal without an LLM call.
    skip_clean_frames: bool = field(
        default_factory=lambda: os.environ.get("EXAMREVIEW_SKIP_CLEAN_FRAMES", "1") not in ("0", "false", "no")
    )
    # Flagged frames closer together than this many sampling intervals are merged
    # into one incident ("attempt").
    incident_merge_intervals: float = field(
        default_factory=lambda: _env_float("EXAMREVIEW_INCIDENT_MERGE_INTERVALS", 2.5)
    )

    # Holes of at least this many seconds between recording files (by the exam
    # times in their names) are reported as "gap" incidents. Off (0) by default.
    gap_seconds: float = field(default_factory=lambda: _env_float("EXAMREVIEW_GAP_SECONDS", 0.0))

    @property
    def exams_dir(self) -> Path:
        return self.data_dir / "exams"

    @property
    def decisions_cache_dir(self) -> Path:
        return self.data_dir / "cache" / "decisions"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.exams_dir, self.cache_dir, self.decisions_cache_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)


_config: AppConfig | None = None


def get_config() -> AppConfig:
    global _config
    if _config is None:
        _config = AppConfig()
        _config.ensure_dirs()
    return _config
