"""Assemble / clear LLM message context (high-signal working set)."""

from __future__ import annotations

import json
import os
from typing import Any

DEFAULT_CONTEXT_CHARS = 120_000
CLEAR_AFTER_MUTATING_TURNS = 3


def context_char_budget() -> int:
    raw = os.environ.get("MIGBENCH_AGENT_CONTEXT_CHARS")
    if raw and raw.isdigit():
        return int(raw)
    return DEFAULT_CONTEXT_CHARS


def estimate_chars(messages: list[dict[str, Any]]) -> int:
    return len(json.dumps(messages, ensure_ascii=False))


def system_instructions(handover: dict[str, Any]) -> str:
    constraints = handover.get("constraints") or []
    constraint_block = "\n".join(f"- {c}" for c in constraints)
    return (
        "You are a coding agent completing a Java 17 migration for one repository.\n"
        "Use tools to inspect, edit, and probe the workspace.\n"
        "Repair loop: after edit_file, call shell and/or run_verifier before concluding.\n"
        "Treat non-zero exits and verifier failures as feedback to fix, not as final "
        "MigrationBench scoring.\n"
        "Do not invoke OpenRewrite. Do not run external MigrationBench eval/scorers.\n"
        "Prefer inspect_pom and windowed read_file over dumping large files.\n"
        "Prefer targeted mvn commands until near completion.\n"
        "Done only when the harness stop-eval passes (all verifiers + error tasks).\n"
        f"Constraints:\n{constraint_block}\n"
    )


def sticky_user_payload(
    handover: dict[str, Any],
    task_state: dict[str, Any],
    *,
    last_stop_eval: dict[str, Any] | None = None,
) -> str:
    ready = [
        {"id": t.get("id"), "check_id": t.get("check_id"), "title": t.get("title")}
        for t in task_state.get("tasks") or []
        if t.get("must_clear") and t.get("status") != "done"
    ]
    snapshot = {
        "goal": handover.get("goal"),
        "budget": handover.get("budget"),
        "constraints": handover.get("constraints"),
        "blocking_facts": (handover.get("context") or {}).get("blocking_facts"),
        "artifacts_pointers": handover.get("artifacts"),
        "open_error_tasks": ready,
        "task_state": [
            {
                "id": t.get("id"),
                "check_id": t.get("check_id"),
                "status": t.get("status"),
                "must_clear": t.get("must_clear"),
            }
            for t in task_state.get("tasks") or []
        ],
        "last_stop_eval": last_stop_eval,
    }
    return (
        "Handover working set (artifacts are pointers only; use tools to JIT-read):\n"
        + json.dumps(snapshot, indent=2, sort_keys=True)
    )


def build_initial_messages(
    handover: dict[str, Any], task_state: dict[str, Any]
) -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": system_instructions(handover)},
        {
            "role": "user",
            "content": sticky_user_payload(handover, task_state)
            + "\n\nFull handover JSON:\n"
            + json.dumps(handover, indent=2, sort_keys=True),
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
    if estimate_chars(prepared) > context_char_budget():
        prepared = _aggressive_compact(
            prepared,
            handover=handover,
            task_state=task_state,
            last_stop_eval=last_stop_eval,
        )
    return prepared


def _clear_old_tool_results(
    messages: list[dict[str, Any]], mutating_turn_indices: list[int]
) -> list[dict[str, Any]]:
    if len(mutating_turn_indices) <= CLEAR_AFTER_MUTATING_TURNS:
        return messages
    keep_after = mutating_turn_indices[-CLEAR_AFTER_MUTATING_TURNS]
    out: list[dict[str, Any]] = []
    tool_index = 0
    for msg in messages:
        role = msg.get("role")
        if role == "tool":
            # Approximate: clear tool msgs that appear before keep_after assistant turns
            # We track via sequential tool messages vs turn markers in content meta.
            meta_turn = msg.get("_turn")
            if isinstance(meta_turn, int) and meta_turn < keep_after:
                cleared = dict(msg)
                name = cleared.get("name") or "tool"
                cleared["content"] = (
                    f"[cleared tool_result name={name}; see agent/tool_logs/]"
                )
                out.append(cleared)
                tool_index += 1
                continue
            tool_index += 1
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
        + "\n(Context compacted; re-read files via tools as needed.)",
    }
    return [system, sticky, *recent]
