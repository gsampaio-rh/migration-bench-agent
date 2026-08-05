"""Agent-computer interface tools (no OpenRewrite, no external eval)."""

from __future__ import annotations

from typing import Any

from migbench_agent.tools.schemas import TOOL_SCHEMAS

__all__ = ["TOOL_SCHEMAS", "ToolExecutor"]


def __getattr__(name: str) -> Any:
    # Lazy: avoid pulling executor when importing goal_checks / maven_parse.
    if name == "ToolExecutor":
        from migbench_agent.tools.executor import ToolExecutor

        return ToolExecutor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
