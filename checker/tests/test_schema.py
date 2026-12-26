"""Both model calls must give the model a fixed JSON schema, not just "some JSON".

On the 88 test videos of exam fa9f8e8f856a, 156 of 3,927 vision answers were broken JSON and became
"unreadable" flags. A schema makes Ollama return only answers of the right shape.
"""
from examreview import rules as rules_mod
from examreview import vision as vision_mod
from examreview.cache import AnalysisCache
from examreview.config import AppConfig
from examreview.rules import RuleEngine
from examreview.vision import VisionAnalyzer


def _cfg(tmp_path):
    c = AppConfig(data_dir=tmp_path, rules_path=tmp_path / "r.txt", retry_backoff_seconds=0)
    c.ensure_dirs()
    return c


def test_vision_call_sends_a_schema(tmp_path, monkeypatch):
    seen = {}

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            pass

        def chat(self, **kw):
            seen.update(kw)
            return {"message": {"content": '{"windows": [], "description": "ok"}'}}

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    img = tmp_path / "f.jpg"
    img.write_bytes(b"frame")
    VisionAnalyzer(_cfg(tmp_path), AnalysisCache(_cfg(tmp_path).cache_dir)).analyze_frame(img)
    schema = seen["format"]
    assert isinstance(schema, dict) and schema["type"] == "object"
    assert set(schema["required"]) == set(vision_mod.DEFAULT_OBSERVATION)
    assert seen["options"]["temperature"] == 0


def test_rule_call_sends_a_schema(tmp_path, monkeypatch):
    seen = {}

    class FakeClient:
        def __init__(self, host=None, **kw):
            pass

        def chat(self, **kw):
            seen.update(kw)
            return {"message": {"content": '{"classification": "suspicious", "tag": "ai"}'}}

    monkeypatch.setattr(rules_mod.ollama, "Client", FakeClient)
    RuleEngine(_cfg(tmp_path)).llm_check({"windows": [], "description": "x"}, "rules")
    schema = seen["format"]
    assert isinstance(schema, dict) and schema["type"] == "object"
    assert schema["properties"]["classification"]["enum"] == ["normal", "suspicious", "violation"]
    assert seen["options"]["temperature"] == 0


def test_vision_think_and_context_are_sent_only_when_set(tmp_path, monkeypatch):
    # A thinking model such as qwen3.6:27b must be told not to think; the 7B model rejects the option.
    seen = []

    class FakeClient:
        def __init__(self, host=None, timeout=None):
            pass

        def chat(self, **kw):
            seen.append(kw)
            return {"message": {"content": '{"windows": [], "description": "ok"}'}}

    monkeypatch.setattr(vision_mod.ollama, "Client", FakeClient)
    img = tmp_path / "f.jpg"
    img.write_bytes(b"frame")
    VisionAnalyzer(_cfg(tmp_path), AnalysisCache(_cfg(tmp_path).cache_dir)).analyze_frame(img)
    assert "think" not in seen[-1] and "num_ctx" not in seen[-1]["options"]

    monkeypatch.setenv("EXAMREVIEW_VISION_THINK", "false")
    monkeypatch.setenv("EXAMREVIEW_VISION_NUM_CTX", "8192")
    img.write_bytes(b"another frame")
    VisionAnalyzer(_cfg(tmp_path), AnalysisCache(_cfg(tmp_path).cache_dir)).analyze_frame(img)
    assert seen[-1]["think"] is False and seen[-1]["options"]["num_ctx"] == 8192
