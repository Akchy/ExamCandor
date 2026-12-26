import threading

import httpx

from examreview import vision as vision_mod
from examreview.cache import AnalysisCache
from examreview.config import AppConfig
from examreview.vision import VisionAnalyzer

A, B = "http://127.0.0.1:11434", "http://127.0.0.1:11435"
OK = '{"windows": [], "description": "ok"}'


def _analyzer(tmp_path, **cfg):
    c = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0, **cfg)
    c.ensure_dirs()
    return VisionAnalyzer(c, AnalysisCache(c.cache_dir))


def _frames(tmp_path, n):
    out = []
    for i in range(n):
        f = tmp_path / f"f{i}.jpg"
        f.write_bytes(f"frame {i}".encode())  # distinct bytes, so nothing comes from the cache
        out.append(f)
    return out


def test_vision_hosts_setting_is_parsed_from_env(monkeypatch):
    monkeypatch.setenv("EXAMREVIEW_VISION_HOSTS", f" {A}, {B} ,")
    assert AppConfig().vision_hosts == [A, B]
    monkeypatch.delenv("EXAMREVIEW_VISION_HOSTS")
    assert AppConfig().vision_hosts == []


def test_without_vision_hosts_everything_goes_to_ollama_host(tmp_path, monkeypatch):
    seen = []

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            seen.append(host)

        def chat(self, **kw):
            return {"message": {"content": OK}}

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    va = _analyzer(tmp_path, ollama_host=A)
    for f in _frames(tmp_path, 3):
        va.analyze_frame(f)
    assert seen == [A, A, A]


def test_concurrent_requests_go_to_the_least_busy_server(tmp_path, monkeypatch):
    seen, release = [], threading.Event()
    started = threading.Semaphore(0)

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            self.host = host

        def chat(self, **kw):
            seen.append(self.host)
            started.release()
            release.wait(5)
            return {"message": {"content": OK}}

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    va = _analyzer(tmp_path, ollama_host=A, vision_hosts=[A, B])
    threads = []
    for f in _frames(tmp_path, 4):
        t = threading.Thread(target=va.analyze_frame, args=(f,))
        t.start()
        started.acquire(timeout=5)  # the request is in flight before the next one starts
        threads.append(t)
    release.set()
    for t in threads:
        t.join(5)
    assert sorted(seen) == [A, A, B, B]


def test_retry_after_connection_failure_uses_the_other_server(tmp_path, monkeypatch):
    seen = []

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            self.host = host

        def chat(self, **kw):
            seen.append(self.host)
            if self.host == A:
                raise httpx.ConnectError("connection refused")
            return {"message": {"content": OK}}

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    va = _analyzer(tmp_path, ollama_host=A, vision_hosts=[A, B])
    for f in _frames(tmp_path, 2):
        assert va.analyze_frame(f)["description"] == "ok"
    assert seen.count(B) == 2 and len(seen) <= 3  # at most one wasted try on the dead server
