"""Goal-verifier I/O: single checks and the full ``goal.verifiers`` suite.

Used by named check tools and by ``policy.yield_completion`` (predicates only).
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable

from migbench_agent.config import mvn_timeout_sec
from migbench_agent.tools.compile_steer import maven_failure_next_actions
from migbench_agent.tools.maven_parse import enrich_failure_observation
from migbench_pipeline.characterize.surefire import (
    parse_surefire_reports,
    surefire_report_xmls,
)
from migbench_pipeline.util.dependency_floors import find_dependency_floor_gaps
from migbench_pipeline.util.pom_inspect import (
    class_majors,
    read_spring_boot_version,
    spring_boot_major,
)

DEPENDENCY_FLOORS_ID = "dependency_floors"
_DEPENDENCY_FLOORS_VERIFIER = {
    "id": DEPENDENCY_FLOORS_ID,
    "command": None,
    "expect": {"floor_gaps_empty": True},
}

ShellRunner = Callable[[str, Path, int], tuple[int, str, str]]

ZERO_TESTS_DISCOVERED = "ZERO_TESTS_DISCOVERED"

_ZERO_TESTS_NEXT = [
    "inspect_pom / junit + surefire deps (JUnit4 on Boot3 → vintage or JUnit5)",
    "fix test discovery; re-run mvn_verify",
    "do not yield until num_tests>0",
]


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


def count_surefire_tests(workspace: Path) -> tuple[int, str]:
    """Return (testcase count, reports status: none|empty|ok).

    Scans every module ``**/target/surefire-reports/TEST-*.xml`` (not Failsafe).
    """
    xml_files = surefire_report_xmls(workspace)
    if not xml_files:
        return 0, "none"
    rows = parse_surefire_reports(workspace)
    if not rows:
        return 0, "empty"
    return len(rows), "ok"


def run_goal_verifiers(
    handover: dict[str, Any],
    *,
    workspace: Path,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
    num_tests_override: int | None = None,
) -> list[dict[str, Any]]:
    """Run every ``goal.verifiers`` entry (mvn_verify, class_majors, …).

    Always includes a live ``dependency_floors`` check so copied/old handovers
    cannot yield green while Amazon would fail on dep versions.
    """
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for verifier in handover.get("goal", {}).get("verifiers") or []:
        if not isinstance(verifier, dict):
            continue
        vid = verifier.get("id")
        if isinstance(vid, str):
            seen_ids.add(vid)
        results.append(
            run_goal_check(
                verifier,
                workspace=workspace,
                shell_runner=shell_runner,
                majors_override=majors_override,
                mvn_exit_override=mvn_exit_override,
                num_tests_override=num_tests_override,
            )
        )
    if DEPENDENCY_FLOORS_ID not in seen_ids:
        results.append(
            run_goal_check(
                dict(_DEPENDENCY_FLOORS_VERIFIER),
                workspace=workspace,
                shell_runner=shell_runner,
                majors_override=majors_override,
                mvn_exit_override=mvn_exit_override,
                num_tests_override=num_tests_override,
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
    num_tests_override: int | None = None,
) -> dict[str, Any]:
    runner = shell_runner or default_shell_runner
    vid = verifier.get("id")
    expect = verifier.get("expect") or {}

    if vid == "mvn_verify":
        return _run_mvn_verify(
            verifier,
            expect=expect,
            workspace=workspace,
            runner=runner,
            mvn_exit_override=mvn_exit_override,
            num_tests_override=num_tests_override,
        )

    if vid == "class_majors":
        majors = (
            list(majors_override)
            if majors_override is not None
            else class_majors(workspace)
        )
        expected = list(expect.get("class_majors") or [])
        ok = set(majors) == set(expected) and bool(majors)
        result = {
            "id": vid,
            "ok": ok,
            "class_majors": majors,
            "expect": expected,
        }
        if not ok:
            result["error_type"] = "CLASS_MAJORS_MISMATCH"
            result["next_actions"] = [
                "inspect_pom / compiler release; rebuild",
                "run check_class_majors",
            ]
        return result

    if vid == "spring_boot_floor":
        version = read_spring_boot_version(workspace / "pom.xml")
        major = spring_boot_major(version)
        minimum = int(expect.get("spring_boot_major_min", 3))
        ok = major is not None and major >= minimum
        result = {
            "id": vid,
            "ok": ok,
            "spring_boot_version": version,
            "spring_boot_major": major,
            "expect_min": minimum,
        }
        if not ok:
            result["error_type"] = "SPRING_BOOT_FLOOR"
            result["next_actions"] = [
                "inspect_pom; bump Spring Boot major if required",
                "run check_spring_boot_floor",
            ]
        return result

    if vid == DEPENDENCY_FLOORS_ID:
        gaps = find_dependency_floor_gaps(workspace)
        ok = not gaps
        result: dict[str, Any] = {
            "id": vid,
            "ok": ok,
            "gaps": gaps,
            "gap_count": len(gaps),
        }
        if not ok:
            shown = [
                f"{g.get('gav')} {g.get('from_version')} → {g.get('to_version')}"
                for g in gaps[:5]
            ]
            result["error_type"] = "DEPENDENCY_FLOOR_GAPS"
            result["next_actions"] = [
                "bump POM versions to floors: " + "; ".join(shown),
                "re-run mvn_verify / yield only when floor gaps are empty",
            ]
        return result

    return {"id": vid, "ok": False, "error": f"unknown verifier {vid!r}"}


def _run_mvn_verify(
    verifier: dict[str, Any],
    *,
    expect: dict[str, Any],
    workspace: Path,
    runner: ShellRunner,
    mvn_exit_override: int | None,
    num_tests_override: int | None,
) -> dict[str, Any]:
    if mvn_exit_override is not None:
        exit_code = mvn_exit_override
        stdout, stderr = "", ""
    else:
        command = verifier.get("command") or "mvn clean verify"
        exit_code, stdout, stderr = runner(
            str(command), workspace, mvn_timeout_sec()
        )

    expect_exit = int(expect.get("exit_code", 0))
    min_tests = int(expect.get("num_tests_min", 1))

    if num_tests_override is not None:
        num_tests = int(num_tests_override)
        reports_status = "override"
    else:
        num_tests, reports_status = count_surefire_tests(workspace)

    exit_ok = exit_code == expect_exit
    tests_ok = num_tests >= min_tests
    ok = exit_ok and tests_ok

    result: dict[str, Any] = {
        "id": "mvn_verify",
        "ok": ok,
        "exit_code": exit_code,
        "num_tests": num_tests,
        "surefire_reports": reports_status,
        "stdout_tail": _tail_lines(stdout, 40),
        "stderr_tail": _tail_lines(stderr, 40),
    }

    if not exit_ok:
        result = enrich_failure_observation(
            result, stdout=stdout, stderr=stderr, exit_code=exit_code
        )
        result["error_type"] = result.get("error_type") or "MVN_VERIFY_FAILED"
        result["next_actions"] = maven_failure_next_actions(
            result.get("error_signature")
            if isinstance(result.get("error_signature"), dict)
            else None,
            surefire_failures=(
                result.get("surefire_failures")
                if isinstance(result.get("surefire_failures"), list)
                else None
            ),
        )
        return result

    if not tests_ok:
        result["error_type"] = ZERO_TESTS_DISCOVERED
        result["error_signature"] = {
            "kind": ZERO_TESTS_DISCOVERED,
            "num_tests": num_tests,
            "surefire_reports": reports_status,
        }
        result["next_actions"] = list(_ZERO_TESTS_NEXT)
        return result

    return result


def _tail_lines(text: str, n: int) -> str:
    lines = text.splitlines()
    if len(lines) <= n:
        return text
    return "\n".join(lines[-n:])
