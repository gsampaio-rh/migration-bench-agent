"""OpenAI-style ↔ Anthropic Messages helpers for Vertex Claude."""

from __future__ import annotations

import json
from typing import Any

from migbench_agent.providers import ProviderResult, ToolCall

ANTHROPIC_VERTEX_VERSION = "vertex-2023-10-16"


def openai_tools_to_anthropic(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tool in tools:
        if tool.get("type") == "function":
            fn = tool.get("function") or {}
            out.append(
                {
                    "name": str(fn.get("name") or ""),
                    "description": str(fn.get("description") or ""),
                    "input_schema": fn.get("parameters")
                    if isinstance(fn.get("parameters"), dict)
                    else {"type": "object", "properties": {}},
                }
            )
        elif "name" in tool and "input_schema" in tool:
            out.append(tool)
    return out


def _parse_tool_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def openai_messages_to_anthropic(
    messages: list[dict[str, Any]],
) -> tuple[str | None, list[dict[str, Any]]]:
    """Convert OpenAI chat messages to Anthropic system + messages."""
    system_parts: list[str] = []
    anth_messages: list[dict[str, Any]] = []

    def _append(role: str, content: Any) -> None:
        if not anth_messages or anth_messages[-1]["role"] != role:
            anth_messages.append({"role": role, "content": content})
            return
        prev = anth_messages[-1]["content"]
        if isinstance(prev, str) and isinstance(content, str):
            anth_messages[-1]["content"] = f"{prev}\n{content}"
            return
        prev_blocks = (
            [{"type": "text", "text": prev}] if isinstance(prev, str) else list(prev)
        )
        next_blocks = (
            [{"type": "text", "text": content}]
            if isinstance(content, str)
            else list(content)
        )
        anth_messages[-1]["content"] = prev_blocks + next_blocks

    for msg in messages:
        clean = {k: v for k, v in msg.items() if not k.startswith("_")}
        role = clean.get("role")
        if role == "system":
            content = clean.get("content")
            if content:
                system_parts.append(str(content))
            continue
        if role == "user":
            _append("user", str(clean.get("content") or ""))
            continue
        if role == "assistant":
            blocks: list[dict[str, Any]] = []
            text = clean.get("content")
            if text:
                blocks.append({"type": "text", "text": str(text)})
            for raw_tc in clean.get("tool_calls") or []:
                fn = raw_tc.get("function") or {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(raw_tc.get("id") or ""),
                        "name": str(fn.get("name") or ""),
                        "input": _parse_tool_arguments(fn.get("arguments")),
                    }
                )
            if not blocks:
                blocks.append({"type": "text", "text": ""})
            _append("assistant", blocks)
            continue
        if role == "tool":
            _append(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": str(
                            clean.get("tool_call_id") or clean.get("id") or ""
                        ),
                        "content": str(clean.get("content") or ""),
                    }
                ],
            )
            continue
    system = "\n\n".join(system_parts) if system_parts else None
    return system, anth_messages


def build_vertex_request_body(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    max_tokens: int,
    temperature: float,
) -> dict[str, Any]:
    system, anth_messages = openai_messages_to_anthropic(messages)
    body: dict[str, Any] = {
        "anthropic_version": ANTHROPIC_VERTEX_VERSION,
        "messages": anth_messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if system:
        body["system"] = system
    anth_tools = openai_tools_to_anthropic(tools)
    if anth_tools:
        body["tools"] = anth_tools
    return body


def normalize_usage(usage: dict[str, Any] | None) -> dict[str, int]:
    usage = usage or {}
    prompt = usage.get("prompt_tokens")
    if not isinstance(prompt, int):
        prompt = usage.get("input_tokens")
    completion = usage.get("completion_tokens")
    if not isinstance(completion, int):
        completion = usage.get("output_tokens")
    prompt_i = int(prompt) if isinstance(prompt, int) else 0
    completion_i = int(completion) if isinstance(completion, int) else 0
    return {
        "prompt_tokens": prompt_i,
        "completion_tokens": completion_i,
        "total_tokens": prompt_i + completion_i,
        "input_tokens": prompt_i,
        "output_tokens": completion_i,
    }


def anthropic_response_to_provider_result(
    payload: dict[str, Any], *, model: str
) -> ProviderResult:
    tool_calls: list[ToolCall] = []
    text_parts: list[str] = []
    reasoning: str | None = None
    for block in payload.get("content") or []:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text":
            text_parts.append(str(block.get("text") or ""))
        elif btype == "tool_use":
            inp = block.get("input")
            tool_calls.append(
                ToolCall(
                    id=str(block.get("id") or f"call_{len(tool_calls)}"),
                    name=str(block.get("name") or ""),
                    arguments=inp if isinstance(inp, dict) else {},
                )
            )
        elif btype == "thinking":
            thinking = block.get("thinking")
            if thinking is not None:
                reasoning = str(thinking)
    usage = normalize_usage(
        payload.get("usage") if isinstance(payload.get("usage"), dict) else None
    )
    raw = dict(payload)
    raw["usage"] = usage
    content = "\n".join(p for p in text_parts if p) or None
    return ProviderResult(
        tool_calls=tool_calls,
        content=content,
        reasoning=reasoning,
        raw=raw,
        model=model,
    )
