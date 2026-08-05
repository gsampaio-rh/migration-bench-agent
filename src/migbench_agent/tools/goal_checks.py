"""Goal-verifier I/O: single checks and the full ``goal.verifiers`` suite.

Used by named check tools and by ``policy.yield_completion`` (predicates only).
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable

from migbench_agent.config import mvn_timeout_sec
from migbench_agent.tools.maven_parse import enrich_failure_observation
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


def run_goal_check(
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
        result: dict[str, Any] = {
            "id": vid,
            "ok": ok,
            "exit_code": exit_code,
            "stdout_tail": _tail_lines(stdout, 40),
            "stderr_tail": _tail_lines(stderr, 40),
        }
        if not ok:
            result = enrich_failure_observation(
                result, stdout=stdout, stderr=stderr, exit_code=exit_code
            )
        return result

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


def _tail_lines(text: str, n: int) -> str:
    lines = text.splitlines()
    if len(lines) <= n:
        return text
    return "\n".join(lines[-n:])
