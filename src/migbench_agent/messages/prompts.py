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
from migbench_agent.tools.compile_steer import maven_failure_next_actions

_ZERO_TESTS = "ZERO_TESTS_DISCOVERED"


def system_instructions(handover: dict[str, Any]) -> str:
    constraints = handover.get("constraints") or []
    constraint_block = "\n".join(f"- {c}" for c in constraints)
    return (
        "You are a coding agent completing a Java 17 migration for one repository.\n"
        "Use tools to inspect, edit, and probe the workspace.\n"
        "Repair loop: after edit_file, call shell and/or mvn_verify / "
        "check_class_majors / check_spring_boot_floor (or run_goal_verifiers) "
        "before yielding.\n"
        "Quality gate (harness): on yield, all goal.verifiers must pass and "
        "error tasks must be done. mvn_verify requires exit_code=0 AND "
        "num_tests>0 (Surefire must discover tests). Exit 0 with zero tests "
        "is failure, not success. dependency_floors must have zero gaps "
        "(Amazon dep versions).\n"
        "Treat verifier and tool failures as feedback to fix — read Evidence "
        "and Next actions; do not treat them as final external scoring.\n"
        "Do not invoke OpenRewrite. Do not run external Amazon scorers or "
        "eval scripts outside this harness.\n"
        "Prefer inspect_pom and windowed read_file over dumping large files.\n"
        "Prefer targeted mvn commands until near completion.\n"
        "Do not repeat the identical failing tool call unchanged.\n"
        "Done only when you yield (reply without tools) and the harness "
        "quality gate passes.\n"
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
    """Assertive Goal / Unmet / Evidence / Next / Do NOT fail-continue copy."""
    goal = (
        "yield with harness quality gate passed "
        "(all verifiers + error residual tasks done)"
    )
    unmet, evidence, error_name, next_actions = _gate_failure_directive(
        failed_ids=failed_ids,
        open_ids=open_ids,
        last_quality_gate=last_quality_gate,
    )
    lines = [
        "Quality gate blocked completion.",
        f"Goal: {goal}.",
        f"Unmet criterion: {unmet}",
        f"Evidence: {evidence}",
        f"Error: {error_name}",
        "Next actions:",
        *[f"{i}) {step}" for i, step in enumerate(next_actions, start=1)],
        "Do NOT: claim done; re-yield unchanged; treat exit 0 with "
        "num_tests=0 as success; run external eval scorers outside this harness.",
        "Failed checks: " + (", ".join(failed_ids) if failed_ids else "(none)"),
        "Open error tasks: " + (", ".join(open_ids) if open_ids else "(none)"),
        f"Details: {json.dumps(last_quality_gate)}",
    ]
    return "\n".join(lines)


def yield_starvation_warn_message(
    *,
    consecutive_tool_only: int,
    open_tasks: list[dict[str, Any]],
    last_failure_signature: Any,
    turns_left: int,
) -> str:
    return (
        "Yield starvation warning.\n"
        "Goal: yield so the harness can run the quality gate.\n"
        f"Unmet criterion: reply without tools within the streak budget "
        f"(now {consecutive_tool_only} consecutive tool-only turns).\n"
        f"Evidence: open_error_tasks={json.dumps(open_tasks)}; "
        f"last_failure_signature={json.dumps(last_failure_signature)}; "
        f"turns_left={turns_left}.\n"
        "Error: YIELD_STARVATION\n"
        "Next actions:\n"
        "1) Finish the current repair step or stop thrashing identical shells\n"
        "2) Yield (reply without tools) so the quality gate can run\n"
        "Do NOT: keep calling tools without yielding; the harness will force "
        "a quality-gate check soon."
    )


def _gate_failure_directive(
    *,
    failed_ids: list[str],
    open_ids: list[str],
    last_quality_gate: dict[str, Any],
) -> tuple[str, str, str, list[str]]:
    results = (
        last_quality_gate.get("verifiers")
        or last_quality_gate.get("verifier_results")
        or []
    )
    by_id = {
        str(r.get("id")): r
        for r in results
        if isinstance(r, dict) and r.get("id")
    }
    mvn = by_id.get("mvn_verify") or {}

    if "mvn_verify" in failed_ids and (
        mvn.get("error_type") == _ZERO_TESTS
        or (mvn.get("ok") is False and int(mvn.get("num_tests") or 0) == 0
            and int(mvn.get("exit_code") or 0) == 0)
    ):
        num = mvn.get("num_tests", 0)
        reports = mvn.get("surefire_reports", "unknown")
        return (
            "mvn_verify requires exit_code=0 AND num_tests>0.",
            f"exit_code={mvn.get('exit_code')}; num_tests={num}; "
            f"surefire_reports={reports}.",
            _ZERO_TESTS,
            [
                "inspect_pom / read junit + surefire deps "
                "(JUnit4 on Boot3 often needs junit-vintage-engine or JUnit5)",
                "fix test discovery; run mvn_verify or run_goal_verifiers",
                "yield only after num_tests>0 and other verifiers ok",
            ],
        )

    if "mvn_verify" in failed_ids:
        sig = mvn.get("error_signature")
        return (
            "mvn_verify requires exit_code=0 AND num_tests>0.",
            f"exit_code={mvn.get('exit_code')}; num_tests={mvn.get('num_tests')}; "
            f"error_signature={mvn.get('error_signature')}.",
            str(mvn.get("error_type") or "MVN_VERIFY_FAILED"),
            maven_failure_next_actions(
                sig if isinstance(sig, dict) else None,
                surefire_failures=(
                    mvn.get("surefire_failures")
                    if isinstance(mvn.get("surefire_failures"), list)
                    else None
                ),
            ),
        )

    if "class_majors" in failed_ids:
        cm = by_id.get("class_majors") or {}
        return (
            "class_majors must equal the exclusive expected set (usually {61}).",
            f"class_majors={cm.get('class_majors')}; expect={cm.get('expect')}.",
            "CLASS_MAJORS_MISMATCH",
            [
                "inspect_pom / compiler release+source+target; rebuild",
                "run check_class_majors or run_goal_verifiers",
                "yield only when majors match",
            ],
        )

    if "spring_boot_floor" in failed_ids:
        sb = by_id.get("spring_boot_floor") or {}
        return (
            "spring_boot_floor requires Boot major >= expect_min.",
            f"spring_boot_version={sb.get('spring_boot_version')}; "
            f"major={sb.get('spring_boot_major')}; "
            f"expect_min={sb.get('expect_min')}.",
            "SPRING_BOOT_FLOOR",
            [
                "inspect_pom; bump Spring Boot to major >= 3 if required",
                "run check_spring_boot_floor or run_goal_verifiers",
            ],
        )

    if "dependency_floors" in failed_ids:
        df = by_id.get("dependency_floors") or {}
        gaps = df.get("gaps") or []
        shown = [
            f"{g.get('gav')} {g.get('from_version')} → {g.get('to_version')}"
            for g in gaps[:5]
            if isinstance(g, dict)
        ]
        return (
            "dependency_floors requires no GAV below vendored floors.",
            f"gap_count={df.get('gap_count', len(gaps))}; gaps={shown}.",
            str(df.get("error_type") or "DEPENDENCY_FLOOR_GAPS"),
            [
                "bump POM property/version to floor for each gap",
                "re-run run_goal_verifiers; yield only when floor gaps are empty",
            ],
        )

    if open_ids:
        return (
            "all must_clear error residual tasks must be status=done.",
            f"open_error_tasks={open_ids}; failed_checks={failed_ids}.",
            "OPEN_ERROR_TASKS",
            [
                "clear open error tasks via targeted edits and verifier probes",
                "run_goal_verifiers then yield",
            ],
        )

    return (
        "all goal.verifiers must pass and error tasks must be done.",
        f"failed_checks={failed_ids}; open_error_tasks={open_ids}.",
        "QUALITY_GATE_FAILED",
        [
            "inspect last_quality_gate Details; repair with tools",
            "run_goal_verifiers; yield only when the gate can pass",
        ],
    )
