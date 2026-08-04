"""Provider factory (lazy-imports Vertex adapter)."""

from __future__ import annotations

from migbench_agent.llm.fake import FakeProvider
from migbench_agent.llm.openai import OpenAICompatibleProvider
from migbench_agent.llm.port import Provider


def build_provider(name: str) -> Provider:
    if name.startswith("fake:"):
        return FakeProvider(script=name.split(":", 1)[1])
    if name == "fake":
        return FakeProvider(script="repair")
    if name in {"openai", "openai_compatible", "live"}:
        return OpenAICompatibleProvider()
    if name in {"vertex_claude", "vertex"}:
        # Lazy import avoids circular import with vertex_claude helpers.
        from migbench_agent.llm.vertex_claude import VertexClaudeProvider

        return VertexClaudeProvider()
    raise ValueError(f"unknown provider {name!r}")
