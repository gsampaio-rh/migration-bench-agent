"""Yield-completion policy when the agent claims done.

Owns running the full ``goal.verifiers`` suite, reconciling tasks, and the
pass/fail predicate. Single-check I/O lives in ``tools.goal_checks``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from migbench_agent.tools.goal_checks import ShellRunner, run_goal_check


@dataclass(frozen=True)
class YieldCompletionResult:
    """Outcome of completion rules after a yield."""

    passed: bool
    verifier_results: list[dict[str, Any]]
    task_state: dict[str, Any]


def run_goal_verifiers(
    handover: dict[str, Any],
    *,
    workspace: Path,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
) -> list[dict[str, Any]]:
    """Run every ``goal.verifiers`` entry (mvn_verify, class_majors, …)."""
    results: list[dict[str, Any]] = []
    for verifier in handover.get("goal", {}).get("verifiers") or []:
        if not isinstance(verifier, dict):
            continue
        results.append(
            run_goal_check(
                verifier,
                workspace=workspace,
                shell_runner=shell_runner,
                majors_override=majors_override,
                mvn_exit_override=mvn_exit_override,
            )
        )
    return results


def reconcile_tasks(
    task_state: dict[str, Any], verifier_results: list[dict[str, Any]]
) -> dict[str, Any]:
    """Mark must_clear tasks done when their linked verifier passed."""
    by_id = {r["id"]: r for r in verifier_results if r.get("id")}
    for task in task_state.get("tasks") or []:
        if not task.get("must_clear"):
            continue
        check = task.get("check_id")
        if check == "java17_bytecode" and by_id.get("class_majors", {}).get("ok"):
            task["status"] = "done"
        elif check == "spring_boot_major" and by_id.get(
            "spring_boot_floor", {}
        ).get("ok"):
            task["status"] = "done"
        elif check in {
            "workspace_tests",
            "regression_vs_baseline",
            "baseline_tests",
        } and by_id.get("mvn_verify", {}).get("ok"):
            task["status"] = "done"
    return task_state


def completion_yield_passed(
    handover: dict[str, Any],
    task_state: dict[str, Any],
    verifier_results: list[dict[str, Any]],
) -> bool:
    """Whether yield-completion rules are satisfied (``goal.stop``)."""
    stop = (handover.get("goal") or {}).get("stop") or {}
    if stop.get("require_all_verifiers", True):
        if not verifier_results or any(not r.get("ok") for r in verifier_results):
            return False
    if stop.get("require_all_error_tasks_done", True):
        for task in task_state.get("tasks") or []:
            if task.get("must_clear") and task.get("status") != "done":
                return False
    return True


def evaluate_yield_completion(
    handover: dict[str, Any],
    task_state: dict[str, Any],
    *,
    workspace: Path,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
) -> YieldCompletionResult:
    """Apply yield-completion policy: run suite, reconcile, predicate."""
    verifier_results = run_goal_verifiers(
        handover,
        workspace=workspace,
        shell_runner=shell_runner,
        majors_override=majors_override,
        mvn_exit_override=mvn_exit_override,
    )
    task_state = reconcile_tasks(task_state, verifier_results)
    passed = completion_yield_passed(handover, task_state, verifier_results)
    return YieldCompletionResult(
        passed=passed,
        verifier_results=verifier_results,
        task_state=task_state,
    )
