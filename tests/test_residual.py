"""Offline residual graph tests — per-repo from ledger evidence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ledger.core import ledger_run
from migbench_pipeline.observer.core import observe_run
from migbench_pipeline.residual.cli import main as residual_main
from migbench_pipeline.residual.core import residual_run
from migbench_pipeline.residual.errors import ResidualError


class WarningStub:
    check_id = "stub_warning"

    def run(self, workspace_path: Path, *, instance_id: str) -> list[dict]:
        return [
            {
                "check_id": self.check_id,
                "severity": "warning",
                "message": f"warn:{instance_id}",
                "evidence_path": None,
            }
        ]


def _pipeline(fixtures_dir: Path, runs_root: Path, run_id: str, *, warning: bool) -> Path:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id=run_id,
    )
    run_dir = runs_root / run_id
    # Empty checks list avoids default characterize/Java findings for this unit test.
    observe_run(run_dir, checks=[WarningStub()] if warning else [])
    ledger_run(run_dir)
    return run_dir


def test_residual_empty_when_all_ok(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _pipeline(fixtures_dir, runs_root, "rs-ok", warning=False)
    result = residual_run(run_dir)
    graph_path = run_dir / "known-alpha" / "stages" / "residual" / "result.json"
    assert graph_path.is_file()
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    assert result["graphs"][0] == graph
    assert graph["instance_id"] == "known-alpha"
    assert graph["source_artifacts"]["ledger"] == "known-alpha/ledger.json"
    assert graph["nodes"] == []
    assert not (run_dir / "stages" / "residual" / "result.json").exists()
    assert (run_dir / "summary.json").is_file()
    assert residual_main(["--run-dir", str(run_dir)]) == 0


def test_residual_nodes_from_warnings(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _pipeline(fixtures_dir, runs_root, "rs-warn", warning=True)
    result = residual_run(run_dir)
    graph = result["graphs"][0]
    assert len(graph["nodes"]) >= 1
    assert any(n["kind"] == "finding" and n["severity"] == "warning" for n in graph["nodes"])
    assert all(n["instance_id"] == "known-alpha" for n in graph["nodes"])


def test_static_gap_dep_and_reactor(tmp_path: Path) -> None:
    run_dir = tmp_path / "rs-static-gap"
    pkg = run_dir / "known-alpha"
    (pkg / "src" / "workspace").mkdir(parents=True)
    (pkg / "stages" / "ledger").mkdir(parents=True)
    (pkg / "stages" / "ledger" / "result.json").write_text(
        json.dumps(
            {
                "instance_id": "known-alpha",
                "workspace_path": str(pkg / "src" / "workspace"),
                "status": "ok",
                "findings": [
                    {
                        "check_id": "dep_version_gap",
                        "severity": "error",
                        "message": "dependency com.h2database:h2 version 1.4.200 below floor 2.3.232",
                        "evidence_path": "known-alpha/workspace/pom.xml",
                    },
                    {
                        "check_id": "reactor_sibling_resolve",
                        "severity": "error",
                        "message": "multi-module reactor sibling resolve failed",
                        "evidence_path": "known-alpha/rewrite.json",
                    },
                ],
                "error": None,
                "passed": False,
                "evidence": {},
            }
        ),
        encoding="utf-8",
    )
    graph = residual_run(run_dir)["graphs"][0]
    by_check = {n["check_id"]: n for n in graph["nodes"]}
    assert by_check["dep_version_gap"]["kind"] == "static_gap"
    assert by_check["dep_version_gap"]["severity"] == "error"
    assert by_check["reactor_sibling_resolve"]["kind"] == "static_gap"
    assert by_check["reactor_sibling_resolve"]["severity"] == "error"


def test_residual_process_failure_before_findings(tmp_path: Path) -> None:
    run_dir = tmp_path / "rs-fail"
    pkg = run_dir / "x"
    (pkg / "src" / "workspace").mkdir(parents=True)
    (pkg / "stages" / "ledger").mkdir(parents=True, exist_ok=True)
    (pkg / "stages" / "ledger" / "result.json").write_text(
        json.dumps(
            {
                "instance_id": "x",
                "workspace_path": str(pkg / "src" / "workspace"),
                "status": "failed",
                "findings": [
                    {
                        "check_id": "stub",
                        "severity": "warning",
                        "message": "should be after failure",
                        "evidence_path": None,
                    }
                ],
                "error": "missing workspace",
                "passed": False,
                "evidence": {"observe": "x/observe.json"},
            }
        ),
        encoding="utf-8",
    )
    result = residual_run(run_dir)
    graph = result["graphs"][0]
    ids = {n["id"] for n in graph["nodes"]}
    assert "x:process_failure" in ids
    assert any(e["from"] == "x:process_failure" for e in graph["edges"])
    assert (pkg / "stages" / "residual" / "result.json").is_file()


def test_missing_ledger(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(ResidualError, match="no repo packages"):
        residual_run(run_dir)
    assert residual_main(["--run-dir", str(run_dir)]) == 1


def test_cli_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = tmp_path / "x"
    run_dir.mkdir()
    assert residual_main(["--run-dir", str(run_dir)]) == 1
    assert capsys.readouterr().err.strip().startswith("residual error:")
