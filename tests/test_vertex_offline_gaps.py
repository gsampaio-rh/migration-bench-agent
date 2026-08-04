"""Gap offline smoke for Vertex Claude (no live Vertex/ADC network)."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from migbench_agent.policy.context import build_initial_messages
from migbench_agent.llm import build_provider
from migbench_agent.llm.vertex_claude import (
    ANTHROPIC_VERTEX_VERSION,
    VertexClaudeProvider,
    anthropic_response_to_provider_result,
    build_vertex_request_body,
    vertex_raw_predict_url,
)
from migbench_agent.tools import TOOL_SCHEMAS

REPO_ROOT = Path(__file__).resolve().parents[1]

VERTEX_ENV = {
    "MIGBENCH_VERTEX_PROJECT": "demo-project",
    "MIGBENCH_VERTEX_REGION": "us-east5",
    "MIGBENCH_VERTEX_MODEL": "claude-sonnet-4-5@20250929",
    "MIGBENCH_VERTEX_AUTH": "adc",
}


@pytest.fixture
def vertex_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("MIGBENCH_VERTEX_"):
            monkeypatch.delenv(key, raising=False)
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://example.invalid/rawPredict",
        code=code,
        msg="error",
        hdrs=None,
        fp=_BytesFP(body),
    )


class _BytesFP:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False

    def read(self, *_args: object) -> bytes:
        return self._data

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize("status", [401, 500])
def test_complete_httperror_raises_with_status(
    vertex_env: None, status: int
) -> None:
    def boom(req: Any, timeout: float = 0) -> Any:
        raise _http_error(status, b'{"error":"nope"}')

    provider = VertexClaudeProvider(
        token_provider=lambda: "tok",
        urlopen=boom,
    )
    with pytest.raises(RuntimeError, match=rf"HTTP {status}"):
        provider.complete([{"role": "user", "content": "hi"}], TOOL_SCHEMAS)


@pytest.mark.parametrize("token", ["", "   "])
def test_empty_adc_token_never_calls_urlopen(
    vertex_env: None, token: str
) -> None:
    called = {"urlopen": False}

    def boom(req: Any, timeout: float = 0) -> Any:
        called["urlopen"] = True
        raise AssertionError("urlopen must not be called")

    provider = VertexClaudeProvider(
        token_provider=lambda: token,
        urlopen=boom,
    )
    with pytest.raises(RuntimeError, match="empty access token"):
        provider.complete([{"role": "user", "content": "hi"}], [])
    assert called["urlopen"] is False


def test_us_eu_rep_hosts_and_at_model_in_path() -> None:
    model = "claude-sonnet-4-5@20250929"
    us_url = vertex_raw_predict_url(project="p", region="us", model=model)
    eu_url = vertex_raw_predict_url(project="p", region="eu", model=model)
    assert "aiplatform.us.rep.googleapis.com" in us_url
    assert "aiplatform.eu.rep.googleapis.com" in eu_url
    assert f"/models/{model}:rawPredict" in us_url
    assert f"/models/{model}:rawPredict" in eu_url
    assert "@" in us_url


def test_text_only_response_mapping() -> None:
    payload = {
        "content": [{"type": "text", "text": "all done"}],
        "usage": {"input_tokens": 40, "output_tokens": 7},
    }
    result = anthropic_response_to_provider_result(payload, model="claude-x")
    assert result.content == "all done"
    assert result.tool_calls == []
    assert result.raw is not None
    assert result.raw["usage"]["prompt_tokens"] == 40
    assert result.raw["usage"]["completion_tokens"] == 7


def test_build_initial_messages_request_body_smoke() -> None:
    messages = build_initial_messages(
        handover={"constraints": []},
        task_state={"tasks": []},
    )
    body = build_vertex_request_body(
        messages, TOOL_SCHEMAS, max_tokens=1024, temperature=0.0
    )
    assert body["anthropic_version"] == ANTHROPIC_VERTEX_VERSION
    assert body["messages"]
    assert body["system"]


def test_batch_script_vertex_env_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("MIGBENCH_VERTEX_") or key in {
            "MIGBENCH_AGENT_PROVIDER",
            "MIGBENCH_AGENT_BASE_URL",
        }:
            monkeypatch.delenv(key, raising=False)
    env = os.environ.copy()
    env["MIGBENCH_AGENT_PROVIDER"] = "vertex_claude"
    for key in list(env):
        if key.startswith("MIGBENCH_VERTEX_"):
            del env[key]
    script = REPO_ROOT / "scripts" / "run-agent-batch.sh"
    proc = subprocess.run(
        ["bash", str(script), str(tmp_path)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "MIGBENCH_VERTEX_PROJECT" in (proc.stderr or "")


def test_httperror_empty_and_non_utf8_body(vertex_env: None) -> None:
    def empty_body(req: Any, timeout: float = 0) -> Any:
        raise _http_error(503, b"")

    provider = VertexClaudeProvider(
        token_provider=lambda: "tok",
        urlopen=empty_body,
    )
    with pytest.raises(RuntimeError, match="HTTP 503"):
        provider.complete([{"role": "user", "content": "hi"}], [])

    def bad_utf8(req: Any, timeout: float = 0) -> Any:
        raise _http_error(502, b"\xff\xfe not utf8")

    provider2 = VertexClaudeProvider(
        token_provider=lambda: "tok",
        urlopen=bad_utf8,
    )
    with pytest.raises(RuntimeError, match="HTTP 502"):
        provider2.complete([{"role": "user", "content": "hi"}], [])


def test_whitespace_api_key_rejected_at_construct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("MIGBENCH_VERTEX_AUTH", "api_key")
    monkeypatch.setenv("MIGBENCH_VERTEX_API_KEY", "   ")
    with pytest.raises(ValueError, match="MIGBENCH_VERTEX_API_KEY"):
        build_provider("vertex_claude")


def test_tools_empty_omits_tools_key_and_complete_ok(vertex_env: None) -> None:
    body = build_vertex_request_body(
        [{"role": "user", "content": "hi"}],
        [],
        max_tokens=128,
        temperature=0.0,
    )
    assert "tools" not in body

    def fake_urlopen(req: Any, timeout: float = 0) -> _FakeHTTPResponse:
        sent = json.loads(req.data.decode("utf-8"))
        assert "tools" not in sent
        return _FakeHTTPResponse(
            {
                "content": [{"type": "text", "text": "ok"}],
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        )

    provider = VertexClaudeProvider(
        token_provider=lambda: "tok",
        urlopen=fake_urlopen,
    )
    result = provider.complete([{"role": "user", "content": "hi"}], [])
    assert result.content == "ok"
    assert result.tool_calls == []
