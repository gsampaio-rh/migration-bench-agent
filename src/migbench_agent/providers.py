"""LLM providers: Fake, OpenAI-compatible HTTP, and Vertex Claude."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ProviderResult:
    tool_calls: list[ToolCall] = field(default_factory=list)
    content: str | None = None
    reasoning: str | None = None
    raw: dict[str, Any] | None = None
    model: str | None = None


class Provider(Protocol):
    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ProviderResult: ...


class FakeProvider:
    """Scripted provider for offline harness tests.

    Scripts:
    - ``repair``: edit Boot→3.x, shell probe, yield (pass with mocks)
    - ``escalate``: edit keeping Boot 2.x, yield, repeat until escalate
    - ``noop_yield``: immediately yield without tools
    """

    def __init__(self, script: str = "noop_yield") -> None:
        self.script = script
        self._step = 0

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ProviderResult:
        self._step += 1
        if self.script == "noop_yield":
            return ProviderResult(
                content="done",
                model="fake",
                raw={"usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
            )
        if self.script == "repair":
            return self._repair_step()
        if self.script == "escalate":
            return self._escalate_step()
        return ProviderResult(content="unknown script", model="fake")

    def _repair_step(self) -> ProviderResult:
        fake_usage = {
            "usage": {
                "prompt_tokens": 10 * self._step,
                "completion_tokens": 5,
                "total_tokens": 10 * self._step + 5,
            }
        }
        if self._step == 1:
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="edit_file",
                        arguments={
                            "path": "pom.xml",
                            "old_string": "2.1.3.RELEASE",
                            "new_string": "3.2.0",
                        },
                    )
                ],
                model="fake",
                raw=fake_usage,
            )
        if self._step == 2:
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="shell",
                        arguments={"command": "mvn -q -DskipTests compile"},
                    )
                ],
                model="fake",
                raw=fake_usage,
            )
        if self._step == 3:
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="run_verifier",
                        arguments={"id": "all"},
                    )
                ],
                model="fake",
                raw=fake_usage,
            )
        return ProviderResult(
            content="repair complete", model="fake", raw=fake_usage
        )

    def _escalate_step(self) -> ProviderResult:
        # Odd steps: mutate a comment marker while leaving Boot 2.x
        # Even steps: yield for stop-eval
        cycle = (self._step - 1) % 2
        round_i = (self._step - 1) // 2
        if cycle == 0:
            old = (
                "<modelVersion>4.0.0</modelVersion>"
                if round_i == 0
                else f"<!--migbench-agent-{round_i - 1}-->"
            )
            new = f"<!--migbench-agent-{round_i}-->"
            if round_i == 0:
                new = (
                    "<modelVersion>4.0.0</modelVersion>"
                    f"<!--migbench-agent-{round_i}-->"
                )
            else:
                old = f"<!--migbench-agent-{round_i - 1}-->"
                new = f"<!--migbench-agent-{round_i}-->"
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id=f"e{self._step}",
                        name="edit_file",
                        arguments={
                            "path": "pom.xml",
                            "old_string": old,
                            "new_string": new,
                        },
                    )
                ],
                model="fake",
                raw={
                    "usage": {
                        "prompt_tokens": 20,
                        "completion_tokens": 5,
                        "total_tokens": 25,
                    }
                },
            )
        return ProviderResult(
            content=f"yield round {round_i}",
            model="fake",
            raw={
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                }
            },
        )


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        request_timeout: float | None = None,
    ) -> None:
        self.base_url = (
            base_url or os.environ.get("MIGBENCH_AGENT_BASE_URL") or ""
        ).rstrip("/")
        self.api_key = (
            api_key
            if api_key is not None
            else (os.environ.get("MIGBENCH_AGENT_API_KEY") or "EMPTY")
        )
        self.model = model or os.environ.get("MIGBENCH_AGENT_MODEL") or "gpt-4o"
        if temperature is not None:
            self.temperature = temperature
        else:
            raw_temp = os.environ.get("MIGBENCH_AGENT_TEMPERATURE", "0.0")
            self.temperature = float(raw_temp)
        if request_timeout is not None:
            self.request_timeout = request_timeout
        else:
            raw_to = os.environ.get("MIGBENCH_AGENT_REQUEST_TIMEOUT", "180")
            self.request_timeout = float(raw_to)
        if not self.base_url:
            raise ValueError(
                "MIGBENCH_AGENT_BASE_URL is required for live provider"
            )

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ProviderResult:
        url = f"{self.base_url}/chat/completions"
        clean_messages = [
            {k: v for k, v in m.items() if not k.startswith("_")}
            for m in messages
        ]
        body: dict[str, Any] = {
            "model": self.model,
            "messages": clean_messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": self.temperature,
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                req, timeout=self.request_timeout
            ) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from exc

        choice = (payload.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") or {}
            args_raw = fn.get("arguments") or "{}"
            try:
                args = (
                    json.loads(args_raw)
                    if isinstance(args_raw, str)
                    else args_raw
                )
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(
                ToolCall(
                    id=str(raw.get("id") or f"call_{len(tool_calls)}"),
                    name=str(fn.get("name") or ""),
                    arguments=args if isinstance(args, dict) else {},
                )
            )
        reasoning = message.get("reasoning") or message.get("reasoning_content")
        if reasoning is not None and not isinstance(reasoning, str):
            reasoning = json.dumps(reasoning, ensure_ascii=False)
        return ProviderResult(
            tool_calls=tool_calls,
            content=message.get("content"),
            reasoning=reasoning if isinstance(reasoning, str) else None,
            raw=payload,
            model=self.model,
        )


def build_provider(name: str) -> Provider:
    if name.startswith("fake:"):
        return FakeProvider(script=name.split(":", 1)[1])
    if name == "fake":
        return FakeProvider(script="repair")
    if name in {"openai", "openai_compatible", "live"}:
        return OpenAICompatibleProvider()
    if name in {"vertex_claude", "vertex"}:
        # Lazy import avoids circular import with vertex_claude helpers.
        from migbench_agent.vertex_claude import VertexClaudeProvider

        return VertexClaudeProvider()
    raise ValueError(f"unknown provider {name!r}")
