"""Recording gaps: stretches of the exam with no screen recording.

The recorder names each file with its clip number and the exam-time range it
covers, e.g. `..._desk_screen_clip_05_00_20_10_-_00_25_10.mp4` is clip 5,
from 0:20:10 to 0:25:10. When every file of a student follows that pattern, the
files are placed at those real exam times, and any hole between them (screen
sharing stopped, recording lost, or a clip missing from the folder) becomes a
"gap" incident for a reviewer.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePath
from typing import Any

_CLIP_RE = re.compile(
    r"(?:clip_(?P<idx>\d+)_)?"
    r"(?P<h1>\d{1,2})_(?P<m1>\d{2})_(?P<s1>\d{2})_-_(?P<h2>\d{1,2})_(?P<m2>\d{2})_(?P<s2>\d{2})$"
)

GAP_TAG = "gap"
# Recordings normally begin 5-20 s into the exam while the recorder starts up, so a
# late start is only reported past this, whatever the between-file threshold is.
LATE_START_SECONDS = 60.0


def parse_clip_name(rel: str) -> dict[str, Any] | None:
    """{index, start, end} (seconds of exam time) from a file name, or None."""
    m = _CLIP_RE.search(PurePath(rel).stem)
    if not m:
        return None
    start = int(m["h1"]) * 3600 + int(m["m1"]) * 60 + int(m["s1"])
    end = int(m["h2"]) * 3600 + int(m["m2"]) * 60 + int(m["s2"])
    if end < start:
        return None
    return {"index": int(m["idx"]) if m["idx"] else None, "start": float(start), "end": float(end)}


def clip_times(chunks: list[str]) -> list[dict[str, Any]] | None:
    """Parsed times for every chunk, or None unless all of them carry times."""
    parsed = [parse_clip_name(c) for c in chunks]
    if not parsed or any(p is None for p in parsed):
        return None
    return parsed  # type: ignore[return-value]


def _hms(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _length(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def find_gaps(chunks: list[str], min_seconds: float) -> list[dict[str, Any]]:
    """Gaps of at least `min_seconds` between files, and a late start (see LATE_START_SECONDS).

    Chunks must be in recording order. Returns [] when the file names carry no times.
    """
    times = clip_times(chunks)
    if times is None or min_seconds <= 0:
        return []
    gaps = []
    first = times[0]
    if first["start"] >= max(min_seconds, LATE_START_SECONDS):
        missing = list(range(1, first["index"])) if first["index"] else []
        gaps.append({"start": 0.0, "end": first["start"], "before": None, "after": 0, "missing_clips": missing})
    for i in range(1, len(times)):
        prev, cur = times[i - 1], times[i]
        if cur["start"] - prev["end"] >= min_seconds:
            missing = (
                list(range(prev["index"] + 1, cur["index"]))
                if prev["index"] is not None and cur["index"] is not None
                else []
            )
            gaps.append({"start": prev["end"], "end": cur["start"], "before": i - 1, "after": i, "missing_clips": missing})
    for g in gaps:
        g["duration"] = round(g["end"] - g["start"], 2)
    return gaps


def gap_incidents(
    chunks: list[str], gaps: list[dict[str, Any]], durations: list[float], offsets: list[float]
) -> list[dict[str, Any]]:
    """Turn gaps into incidents shaped like the frame-based ones in reporting.py.

    Evidence points at the last moment before the gap and the first moment after it.
    """
    incidents = []
    for g in gaps:
        where = f"from {_hms(g['start'])} to {_hms(g['end'])} ({_length(g['duration'])})"
        if g["before"] is None:
            text = f"Recording starts late: nothing recorded {where}."
        else:
            text = f"No screen recording {where}."
        if g["missing_clips"]:
            nums = ", ".join(str(n) for n in g["missing_clips"])
            text += f" Clip{'s' if len(g['missing_clips']) > 1 else ''} {nums} {'are' if len(g['missing_clips']) > 1 else 'is'} not in the folder."
        elif g["before"] is not None:
            text += " No clip is missing, so the recording itself stopped."

        frames = []
        if g["before"] is not None:
            b = g["before"]
            t = max(0.0, durations[b] - 1)
            frames.append({"chunk": chunks[b], "chunk_index": b, "t": round(t, 2), "exam_t": round(offsets[b] + t, 2),
                           "classification": "suspicious", "tag": GAP_TAG, "explanation": "Last frame before the gap"})
        a = g["after"]
        frames.append({"chunk": chunks[a], "chunk_index": a, "t": 0.0, "exam_t": round(offsets[a], 2),
                       "classification": "suspicious", "tag": GAP_TAG, "explanation": "First frame after the gap"})
        lead = frames[0]
        # Review verdicts are keyed by incident id across the whole exam, so the id must be
        # unique per student: include the (student-specific) file name after the gap.
        digest = hashlib.sha1(f"gap|{chunks[a]}|{g['start']}|{g['end']}".encode()).hexdigest()[:12]
        incidents.append(
            {
                "id": f"gap-{digest}",
                "severity": "suspicious",
                "tag": GAP_TAG,
                "tags": {GAP_TAG: 1},
                "start": g["start"],
                "end": g["end"],
                "duration": g["duration"],
                "chunk": lead["chunk"],
                "chunk_index": lead["chunk_index"],
                "chunk_t": lead["t"],
                "frame_count": 0,
                "confidence": 1.0,
                "rule": "Recording gap",
                "explanation": text,
                "evidence": [],
                "key_frames": frames,
                "frames": frames,
                "missing_clips": g["missing_clips"],
            }
        )
    return incidents
