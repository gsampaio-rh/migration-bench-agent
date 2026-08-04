"""Offline handover contract tests."""

from __future__ import annotations

import json
from pathlib import Path

from migbench_pipeline.handover.core import handover_run
from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ledger.core import ledger_run
from migbench_pipeline.observer.core import observe_run
from migbench_pipeline.residual.core import residual_run
from migbench_pipeline.rewrite.core import rewrite_run
from migbench_pipeline.rewrite.runner import RunnerResult
from migbench_pipeline.run_layout import write_repo_json


class TelemetryStub:
    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        pom = workspace_path / "pom.xml"
        text = pom.read_text(encoding="utf-8")
        pom.write_text(
            text.replace("1.8", "17").replace(">8<", ">17<"),
            encoding="utf-8",
        )
        return RunnerResult(
            status="changed",
            telemetry={
                "passes": [
                    {
                        "name": "java",
                        "recipes": ["r"],
                        "exit_code": 0,
                        "changes_detected": True,
                        "error": None,
                        "timed_out": False,
                    }
                ],
                "spring_detected": False,
                "spring_boot_version_before": None,
                "spring_boot_version_after": None,
                "java_props_before": {"java.version": "1.8"},
                "java_props_after": {"java.version": "17"},
            },
        )


def test_handover_has_tasks_from_workspace_tests(
    fixtures_dir: Path, runs_root: Path
) -> None:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="ho-1",
    )
    run_dir = runs_root / "ho-1"
    rewrite_run(run_dir, runner=TelemetryStub())
    write_repo_json(
        run_dir,
        "known-alpha",
        "characterize_baseline.json",
        {
            "instance_id": "known-alpha",
            "exit_code": 0,
            "tests_passed": 1,
            "tests_failed": 0,
            "tests": [
                {
                    "class": "com.A",
                    "name": "ok",
                    "status": "passed",
                    "message": "",
                }
            ],
            "compiled_majors": [52],
        },
    )
    write_repo_json(
        run_dir,
        "known-alpha",
        "characterize_workspace.json",
        {
            "instance_id": "known-alpha",
            "exit_code": 1,
            "tests_passed": 0,
            "tests_failed": 1,
            "tests": [
                {
                    "class": "com.A",
                    "name": "ok",
                    "status": "error",
                    "message": "boom",
                }
            ],
            "compiled_majors": [61],
        },
    )
    observe_run(run_dir)
    ledger_run(run_dir)
    residual_run(run_dir)
    out = handover_run(run_dir)
    doc = json.loads(
        (run_dir / "known-alpha" / "handover.json").read_text(encoding="utf-8")
    )
    assert doc["schema_version"] == 1
    assert doc["goal"]["target"] == "java17_migrationbench"
    assert doc["tasks"]
    assert any(t["kind"] in {"test_failure", "finding"} for t in doc["tasks"])
    assert doc["artifacts"]["residual_graph"].endswith("residual_graph.json")
    assert out["run_id"] == "ho-1"
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["repos"][0]["handover_tasks"] >= 1
