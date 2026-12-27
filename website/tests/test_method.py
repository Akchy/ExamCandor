"""The real method on a made-up video, against a stand-in for the AI model's server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import pytest

from examcandor import importer, method
from test_access import new_exam
from test_recordings import allow, at_once, copy_in, rows  # noqa: F401


@pytest.fixture
def server(monkeypatch):
    """Sees ChatGPT in a window; judges what is left as suspicious."""
    class Answers(BaseHTTPRequestHandler):
        title, asked, broken = "ChatGPT", [], False

        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fields = body["response_format"]["json_schema"]["schema"]["properties"]
            none = {"visible": False, "name": "", "evidence": ""}
            answer = {"windows": [{"app": "Firefox", "title": Answers.title}], "browser_tabs": [], "urls": [],
                      "communication_app": none, "ai_tool": {"visible": True, "name": "Something", "evidence": "seen"},
                      "online_doc_sharing": none, "google_ai_overview": False, "description": "d"} if "windows" in fields else \
                {"what_is_open": "", "prohibited_tool_open": False, "classification": "suspicious", "rule": "r",
                 "evidence": ["e"], "explanation": "x", "confidence": 0.5, "tag": "ai"}
            Answers.asked.append("look" if "windows" in fields else "judge")
            out = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}]}).encode()
            self.send_response(500 if Answers.broken else 200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    s = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_address[1]}"
    monkeypatch.setattr(method, "HOSTS", url)
    monkeypatch.setenv("EXAMREVIEW_VISION_HOSTS", url)
    monkeypatch.setenv("EXAMREVIEW_RETRY_BACKOFF", "0")
    Answers.asked = []
    yield Answers
    s.shutdown()


@pytest.fixture
def video(tmp_path):
    out = cv2.VideoWriter(str(tmp_path / "v.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 2, (320, 240))
    for i in range(40):  # 20 seconds; the picture changes completely halfway
        out.write(np.full((240, 320, 3), 20 if i < 20 else 220, np.uint8))
    out.release()
    return tmp_path / "v.mp4"


def test_a_name_on_the_list_is_a_violation_and_otherwise_the_model_judges(server, video, tmp_path):
    m = method.Method()
    assert m.ready()
    found = m.check(video, tmp_path / "work", "No AI.", "chatgpt: chatgpt", 5, lambda: False, 1)
    assert round(found["duration"]) == 20 and [x["t"] for x in found["moments"]] == [0, 5, 10, 15]
    assert {(x["severity"], x["tag"]) for x in found["moments"]} == {("violation", "chatgpt")}
    assert server.asked == ["look", "look"]
    found = m.check(video, tmp_path / "work", "No AI.", "", 5, lambda: False, 1)  # the name is off the list
    assert {(x["severity"], x["tag"]) for x in found["moments"]} == {("suspicious", "ai")}
    assert server.asked.count("look") == 2 and "judge" in server.asked  # what was seen is kept; only the judging is new
    found = m.check(video, tmp_path / "other", "No AI.", "chatgpt: chatgpt", 10, lambda: False, 1)
    assert [x["t"] for x in found["moments"]] == [0, 10]  # one picture every 10 seconds
    assert not list((tmp_path / "work").rglob("*.jpg"))


def test_stopping_bad_videos_and_no_model(server, video, tmp_path, monkeypatch):
    m = method.Method()
    with pytest.raises(method.Stopped):
        m.check(video, tmp_path / "w", "r", "", 5, lambda: True, 1)
    (tmp_path / "bad.mp4").write_text("not a video")
    with pytest.raises(method.BadVideo):
        m.check(tmp_path / "bad.mp4", tmp_path / "w", "r", "", 5, lambda: False, 1)
    server.broken = True
    with pytest.raises(method.NoModel):
        m.check(video, tmp_path / "w2", "r", "", 5, lambda: False, 1)
    monkeypatch.setattr(method, "HOSTS", "http://127.0.0.1:9")
    assert not m.ready()


def test_importing_a_full_run(person, data, pool, tmp_path):
    prof = person("prof", "professor")
    copy_in(data, students=("Ann One", "Bob Two"))
    allow(prof)
    exam = new_exam(prof)
    prof.post(f"{exam}/recordings", data={"folder": "December"})
    run = tmp_path / "run/exams/x"
    (run / "students/ann-1/chunks").mkdir(parents=True)
    (run / "exam.json").write_text(json.dumps({"students": [{"id": "ann-1", "name": "Ann One"}]}))
    (run / "rules.txt").write_text((method.CHECKER / "rules.txt").read_text())
    flagged = {"classification": "violation", "tag": "email", "rule": "r", "explanation": "x", "evidence": []}
    for name, extra in (("Ann One part2.mp4", {}), ("Ann One part10.mp4", {"error": "broken"}), ("other.mp4", {})):
        (run / f"students/ann-1/chunks/{name}.json").write_text(json.dumps({
            "chunk": name, "duration": 300.0, "processed_at": "2026-12-16T05:00:00+00:00",
            "frames": [{"t": 5, "decision": flagged}, {"t": 10, "decision": {"classification": "normal"}}, {"t": 15, "decision": {}}], **extra}))
    (run / "students/ann-1/chunks/half.partial.json").write_text('{"params": {}, "frames": []}')
    first = importer.import_run(pool, exam.split("/")[-1], tmp_path / "run")
    assert first == {"videos": 4, "imported": 1, "already_there": 0, "not_in_this_exam": 1, "failed_in_the_run": 1, "same_rules": True}
    assert importer.import_run(pool, exam.split("/")[-1], tmp_path / "run")["already_there"] == 1
    assert len(rows(pool, "SELECT 1 FROM moments")) == 1
    text = prof.get(f"{exam}/setup").text
    assert "1 of 4 videos checked" in text and "new rules" not in text and "Carry on checking" in text
