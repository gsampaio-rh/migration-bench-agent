"""Offline tests for scripts/prepare-agent-condition-run.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "prepare-agent-condition-run.py"


def _write_json(path: Path, doc: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def _make_source_pkg(
    root: Path,
    instance_id: str,
    *,
    rewrite_status: str,
    with_diff: bool,
    mutate_workspace: bool,
) -> Path:
    pkg = root / instance_id
    baseline = pkg / "src" / "baseline"
    workspace = pkg / "src" / "workspace"
    baseline.mkdir(parents=True)
    (baseline / "pom.xml").write_text(
        "<project><version>1.0</version><!--base--></project>\n",
        encoding="utf-8",
    )
    (baseline / "README.md").write_text("baseline\n", encoding="utf-8")
    shutil.copytree(baseline, workspace)
    if mutate_workspace:
        (workspace / "pom.xml").write_text(
            "<project><version>1.0</version><!--agent-mutated--></project>\n",
            encoding="utf-8",
        )
        agent = pkg / "agent"
        agent.mkdir()
        (agent / "result.json").write_text('{"status":"passed"}\n', encoding="utf-8")
        (agent / "trace.jsonl").write_text("{}\n", encoding="utf-8")

    if with_diff:
        art = pkg / "artifacts"
        art.mkdir(parents=True)
        (art / "rewrite.diff").write_text(
            "--- a/pom.xml\n"
            "+++ b/pom.xml\n"
            "@@ -1 +1 @@\n"
            "-<project><version>1.0</version><!--base--></project>\n"
            "+<project><version>1.0</version><!--rewritten--></project>\n",
            encoding="utf-8",
        )

    _write_json(
        pkg / "stages" / "rewrite" / "result.json",
        {"status": rewrite_status, "instance_id": instance_id},
    )
    for stage in (
        "ingest",
        "characterize_baseline",
        "characterize_workspace",
        "observe",
        "ledger",
        "residual",
        "handover",
    ):
        stage_dir = pkg / "stages" / stage
        stage_dir.mkdir(parents=True, exist_ok=True)
        if stage == "handover":
            _write_json(
                stage_dir / "handover.json",
                {
                    "schema_version": 3,
                    "instance_id": instance_id,
                    "run_id": root.name,
                    "constraints": [],
                    "context": {
                        "workspace_path": f"{instance_id}/src/workspace",
                        "baseline_path": f"{instance_id}/src/baseline",
                    },
                    "goal": {"verifiers": []},
                    "budget": {"max_turns": 80},
                    "tasks": [],
                },
            )
        else:
            _write_json(stage_dir / "result.json", {"status": "ok"})
    # Amazon stage eval on source should not be copied
    _write_json(pkg / "stages" / "eval" / "result.json", {"success": True})
    return pkg


def _run_prepare(
    source: Path,
    dest: Path,
    selected: Path,
    *extra: str,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(SCRIPT),
        "--source-run",
        str(source),
        "--dest-run",
        str(dest),
        "--selected-json",
        str(selected),
        *extra,
    ]
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def test_baseline_plus_diff_restore_not_agent_workspace(tmp_path: Path) -> None:
    source = tmp_path / "source-run"
    dest = tmp_path / "dest-run"
    selected = tmp_path / "selected.json"
    iid = "demo__repo"
    _make_source_pkg(
        source,
        iid,
        rewrite_status="changed",
        with_diff=True,
        mutate_workspace=True,
    )
    # Forbidden rollups on source must not appear on dest
    (source / "agent_batch.jsonl").write_text("{}\n", encoding="utf-8")
    (source / "metrics.json").write_text("{}\n", encoding="utf-8")
    (source / "eval").mkdir()
    (source / "eval" / "x.json").write_text("{}\n", encoding="utf-8")
    _write_json(selected, {"instance_ids": [iid], "count": 1})

    proc = _run_prepare(source, dest, selected)
    assert proc.returncode == 0, proc.stderr
    dest_pom = (dest / iid / "src" / "workspace" / "pom.xml").read_text(
        encoding="utf-8"
    )
    assert "<!--rewritten-->" in dest_pom
    assert "<!--agent-mutated-->" not in dest_pom
    src_pom = (source / iid / "src" / "workspace" / "pom.xml").read_text(
        encoding="utf-8"
    )
    assert dest_pom != src_pom
    assert not (dest / iid / "agent").exists()
    assert not (dest / iid / "stages" / "eval").exists()
    assert not (dest / "eval").exists()
    assert not (dest / "agent_batch.jsonl").exists()
    assert not (dest / "metrics.json").exists()
    handover = json.loads(
        (dest / iid / "stages" / "handover" / "handover.json").read_text(
            encoding="utf-8"
        )
    )
    assert handover["schema_version"] == 3
    assert handover["run_id"] == dest.name


def test_missing_rewrite_diff_when_changed_fails(tmp_path: Path) -> None:
    source = tmp_path / "source-run"
    dest = tmp_path / "dest-run"
    selected = tmp_path / "selected.json"
    iid = "broken__repo"
    _make_source_pkg(
        source,
        iid,
        rewrite_status="changed",
        with_diff=False,
        mutate_workspace=True,
    )
    _write_json(selected, {"instance_ids": [iid], "count": 1})
    proc = _run_prepare(source, dest, selected)
    assert proc.returncode >= 2
    assert iid in (proc.stderr or "")
    assert "rewrite.diff" in (proc.stderr or "")
    # Must not leave a blind copy of agent workspace as success path
    assert not (dest / iid / "src" / "workspace" / "pom.xml").exists() or (
        "<!--agent-mutated-->"
        not in (dest / iid / "src" / "workspace" / "pom.xml").read_text(
            encoding="utf-8"
        )
    )


def test_unchanged_without_diff_copies_baseline(tmp_path: Path) -> None:
    source = tmp_path / "source-run"
    dest = tmp_path / "dest-run"
    selected = tmp_path / "selected.json"
    iid = "clean__repo"
    _make_source_pkg(
        source,
        iid,
        rewrite_status="unchanged",
        with_diff=False,
        mutate_workspace=True,
    )
    _write_json(selected, {"instance_ids": [iid], "count": 1})
    proc = _run_prepare(source, dest, selected)
    assert proc.returncode == 0, proc.stderr
    assert (dest / iid / "src" / "workspace" / "pom.xml").read_text(
        encoding="utf-8"
    ) == (source / iid / "src" / "baseline" / "pom.xml").read_text(encoding="utf-8")


def test_missing_source_instance_lists_id(tmp_path: Path) -> None:
    source = tmp_path / "source-run"
    source.mkdir()
    dest = tmp_path / "dest-run"
    selected = tmp_path / "selected.json"
    _write_json(selected, {"instance_ids": ["absent__repo"], "count": 1})
    proc = _run_prepare(source, dest, selected)
    assert proc.returncode >= 2
    assert "absent__repo" in (proc.stderr or "")


def test_dest_nonempty_requires_force(tmp_path: Path) -> None:
    source = tmp_path / "source-run"
    dest = tmp_path / "dest-run"
    selected = tmp_path / "selected.json"
    iid = "demo__repo"
    _make_source_pkg(
        source,
        iid,
        rewrite_status="unchanged",
        with_diff=False,
        mutate_workspace=False,
    )
    _write_json(selected, {"instance_ids": [iid], "count": 1})
    dest.mkdir()
    (dest / "stale.txt").write_text("x\n", encoding="utf-8")
    proc = _run_prepare(source, dest, selected)
    assert proc.returncode >= 2
    assert "--force" in (proc.stderr or "")
    proc2 = _run_prepare(source, dest, selected, "--force")
    assert proc2.returncode == 0, proc2.stderr
    assert (dest / "stale.txt").is_file()  # sibling files kept
