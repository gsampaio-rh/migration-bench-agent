"""Offline ledger tests — observer-backed, before eval."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ledger.cli import main as ledger_main
from migbench_pipeline.ledger.core import ledger_run
from migbench_pipeline.ledger.errors import LedgerError
from migbench_pipeline.observer.core import observe_run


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


def _make_observed(
    fixtures_dir: Path, runs_root: Path, run_id: str, *, warning: bool = False
) -> Path:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id=run_id,
    )
    run_dir = runs_root / run_id
    if warning:
        observe_run(run_dir, checks=[WarningStub()])
    else:
        observe_run(run_dir)
    return run_dir


def test_ledger_from_observer_ok(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_observed(fixtures_dir, runs_root, "ld-ok")
    ledger = ledger_run(run_dir)
    assert ledger == json.loads((run_dir / "ledger.json").read_text(encoding="utf-8"))
    assert set(ledger) == {"run_id", "entries", "source_artifacts", "completed_at"}
    assert ledger["source_artifacts"]["observer_report"] == "observer_report.json"
    assert "nodes" not in ledger and "edges" not in ledger
    entry = ledger["entries"][0]
    assert entry["passed"] is True
    assert entry["status"] == "ok"
    assert entry["evidence"]["observer_report"] == "observer_report.json"
    assert ledger_main(["--run-dir", str(run_dir)]) == 0


def test_ledger_findings_not_passed(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_observed(fixtures_dir, runs_root, "ld-warn", warning=True)
    ledger = ledger_run(run_dir)
    assert ledger["entries"][0]["passed"] is False
    assert ledger["entries"][0]["status"] == "findings"


def test_missing_observer_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(LedgerError, match="missing observer_report"):
        ledger_run(run_dir)
    assert not (run_dir / "ledger.json").exists()
    assert ledger_main(["--run-dir", str(run_dir)]) == 1


def test_ignores_eval_report(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_observed(fixtures_dir, runs_root, "ld-no-eval")
    (run_dir / "eval_report.json").write_text('{"should":"not matter"}', encoding="utf-8")
    ledger = ledger_run(run_dir)
    assert ledger["entries"][0]["passed"] is True
    assert "eval_report" not in json.dumps(ledger["source_artifacts"])


def test_cli_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = tmp_path / "x"
    run_dir.mkdir()
    assert ledger_main(["--run-dir", str(run_dir)]) == 1
    assert capsys.readouterr().err.strip().startswith("ledger error:")
