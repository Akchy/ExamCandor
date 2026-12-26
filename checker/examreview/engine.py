"""Where model calls go: Ollama (default), or vLLM with EXAMREVIEW_ENGINE=vllm, for many requests at once.

VllmClient takes the same chat() arguments as ollama.Client and answers in the same shape, so the
callers do not change. vLLM's context size is set when it starts, so num_ctx and keep_alive are ignored.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

import httpx
import ollama


def is_vllm() -> bool:
    return os.environ.get("EXAMREVIEW_ENGINE", "ollama") == "vllm"


def client(host: str | None, timeout: float):
    return VllmClient(host, timeout) if is_vllm() else ollama.Client(host=host, timeout=timeout)


class VllmClient:
    def __init__(self, host: str | None, timeout: float, transport: httpx.BaseTransport | None = None):
        self._url = f"{host or 'http://127.0.0.1:8000'}/v1/chat/completions"
        self._timeout, self._transport = timeout, transport

    def chat(self, *, model, messages, format, options, think=False, keep_alive=None) -> dict:
        body = {
            "model": model,
            "messages": [{"role": m["role"], "content": [*map(_picture, m.get("images", [])),
                                                         {"type": "text", "text": m["content"]}]} for m in messages],
            "temperature": options.get("temperature", 0),
            "max_tokens": options["num_predict"],
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": format}},
            "chat_template_kwargs": {"enable_thinking": bool(think)},
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as http:
            response = http.post(self._url, json=body)
        if response.is_error:
            raise ollama.ResponseError(response.text[:300], response.status_code)
        return {"message": {"content": response.json()["choices"][0]["message"]["content"] or ""}}


def _picture(path: str) -> dict:
    data = base64.b64encode(Path(path).read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}
