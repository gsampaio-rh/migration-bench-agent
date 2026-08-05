"""Assemble / clear LLM message context (high-signal working set).

LLM-facing wording lives in migbench_agent.messages; this module orchestrates
prepare / clear / compact / sticky refresh.
"""

from __future__ import annotations

import json
import os
from typing import Any

from migbench_agent.messages import (
    cleared_tool_result_placeholder,
    compact_sticky_suffix,
    initial_user_framing_content,
    sticky_user_payload,
    system_instructions,
)

DEFAULT_CONTEXT_CHARS = 120_000
CLEAR_AFTER_MUTATING_TURNS = 3

# Re-export copy builders for backward-compatible imports.
__all__ = [
    "CLEAR_AFTER_MUTATING_TURNS",
    "DEFAULT_CONTEXT_CHARS",
    "build_initial_messages",
    "context_char_budget",
    "estimate_chars",
    "prepare_messages_for_model",
    "sticky_user_payload",
    "system_instructions",
]


def context_char_budget() -> int:
    raw = os.environ.get("MIGBENCH_AGENT_CONTEXT_CHARS")
    if raw and raw.isdigit():
        return int(raw)
    return DEFAULT_CONTEXT_CHARS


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
    last_stop_eval: dict[str, Any] | None,
    mutating_turn_indices: list[int],
) -> list[dict[str, Any]]:
    """Return a copy with cleared old tool results and sticky re-inject if needed."""
    prepared = [dict(m) for m in messages]
    prepared = _clear_old_tool_results(prepared, mutating_turn_indices)
    prepared = _refresh_sticky(
        prepared,
        handover=handover,
        task_state=task_state,
        last_stop_eval=last_stop_eval,
    )
    if estimate_chars(prepared) > context_char_budget():
        prepared = _aggressive_compact(
            prepared,
            handover=handover,
            task_state=task_state,
            last_stop_eval=last_stop_eval,
        )
    return prepared


def _refresh_sticky(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    last_stop_eval: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Re-inject sticky working set after the system message so signatures survive clear."""
    sticky_content = sticky_user_payload(
        handover, task_state, last_stop_eval=last_stop_eval
    )
    sticky_msg = {"role": "user", "content": sticky_content, "_sticky": True}
    out: list[dict[str, Any]] = []
    inserted = False
    for msg in messages:
        if msg.get("_sticky"):
            continue  # drop prior sticky refresh copies
        out.append(msg)
        if not inserted and msg.get("role") == "system":
            out.append(sticky_msg)
            inserted = True
    if not inserted:
        out.insert(0, sticky_msg)
    return out


def _clear_old_tool_results(
    messages: list[dict[str, Any]], mutating_turn_indices: list[int]
) -> list[dict[str, Any]]:
    if len(mutating_turn_indices) <= CLEAR_AFTER_MUTATING_TURNS:
        return messages
    keep_after = mutating_turn_indices[-CLEAR_AFTER_MUTATING_TURNS]
    out: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        if role == "tool":
            meta_turn = msg.get("_turn")
            if isinstance(meta_turn, int) and meta_turn < keep_after:
                cleared = dict(msg)
                name = cleared.get("name") or "tool"
                cleared["content"] = cleared_tool_result_placeholder(str(name))
                out.append(cleared)
                continue
        out.append(msg)
    return out


def _aggressive_compact(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    last_stop_eval: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    system = next(
        (m for m in messages if m.get("role") == "system"),
        {"role": "system", "content": system_instructions(handover)},
    )
    recent = messages[-12:] if len(messages) > 12 else messages
    sticky = {
        "role": "user",
        "content": sticky_user_payload(
            handover, task_state, last_stop_eval=last_stop_eval
        )
        + compact_sticky_suffix(),
    }
    return [system, sticky, *recent]
