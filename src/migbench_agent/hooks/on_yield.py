"""Hook: when the agent yields (content-only) or force-yield fires.

Evaluates yield-completion rules, then escalate / fail-continue / pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from migbench_agent.artifacts.task_state import (
    error_tasks_all_done,
    open_error_tasks,
    write_result,
    write_task_state,
)
from migbench_agent.messages import fail_continue_user_message, sticky_user_payload
from migbench_agent.observability import AgentTrace
from migbench_agent.policy.yield_completion import evaluate_yield_completion
from migbench_agent.tools.compile_steer import is_java_compile_signature
from migbench_agent.tools.goal_checks import ShellRunner


@dataclass
class YieldCounters:
    """Mutable counters updated by ``run_quality_gate``."""

    consecutive_failed: int
    edits_since_quality_gate: bool
    consecutive_tool_only: int
    warned_this_streak: bool
    # One-shot: first Java-compile QG must fail-continue even at escalate threshold.
    java_compile_escalate_grace_used: bool = False


def _mvn_java_compile_signature(
    verifier_results: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return mvn_verify error_signature when it is a Java compile failure."""
    for item in verifier_results:
        if not isinstance(item, dict) or item.get("id") != "mvn_verify":
            continue
        if item.get("ok"):
            continue
        sig = item.get("error_signature")
        if is_java_compile_signature(sig) and isinstance(sig, dict):
            return sig
    return None


def _record_gate_signals(
    task_state: dict[str, Any], verifier_results: list[dict[str, Any]]
) -> None:
    """Persist sticky signals from quality-gate verifier results."""
    for item in verifier_results:
        if not isinstance(item, dict):
            continue
        if item.get("id") == "class_majors" and "class_majors" in item:
            task_state["observed_class_majors"] = list(item["class_majors"])
        if item.get("ok"):
            continue
        sig = item.get("error_signature")
        if isinstance(sig, dict) and sig:
            task_state["last_failure_signature"] = {
                k: sig[k]
                for k in ("module", "goal", "message", "path", "exit_code")
                if k in sig and sig[k] is not None
            }


def append_fail_continue(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    verifier_results: list[dict[str, Any]],
    last_quality_gate: dict[str, Any],
    turn: int,
) -> None:
    failed_ids = [
        str(r.get("id"))
        for r in verifier_results
        if isinstance(r, dict) and not r.get("ok") and r.get("id")
    ]
    open_ids = [
        str(t.get("check_id") or t.get("id"))
        for t in open_error_tasks(task_state)
    ]
    messages.append(
        {
            "role": "user",
            "content": fail_continue_user_message(
                failed_ids=failed_ids,
                open_ids=open_ids,
                last_quality_gate=last_quality_gate,
            ),
            "_turn": turn,
        }
    )
    messages.append(
        {
            "role": "user",
            "content": sticky_user_payload(
                handover, task_state, last_quality_gate=last_quality_gate
            ),
            "_turn": turn,
            "_sticky": True,
        }
    )


def run_quality_gate(
    *,
    forced: bool,
    handover: dict[str, Any],
    workspace: Path,
    agent_dir: Path,
    messages: list[dict[str, Any]],
    task_state: dict[str, Any],
    counters: YieldCounters,
    turns: int,
    escalate_after: int,
    trace: AgentTrace,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
    num_tests_override: int | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any]]:
    """Run quality gate on yield.

    Returns ``(terminal_result_or_none, task_state, last_quality_gate)``.
    Mutates ``messages`` and ``counters``; may write result/task_state artifacts.
    """
    counters.consecutive_tool_only = 0
    counters.warned_this_streak = False
    completion = evaluate_yield_completion(
        handover,
        task_state,
        workspace=workspace,
        shell_runner=shell_runner,
        majors_override=majors_override,
        mvn_exit_override=mvn_exit_override,
        num_tests_override=num_tests_override,
    )
    task_state = completion.task_state
    verifier_results = completion.verifier_results
    passed = completion.passed
    _record_gate_signals(task_state, verifier_results)
    write_task_state(agent_dir, task_state)
    last_quality_gate: dict[str, Any] = {
        "passed": passed,
        "forced": forced,
        "verifiers": verifier_results,
        "open_error_tasks": [
            {"id": t.get("id"), "check_id": t.get("check_id")}
            for t in open_error_tasks(task_state)
        ],
    }
    trace.quality_gate(turn=turns, payload=last_quality_gate)

    if passed and error_tasks_all_done(task_state):
        out = {
            "status": "passed",
            "turns": turns,
            "verifiers": verifier_results,
            "token_totals": dict(trace.totals),
        }
        write_result(agent_dir, out)
        trace.session_end(out)
        return out, task_state, last_quality_gate

    if counters.edits_since_quality_gate:
        counters.consecutive_failed += 1
        counters.edits_since_quality_gate = False

    # First Java-compile QG: always fail-continue once (even at escalate threshold).
    first_java_compile = (
        not counters.java_compile_escalate_grace_used
        and _mvn_java_compile_signature(verifier_results) is not None
    )
    if first_java_compile:
        counters.java_compile_escalate_grace_used = True
        task_state["java_compile_escalate_grace_used"] = True
        write_task_state(agent_dir, task_state)

    at_escalate = counters.consecutive_failed >= escalate_after
    if at_escalate and not first_java_compile:
        out = {
            "status": "escalated",
            "reason": (
                f"{counters.consecutive_failed} consecutive failed quality gates "
                "after edits"
            ),
            "turns": turns,
            "verifiers": verifier_results,
            "open_error_tasks": last_quality_gate["open_error_tasks"],
            "token_totals": dict(trace.totals),
        }
        write_result(agent_dir, out)
        trace.session_end(out)
        return out, task_state, last_quality_gate

    append_fail_continue(
        messages,
        handover=handover,
        task_state=task_state,
        verifier_results=verifier_results,
        last_quality_gate=last_quality_gate,
        turn=turns,
    )
    return None, task_state, last_quality_gate
