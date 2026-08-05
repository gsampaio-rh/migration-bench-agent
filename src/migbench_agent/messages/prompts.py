"""LLM-facing prompt and user-message copy builders.

Orchestration (clear/compact/prepare) stays in migbench_agent.context; harness
calls these builders for fail-continue and yield-starvation warn text.

Model-facing wording uses yield + quality gate. Do not change mid-run during
an active batch.
"""

from __future__ import annotations

import json
from typing import Any

from migbench_agent.artifacts.task_state import open_error_tasks


def system_instructions(handover: dict[str, Any]) -> str:
    constraints = handover.get("constraints") or []
    constraint_block = "\n".join(f"- {c}" for c in constraints)
    return (
        "You are a coding agent completing a Java 17 migration for one repository.\n"
        "Use tools to inspect, edit, and probe the workspace.\n"
        "Repair loop: after edit_file, call shell and/or mvn_verify / "
        "check_class_majors / check_spring_boot_floor (or run_goal_verifiers) "
        "before concluding.\n"
        "Treat non-zero exits and verifier failures as feedback to fix, not as "
        "final external scoring.\n"
        "Do not invoke OpenRewrite. Do not run external Amazon scorers or "
        "eval scripts outside this harness.\n"
        "Prefer inspect_pom and windowed read_file over dumping large files.\n"
        "Prefer targeted mvn commands until near completion.\n"
        "Done only when you yield (reply without tools) and the harness "
        "quality gate passes (all verifiers + error tasks).\n"
        f"Constraints:\n{constraint_block}\n"
    )


def sticky_user_payload(
    handover: dict[str, Any],
    task_state: dict[str, Any],
    *,
    last_quality_gate: dict[str, Any] | None = None,
) -> str:
    ready = [
        {"id": t.get("id"), "check_id": t.get("check_id"), "title": t.get("title")}
        for t in open_error_tasks(task_state)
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
        "last_quality_gate": last_quality_gate,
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
    last_quality_gate: dict[str, Any],
) -> str:
    gate_lines = [
        "Quality gate failed.",
        "Failed checks: " + (", ".join(failed_ids) if failed_ids else "(none)"),
        "Open error tasks: " + (", ".join(open_ids) if open_ids else "(none)"),
        "Continue repairing with tools until mvn_verify exits 0 and "
        "class_majors match the exclusive expected set.",
        f"Details: {json.dumps(last_quality_gate)}",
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
        "Yield soon (reply without tools) so the harness can run the quality "
        "gate, or it will force a quality-gate check."
    )
