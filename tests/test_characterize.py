"""Offline characterize tests (stub Maven runner)."""

from __future__ import annotations

import json
from pathlib import Path

from migbench_pipeline.characterize.core import characterize_run
from migbench_pipeline.characterize.runner import CharacterizeExecResult
from migbench_pipeline.characterize.surefire import parse_surefire_reports
from migbench_pipeline.ingest.core import ingest_instances


class StubCharacterizeRunner:
    def __init__(self, exit_code: int = 0) -> None:
        self.exit_code = exit_code
        self.calls: list[str] = []

    def run(
        self, project_dir: Path, *, label: str, log_dir: Path
    ) -> CharacterizeExecResult:
        self.calls.append(label)
        reports = project_dir / "target" / "surefire-reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "TEST-Demo.xml").write_text(
            """<?xml version="1.0"?>
            <testsuite>
              <testcase classname="com.demo.A" name="ok"/>
              <testcase classname="com.demo.B" name="bad">
                <error message="boom"/>
              </testcase>
            </testsuite>
            """,
            encoding="utf-8",
        )
        return CharacterizeExecResult(
            exit_code=self.exit_code,
            log_relpath="logs/maven/stub.log",
            error_tail="stub error" if self.exit_code else "",
        )


def test_parse_surefire(tmp_path: Path) -> None:
    reports = tmp_path / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-X.xml").write_text(
        """<?xml version="1.0"?>
        <testsuite>
          <testcase classname="C" name="t1"/>
          <testcase classname="C" name="t2"><failure message="x"/></testcase>
        </testsuite>
        """,
        encoding="utf-8",
    )
    rows = parse_surefire_reports(tmp_path)
    assert len(rows) == 2
    assert rows[0]["status"] == "passed"
    assert rows[1]["status"] == "failed"


def test_parse_surefire_multi_module(tmp_path: Path) -> None:
    """Reports under module/target/surefire-reports must be counted."""
    for mod, names in (("client", ("t1",)), ("server", ("t2", "t3"))):
        reports = tmp_path / mod / "target" / "surefire-reports"
        reports.mkdir(parents=True)
        cases = "".join(
            f'<testcase classname="{mod}" name="{n}"/>' for n in names
        )
        (reports / f"TEST-{mod}.xml").write_text(
            f'<?xml version="1.0"?><testsuite>{cases}</testsuite>',
            encoding="utf-8",
        )
    rows = parse_surefire_reports(tmp_path)
    assert len(rows) == 3
    assert {r["name"] for r in rows} == {"t1", "t2", "t3"}


def test_characterize_baseline_and_workspace(
    fixtures_dir: Path, runs_root: Path
) -> None:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="char-1",
    )
    run_dir = runs_root / "char-1"
    stub = StubCharacterizeRunner(exit_code=1)
    out = characterize_run(run_dir, target="baseline", runner=stub)
    assert out["target"] == "baseline"
    path = run_dir / "known-alpha" / "stages" / "characterize_baseline" / "result.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["exit_code"] == 1
    assert data["tests_passed"] == 1
    assert data["tests_failed"] == 1
    assert data["log_path"] == "known-alpha/logs/maven/stub.log"

    stub2 = StubCharacterizeRunner(exit_code=0)
    characterize_run(run_dir, target="workspace", runner=stub2)
    assert (run_dir / "known-alpha" / "stages" / "characterize_workspace" / "result.json").is_file()
