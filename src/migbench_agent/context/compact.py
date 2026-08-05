"""Aggressive message compact when the char budget is exceeded."""

from __future__ import annotations

from typing import Any

from migbench_agent.messages import (
    compact_sticky_suffix,
    sticky_user_payload,
    system_instructions,
)


def aggressive_compact(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    last_quality_gate: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Keep system + fresh sticky + recent tail."""
    system = next(
        (m for m in messages if m.get("role") == "system"),
        {"role": "system", "content": system_instructions(handover)},
    )
    recent = messages[-12:] if len(messages) > 12 else messages
    sticky = {
        "role": "user",
        "content": sticky_user_payload(
            handover, task_state, last_quality_gate=last_quality_gate
        )
        + compact_sticky_suffix(),
    }
    return [system, sticky, *recent]
