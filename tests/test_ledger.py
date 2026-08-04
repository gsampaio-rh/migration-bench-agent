"""Offline ledger tests — per-repo observe → ledger."""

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
    result = ledger_run(run_dir)
    entry_path = run_dir / "known-alpha" / "stages" / "ledger" / "result.json"
    assert entry_path.is_file()
    on_disk = json.loads(entry_path.read_text(encoding="utf-8"))
    assert result["entries"][0] == on_disk
    assert on_disk["passed"] is True
    assert on_disk["status"] == "ok"
    assert on_disk["evidence"]["observe"] == "known-alpha/observe.json"
    assert not (run_dir / "stages" / "ledger" / "result.json").exists()
    assert (run_dir / "summary.json").is_file()
    assert ledger_main(["--run-dir", str(run_dir)]) == 0


def test_ledger_findings_not_passed(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_observed(fixtures_dir, runs_root, "ld-warn", warning=True)
    ledger = ledger_run(run_dir)
    assert ledger["entries"][0]["passed"] is False
    assert ledger["entries"][0]["status"] == "findings"


def test_missing_observe(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(LedgerError, match="no repo packages"):
        ledger_run(run_dir)
    assert ledger_main(["--run-dir", str(run_dir)]) == 1


def test_ignores_eval_report(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_observed(fixtures_dir, runs_root, "ld-no-eval")
    (run_dir / "eval_report.json").write_text('{"should":"not matter"}', encoding="utf-8")
    ledger = ledger_run(run_dir)
    assert ledger["entries"][0]["passed"] is True
    assert not (run_dir / "known-alpha" / "stages" / "ledger" / "result.json").read_text(
        encoding="utf-8"
    ).startswith('{"should"')
    assert (run_dir / "eval_report.json").is_file()


def test_cli_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = tmp_path / "x"
    run_dir.mkdir()
    assert ledger_main(["--run-dir", str(run_dir)]) == 1
    assert capsys.readouterr().err.strip().startswith("ledger error:")
