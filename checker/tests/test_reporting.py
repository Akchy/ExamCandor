from examreview import reporting


def _frame(chunk, idx, t, offset, cls="normal", tag="normal"):
    return {"chunk": chunk, "chunk_index": idx, "t": t, "exam_t": offset + t,
            "decision": {"classification": cls, "tag": tag, "explanation": f"{tag} at {t}", "evidence": [tag]}}


def test_consecutive_flags_merge_into_one_incident_and_gaps_split():
    frames = [
        _frame("a.mp4", 0, 0, 0),
        _frame("a.mp4", 0, 5, 0, "suspicious", "looking"),
        _frame("a.mp4", 0, 10, 0, "violation", "phone"),
        _frame("a.mp4", 0, 15, 0, "violation", "phone"),
        _frame("a.mp4", 0, 20, 0),
        _frame("a.mp4", 0, 25, 0),
        _frame("a.mp4", 0, 30, 0),
        _frame("a.mp4", 0, 35, 0, "suspicious", "person"),
    ]
    incidents = reporting.build_incidents(frames, interval=5, merge_intervals=2.5)

    assert len(incidents) == 2
    first, second = incidents
    assert first["severity"] == "violation"
    assert first["tag"] == "phone"
    assert first["start"] == 5 and first["end"] == 15 and first["duration"] == 15
    assert first["frame_count"] == 3
    assert second["severity"] == "suspicious" and second["tag"] == "person"


def test_incident_merges_across_chunk_boundary_and_ids_are_stable():
    frames = [_frame("a.mp4", 0, 295, 0, "violation", "phone"), _frame("b.mp4", 1, 0, 300, "violation", "phone")]
    a = reporting.build_incidents(frames, 5, 2.5)
    b = reporting.build_incidents(frames, 5, 2.5)
    assert len(a) == 1
    assert a[0]["chunk"] == "a.mp4"
    assert a[0]["id"] == b[0]["id"]


def _student_report(chunk_results, chunks=("c1.mp4", "c2.mp4")):
    exam = {"id": "e", "name": "E", "params": {"interval": 5}}
    student = {"id": "s1", "name": "Sam", "chunks": list(chunks)}
    return reporting.build_student_report(exam, student, chunk_results, "rh", 2.5)


def test_student_report_offsets_use_real_chunk_durations():
    results = {
        "c1.mp4": {"duration": 290.0, "rules_hash": "rh", "frames": [{"t": 0, "decision": {"classification": "normal"}}]},
        "c2.mp4": {"duration": 300.0, "rules_hash": "old", "frames": [
            {"t": 10, "decision": {"classification": "violation", "tag": "phone"}}]},
    }
    rep = _student_report(results)
    assert rep["chunks"][1]["offset"] == 290.0
    assert rep["incidents"][0]["start"] == 300.0
    assert rep["progress"]["chunks_done"] == 2
    assert rep["progress"]["stale_rules_chunks"] == 1


def test_reviews_exclude_dismissed_from_counts_and_class_report():
    results = {
        "c1.mp4": {"duration": 300.0, "rules_hash": "rh", "frames": [
            {"t": 0, "decision": {"classification": "violation", "tag": "phone"}},
            {"t": 100, "decision": {"classification": "suspicious", "tag": "person"}}]},
        "c2.mp4": {"error": "corrupt"},
    }
    rep = _student_report(results)
    phone = next(i for i in rep["incidents"] if i["tag"] == "phone")
    reviewed = reporting.apply_reviews(rep, {phone["id"]: {"verdict": "dismissed"}})

    s = reviewed["summary"]
    assert s["violation"] == 0 and s["suspicious"] == 1
    assert s["dismissed"] == 1 and s["unreviewed"] == 1
    assert s["status"] == "done" and s["chunks_failed"] == 1

    cls = reporting.build_class_report({"id": "e", "name": "E"}, [reviewed])
    assert cls["totals"]["students_suspicious_only"] == 1
    assert [t["tag"] for t in cls["by_tag"]] == ["person"]
    assert "Sam" in reporting.students_csv(cls)
    assert "dismissed" in reporting.incidents_csv([reviewed])


def test_student_without_recordings():
    rep = reporting.apply_reviews(_student_report({}, chunks=()), {})
    assert rep["summary"]["status"] == "no_recordings"


def test_incident_confidence_ignores_missing_values():
    def confidence(*values):
        frames = [{"chunk": "c.mp4", "chunk_index": 0, "t": i * 5.0, "exam_t": i * 5.0,
                   "decision": {"classification": "violation", "tag": "x", "confidence": v}}
                  for i, v in enumerate(values)]
        (inc,) = reporting.build_incidents(frames, 5, 3)
        return inc["confidence"]
    assert confidence(None, 0.6) == 0.6
    assert confidence(None) is None


def test_class_report_review_breakdown():
    def student(sid, frames):
        exam = {"id": "e", "name": "E", "params": {"interval": 5}}
        rep = reporting.build_student_report(exam, {"id": sid, "name": sid, "chunks": ["c.mp4"]},
                                             {"c.mp4": {"duration": 300.0, "rules_hash": "rh", "frames": frames}}, "rh", 2.5)
        return rep
    flags = [{"t": 0, "decision": {"classification": "violation", "tag": "phone"}},
             {"t": 100, "decision": {"classification": "suspicious", "tag": "person"}}]
    a, b, c = student("a", flags), student("b", flags), student("c", [{"t": 0, "decision": {"classification": "normal"}}])
    ia, ib = {i["tag"]: i["id"] for i in a["incidents"]}, {i["tag"]: i["id"] for i in b["incidents"]}
    a = reporting.apply_reviews(a, {ia["phone"]: {"verdict": "confirmed", "note": "used phone", "updated_at": "2026-12-01T10:00:00"},
                                    ia["person"]: {"verdict": "dismissed", "updated_at": "2026-12-02T10:00:00"}})
    b = reporting.apply_reviews(b, {ib["phone"]: {"verdict": "dismissed", "updated_at": "2026-12-01T09:00:00"}})
    c = reporting.apply_reviews(c, {})

    assert a["summary"]["confirmed_violation"] == 1 and a["summary"]["confirmed_note"] == "used phone"
    assert a["summary"]["last_review_at"] == "2026-12-02T10:00:00"
    cls = reporting.build_class_report({"id": "e", "name": "E"}, [a, b, c])
    t = cls["totals"]
    assert t["students_flagged"] == 2 and t["students_review_done"] == 1 and t.get("students_cleared", 0) == 0
    assert t["students_confirmed_violation"] == 1 and t["students_never_flagged"] == 1
    assert t["confirmed_violation"] == 1 and t["dismissed"] == 2 and t["unreviewed"] == 1
    assert t["last_review_at"] == "2026-12-02T10:00:00"
    rows = {r["tag"]: r for r in cls["by_tag_review"]}
    assert rows["phone"] == {"tag": "phone", "confirmed_violation": 1, "confirmed_suspicious": 0, "dismissed": 1, "unreviewed": 0}
    assert rows["person"]["dismissed"] == 1 and rows["person"]["unreviewed"] == 1
    assert sum(bk["dismissed"] for bk in cls["by_time"]["buckets"]) == 2

    b = reporting.apply_reviews(b, {ib["phone"]: {"verdict": "dismissed"}, ib["person"]: {"verdict": "dismissed"}})
    t = reporting.build_class_report({"id": "e", "name": "E"}, [a, b, c])["totals"]
    assert t["students_cleared"] == 1 and t["students_review_done"] == 2


def test_review_breakdown_keeps_every_type():
    exam = {"id": "e", "name": "E", "params": {"interval": 5}}
    frames = [{"t": j * 30.0, "decision": {"classification": "violation", "tag": f"t{j}"}} for j in range(12)]
    rep = reporting.build_student_report(exam, {"id": "a", "name": "a", "chunks": ["c.mp4"]},
                                         {"c.mp4": {"duration": 400.0, "rules_hash": "rh", "frames": frames}}, "rh", 2.5)
    cls = reporting.build_class_report({"id": "e", "name": "E"}, [reporting.apply_reviews(rep, {})])
    assert len(cls["by_tag_review"]) == 12 and len(cls["by_tag"]) == 10
