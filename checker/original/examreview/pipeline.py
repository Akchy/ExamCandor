"""Per-video pipeline: extract -> vision analysis -> rule evaluation."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any, Callable

from examreview.rules import RuleEngine
from examreview.video import extract_frames, video_duration
from examreview.vision import VisionAnalyzer

logger = logging.getLogger(__name__)


def build_report(
    job_id: str,
    frames: list[dict[str, Any]],
    vision_results: list[dict[str, Any]],
    rule_results: list[dict[str, Any]],
) -> dict[str, Any]:
    frames_by_name = {f["frame"]: f for f in frames}
    vision_by_name = {v["frame"]: v for v in vision_results}
    decisions_by_name = {d["frame"]: d["decision"] for d in rule_results}

    counts = {"violation": 0, "suspicious": 0, "normal": 0}
    report_frames = []

    for name, frame in frames_by_name.items():
        vision = vision_by_name.get(name, {})
        decision = decisions_by_name.get(name, {})
        classification = decision.get("classification", "normal")
        counts[classification] = counts.get(classification, 0) + 1

        report_frames.append(
            {
                "frame": name,
                "timestamp": frame["timestamp"],
                "timestamp_seconds": frame["timestamp_seconds"],
                "skipped": vision.get("skipped", False),
                "analysis": vision.get("analysis", {}),
                "decision": decision,
            }
        )

    report_frames.sort(key=lambda f: f["timestamp_seconds"])

    return {
        "job_id": job_id,
        "summary": {
            "total_frames": len(report_frames),
            "violation_count": counts.get("violation", 0),
            "suspicious_count": counts.get("suspicious", 0),
            "normal_count": counts.get("normal", 0),
        },
        "frames": report_frames,
    }


def process_chunk(
    video_path: str | Path,
    work_dir: str | Path,
    interval: int,
    width: int,
    analyzer: VisionAnalyzer,
    engine: RuleEngine,
    rules_text: str,
    on_progress: Callable[[str, int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    checkpoint_path: str | Path | None = None,
    checkpoint_params: dict[str, Any] | None = None,
    decoder_threads: int = 0,
) -> dict[str, Any]:
    """Extract -> analyze -> evaluate one recording chunk.

    Frames are written to `work_dir` only for the duration of the call and deleted
    afterwards; evidence thumbnails are re-decoded from the original video on demand.
    Returns {"duration", "frames": [{t, skipped, analysis, decision}], "vision_calls", "resumed_frames"}.

    With `checkpoint_path`, every analysed frame is saved there as it completes, so a
    run that is stopped part-way through this file resumes from the next frame instead
    of the first. The checkpoint is only reused when `checkpoint_params` (model,
    prompt version, interval, width) match; the caller deletes it once the file's
    result is saved.
    """
    work_dir = Path(work_dir)
    progress = on_progress or (lambda stage, cur, tot: None)
    done = load_checkpoint(checkpoint_path, checkpoint_params)
    on_result = None
    if checkpoint_path is not None:
        def on_result(t: float, result: dict[str, Any]) -> None:
            done[t] = result
            save_checkpoint(checkpoint_path, checkpoint_params, done)
    try:
        frames = extract_frames(video_path, work_dir, interval=interval, width=width, threads=decoder_threads)
        duration = video_duration(video_path) or (frames[-1]["timestamp_seconds"] + interval)

        progress("analyzing", 0, len(frames))
        resumed = dict(done)
        vision = analyzer.analyze_batch(
            frames, on_progress=lambda c, t: progress("analyzing", c, t), should_stop=should_stop,
            done=resumed, on_result=on_result,
        )
        decisions = engine.evaluate_batch(vision, rules_text=rules_text)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    by_frame = {d["frame"]: d["decision"] for d in decisions}
    out = []
    for frame, v in zip(frames, vision):
        out.append(
            {
                "t": round(frame["timestamp_seconds"], 2),
                "skipped": v.get("skipped", False),
                "analysis": v.get("analysis", {}),
                "decision": by_frame.get(frame["frame"], {}),
            }
        )
    return {
        "duration": round(duration, 2),
        "frames": out,
        "vision_calls": sum(1 for v in vision if not v.get("skipped") and not v.get("resumed")),
        "resumed_frames": sum(1 for v in vision if v.get("resumed")),
    }


def load_checkpoint(path: str | Path | None, params: dict[str, Any] | None) -> dict[float, dict[str, Any]]:
    """Frames saved by an interrupted run of this file, keyed by time; {} if none or stale."""
    if path is None:
        return {}
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("params") != params:
        return {}  # different model/prompt/interval/width: start the file over
    out = {}
    for f in data.get("frames", []):
        try:
            out[round(float(f["t"]), 2)] = {"skipped": bool(f.get("skipped")), "analysis": f.get("analysis") or {}}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def save_checkpoint(path: str | Path, params: dict[str, Any] | None, done: dict[float, dict[str, Any]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = [{"t": t, **r} for t, r in sorted(done.items())]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"params": params, "frames": frames}))
    tmp.replace(path)  # atomic: a crash mid-write leaves the previous checkpoint intact
