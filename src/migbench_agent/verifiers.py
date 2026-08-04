"""Deterministic goal.verifiers + task reconcile."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Callable

from migbench_pipeline.util.pom_inspect import (
    class_majors,
    read_spring_boot_version,
    spring_boot_major,
)

ShellRunner = Callable[[str, Path, int], tuple[int, str, str]]


def default_shell_runner(
    command: str, cwd: Path, timeout_sec: int
) -> tuple[int, str, str]:
    proc = subprocess.run(
        command,
        shell=True,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout_sec,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def mvn_timeout_sec() -> int:
    raw = os.environ.get("MIGBENCH_AGENT_MVN_TIMEOUT_SEC")
    if raw and raw.isdigit():
        return int(raw)
    return 600


def run_one_verifier(
    verifier: dict[str, Any],
    *,
    workspace: Path,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
) -> dict[str, Any]:
    runner = shell_runner or default_shell_runner
    vid = verifier.get("id")
    expect = verifier.get("expect") or {}

    if vid == "mvn_verify":
        if mvn_exit_override is not None:
            exit_code = mvn_exit_override
            stdout, stderr = "", ""
        else:
            command = verifier.get("command") or "mvn clean verify"
            exit_code, stdout, stderr = runner(
                str(command), workspace, mvn_timeout_sec()
            )
        ok = exit_code == int(expect.get("exit_code", 0))
        return {
            "id": vid,
            "ok": ok,
            "exit_code": exit_code,
            "stdout_tail": _tail_lines(stdout, 40),
            "stderr_tail": _tail_lines(stderr, 40),
        }

    if vid == "class_majors":
        majors = (
            list(majors_override)
            if majors_override is not None
            else class_majors(workspace)
        )
        expected = list(expect.get("class_majors") or [])
        ok = set(majors) == set(expected) and bool(majors)
        return {"id": vid, "ok": ok, "class_majors": majors, "expect": expected}

    if vid == "spring_boot_floor":
        version = read_spring_boot_version(workspace / "pom.xml")
        major = spring_boot_major(version)
        minimum = int(expect.get("spring_boot_major_min", 3))
        ok = major is not None and major >= minimum
        return {
            "id": vid,
            "ok": ok,
            "spring_boot_version": version,
            "spring_boot_major": major,
            "expect_min": minimum,
        }

    return {"id": vid, "ok": False, "error": f"unknown verifier {vid!r}"}


def run_all_verifiers(
    handover: dict[str, Any],
    *,
    workspace: Path,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
) -> list[dict[str, Any]]:
    results = []
    for verifier in handover.get("goal", {}).get("verifiers") or []:
        if not isinstance(verifier, dict):
            continue
        results.append(
            run_one_verifier(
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


def _tail_lines(text: str, n: int) -> str:
    lines = text.splitlines()
    if len(lines) <= n:
        return text
    return "\n".join(lines[-n:])
