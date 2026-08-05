"""Unit tests for goal verifier helpers (Surefire counting)."""

from __future__ import annotations

from pathlib import Path

from migbench_agent.tools.goal_checks import (
    count_surefire_tests,
    run_goal_check,
    run_goal_verifiers,
)


def _write_report(dir_path: Path, name: str, n_cases: int) -> None:
    dir_path.mkdir(parents=True, exist_ok=True)
    cases = "".join(
        f'<testcase classname="C" name="t{i}"/>' for i in range(n_cases)
    )
    (dir_path / f"TEST-{name}.xml").write_text(
        f'<?xml version="1.0"?><testsuite>{cases}</testsuite>',
        encoding="utf-8",
    )


def test_count_surefire_none(tmp_path: Path) -> None:
    assert count_surefire_tests(tmp_path) == (0, "none")


def test_count_surefire_empty_xml(tmp_path: Path) -> None:
    reports = tmp_path / "mod" / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-Empty.xml").write_text(
        '<?xml version="1.0"?><testsuite></testsuite>',
        encoding="utf-8",
    )
    assert count_surefire_tests(tmp_path) == (0, "empty")


def test_count_surefire_multi_module_ok(tmp_path: Path) -> None:
    _write_report(tmp_path / "a" / "target" / "surefire-reports", "A", 2)
    _write_report(tmp_path / "b" / "target" / "surefire-reports", "B", 3)
    # Root-only path must not be required
    assert not (tmp_path / "target" / "surefire-reports").exists()
    assert count_surefire_tests(tmp_path) == (5, "ok")


def test_dependency_floors_verifier_fails_on_gap(tmp_path: Path) -> None:
    from migbench_pipeline.util.dependency_floors import load_floors

    floor = load_floors()["org.slf4j:slf4j-api"]
    (tmp_path / "pom.xml").write_text(
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <dependencies>
            <dependency>
              <groupId>org.slf4j</groupId>
              <artifactId>slf4j-api</artifactId>
              <version>1.7.36</version>
            </dependency>
          </dependencies>
        </project>
        """.strip()
        + "\n",
        encoding="utf-8",
    )
    result = run_goal_check(
        {"id": "dependency_floors", "expect": {"floor_gaps_empty": True}},
        workspace=tmp_path,
    )
    assert result["ok"] is False
    assert result["error_type"] == "DEPENDENCY_FLOOR_GAPS"
    assert any(g["gav"] == "org.slf4j:slf4j-api" for g in result["gaps"])
    assert any(g["to_version"] == floor for g in result["gaps"])


def test_run_goal_verifiers_always_includes_dependency_floors(
    tmp_path: Path,
) -> None:
    handover = {
        "goal": {
            "verifiers": [
                {
                    "id": "mvn_verify",
                    "command": "true",
                    "expect": {"exit_code": 0, "num_tests_min": 0},
                },
                {
                    "id": "class_majors",
                    "expect": {"class_majors": [61]},
                },
            ]
        }
    }
    results = run_goal_verifiers(
        handover,
        workspace=tmp_path,
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
    )
    by_id = {r["id"]: r for r in results}
    assert "dependency_floors" in by_id
    assert by_id["dependency_floors"]["ok"] is True
