"""End-to-end batch processing with real (tiny) videos and a fake vision model."""

import json

import cv2
import numpy as np
import pytest

from examreview import exams as exams_mod
from examreview.config import AppConfig
from examreview.exams import ExamRunner, ExamStore
from examreview.rules import RuleEngine
from examreview.vision import VisionAnalyzer


def _write_video(path, seconds, color_at):
    path.parent.mkdir(parents=True, exist_ok=True)
    fps = 5
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (160, 120))
    for i in range(seconds * fps):
        writer.write(np.full((120, 160, 3), color_at(i / fps), dtype=np.uint8))
    writer.release()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "exam"
    # Alice: a "phone" appears (bright frames) from 10s to 20s of her second chunk.
    _write_video(root / "Alice" / "chunk1.mp4", 30, lambda t: 40)
    _write_video(root / "Alice" / "chunk2.mp4", 30, lambda t: 250 if 10 <= t < 20 else 40)
    _write_video(root / "Bob" / "chunk1.mp4", 30, lambda t: 60)
    (root / "Bob" / "chunk2.mp4").write_bytes(b"not a video")
    (root / "Carol").mkdir()

    config = AppConfig(data_dir=tmp_path / "data", rules_path=tmp_path / "rules.txt", workers=2)
    config.rules_path.write_text("No phones.")
    config.ensure_dirs()

    calls = {"vision": 0, "llm": 0}

    def fake_analyze(self, path):
        calls["vision"] += 1
        bright = cv2.imread(str(path)).mean() > 150
        return {"people": 1, "phone": {"visible": bool(bright)}, "screen": {"visible": False}}

    def fake_llm(self, observation, rules_text):
        calls["llm"] += 1
        return {"classification": "normal", "tag": "normal"}

    monkeypatch.setattr(VisionAnalyzer, "analyze_frame", fake_analyze)
    monkeypatch.setattr(RuleEngine, "llm_check", fake_llm)
    store = ExamStore(config)
    exam = store.create("Test exam", str(root), interval=5, width=320, workers=2, rules_text=None)
    return store, config, exam, calls


def test_full_run_builds_incidents_and_tolerates_bad_files(setup):
    store, config, exam, calls = setup
    ExamRunner(store, config, exam.id).run_blocking()

    exam = store.get(exam.id)
    assert exam.status == "completed"
    assert "1 video file(s) could not be processed" in exam.error
    assert not store.lock_path(exam.id).exists()

    reports = {r["student"]["name"]: r for r in store.all_student_reports(exam)}
    alice = reports["Alice"]
    assert alice["summary"]["violation"] == 1
    inc = alice["incidents"][0]
    assert inc["tag"] == "phone" and inc["chunk"] == "chunk2.mp4"
    assert 35 <= inc["start"] <= 45  # 30s first chunk + ~10s into chunk 2
    assert reports["Bob"]["summary"]["chunks_failed"] == 1
    assert reports["Carol"]["summary"]["status"] == "no_recordings"
    # Static scenes are deduplicated: far fewer model calls than sampled frames.
    assert calls["vision"] < store.progress(exam.id)["frames"]
    # Clean frames never reach the rule LLM.
    assert calls["llm"] == 0


def test_resume_only_processes_missing_chunks(setup):
    store, config, exam, calls = setup
    ExamRunner(store, config, exam.id).run_blocking()
    first = calls["vision"]

    alice = exam.student(next(s["id"] for s in exam.students if s["name"] == "Alice"))
    store.chunk_result_path(exam.id, alice["id"], "chunk1.mp4").unlink()
    calls["vision"] = 0
    ExamRunner(store, config, exam.id).run_blocking()

    assert 0 < calls["vision"] < first
    p = store.progress(exam.id)
    assert p["chunks_processed_this_run"] == 2  # Alice chunk1 + Bob's corrupt file retried


def test_reevaluate_uses_stored_observations(setup, monkeypatch):
    store, config, exam, calls = setup
    ExamRunner(store, config, exam.id).run_blocking()
    store.rules_path(exam.id).write_text("No phones. Also no bright lights.")
    calls["vision"] = 0
    ExamRunner(store, config, exam.id, mode="reevaluate").run_blocking()
    assert calls["vision"] == 0
    reports = store.all_student_reports(store.get(exam.id))
    assert all(r["progress"]["stale_rules_chunks"] == 0 for r in reports)


def test_interrupted_run_is_marked_paused(setup):
    store, config, exam, _ = setup
    store.update(exam.id, status="running")
    store.lock_path(exam.id).write_text("999999")  # a pid that is not alive
    assert store.get(exam.id).status == "paused"


def test_lock_prevents_double_processing(setup):
    store, config, exam, _ = setup
    store.acquire_lock(exam.id)
    with pytest.raises(Exception, match="already being processed"):
        ExamRunner(store, config, exam.id).run_blocking()
    store.release_lock(exam.id)


def test_stopped_file_resumes_from_the_next_frame(tmp_path, monkeypatch):
    """Stop part-way through a file; the restart only sends the remaining frames to the model."""
    from examreview.cache import AnalysisCache
    from examreview.errors import ProcessingCancelled
    from examreview.pipeline import process_chunk

    video = tmp_path / "v.mp4"
    _write_video(video, 30, lambda t: 20 + int(t // 5) * 35)  # a new scene every 5 s: nothing is skipped
    config = AppConfig(data_dir=tmp_path / "data", rules_path=tmp_path / "rules.txt")
    config.ensure_dirs()
    seen = []
    monkeypatch.setattr(VisionAnalyzer, "analyze_frame", lambda self, path: seen.append(path) or {"description": "x"})
    analyzer, engine = VisionAnalyzer(config, AnalysisCache(config.cache_dir)), RuleEngine(config)
    ckpt, params = tmp_path / "c.partial.json", {"model": "m", "prompt_version": "p", "interval": 5, "width": 320}

    def run(stop_after=None):
        return process_chunk(video, tmp_path / "work", 5, 320, analyzer, engine, "rules",
                             should_stop=lambda: stop_after is not None and len(seen) >= stop_after,
                             checkpoint_path=ckpt, checkpoint_params=params)

    with pytest.raises(ProcessingCancelled):
        run(stop_after=3)
    assert len(seen) == 3 and len(json.loads(ckpt.read_text())["frames"]) == 3

    result = run()
    assert len(seen) == 6                       # only frames 4-6 were analysed after the restart
    assert result["resumed_frames"] == 3 and result["vision_calls"] == 3
    assert [f["t"] for f in result["frames"]] == [0, 5, 10, 15, 20, 25]

    # A checkpoint from a different model/prompt is ignored, so the file starts over.
    seen.clear()
    params = {**params, "model": "other"}
    assert run()["resumed_frames"] == 0 and len(seen) == 6


def test_finished_run_leaves_no_checkpoints(setup):
    store, config, exam, calls = setup
    ExamRunner(store, config, exam.id).run_blocking()
    assert not list(store.exam_dir(exam.id).rglob("*.partial.json"))


def test_resume_retries_frames_whose_answer_was_broken(tmp_path, monkeypatch):
    """A frame saved with an error mark is analysed again on resume, not reused."""
    from examreview.cache import AnalysisCache
    from examreview.errors import ProcessingCancelled
    from examreview.pipeline import process_chunk

    video = tmp_path / "v.mp4"
    _write_video(video, 15, lambda t: 20 + int(t // 5) * 35)
    config = AppConfig(data_dir=tmp_path / "data", rules_path=tmp_path / "rules.txt")
    config.ensure_dirs()
    seen = []

    def fake(self, path):
        seen.append(path)
        return {"description": "x", "error": "malformed_model_response"} if len(seen) == 2 else {"description": "x"}

    monkeypatch.setattr(VisionAnalyzer, "analyze_frame", fake)
    analyzer, engine = VisionAnalyzer(config, AnalysisCache(config.cache_dir)), RuleEngine(config)
    ckpt, params = tmp_path / "c.partial.json", {"model": "m", "prompt_version": "p", "interval": 5, "width": 320}

    def run(stop_after=None):
        return process_chunk(video, tmp_path / "work", 5, 320, analyzer, engine, "rules",
                             should_stop=lambda: stop_after is not None and len(seen) >= stop_after,
                             checkpoint_path=ckpt, checkpoint_params=params)

    with pytest.raises(ProcessingCancelled):
        run(stop_after=2)                       # frame 2 was saved with an error mark
    result = run()
    assert result["resumed_frames"] == 1        # only the good frame is reused
    assert len(seen) == 4                       # frame 2 again, then frame 3
    assert not any(f["analysis"].get("error") for f in result["frames"])


def test_disk_bytes_and_delete(tmp_path):
    config = AppConfig(data_dir=tmp_path / "data")
    store = ExamStore(config)
    root = tmp_path / "rec"
    _write_video(root / "Bob" / "c1.mp4", 2, lambda t: 40)
    exam = store.create("Test", str(root), 5, 320, 1, "No phones.")
    assert store.disk_bytes(exam.id) > 0
    store.delete(exam.id)
    assert store.get(exam.id) is None
    assert (root / "Bob" / "c1.mp4").exists()  # recordings are never touched
