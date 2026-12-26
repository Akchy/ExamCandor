from examreview import reporting
from examreview.gaps import find_gaps, parse_clip_name

P = "S_._1@x.edu_desk_screen_clip_"


def test_parse_clip_name():
    assert parse_clip_name(P + "05_00_20_10_-_00_25_10.mp4") == {"index": 5, "start": 1210.0, "end": 1510.0}
    assert parse_clip_name("sub/" + P + "30_02_14_04_-_02_14_07.mp4")["end"] == 2 * 3600 + 14 * 60 + 7
    assert parse_clip_name("chunk_001.mp4") is None


def test_gaps_between_files_late_start_and_missing_clips():
    chunks = [
        P + "01_00_06_07_-_00_10_00.mp4",   # starts 6:07 late
        P + "02_00_10_01_-_00_15_00.mp4",   # 1 s boundary: ignored
        P + "04_00_17_52_-_00_20_00.mp4",   # clip 3 missing, 2:52 hole
        P + "05_00_20_40_-_00_25_00.mp4",   # 40 s hole, no clip missing
    ]
    gaps = find_gaps(chunks, 10)
    assert [(g["start"], g["end"], g["missing_clips"]) for g in gaps] == [
        (0.0, 367.0, []), (900.0, 1072.0, [3]), (1200.0, 1240.0, [])]
    assert find_gaps(["a.mp4", "b.mp4"], 10) == []  # names without times: no gap detection


def test_student_report_uses_file_times_and_adds_gap_incidents():
    chunks = [P + "01_00_00_10_-_00_05_10.mp4", P + "03_00_10_10_-_00_15_10.mp4"]
    flag = {"classification": "violation", "tag": "discord", "explanation": "x", "evidence": ["x"]}
    results = {
        chunks[0]: {"duration": 300, "frames": [{"t": 295, "decision": flag}], "rules_hash": "rh"},
        chunks[1]: {"duration": 300, "frames": [{"t": 0, "decision": flag}], "rules_hash": "rh"},
    }
    exam = {"id": "e", "name": "E", "params": {"interval": 5}}
    rep = reporting.build_student_report(exam, {"id": "s", "name": "S", "chunks": chunks}, results, "rh", 2.5, 10)
    assert [c["offset"] for c in rep["chunks"]] == [10.0, 610.0]
    kinds = [(i["tag"], i["start"]) for i in rep["incidents"]]
    # the two discord frames sit on either side of a 5-minute hole, so they are not merged
    assert kinds == [("discord", 305.0), ("gap", 310.0), ("discord", 610.0)]
    gap = rep["incidents"][1]
    assert gap["severity"] == "suspicious" and "Clip 2 is not in the folder" in gap["explanation"]
    assert [f["chunk_index"] for f in gap["key_frames"]] == [0, 1]
    assert rep["progress"]["gap_seconds"] == 300.0
    summary = reporting.apply_reviews(rep, {gap["id"]: {"verdict": "dismissed"}})["summary"]
    assert summary["suspicious"] == 0 and summary["violation"] == 2


def test_gap_ids_differ_between_students_with_identical_gap_times():
    def report(student):
        chunks = [f"{student}_._1@x_desk_screen_clip_01_00_00_10_-_00_05_10.mp4",
                  f"{student}_._1@x_desk_screen_clip_03_00_10_10_-_00_15_10.mp4"]
        exam = {"id": "e", "name": "E", "params": {"interval": 5}}
        return reporting.build_student_report(exam, {"id": student, "name": student, "chunks": chunks}, {}, "rh", 2.5, 10)
    a, b = report("ALICE"), report("BOB")
    assert a["incidents"][0]["id"] != b["incidents"][0]["id"]
