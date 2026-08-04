"""Layout v2 path helpers and dashboard writer."""

from __future__ import annotations

import json
from pathlib import Path

from migbench_pipeline.run_layout import (
    list_instance_ids,
    workspace_dir,
    write_dashboard,
    write_repo_json,
)


def test_workspace_under_src(tmp_path: Path) -> None:
    run = tmp_path / "r1"
    ws = workspace_dir(run, "owner__repo")
    ws.mkdir(parents=True)
    assert ws == run / "owner__repo" / "src" / "workspace"
    assert list_instance_ids(run) == ["owner__repo"]


def test_write_repo_json_stage_paired(tmp_path: Path) -> None:
    run = tmp_path / "r1"
    (run / "a" / "src" / "workspace").mkdir(parents=True)
    path = write_repo_json(run, "a", "rewrite.json", {"status": "unchanged"})
    assert path == run / "a" / "stages" / "rewrite" / "result.json"
    assert path.is_file()


def test_write_dashboard_complete_phase(tmp_path: Path) -> None:
    run = tmp_path / "dash-run"
    (run / "a" / "src" / "workspace").mkdir(parents=True)
    (run / "corpus.json").write_text(
        json.dumps({"instance_ids": ["a"]}), encoding="utf-8"
    )
    write_repo_json(run, "a", "handover.json", {"schema_version": 3, "tasks": []})
    (run / "agent_summary.json").write_text(
        json.dumps({"total": 1, "passed": 1, "failed": 0, "other": 0}),
        encoding="utf-8",
    )
    (run / "eval_summary.json").write_text(
        json.dumps(
            {
                "total": 1,
                "success_count": 1,
                "migration_bench": {"mode": "maximal"},
            }
        ),
        encoding="utf-8",
    )
    dash = write_dashboard(run)
    assert dash["phase"] == "complete"
    assert (run / "dashboard.json").is_file()
    assert dash["eval"]["success_count"] == 1
