import json

import httpx
import ollama
import pytest

from examreview import engine

SCHEMA = {"type": "object"}


def _client(reply):
    seen = []

    def handle(request):
        seen.append((str(request.url), json.loads(request.content)))
        return reply
    return engine.VllmClient("http://gpu:8000", 5, httpx.MockTransport(handle)), seen


def _ok(text="{}"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def test_vllm_gets_the_picture_schema_and_limits(tmp_path):
    img = tmp_path / "f.jpg"
    img.write_bytes(b"jpeg")
    client, seen = _client(_ok('{"a": 1}'))
    answer = client.chat(model="m", keep_alive="30m", format=SCHEMA, options={"num_predict": 9, "temperature": 0, "num_ctx": 1},
                         messages=[{"role": "user", "content": "look", "images": [str(img)]}])
    url, body = seen[0]
    assert answer["message"]["content"] == '{"a": 1}'
    assert url == "http://gpu:8000/v1/chat/completions"
    assert body["max_tokens"] == 9 and body["temperature"] == 0
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    picture, text = body["messages"][0]["content"]
    assert picture["image_url"]["url"] == "data:image/jpeg;base64,anBlZw==" and text["text"] == "look"


def test_vllm_text_only_and_server_errors():
    client, seen = _client(_ok())
    client.chat(model="m", messages=[{"role": "user", "content": "judge"}], format=SCHEMA, options={"num_predict": 1})
    assert seen[0][1]["messages"][0]["content"] == [{"type": "text", "text": "judge"}]
    client, _ = _client(httpx.Response(500, text="boom"))
    with pytest.raises(ollama.ResponseError):  # what the callers already handle
        client.chat(model="m", messages=[{"role": "user", "content": "x"}], format=SCHEMA, options={"num_predict": 1})


def test_engine_is_chosen_by_the_environment(monkeypatch):
    monkeypatch.delenv("EXAMREVIEW_ENGINE", raising=False)
    assert isinstance(engine.client("http://h:1", 5), ollama.Client)
    monkeypatch.setenv("EXAMREVIEW_ENGINE", "vllm")
    assert isinstance(engine.client("http://h:1", 5), engine.VllmClient)
