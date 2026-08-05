"""Re-inject sticky working-set message after the system message."""

from __future__ import annotations

from typing import Any

from migbench_agent.messages import sticky_user_payload


def refresh_sticky(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    last_quality_gate: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Drop prior sticky copies and insert a fresh one after system."""
    sticky_content = sticky_user_payload(
        handover, task_state, last_quality_gate=last_quality_gate
    )
    sticky_msg = {"role": "user", "content": sticky_content, "_sticky": True}
    out: list[dict[str, Any]] = []
    inserted = False
    for msg in messages:
        if msg.get("_sticky"):
            continue
        out.append(msg)
        if not inserted and msg.get("role") == "system":
            out.append(sticky_msg)
            inserted = True
    if not inserted:
        out.insert(0, sticky_msg)
    return out
