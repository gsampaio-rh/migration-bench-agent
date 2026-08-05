"""Clear old tool_result payloads from the message list."""

from __future__ import annotations

from typing import Any

from migbench_agent.config import CLEAR_AFTER_MUTATING_TURNS
from migbench_agent.messages import cleared_tool_result_placeholder


def clear_old_tool_results(
    messages: list[dict[str, Any]], mutating_turn_indices: list[int]
) -> list[dict[str, Any]]:
    """Replace tool results older than the keep window with placeholders."""
    if len(mutating_turn_indices) <= CLEAR_AFTER_MUTATING_TURNS:
        return messages
    keep_after = mutating_turn_indices[-CLEAR_AFTER_MUTATING_TURNS]
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.get("role") == "tool":
            meta_turn = msg.get("_turn")
            if isinstance(meta_turn, int) and meta_turn < keep_after:
                cleared = dict(msg)
                name = cleared.get("name") or "tool"
                cleared["content"] = cleared_tool_result_placeholder(str(name))
                out.append(cleared)
                continue
        out.append(msg)
    return out
