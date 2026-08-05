"""Unit tests for OpenAICompatibleProvider timeout default + retries."""

from __future__ import annotations

import io
import json
from typing import Any
from urllib.error import HTTPError

import pytest

from migbench_agent.llm.openai import OpenAICompatibleProvider


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _ok_payload() -> dict[str, Any]:
    return {
        "choices": [
            {
                "message": {
                    "content": "ok",
                    "tool_calls": [],
                }
            }
        ]
    }


def test_default_request_timeout_is_300(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MIGBENCH_AGENT_REQUEST_TIMEOUT", raising=False)
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    provider = OpenAICompatibleProvider()
    assert provider.request_timeout == 300.0


def test_ctor_timeout_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    monkeypatch.setenv("MIGBENCH_AGENT_REQUEST_TIMEOUT", "999")
    provider = OpenAICompatibleProvider(request_timeout=42.0)
    assert provider.request_timeout == 42.0


def test_success_on_first_attempt_single_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    calls = {"n": 0}

    def fake_urlopen(req: object, timeout: float = 0) -> _FakeHTTPResponse:
        calls["n"] += 1
        return _FakeHTTPResponse(_ok_payload())

    monkeypatch.setattr(
        "migbench_agent.llm.openai.urllib.request.urlopen", fake_urlopen
    )
    provider = OpenAICompatibleProvider(max_attempts=3)
    result = provider.complete([{"role": "user", "content": "hi"}], tools=[])
    assert result.content == "ok"
    assert calls["n"] == 1


def test_timeout_retries_then_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    monkeypatch.setenv("MIGBENCH_AGENT_REQUEST_MAX_ATTEMPTS", "3")
    calls = {"n": 0}

    def fake_urlopen(req: object, timeout: float = 0) -> _FakeHTTPResponse:
        calls["n"] += 1
        if calls["n"] < 3:
            raise TimeoutError("The read operation timed out")
        return _FakeHTTPResponse(_ok_payload())

    monkeypatch.setattr(
        "migbench_agent.llm.openai.urllib.request.urlopen", fake_urlopen
    )
    # Avoid sleeping in unit tests.
    monkeypatch.setattr("migbench_agent.llm.openai.time.sleep", lambda *_: None)
    provider = OpenAICompatibleProvider()
    result = provider.complete([{"role": "user", "content": "hi"}], tools=[])
    assert result.content == "ok"
    assert calls["n"] == 3


def test_timeout_exhausts_with_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    monkeypatch.setenv("MIGBENCH_AGENT_REQUEST_MAX_ATTEMPTS", "3")
    calls = {"n": 0}

    def fake_urlopen(req: object, timeout: float = 0) -> _FakeHTTPResponse:
        calls["n"] += 1
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(
        "migbench_agent.llm.openai.urllib.request.urlopen", fake_urlopen
    )
    monkeypatch.setattr("migbench_agent.llm.openai.time.sleep", lambda *_: None)
    provider = OpenAICompatibleProvider()
    with pytest.raises(TimeoutError) as excinfo:
        provider.complete([{"role": "user", "content": "hi"}], tools=[])
    msg = str(excinfo.value).lower()
    assert "timeout" in msg
    assert "3" in msg or "attempt" in msg
    assert calls["n"] == 3


def test_remote_disconnected_retries_then_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from http.client import RemoteDisconnected
    from urllib.error import URLError

    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    monkeypatch.setenv("MIGBENCH_AGENT_REQUEST_MAX_ATTEMPTS", "3")
    calls = {"n": 0}

    def fake_urlopen(req: object, timeout: float = 0) -> _FakeHTTPResponse:
        calls["n"] += 1
        if calls["n"] < 3:
            raise URLError(RemoteDisconnected("Remote end closed connection"))
        return _FakeHTTPResponse(_ok_payload())

    monkeypatch.setattr(
        "migbench_agent.llm.openai.urllib.request.urlopen", fake_urlopen
    )
    monkeypatch.setattr("migbench_agent.llm.openai.time.sleep", lambda *_: None)
    provider = OpenAICompatibleProvider()
    result = provider.complete([{"role": "user", "content": "hi"}], tools=[])
    assert result.content == "ok"
    assert calls["n"] == 3


def test_http_5xx_raises_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://example.test/v1")
    calls = {"n": 0}

    def fake_urlopen(req: object, timeout: float = 0) -> _FakeHTTPResponse:
        calls["n"] += 1
        raise HTTPError(
            "http://example.test/v1/chat/completions",
            503,
            "Unavailable",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b"boom"),
        )

    monkeypatch.setattr(
        "migbench_agent.llm.openai.urllib.request.urlopen", fake_urlopen
    )
    provider = OpenAICompatibleProvider(max_attempts=3)
    with pytest.raises(RuntimeError, match="LLM HTTP 503"):
        provider.complete([{"role": "user", "content": "hi"}], tools=[])
    assert calls["n"] == 1
