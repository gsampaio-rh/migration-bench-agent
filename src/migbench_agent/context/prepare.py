"""Assemble initial messages and prepare the working set for each LLM call."""

from __future__ import annotations

import json
from typing import Any

from migbench_agent.config import context_char_budget
from migbench_agent.context.clear import clear_old_tool_results
from migbench_agent.context.compact import aggressive_compact
from migbench_agent.context.sticky import refresh_sticky
from migbench_agent.messages import (
    initial_user_framing_content,
    system_instructions,
)


def estimate_chars(messages: list[dict[str, Any]]) -> int:
    return len(json.dumps(messages, ensure_ascii=False))


def build_initial_messages(
    handover: dict[str, Any], task_state: dict[str, Any]
) -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": system_instructions(handover)},
        {
            "role": "user",
            "content": initial_user_framing_content(handover, task_state),
        },
    ]


def prepare_messages_for_model(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    last_quality_gate: dict[str, Any] | None,
    mutating_turn_indices: list[int],
) -> list[dict[str, Any]]:
    """Return a copy with cleared old tool results and sticky re-inject if needed."""
    prepared = [dict(m) for m in messages]
    prepared = clear_old_tool_results(prepared, mutating_turn_indices)
    prepared = refresh_sticky(
        prepared,
        handover=handover,
        task_state=task_state,
        last_quality_gate=last_quality_gate,
    )
    if estimate_chars(prepared) > context_char_budget():
        prepared = aggressive_compact(
            prepared,
            handover=handover,
            task_state=task_state,
            last_quality_gate=last_quality_gate,
        )
    return prepared
