"""Offline residual graph tests — from ledger evidence, no LLM execution."""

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
    observe_run(run_dir, checks=[WarningStub()] if warning else None)
    ledger_run(run_dir)
    return run_dir


def test_residual_empty_when_all_ok(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _pipeline(fixtures_dir, runs_root, "rs-ok", warning=False)
    graph = residual_run(run_dir)
    assert graph == json.loads((run_dir / "residual_graph.json").read_text(encoding="utf-8"))
    assert set(graph) == {"run_id", "nodes", "edges", "source_artifacts", "completed_at"}
    # Default observe may emit info findings only → no residual nodes
    assert all(n["severity"] in {"warning", "error"} for n in graph["nodes"])
    assert graph["source_artifacts"]["ledger"] == "ledger.json"
    assert residual_main(["--run-dir", str(run_dir)]) == 0


def test_residual_nodes_from_warnings(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _pipeline(fixtures_dir, runs_root, "rs-warn", warning=True)
    graph = residual_run(run_dir)
    assert len(graph["nodes"]) >= 1
    assert any(n["kind"] == "finding" and n["severity"] == "warning" for n in graph["nodes"])
    assert all(n["instance_id"] == "known-alpha" for n in graph["nodes"])


def test_residual_process_failure_before_findings(tmp_path: Path) -> None:
    run_dir = tmp_path / "rs-fail"
    run_dir.mkdir()
    (run_dir / "ledger.json").write_text(
        json.dumps(
            {
                "run_id": "rs-fail",
                "entries": [
                    {
                        "instance_id": "x",
                        "workspace_path": "/tmp/x",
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
                        "evidence": {"observer_report": "observer_report.json"},
                    }
                ],
                "source_artifacts": {"observer_report": "observer_report.json"},
                "completed_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    graph = residual_run(run_dir)
    ids = {n["id"] for n in graph["nodes"]}
    assert "x:process_failure" in ids
    assert any(e["from"] == "x:process_failure" for e in graph["edges"])


def test_missing_ledger(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(ResidualError, match="missing ledger"):
        residual_run(run_dir)
    assert residual_main(["--run-dir", str(run_dir)]) == 1


def test_cli_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = tmp_path / "x"
    run_dir.mkdir()
    assert residual_main(["--run-dir", str(run_dir)]) == 1
    assert capsys.readouterr().err.strip().startswith("residual error:")
