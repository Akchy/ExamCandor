"""Turn per-frame decisions into incidents, per-student reports and the class report.

Terminology:
  frame     - one sampled image (every `interval` seconds) with a classification
  incident  - a run of flagged (suspicious/violation) frames close together in time,
              i.e. one "cheating attempt"; this is what reviewers confirm or dismiss
  exam time - when file names carry their exam-time range (see gaps.py), each chunk
              starts at the time in its name, so recording gaps stay visible;
              otherwise chunk offsets are the cumulative real durations of the
              preceding chunks, counted from the start of the first chunk
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable

from examreview.gaps import clip_times, find_gaps, gap_incidents

SEVERITY_RANK = {"normal": 0, "suspicious": 1, "violation": 2}
KEY_FRAMES_PER_INCIDENT = 4
MAX_FRAMES_PER_INCIDENT = 60
TIME_BUCKET_MINUTES = 15


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def classification_of(frame: dict[str, Any]) -> str:
    cls = (frame.get("decision") or {}).get("classification", "normal")
    return cls if cls in SEVERITY_RANK else "suspicious"


def incident_id(chunk: str, t: float) -> str:
    return hashlib.sha1(f"{chunk}|{t:.2f}".encode("utf-8")).hexdigest()[:12]


def _spread(items: list[Any], n: int) -> list[Any]:
    if len(items) <= n:
        return list(items)
    step = (len(items) - 1) / (n - 1)
    return [items[round(i * step)] for i in range(n)]


def build_incidents(frames: list[dict[str, Any]], interval: float, merge_intervals: float) -> list[dict[str, Any]]:
    """Group flagged frames (already sorted by exam_t) into incidents."""
    gap = interval * merge_intervals
    groups: list[list[dict[str, Any]]] = []
    for f in frames:
        if classification_of(f) == "normal":
            continue
        if groups and f["exam_t"] - groups[-1][-1]["exam_t"] <= gap:
            groups[-1].append(f)
        else:
            groups.append([f])

    incidents = []
    for group in groups:
        severity = max((classification_of(f) for f in group), key=SEVERITY_RANK.get)
        lead = [f for f in group if classification_of(f) == severity]
        tags = Counter((f.get("decision") or {}).get("tag") or "flagged" for f in group)
        lead_tags = Counter((f.get("decision") or {}).get("tag") or "flagged" for f in lead)
        first, last, best = group[0], group[-1], lead[0]
        best_decision = best.get("decision") or {}

        evidence: list[str] = []
        for f in group:
            for e in (f.get("decision") or {}).get("evidence") or []:
                if e not in evidence:
                    evidence.append(e)

        compact = [
            {
                "chunk": f["chunk"],
                "chunk_index": f["chunk_index"],
                "t": f["t"],
                "exam_t": f["exam_t"],
                "classification": classification_of(f),
                "tag": (f.get("decision") or {}).get("tag") or "",
                "explanation": (f.get("decision") or {}).get("explanation") or "",
            }
            for f in group
        ]
        incidents.append(
            {
                "id": incident_id(first["chunk"], first["t"]),
                "severity": severity,
                "tag": lead_tags.most_common(1)[0][0],
                "tags": dict(tags.most_common()),
                "start": first["exam_t"],
                "end": last["exam_t"],
                "duration": round(last["exam_t"] - first["exam_t"] + interval, 2),
                "chunk": first["chunk"],
                "chunk_index": first["chunk_index"],
                "chunk_t": first["t"],
                "frame_count": len(group),
                "confidence": max((float(c) for f in group
                                   if (c := (f.get("decision") or {}).get("confidence")) is not None), default=None),
                "rule": best_decision.get("rule") or "",
                "explanation": best_decision.get("explanation") or "",
                "evidence": evidence[:8],
                "key_frames": _spread(compact, KEY_FRAMES_PER_INCIDENT),
                "frames": compact[:MAX_FRAMES_PER_INCIDENT],
            }
        )
    return incidents


def build_student_report(
    exam: dict[str, Any],
    student: dict[str, Any],
    chunk_results: dict[str, dict[str, Any]],
    rules_hash: str,
    merge_intervals: float,
    gap_seconds: float = 0.0,
) -> dict[str, Any]:
    interval = exam["params"]["interval"]
    times = clip_times(student["chunks"])
    offset = 0.0
    chunks_out = []
    frames: list[dict[str, Any]] = []
    for index, rel in enumerate(student["chunks"]):
        if times is not None:
            offset = times[index]["start"]
        res = chunk_results.get(rel)
        if res is None:
            status = "pending"
        elif res.get("error"):
            status = "error"
        else:
            status = "done"
        duration = float((res or {}).get("duration") or 0)
        if not duration and times is not None and status != "done":
            duration = times[index]["end"] - times[index]["start"]  # nominal, from the file name
        chunks_out.append(
            {
                "index": index,
                "file": rel,
                "offset": round(offset, 2),
                "duration": duration,
                "status": status,
                "error": (res or {}).get("error"),
                "vision_calls": (res or {}).get("vision_calls", 0),
                "stale_rules": bool(res and status == "done" and res.get("rules_hash") != rules_hash),
            }
        )
        if status == "done":
            for f in res.get("frames", []):
                frames.append({**f, "chunk": rel, "chunk_index": index, "exam_t": round(offset + f["t"], 2)})
        # Unprocessed chunks are assumed to be the nominal 5 minutes so later
        # chunks' exam times stay roughly right until everything is processed.
        offset += duration if duration > 0 else 300.0

    frames.sort(key=lambda f: f["exam_t"])
    incidents = build_incidents(frames, interval, merge_intervals)
    gaps = find_gaps(student["chunks"], gap_seconds)
    if gaps:
        incidents += gap_incidents(
            student["chunks"], gaps, [c["duration"] for c in chunks_out], [c["offset"] for c in chunks_out]
        )
        incidents.sort(key=lambda i: i["start"])
    done = sum(1 for c in chunks_out if c["status"] == "done")
    failed = sum(1 for c in chunks_out if c["status"] == "error")
    return {
        "student": {"id": student["id"], "name": student["name"]},
        "generated_at": _now(),
        "chunks": chunks_out,
        "incidents": incidents,
        "progress": {
            "chunks_total": len(chunks_out),
            "chunks_done": done,
            "chunks_failed": failed,
            "frames": len(frames),
            "duration_seconds": round(sum(c["duration"] for c in chunks_out if c["status"] == "done"), 2),
            "stale_rules_chunks": sum(1 for c in chunks_out if c["stale_rules"]),
            "gap_seconds": round(sum(g["duration"] for g in gaps), 2),
        },
    }


MARKER_TAG = "marked"


def marker_incidents(report: dict[str, Any], markers: Iterable[dict[str, Any]], interval: float) -> list[dict[str, Any]]:
    """Reviewer markers ("something happens here") as incidents, so they share the timeline,
    counts and exports. A marker is the reviewer's own finding, so it counts as confirmed.
    Markers whose file is no longer in the student's file list are left out."""
    index = {c["file"]: c for c in report.get("chunks", [])}
    out = []
    for m in markers:
        chunk = index.get(m.get("chunk"))
        if chunk is None:
            continue
        t = float(m["t"])
        exam_t = round(chunk["offset"] + t, 2)
        severity = m.get("severity") if m.get("severity") in ("violation", "suspicious") else "suspicious"
        note = m.get("note") or ""
        frame = {"chunk": chunk["file"], "chunk_index": chunk["index"], "t": round(t, 2), "exam_t": exam_t,
                 "classification": severity, "tag": MARKER_TAG, "explanation": note or "Marked by a reviewer"}
        out.append({
            "id": m["id"],
            "source": "reviewer",
            "severity": severity,
            "tag": MARKER_TAG,
            "tags": {MARKER_TAG: 1},
            "start": exam_t,
            "end": exam_t,
            "duration": float(interval),
            "chunk": chunk["file"],
            "chunk_index": chunk["index"],
            "chunk_t": round(t, 2),
            "frame_count": 0,
            "confidence": 1.0,
            "rule": "Marked by a reviewer",
            "explanation": note,
            "evidence": [],
            "key_frames": [frame],
            "frames": [frame],
            "marker": {k: m.get(k) for k in ("created_at", "updated_at")},
            "review": {"verdict": "confirmed", "note": note, "student_id": m.get("student_id"),
                       "updated_at": m.get("updated_at")},
        })
    return out


def apply_markers(report: dict[str, Any], markers: Iterable[dict[str, Any]], interval: float) -> dict[str, Any]:
    extra = marker_incidents(report, markers, interval)
    if not extra:
        return report
    return {**report, "incidents": sorted([*report.get("incidents", []), *extra], key=lambda i: i["start"])}


def apply_reviews(report: dict[str, Any], reviews: dict[str, Any]) -> dict[str, Any]:
    """Attach reviewer verdicts to incidents and compute the review-aware summary.

    Dismissed incidents stay visible (for audit) but are excluded from counts.
    Reviewer markers carry their own review (see marker_incidents).
    """
    incidents = []
    for inc in report.get("incidents", []):
        review = inc["review"] if inc.get("source") == "reviewer" else reviews.get(inc["id"])
        incidents.append({**inc, "review": review})
    report = {**report, "incidents": incidents}
    report["summary"] = summarize_incidents(incidents, report.get("progress", {}))
    return report


def incident_matches(inc: dict[str, Any], words: list[str]) -> bool:
    """True if every word (lower case) appears in the incident's text: its type, tags and severity, the model's
    explanation, rule and evidence, and the reviewer's verdict and note. Same fields as the page's search."""
    review = inc.get("review") or {}
    parts = [review.get("note"), inc.get("explanation"), inc.get("rule"), *(inc.get("evidence") or []),
             inc.get("tag"), *(inc.get("tags") or {}), inc.get("severity"), review.get("verdict")]
    hay = "\n".join(p for p in parts if isinstance(p, str)).lower()
    return all(w in hay for w in words)


def _verdict(inc: dict[str, Any]) -> str | None:
    return (inc.get("review") or {}).get("verdict")


def _confirmed_note(incidents: list[dict[str, Any]]) -> str:
    """The reviewer's first note on a confirmed incident, violations first: a one-line reason for the overview."""
    for sev in ("violation", "suspicious"):
        for i in incidents:
            note = ((i.get("review") or {}).get("note") or "").strip()
            if note and _verdict(i) == "confirmed" and i["severity"] == sev:
                return note
    return ""


def summarize_incidents(incidents: list[dict[str, Any]], progress: dict[str, Any]) -> dict[str, Any]:
    active = [i for i in incidents if _verdict(i) != "dismissed"]
    tags = Counter(i["tag"] for i in active)
    total = progress.get("chunks_total", 0)
    done = progress.get("chunks_done", 0)
    failed = progress.get("chunks_failed", 0)
    if total == 0:
        status = "no_recordings"
    elif done + failed == 0:
        status = "pending"
    elif done + failed < total:
        status = "partial"
    else:
        status = "done"
    return {
        "status": status,
        "violation": sum(1 for i in active if i["severity"] == "violation"),
        "suspicious": sum(1 for i in active if i["severity"] == "suspicious"),
        "flagged_seconds": round(sum(i["duration"] for i in active), 1),
        "confirmed": sum(1 for i in incidents if _verdict(i) == "confirmed"),
        "dismissed": sum(1 for i in incidents if _verdict(i) == "dismissed"),
        "unreviewed": sum(1 for i in incidents if not _verdict(i)),
        "confirmed_violation": sum(1 for i in incidents if _verdict(i) == "confirmed" and i["severity"] == "violation"),
        "confirmed_suspicious": sum(1 for i in incidents if _verdict(i) == "confirmed" and i["severity"] == "suspicious"),
        "confirmed_note": _confirmed_note(incidents),
        "last_review_at": max(((i.get("review") or {}).get("updated_at") or "" for i in incidents), default="") or None,
        "marked": sum(1 for i in incidents if i.get("source") == "reviewer"),
        # Markers are also in violation/suspicious above; these let the UI show them separately.
        "marked_violation": sum(1 for i in active if i.get("source") == "reviewer" and i["severity"] == "violation"),
        "marked_suspicious": sum(1 for i in active if i.get("source") == "reviewer" and i["severity"] == "suspicious"),
        "top_tags": [t for t, _ in tags.most_common(3)],
        **progress,
    }


def empty_report(student: dict[str, Any]) -> dict[str, Any]:
    chunks = [
        {"index": i, "file": rel, "offset": i * 300.0, "duration": 0, "status": "pending", "error": None,
         "vision_calls": 0, "stale_rules": False}
        for i, rel in enumerate(student["chunks"])
    ]
    return {
        "student": {"id": student["id"], "name": student["name"]},
        "generated_at": None,
        "chunks": chunks,
        "incidents": [],
        "progress": {"chunks_total": len(chunks), "chunks_done": 0, "chunks_failed": 0, "frames": 0,
                     "duration_seconds": 0, "stale_rules_chunks": 0},
    }


def build_class_report(exam: dict[str, Any], student_reports: list[dict[str, Any]]) -> dict[str, Any]:
    """`student_reports` must already have reviews applied (see apply_reviews)."""
    rows = []
    by_tag: dict[str, Counter] = {}
    review_tag: dict[str, Counter] = {}
    by_bucket: dict[int, Counter] = {}
    totals = Counter()
    last_review = ""

    for rep in student_reports:
        s = rep["summary"]
        rows.append({"id": rep["student"]["id"], "name": rep["student"]["name"], **s})
        totals["students"] += 1
        totals[f"status_{s['status']}"] += 1
        totals["incidents_violation"] += s["violation"]
        totals["incidents_suspicious"] += s["suspicious"]
        totals["confirmed"] += s["confirmed"]
        totals["dismissed"] += s["dismissed"]
        totals["unreviewed"] += s["unreviewed"]
        totals["confirmed_violation"] += s["confirmed_violation"]
        totals["confirmed_suspicious"] += s["confirmed_suspicious"]
        if s["confirmed_violation"]:
            totals["students_confirmed_violation"] += 1
        elif s["confirmed_suspicious"]:
            totals["students_confirmed_suspicious_only"] += 1
        if s["confirmed"] + s["dismissed"] + s["unreviewed"]:
            totals["students_flagged"] += 1
            if not s["unreviewed"]:
                totals["students_review_done"] += 1
                if not s["confirmed"]:
                    totals["students_cleared"] += 1
        elif s["chunks_done"] > 0:
            totals["students_never_flagged"] += 1
        last_review = max(last_review, s.get("last_review_at") or "")
        totals["recorded_seconds"] += s.get("duration_seconds", 0)
        totals["stale_rules_chunks"] += s.get("stale_rules_chunks", 0)
        if s["chunks_done"] > 0:
            if s["violation"]:
                totals["students_with_violation"] += 1
            elif s["suspicious"]:
                totals["students_suspicious_only"] += 1
            else:
                totals["students_clean"] += 1
        for inc in rep["incidents"]:
            verdict = _verdict(inc)
            # Review breakdown: confirmed by severity, dismissed, unreviewed (every incident counts once).
            key = f"confirmed_{inc['severity']}" if verdict == "confirmed" else (verdict or "unreviewed")
            bucket = int(inc["start"] // (TIME_BUCKET_MINUTES * 60))
            review_tag.setdefault(inc["tag"], Counter())[key] += 1
            by_bucket.setdefault(bucket, Counter())[key] += 1
            if verdict == "dismissed":
                continue
            by_tag.setdefault(inc["tag"], Counter())[inc["severity"]] += 1
            by_bucket[bucket][inc["severity"]] += 1

    rows.sort(key=lambda r: (-r["violation"], -r["suspicious"], -r["flagged_seconds"], r["name"].lower()))

    tag_rows = sorted(
        ({"tag": t, "violation": c["violation"], "suspicious": c["suspicious"]} for t, c in by_tag.items()),
        key=lambda r: -(r["violation"] + r["suspicious"]),
    )
    if len(tag_rows) > 10:
        other = {"tag": "other", "violation": 0, "suspicious": 0}
        for r in tag_rows[9:]:
            other["violation"] += r["violation"]
            other["suspicious"] += r["suspicious"]
        tag_rows = tag_rows[:9] + [other]

    review_keys = ("confirmed_violation", "confirmed_suspicious", "dismissed", "unreviewed")
    # Every type, not folded into "other": which types are small depends on the view (confirmed only, or all
    # verdicts), so the page sorts and folds them itself.
    review_rows = sorted(({"tag": t, **{k: c[k] for k in review_keys}} for t, c in review_tag.items()),
                         key=lambda r: -sum(r[k] for k in review_keys))

    last_bucket = max(by_bucket) if by_bucket else -1
    longest = max((r.get("duration_seconds", 0) for r in rows), default=0)
    last_bucket = max(last_bucket, int(longest // (TIME_BUCKET_MINUTES * 60)))
    buckets = [
        {
            "start_minute": b * TIME_BUCKET_MINUTES,
            "violation": by_bucket.get(b, Counter())["violation"],
            "suspicious": by_bucket.get(b, Counter())["suspicious"],
            **{k: by_bucket.get(b, Counter())[k] for k in review_keys},
        }
        for b in range(last_bucket + 1)
    ]

    return {
        "exam": {"id": exam["id"], "name": exam["name"]},
        "generated_at": _now(),
        "totals": {**totals, "last_review_at": last_review or None},
        "by_tag": tag_rows,
        "by_tag_review": review_rows,
        "by_time": {"bucket_minutes": TIME_BUCKET_MINUTES, "buckets": buckets},
        "students": rows,
    }


def fmt_hms(seconds: float) -> str:
    seconds = int(seconds or 0)
    return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"


def _csv(header: list[str], rows: Iterable[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def students_csv(class_report: dict[str, Any]) -> str:
    return _csv(
        ["student", "status", "chunks_done", "chunks_total", "chunks_failed", "recorded", "violation_incidents",
         "suspicious_incidents", "flagged_time", "top_types", "confirmed", "dismissed", "unreviewed"],
        (
            [r["name"], r["status"], r["chunks_done"], r["chunks_total"], r["chunks_failed"],
             fmt_hms(r.get("duration_seconds", 0)), r["violation"], r["suspicious"], fmt_hms(r["flagged_seconds"]),
             " ".join(r["top_tags"]), r["confirmed"], r["dismissed"], r["unreviewed"]]
            for r in class_report["students"]
        ),
    )


def _source(inc: dict[str, Any]) -> str:
    if inc.get("source") == "reviewer":
        return "reviewer"
    return "file names" if inc["tag"] == "gap" else "model"


def incidents_csv(student_reports: list[dict[str, Any]]) -> str:
    rows = []
    for rep in student_reports:
        for inc in rep["incidents"]:
            review = inc.get("review") or {}
            rows.append(
                [rep["student"]["name"], inc["id"], inc["severity"], inc["tag"], fmt_hms(inc["start"]),
                 fmt_hms(inc["duration"]), inc["chunk"], fmt_hms(inc["chunk_t"]), inc["explanation"],
                 "; ".join(inc["evidence"]), review.get("verdict") or "unreviewed", review.get("note") or "",
                 _source(inc)]
            )
    return _csv(
        ["student", "incident_id", "severity", "type", "exam_time", "duration", "video_file", "time_in_video",
         "explanation", "evidence", "review", "review_note", "found_by"],
        rows,
    )
