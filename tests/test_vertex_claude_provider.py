"""Offline tests for Vertex Claude provider (no live Vertex/ADC network)."""

from __future__ import annotations

import json
import os
from typing import Any
from unittest.mock import patch

import pytest

from migbench_agent.providers import build_provider
from migbench_agent.tools import TOOL_SCHEMAS
from migbench_agent.vertex_claude import (
    ANTHROPIC_VERTEX_VERSION,
    VertexClaudeProvider,
    anthropic_response_to_provider_result,
    build_vertex_request_body,
    openai_messages_to_anthropic,
    openai_tools_to_anthropic,
    vertex_raw_predict_url,
)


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
    monkeypatch.delenv("MIGBENCH_AGENT_BASE_URL", raising=False)
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)


def test_build_provider_vertex_claude_without_base_url(vertex_env: None) -> None:
    provider = build_provider("vertex_claude")
    assert isinstance(provider, VertexClaudeProvider)
    assert provider.model == VERTEX_ENV["MIGBENCH_VERTEX_MODEL"]
    assert "us-east5" in provider.endpoint
    assert "demo-project" in provider.endpoint


def test_build_provider_vertex_alias(vertex_env: None) -> None:
    assert isinstance(build_provider("vertex"), VertexClaudeProvider)


def test_cli_help_lists_vertex_claude() -> None:
    from migbench_agent.cli import main
    import sys
    from io import StringIO

    buf = StringIO()
    with patch.object(sys, "stdout", buf):
        with pytest.raises(SystemExit) as exc:
            main(["--help"])
    assert exc.value.code == 0
    assert "vertex_claude" in buf.getvalue()


def test_fake_and_openai_still_work(monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_provider("fake").script == "repair"
    assert build_provider("fake:noop_yield").script == "noop_yield"
    monkeypatch.delenv("MIGBENCH_AGENT_BASE_URL", raising=False)
    with pytest.raises(ValueError, match="MIGBENCH_AGENT_BASE_URL"):
        build_provider("openai_compatible")
    monkeypatch.setenv("MIGBENCH_AGENT_BASE_URL", "http://127.0.0.1:9")
    assert build_provider("openai_compatible").base_url.endswith("127.0.0.1:9")


def test_unknown_provider_raises() -> None:
    with pytest.raises(ValueError, match="unknown provider"):
        build_provider("not_a_provider")


@pytest.mark.parametrize(
    "bad",
    [
        {"MIGBENCH_VERTEX_PROJECT": ""},
        {"MIGBENCH_VERTEX_REGION": "   "},
        {"MIGBENCH_VERTEX_MODEL": None},
        {"MIGBENCH_VERTEX_AUTH": ""},
    ],
)
def test_missing_vertex_env_raises(
    monkeypatch: pytest.MonkeyPatch, bad: dict[str, str | None]
) -> None:
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)
    for key, value in bad.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match="MIGBENCH_VERTEX_"):
        build_provider("vertex_claude")


def test_invalid_auth_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("MIGBENCH_VERTEX_AUTH", "oauth_magic")
    with pytest.raises(ValueError, match="MIGBENCH_VERTEX_AUTH"):
        build_provider("vertex_claude")


def test_api_key_auth_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("MIGBENCH_VERTEX_AUTH", "api_key")
    monkeypatch.delenv("MIGBENCH_VERTEX_API_KEY", raising=False)
    with pytest.raises(ValueError, match="MIGBENCH_VERTEX_API_KEY"):
        build_provider("vertex_claude")


def test_adc_construct_without_api_key(vertex_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MIGBENCH_VERTEX_API_KEY", raising=False)
    provider = build_provider("vertex_claude")
    assert provider.auth == "adc"
    assert provider.api_key is None


def test_openai_tools_to_anthropic_shape() -> None:
    tools = openai_tools_to_anthropic(TOOL_SCHEMAS)
    assert tools
    names = {t["name"] for t in tools}
    assert "edit_file" in names
    assert "shell" in names
    sample = next(t for t in tools if t["name"] == "edit_file")
    assert "input_schema" in sample
    assert "parameters" not in sample


def test_multi_tool_call_message_conversion() -> None:
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "go"},
        {
            "role": "assistant",
            "content": "working",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": json.dumps({"path": "pom.xml"}),
                    },
                },
                {
                    "id": "c2",
                    "type": "function",
                    "function": {
                        "name": "shell",
                        "arguments": json.dumps({"command": "ls"}),
                    },
                },
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "c1",
            "name": "read_file",
            "content": '{"ok": true}',
        },
        {
            "role": "tool",
            "tool_call_id": "c2",
            "name": "shell",
            "content": '{"ok": true, "exit": 0}',
        },
    ]
    system, anth = openai_messages_to_anthropic(messages)
    assert system == "sys"
    body = build_vertex_request_body(
        messages, TOOL_SCHEMAS, max_tokens=1024, temperature=0.0
    )
    assert body["anthropic_version"] == ANTHROPIC_VERTEX_VERSION
    assert "model" not in body
    assert isinstance(body["tools"], list)
    assistant = next(m for m in anth if m["role"] == "assistant")
    tool_uses = [b for b in assistant["content"] if b["type"] == "tool_use"]
    assert len(tool_uses) == 2
    assert {b["id"] for b in tool_uses} == {"c1", "c2"}
    user_tool = [m for m in anth if m["role"] == "user"][-1]
    results = user_tool["content"]
    assert isinstance(results, list)
    assert {b["tool_use_id"] for b in results} == {"c1", "c2"}
    assert all(b["type"] == "tool_result" for b in results)


def test_response_mapping_and_usage_normalization() -> None:
    payload = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-4-5@20250929",
        "content": [
            {"type": "text", "text": "I'll edit"},
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "edit_file",
                "input": {
                    "path": "pom.xml",
                    "old_string": "2.1.3.RELEASE",
                    "new_string": "3.2.0",
                },
            },
        ],
        "usage": {"input_tokens": 111, "output_tokens": 22},
    }
    result = anthropic_response_to_provider_result(
        payload, model="claude-sonnet-4-5@20250929"
    )
    assert result.content == "I'll edit"
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].id == "toolu_1"
    assert result.tool_calls[0].name == "edit_file"
    assert result.tool_calls[0].arguments["path"] == "pom.xml"
    assert result.raw is not None
    assert result.raw["usage"]["prompt_tokens"] == 111
    assert result.raw["usage"]["completion_tokens"] == 22


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_complete_mocked_http_no_empty_bearer(vertex_env: None) -> None:
    captured: dict[str, Any] = {}

    def fake_urlopen(req: Any, timeout: float = 0) -> _FakeHTTPResponse:
        captured["url"] = req.full_url
        captured["headers"] = dict(req.headers)
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "inspect_pom",
                        "input": {},
                    }
                ],
                "usage": {"input_tokens": 9, "output_tokens": 3},
            }
        )

    provider = VertexClaudeProvider(
        token_provider=lambda: "test-adc-token",
        urlopen=fake_urlopen,
    )
    result = provider.complete(
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
        ],
        TOOL_SCHEMAS,
    )
    assert captured["body"]["anthropic_version"] == ANTHROPIC_VERTEX_VERSION
    assert "tools" in captured["body"]
    auth = captured["headers"].get("Authorization") or captured["headers"].get(
        "authorization"
    )
    assert auth == "Bearer test-adc-token"
    assert result.tool_calls[0].name == "inspect_pom"
    assert result.raw is not None
    assert result.raw["usage"]["prompt_tokens"] == 9


def test_api_key_auth_header(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in VERTEX_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("MIGBENCH_VERTEX_AUTH", "api_key")
    monkeypatch.setenv("MIGBENCH_VERTEX_API_KEY", "secret-key")
    captured: dict[str, Any] = {}

    def fake_urlopen(req: Any, timeout: float = 0) -> _FakeHTTPResponse:
        captured["headers"] = {k.lower(): v for k, v in dict(req.headers).items()}
        return _FakeHTTPResponse(
            {"content": [{"type": "text", "text": "ok"}], "usage": {}}
        )

    provider = VertexClaudeProvider(urlopen=fake_urlopen)
    provider.complete([{"role": "user", "content": "hi"}], [])
    assert captured["headers"].get("x-goog-api-key") == "secret-key"
    assert "authorization" not in captured["headers"]


def test_regional_and_global_urls() -> None:
    regional = vertex_raw_predict_url(
        project="p", region="us-east5", model="claude-x"
    )
    assert regional.startswith("https://us-east5-aiplatform.googleapis.com/")
    assert "/locations/us-east5/" in regional
    assert regional.endswith(":rawPredict")
    global_url = vertex_raw_predict_url(
        project="p", region="global", model="claude-x"
    )
    assert global_url.startswith("https://aiplatform.googleapis.com/")
    assert "/locations/global/" in global_url


def test_vertex_not_openai_compatible_class(vertex_env: None) -> None:
    from migbench_agent.providers import OpenAICompatibleProvider

    provider = build_provider("vertex_claude")
    assert not isinstance(provider, OpenAICompatibleProvider)
