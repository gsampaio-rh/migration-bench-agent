"""Offline observer tests (no network, no LLM, no eval imports)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.observer.cli import main as observe_main
from migbench_pipeline.observer.core import observe_run
from migbench_pipeline.observer.errors import ObserveError

REPO_ROOT = Path(__file__).resolve().parents[1]
OBSERVER_SRC = REPO_ROOT / "src" / "migbench_pipeline" / "observer"


class WarningStub:
    check_id = "stub_warning"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        return [
            {
                "check_id": self.check_id,
                "severity": "warning",
                "message": f"warn:{instance_id}",
                "evidence_path": None,
            }
        ]


class BoomStub:
    check_id = "stub_boom"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        raise RuntimeError("check boom")


def _make_run(
    fixtures_dir: Path, runs_root: Path, instance_ids: list[str], run_id: str
) -> Path:
    ingest_instances(
        instance_ids,
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id=run_id,
    )
    return runs_root / run_id


def test_default_ok_with_rewrite_absent(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-ok")
    report = observe_run(run_dir)
    on_disk = json.loads(
        (run_dir / "known-alpha" / "stages" / "observe" / "result.json").read_text(encoding="utf-8")
    )
    assert report["workspaces"][0] == on_disk
    assert report["checks_run"][0] == "workspace_present"
    assert report["checks_run"][1] == "rewrite_diff_present"
    assert "java17_bytecode" in report["checks_run"]
    assert "workspace_tests" in report["checks_run"]
    entry = report["workspaces"][0]
    assert entry["status"] == "ok"
    assert entry["error"] is None
    assert any(
        f["check_id"] == "rewrite_diff_present" and "not recorded" in f["message"]
        for f in entry["findings"]
    )
    assert not (run_dir / "observer_report.json").exists()
    assert (run_dir / "summary.json").is_file()
    assert observe_main(["--run-dir", str(run_dir)]) == 0


def test_stub_warning_status_findings_exit_zero(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-warn")
    report = observe_run(run_dir, checks=[WarningStub()])
    assert report["workspaces"][0]["status"] == "findings"
    assert observe_main(["--run-dir", str(run_dir)], checks=[WarningStub()]) == 0


def test_missing_workspace_failed(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-missing")
    ingest_path = run_dir / "known-alpha" / "stages" / "ingest" / "result.json"
    ingest = json.loads(ingest_path.read_text(encoding="utf-8"))
    ingest["workspace_path"] = str(run_dir / "gone")
    ingest_path.write_text(json.dumps(ingest), encoding="utf-8")
    report = observe_run(run_dir)
    entry = report["workspaces"][0]
    assert entry["status"] == "failed"
    assert "does not exist" in (entry["error"] or "")
    assert observe_main(["--run-dir", str(run_dir)]) == 1


def test_check_exception_failed(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-boom")
    report = observe_run(run_dir, checks=[BoomStub()])
    entry = report["workspaces"][0]
    assert entry["status"] == "failed"
    assert entry["findings"] == []
    assert "check boom" in (entry["error"] or "")
    assert observe_main(["--run-dir", str(run_dir)], checks=[BoomStub()]) == 1


def test_empty_run_no_packages(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty-ws"
    run_dir.mkdir()
    with pytest.raises(ObserveError, match="no repo packages"):
        observe_run(run_dir)
    assert not (run_dir / "known-alpha" / "stages" / "observe" / "result.json").exists()


def test_rewrite_changed_missing_diff_warning(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-nodiff")
    (run_dir / "known-alpha" / "stages" / "rewrite").mkdir(parents=True, exist_ok=True)
    (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").write_text(
        json.dumps(
            {
                "instance_id": "known-alpha",
                "workspace_path": str(run_dir / "known-alpha" / "src" / "workspace"),
                "status": "changed",
                "diff_path": "known-alpha/artifacts/rewrite.diff",
                "error": None,
            }
        ),
        encoding="utf-8",
    )
    report = observe_run(run_dir)
    entry = report["workspaces"][0]
    assert entry["status"] == "findings"
    assert any(
        f["check_id"] == "rewrite_diff_present" and f["severity"] == "warning"
        for f in entry["findings"]
    )


def test_rewrite_changed_with_diff_info(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-diff")
    diff = run_dir / "known-alpha" / "artifacts" / "rewrite.diff"
    diff.write_text("--- a\n+++ b\n", encoding="utf-8")
    (run_dir / "known-alpha" / "stages" / "rewrite").mkdir(parents=True, exist_ok=True)
    (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").write_text(
        json.dumps(
            {
                "instance_id": "known-alpha",
                "workspace_path": str(run_dir / "known-alpha" / "src" / "workspace"),
                "status": "changed",
                "diff_path": "known-alpha/artifacts/rewrite.diff",
                "error": None,
            }
        ),
        encoding="utf-8",
    )
    report = observe_run(run_dir)
    entry = report["workspaces"][0]
    assert entry["status"] == "ok"
    assert any(
        f["check_id"] == "rewrite_diff_present"
        and f["severity"] == "info"
        and f["evidence_path"] == "known-alpha/artifacts/rewrite.diff"
        for f in entry["findings"]
    )


def test_invalid_rewrite_json_treated_as_absent(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-bad-rw")
    (run_dir / "known-alpha" / "stages" / "rewrite").mkdir(parents=True, exist_ok=True)
    (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").write_text("not-json{{{", encoding="utf-8")
    report = observe_run(run_dir)
    assert report["workspaces"][0]["status"] == "ok"
    assert any(
        "not recorded" in f["message"] for f in report["workspaces"][0]["findings"]
    )


def test_rerun_overwrites(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-rerun")
    first = observe_run(run_dir, checks=[])
    (run_dir / "known-alpha" / "stages" / "observe").mkdir(parents=True, exist_ok=True)
    (run_dir / "known-alpha" / "stages" / "observe" / "result.json").write_text(
        '{"stale": true}\n', encoding="utf-8"
    )
    second = observe_run(run_dir, checks=[WarningStub()])
    on_disk = json.loads(
        (run_dir / "known-alpha" / "stages" / "observe" / "result.json").read_text(encoding="utf-8")
    )
    assert "stale" not in on_disk
    assert second["workspaces"][0] == on_disk
    assert on_disk["status"] == "findings"


def test_ignores_eval_report_presence(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-ignore-eval")
    first = observe_run(run_dir, checks=[])
    first_disk = (run_dir / "known-alpha" / "stages" / "observe" / "result.json").read_text(encoding="utf-8")
    (run_dir / "eval_report.json").write_text("not-json-junk{{{", encoding="utf-8")
    second = observe_run(run_dir, checks=[])
    assert first["workspaces"] == second["workspaces"]
    assert (run_dir / "known-alpha" / "stages" / "observe" / "result.json").read_text(encoding="utf-8") == first_disk


def test_no_eval_imports_in_observer_src_or_tests() -> None:
    paths = list(OBSERVER_SRC.rglob("*.py")) + [Path(__file__)]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("migbench_pipeline.eval")
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("migbench_pipeline.eval")


def test_readme_observer_section() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Observer (feat-observer)" in readme
    assert "observer ≠ MigrationBench eval" in readme or "external-eval" in readme
