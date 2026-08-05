"""LLM-facing prompt and user-message copy builders.

Orchestration (clear/compact/prepare) stays in policy.context; harness calls
these builders for fail-continue and yield-starvation warn text.

TODO(tech-debt): replace model-facing "stop-eval"/"eval" jargon with
"yield" + "quality gate" wording — see docs/tech-debt.md.
Do not change mid-run during an active catch-up batch.
"""

from __future__ import annotations

import json
from typing import Any


def _open_error_tasks(task_state: dict[str, Any]) -> list[dict[str, Any]]:
    """Mirror policy.stop.open_error_tasks without importing policy (avoid cycles)."""
    return [
        t
        for t in task_state.get("tasks") or []
        if t.get("must_clear") and t.get("status") != "done"
    ]


def system_instructions(handover: dict[str, Any]) -> str:
    constraints = handover.get("constraints") or []
    constraint_block = "\n".join(f"- {c}" for c in constraints)
    return (
        "You are a coding agent completing a Java 17 migration for one repository.\n"
        "Use tools to inspect, edit, and probe the workspace.\n"
        "Repair loop: after edit_file, call shell and/or run_verifier before concluding.\n"
        "Treat non-zero exits and verifier failures as feedback to fix, not as "
        "final external scoring.\n"
        "Do not invoke OpenRewrite. Do not run external eval/scorers outside "
        "this harness.\n"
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
        for t in _open_error_tasks(task_state)
    ]
    snapshot: dict[str, Any] = {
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
    last_sig = task_state.get("last_failure_signature")
    if last_sig is not None:
        snapshot["last_failure_signature"] = last_sig
    majors = task_state.get("observed_class_majors")
    if majors is not None:
        snapshot["observed_class_majors"] = majors
    return (
        "Handover working set (artifacts are pointers only; use tools to JIT-read):\n"
        + json.dumps(snapshot, indent=2, sort_keys=True)
    )


def initial_user_framing_content(
    handover: dict[str, Any], task_state: dict[str, Any]
) -> str:
    return (
        sticky_user_payload(handover, task_state)
        + "\n\nFull handover JSON:\n"
        + json.dumps(handover, indent=2, sort_keys=True)
    )


def cleared_tool_result_placeholder(tool_name: str) -> str:
    name = tool_name or "tool"
    return f"[cleared tool_result name={name}; see agent/tool_logs/]"


def compact_sticky_suffix() -> str:
    return "\n(Context compacted; re-read files via tools as needed.)"


def fail_continue_user_message(
    *,
    failed_ids: list[str],
    open_ids: list[str],
    last_stop_eval: dict[str, Any],
) -> str:
    gate_lines = [
        "Quality gate failed (internal stop-eval).",
        "Failed checks: " + (", ".join(failed_ids) if failed_ids else "(none)"),
        "Open error tasks: " + (", ".join(open_ids) if open_ids else "(none)"),
        "Continue repairing with tools until mvn_verify exits 0 and "
        "class_majors match the exclusive expected set.",
        f"Details: {json.dumps(last_stop_eval)}",
    ]
    return "\n".join(gate_lines)


def yield_starvation_warn_message(
    *,
    consecutive_tool_only: int,
    open_tasks: list[dict[str, Any]],
    last_failure_signature: Any,
    turns_left: int,
) -> str:
    return (
        "Yield starvation warning: "
        f"{consecutive_tool_only} consecutive tool-only turns without yield. "
        f"open_error_tasks={json.dumps(open_tasks)}; "
        f"last_failure_signature={json.dumps(last_failure_signature)}; "
        f"turns_left={turns_left}. "
        "Call stop-eval soon (yield without tools) or the harness will force "
        "a stop-eval."
    )
