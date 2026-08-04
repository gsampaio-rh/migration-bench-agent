"""Pure stop-eval / task-query helpers (no subprocess or filesystem writes)."""

from __future__ import annotations

from typing import Any


def has_process_failure(task_state: dict[str, Any]) -> bool:
    for task in task_state.get("tasks") or []:
        if not task.get("must_clear") or task.get("status") == "done":
            continue
        if task.get("kind") == "process_failure":
            return True
        if ":process_failure" in str(task.get("id") or ""):
            return True
    return False


def error_tasks_all_done(task_state: dict[str, Any]) -> bool:
    for task in task_state.get("tasks") or []:
        if task.get("must_clear") and task.get("status") != "done":
            return False
    return True


def open_error_tasks(task_state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        t
        for t in task_state.get("tasks") or []
        if t.get("must_clear") and t.get("status") != "done"
    ]


def reconcile_tasks(
    task_state: dict[str, Any], verifier_results: list[dict[str, Any]]
) -> dict[str, Any]:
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


def stop_eval_passed(
    handover: dict[str, Any],
    task_state: dict[str, Any],
    verifier_results: list[dict[str, Any]],
) -> bool:
    stop = (handover.get("goal") or {}).get("stop") or {}
    if stop.get("require_all_verifiers", True):
        if not verifier_results or any(not r.get("ok") for r in verifier_results):
            return False
    if stop.get("require_all_error_tasks_done", True):
        for task in task_state.get("tasks") or []:
            if task.get("must_clear") and task.get("status") != "done":
                return False
    return True
