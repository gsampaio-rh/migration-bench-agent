"""Built-in deterministic CheckRunner implementations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from migbench_pipeline.run_layout import (
    CHARACTERIZE_BASELINE_NAME,
    CHARACTERIZE_WORKSPACE_NAME,
    REWRITE_NAME,
    read_repo_json,
    rewrite_diff_rel,
    workspace_dir,
)
from migbench_pipeline.util.dependency_floors import find_dependency_floor_gaps
from migbench_pipeline.util.pom_inspect import (
    class_majors,
    looks_like_spring_pom_text,
    read_spring_boot_version,
    spring_boot_major,
)

REQUIRED_MAJOR = 61


class WorkspacePresentCheck:
    """Placeholder check_id for CLI default order; missing paths are process failures."""

    check_id = "workspace_present"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        return []


class RewriteDiffPresentCheck:
    """Observe rewrite diff evidence from per-repo ``rewrite.json``."""

    check_id = "rewrite_diff_present"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        rewrite = read_repo_json(self._run_dir, instance_id, REWRITE_NAME)
        if rewrite is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": "rewrite.json not recorded for this repo",
                    "evidence_path": None,
                }
            ]

        status = rewrite.get("status")
        diff_rel = rewrite_diff_rel(instance_id)
        diff_exists = (self._run_dir / diff_rel).is_file()

        if status == "changed":
            if diff_exists:
                return [
                    {
                        "check_id": self.check_id,
                        "severity": "info",
                        "message": "rewrite status=changed and diff artifact present",
                        "evidence_path": diff_rel,
                    }
                ]
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": "rewrite status=changed but diff artifact missing",
                    "evidence_path": None,
                }
            ]

        return []


class Java17BytecodeCheck:
    check_id = "java17_bytecode"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        char = read_repo_json(
            self._run_dir, instance_id, CHARACTERIZE_WORKSPACE_NAME
        )
        evidence = (
            f"{instance_id}/{CHARACTERIZE_WORKSPACE_NAME}" if char else None
        )
        if char is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": (
                        "characterize_workspace.json not present; "
                        "bytecode majors not assessed"
                    ),
                    "evidence_path": None,
                }
            ]
        majors = list(char.get("compiled_majors") or [])
        if not majors:
            majors = class_majors(workspace_dir(self._run_dir, instance_id))
        if not majors:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": "no compiled class majors found under workspace/target",
                    "evidence_path": evidence,
                }
            ]
        if set(majors) != {REQUIRED_MAJOR}:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "error",
                    "message": (
                        f"compiled majors {majors} != required {{{REQUIRED_MAJOR}}}"
                    ),
                    "evidence_path": evidence,
                }
            ]
        return [
            {
                "check_id": self.check_id,
                "severity": "info",
                "message": f"compiled majors match Java 17 ({REQUIRED_MAJOR})",
                "evidence_path": evidence,
            }
        ]


class SpringBootMajorCheck:
    check_id = "spring_boot_major"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        pom = workspace_path / "pom.xml"
        if not pom.is_file():
            return []
        text = pom.read_text(encoding="utf-8", errors="replace")
        if not looks_like_spring_pom_text(text):
            return []
        version = read_spring_boot_version(pom)
        major = spring_boot_major(version)
        evidence = f"{instance_id}/workspace/pom.xml"
        if major is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": "Spring detected but Boot version not parsed from POM",
                    "evidence_path": evidence,
                }
            ]
        if major < 3:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "error",
                    "message": (
                        f"Spring Boot major {major} (< 3); version={version!r}"
                    ),
                    "evidence_path": evidence,
                }
            ]
        return [
            {
                "check_id": self.check_id,
                "severity": "info",
                "message": f"Spring Boot version {version} (major {major})",
                "evidence_path": evidence,
            }
        ]


class SpringUpgradeNoopCheck:
    check_id = "spring_upgrade_noop"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        rewrite = read_repo_json(self._run_dir, instance_id, REWRITE_NAME)
        if not rewrite or not rewrite.get("spring_detected"):
            return []
        before = rewrite.get("spring_boot_version_before")
        after = rewrite.get("spring_boot_version_after")
        passes = rewrite.get("passes") or []
        spring_pass = next((p for p in passes if p.get("name") == "spring"), None)
        evidence = f"{instance_id}/{REWRITE_NAME}"
        if spring_pass is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": "Spring detected but no spring rewrite pass recorded",
                    "evidence_path": evidence,
                }
            ]
        if spring_pass.get("exit_code") not in (0, None) and spring_pass.get("error"):
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": (
                        "Spring rewrite pass failed: "
                        f"{(spring_pass.get('error') or '')[:200]}"
                    ),
                    "evidence_path": evidence,
                }
            ]
        before_major = spring_boot_major(before if isinstance(before, str) else None)
        after_major = spring_boot_major(after if isinstance(after, str) else None)
        if before_major is not None and before_major < 3 and (
            after_major is None or after_major < 3
        ):
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": (
                        "Spring upgrade noop or incomplete: "
                        f"before={before!r} after={after!r}"
                    ),
                    "evidence_path": evidence,
                }
            ]
        if not spring_pass.get("changes_detected") and (
            before_major is not None and before_major < 3
        ):
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": "Spring rewrite pass reported no POM changes",
                    "evidence_path": evidence,
                }
            ]
        return []


class DepVersionGapCheck:
    """Read-only: GAVs still below vendored dependency floors."""

    check_id = "dep_version_gap"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        gaps = find_dependency_floor_gaps(workspace_path)
        if not gaps:
            return []
        findings: list[dict[str, Any]] = []
        for gap in gaps:
            gav = gap["gav"]
            observed = gap["from_version"]
            floor = gap["to_version"]
            findings.append(
                {
                    "check_id": self.check_id,
                    "severity": "error",
                    "message": (
                        f"dependency {gav} version {observed} below floor {floor}"
                    ),
                    "evidence_path": f"{instance_id}/workspace/pom.xml",
                }
            )
        return findings


class ReactorSiblingResolveCheck:
    """Multi-module reactor install hygiene failure → residual for agent."""

    check_id = "reactor_sibling_resolve"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        rewrite = read_repo_json(self._run_dir, instance_id, REWRITE_NAME)
        if rewrite is None:
            return []
        hygiene = rewrite.get("reactor_hygiene")
        if not isinstance(hygiene, dict):
            return []
        if hygiene.get("multi_module") is True and hygiene.get("ok") is False:
            err = hygiene.get("error") or "reactor install failed"
            return [
                {
                    "check_id": self.check_id,
                    "severity": "error",
                    "message": (
                        "multi-module reactor sibling resolve failed: "
                        f"{str(err)[:200]}"
                    ),
                    "evidence_path": f"{instance_id}/{REWRITE_NAME}",
                }
            ]
        return []


class BaselineTestsCheck:
    check_id = "baseline_tests"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        char = read_repo_json(
            self._run_dir, instance_id, CHARACTERIZE_BASELINE_NAME
        )
        if char is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": "characterize_baseline.json not present",
                    "evidence_path": None,
                }
            ]
        evidence = f"{instance_id}/{CHARACTERIZE_BASELINE_NAME}"
        exit_code = char.get("exit_code")
        failed = int(char.get("tests_failed") or 0)
        if exit_code not in (0, None) or failed > 0:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": (
                        f"baseline tests already red exit={exit_code} "
                        f"failed={failed}"
                    ),
                    "evidence_path": evidence,
                }
            ]
        return [
            {
                "check_id": self.check_id,
                "severity": "info",
                "message": (
                    f"baseline tests green "
                    f"passed={char.get('tests_passed', 0)}"
                ),
                "evidence_path": evidence,
            }
        ]


class WorkspaceTestsCheck:
    check_id = "workspace_tests"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        char = read_repo_json(
            self._run_dir, instance_id, CHARACTERIZE_WORKSPACE_NAME
        )
        if char is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": "characterize_workspace.json not present",
                    "evidence_path": None,
                }
            ]
        evidence = f"{instance_id}/{CHARACTERIZE_WORKSPACE_NAME}"
        findings: list[dict[str, Any]] = []
        for test in char.get("tests") or []:
            if not isinstance(test, dict):
                continue
            if test.get("status") not in {"failed", "error"}:
                continue
            classname = test.get("class") or "unknown"
            name = test.get("name") or "unknown"
            msg = test.get("message") or test.get("status")
            findings.append(
                {
                    "check_id": self.check_id,
                    "severity": "error",
                    "message": f"{classname}#{name}: {msg}"[:400],
                    "evidence_path": evidence,
                }
            )
        if findings:
            return findings
        exit_code = char.get("exit_code")
        if exit_code not in (0, None):
            return [
                {
                    "check_id": self.check_id,
                    "severity": "error",
                    "message": (
                        f"workspace mvn test exit={exit_code} "
                        f"(no surefire rows parsed)"
                    ),
                    "evidence_path": evidence,
                }
            ]
        return [
            {
                "check_id": self.check_id,
                "severity": "info",
                "message": "workspace tests green",
                "evidence_path": evidence,
            }
        ]


class RegressionVsBaselineCheck:
    check_id = "regression_vs_baseline"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        baseline = read_repo_json(
            self._run_dir, instance_id, CHARACTERIZE_BASELINE_NAME
        )
        workspace = read_repo_json(
            self._run_dir, instance_id, CHARACTERIZE_WORKSPACE_NAME
        )
        if baseline is None or workspace is None:
            return []
        base_map = _test_map(baseline.get("tests") or [])
        work_map = _test_map(workspace.get("tests") or [])
        evidence = f"{instance_id}/{CHARACTERIZE_WORKSPACE_NAME}"
        findings: list[dict[str, Any]] = []
        for key, base_status in base_map.items():
            work_status = work_map.get(key)
            if work_status is None:
                continue
            if base_status == "passed" and work_status in {"failed", "error"}:
                findings.append(
                    {
                        "check_id": self.check_id,
                        "severity": "error",
                        "message": (
                            f"regression {key[0]}#{key[1]}: "
                            f"{base_status}→{work_status}"
                        ),
                        "evidence_path": evidence,
                    }
                )
        if findings:
            return findings
        return [
            {
                "check_id": self.check_id,
                "severity": "info",
                "message": "no pass→fail regressions vs baseline",
                "evidence_path": evidence,
            }
        ]


def _test_map(tests: list[Any]) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for test in tests:
        if not isinstance(test, dict):
            continue
        key = (str(test.get("class") or ""), str(test.get("name") or ""))
        status = str(test.get("status") or "")
        if key[0] or key[1]:
            out[key] = status
    return out


def default_checks(run_dir: Path) -> list[Any]:
    return [
        WorkspacePresentCheck(),
        RewriteDiffPresentCheck(run_dir),
        Java17BytecodeCheck(run_dir),
        DepVersionGapCheck(),
        ReactorSiblingResolveCheck(run_dir),
        SpringBootMajorCheck(run_dir),
        SpringUpgradeNoopCheck(run_dir),
        BaselineTestsCheck(run_dir),
        WorkspaceTestsCheck(run_dir),
        RegressionVsBaselineCheck(run_dir),
    ]
