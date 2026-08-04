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


class OkStub:
    check_id = "stub_ok"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        return [
            {
                "check_id": self.check_id,
                "severity": "info",
                "message": "all good",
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
    on_disk = json.loads((run_dir / "observer_report.json").read_text(encoding="utf-8"))
    assert report == on_disk
    assert set(report) == {"run_id", "workspaces", "checks_run", "completed_at"}
    assert report["checks_run"] == ["workspace_present", "rewrite_diff_present"]
    entry = report["workspaces"][0]
    assert entry["status"] == "ok"
    assert entry["error"] is None
    assert any(f["severity"] == "info" for f in entry["findings"])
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
    manifest_path = run_dir / "ingest_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["workspaces"][0]["path"] = str(run_dir / "workspaces" / "gone")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report = observe_run(run_dir, checks=[OkStub()])
    entry = report["workspaces"][0]
    assert entry["status"] == "failed"
    assert entry["error"] is not None
    assert entry["findings"] == []
    assert observe_main(["--run-dir", str(run_dir)], checks=[OkStub()]) == 1


def test_check_exception_failed(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-boom")
    report = observe_run(run_dir, checks=[BoomStub()])
    assert report["workspaces"][0]["status"] == "failed"
    assert report["workspaces"][0]["findings"] == []
    assert "check boom" in (report["workspaces"][0]["error"] or "")


def test_missing_manifest_no_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(ObserveError, match="missing ingest_manifest"):
        observe_run(run_dir)
    assert not (run_dir / "observer_report.json").exists()
    assert observe_main(["--run-dir", str(run_dir)]) == 1


def test_empty_workspaces_no_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty-ws"
    run_dir.mkdir()
    (run_dir / "ingest_manifest.json").write_text(
        json.dumps(
            {
                "run_id": "x",
                "workspaces": [],
                "instance_ids": [],
                "dataset_id": "AmazonScience/migration-bench-java-selected",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ObserveError, match="non-empty"):
        observe_run(run_dir)
    assert not (run_dir / "observer_report.json").exists()


def test_rewrite_changed_missing_diff_warning(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-nodiff")
    path = str(run_dir / "workspaces" / "known-alpha")
    (run_dir / "rewrite_result.json").write_text(
        json.dumps(
            {
                "run_id": "ob-nodiff",
                "recipe_id": "org.openrewrite.java.migrate.UpgradeToJava17",
                "workspaces": [
                    {
                        "instance_id": "known-alpha",
                        "workspace_path": path,
                        "status": "changed",
                        "diff_path": "artifacts/rewrite/known-alpha.diff",
                        "error": None,
                    }
                ],
                "completed_at": "2026-01-01T00:00:00+00:00",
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
    assert observe_main(["--run-dir", str(run_dir)]) == 0


def test_rewrite_match_uses_manifest_instance_id_not_dirname(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-alias")
    alias = run_dir / "workspaces" / "alias-dir"
    alias.mkdir(parents=True)
    # Point manifest path at alias-dir while keeping instance_id=known-alpha.
    manifest_path = run_dir / "ingest_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["workspaces"][0]["path"] = str(alias)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    diff = run_dir / "artifacts" / "rewrite" / "known-alpha.diff"
    diff.parent.mkdir(parents=True)
    diff.write_text("--- a\n+++ b\n", encoding="utf-8")
    (run_dir / "rewrite_result.json").write_text(
        json.dumps(
            {
                "run_id": "ob-alias",
                "recipe_id": "org.openrewrite.java.migrate.UpgradeToJava17",
                "workspaces": [
                    {
                        "instance_id": "known-alpha",
                        "workspace_path": str(alias),
                        "status": "changed",
                        "diff_path": "artifacts/rewrite/known-alpha.diff",
                        "error": None,
                    }
                ],
                "completed_at": "2026-01-01T00:00:00+00:00",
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
        and f["evidence_path"] == "artifacts/rewrite/known-alpha.diff"
        for f in entry["findings"]
    )
    assert not any("alias-dir" in f["message"] for f in entry["findings"])


def test_rewrite_changed_with_diff_info(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-diff")
    path = str(run_dir / "workspaces" / "known-alpha")
    diff = run_dir / "artifacts" / "rewrite" / "known-alpha.diff"
    diff.parent.mkdir(parents=True)
    diff.write_text("--- a\n+++ b\n", encoding="utf-8")
    (run_dir / "rewrite_result.json").write_text(
        json.dumps(
            {
                "run_id": "ob-diff",
                "recipe_id": "org.openrewrite.java.migrate.UpgradeToJava17",
                "workspaces": [
                    {
                        "instance_id": "known-alpha",
                        "workspace_path": path,
                        "status": "changed",
                        "diff_path": "artifacts/rewrite/known-alpha.diff",
                        "error": None,
                    }
                ],
                "completed_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    report = observe_run(run_dir)
    assert report["workspaces"][0]["status"] == "ok"
    assert any(
        f["severity"] == "info" and f["evidence_path"] == "artifacts/rewrite/known-alpha.diff"
        for f in report["workspaces"][0]["findings"]
    )


def test_invalid_rewrite_result_treated_as_absent(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-bad-rw")
    (run_dir / "rewrite_result.json").write_text("not-json{{{", encoding="utf-8")
    report = observe_run(run_dir)
    assert report["workspaces"][0]["status"] == "ok"
    assert any(
        "not recorded" in f["message"] for f in report["workspaces"][0]["findings"]
    )


def test_rerun_overwrites(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-rerun")
    first = observe_run(run_dir, checks=[OkStub()])
    (run_dir / "observer_report.json").write_text('{"stale": true}\n', encoding="utf-8")
    second = observe_run(run_dir, checks=[WarningStub()])
    on_disk = json.loads((run_dir / "observer_report.json").read_text(encoding="utf-8"))
    assert "stale" not in on_disk
    assert list(on_disk.keys()) == sorted(on_disk.keys())
    assert on_disk == second
    assert first["workspaces"][0]["status"] == "ok"
    assert second["workspaces"][0]["status"] == "findings"


def test_ignores_eval_report_presence(
    fixtures_dir: Path, runs_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixed = __import__("datetime").datetime(2026, 1, 2, 3, 4, 5, tzinfo=__import__("datetime").timezone.utc)

    class _FrozenDateTime:
        @classmethod
        def now(cls, tz=None):
            return fixed

        timezone = __import__("datetime").timezone

    monkeypatch.setattr("migbench_pipeline.observer.core.datetime", _FrozenDateTime)
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ob-ignore-eval")
    first = observe_run(run_dir, checks=[OkStub()])
    first_disk = (run_dir / "observer_report.json").read_text(encoding="utf-8")
    (run_dir / "eval_report.json").write_text("not-json-junk{{{", encoding="utf-8")
    second = observe_run(run_dir, checks=[OkStub()])
    assert first == second
    assert (run_dir / "observer_report.json").read_text(encoding="utf-8") == first_disk


def test_cli_stderr_prefix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = tmp_path / "no-manifest"
    run_dir.mkdir()
    assert observe_main(["--run-dir", str(run_dir)]) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert err[0].startswith("observe error:")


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
    assert "observer ≠ eval" in readme or "observer ≠ eval".replace("≠", "!=") in readme
    # unicode or ascii both ok — check phrase
    assert "observer" in readme.lower() and "eval" in readme.lower()
