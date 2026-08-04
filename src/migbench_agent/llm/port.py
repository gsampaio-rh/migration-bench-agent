"""LLM provider port: Protocol and result types (no HTTP)."""

from __future__ import annotations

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
