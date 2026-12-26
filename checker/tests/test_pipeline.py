from examreview.pipeline import build_report


def test_build_report_counts_classifications_and_sorts_by_time():
    frames = [
        {"frame": "frame_00001.jpg", "timestamp": "00:00:05", "timestamp_seconds": 5},
        {"frame": "frame_00000.jpg", "timestamp": "00:00:00", "timestamp_seconds": 0},
    ]
    vision_results = [
        {"frame": "frame_00000.jpg", "skipped": False, "analysis": {"people": 1}},
        {"frame": "frame_00001.jpg", "skipped": False, "analysis": {"people": 1}},
    ]
    rule_results = [
        {"frame": "frame_00000.jpg", "decision": {"classification": "normal"}},
        {"frame": "frame_00001.jpg", "decision": {"classification": "violation"}},
    ]

    report = build_report("job1", frames, vision_results, rule_results)

    assert report["summary"]["total_frames"] == 2
    assert report["summary"]["violation_count"] == 1
    assert report["summary"]["normal_count"] == 1
    assert [f["frame"] for f in report["frames"]] == ["frame_00000.jpg", "frame_00001.jpg"]
