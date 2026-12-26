from examreview.cache import AnalysisCache


def test_get_returns_none_for_missing_key(tmp_path):
    cache = AnalysisCache(tmp_path)
    assert cache.get("does-not-exist") is None


def test_set_then_get_round_trips(tmp_path):
    cache = AnalysisCache(tmp_path)
    cache.set("abc", {"people": 2})
    assert cache.get("abc") == {"people": 2}


def test_key_is_stable_for_same_inputs(tmp_path):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"fake-jpeg-bytes")

    cache = AnalysisCache(tmp_path / "cache")
    key_a = cache.key_for(image, "qwen2.5vl:7b", "v1")
    key_b = cache.key_for(image, "qwen2.5vl:7b", "v1")
    assert key_a == key_b


def test_key_changes_when_model_changes(tmp_path):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"fake-jpeg-bytes")

    cache = AnalysisCache(tmp_path / "cache")
    key_a = cache.key_for(image, "qwen2.5vl:7b", "v1")
    key_b = cache.key_for(image, "llama3.2-vision", "v1")
    assert key_a != key_b


def test_key_changes_when_prompt_version_changes(tmp_path):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"fake-jpeg-bytes")

    cache = AnalysisCache(tmp_path / "cache")
    key_a = cache.key_for(image, "qwen2.5vl:7b", "v1")
    key_b = cache.key_for(image, "qwen2.5vl:7b", "v2")
    assert key_a != key_b
