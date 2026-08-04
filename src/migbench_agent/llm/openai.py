"""OpenAI-compatible HTTP chat-completions provider."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from migbench_agent.llm.port import ProviderResult, ToolCall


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
