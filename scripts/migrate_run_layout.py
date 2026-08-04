#!/usr/bin/env python3
"""Migrate a run directory from layout v1 (flat) to layout v2 (stage-paired).

Does not re-run pipeline/agent/eval. Idempotent when already on v2.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from migbench_pipeline.run_layout import (  # noqa: E402
    AGENT_SUMMARY_NAME,
    EVAL_SUMMARY_NAME,
    HANDOVER_NAME,
    PIPELINE_STAGES,
    SRC_DIRNAME,
    WORKSPACE_DIRNAME,
    _STAGE_ARTIFACT,
    list_instance_ids,
    repo_dir,
    stage_dir,
    stage_log_path,
    write_dashboard,
    write_stage_log_banner,
)

STAGE_JSON_LEGACY = {
    "ingest.json": "ingest",
    "characterize_baseline.json": "characterize_baseline",
    "characterize_workspace.json": "characterize_workspace",
    "rewrite.json": "rewrite",
    "observe.json": "observe",
    "ledger.json": "ledger",
    "residual_graph.json": "residual",
    "handover.json": "handover",
}

MAVEN_STAGES = {
    "characterize_baseline",
    "characterize_workspace",
    "rewrite",
}


def _move(src: Path, dest: Path) -> None:
    if not src.exists():
        return
    if dest.exists():
        if src.resolve() == dest.resolve():
            return
        # Already migrated destination: drop leftover source if identical tree
        if src.is_dir() and dest.is_dir():
            shutil.rmtree(src)
            return
        if src.is_file() and dest.is_file():
            src.unlink()
            return
        raise FileExistsError(f"refusing to overwrite {dest} from {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))


def migrate_instance(run_dir: Path, instance_id: str) -> None:
    pkg = repo_dir(run_dir, instance_id)
    if not pkg.is_dir():
        return

    # src/{workspace,baseline}
    legacy_ws = pkg / "workspace"
    legacy_bl = pkg / "baseline"
    new_ws = pkg / SRC_DIRNAME / "workspace"
    new_bl = pkg / SRC_DIRNAME / "baseline"
    if legacy_ws.is_dir() and not new_ws.is_dir():
        _move(legacy_ws, new_ws)
    elif legacy_ws.is_dir() and new_ws.is_dir():
        shutil.rmtree(legacy_ws)
    if legacy_bl.is_dir() and not new_bl.is_dir():
        _move(legacy_bl, new_bl)
    elif legacy_bl.is_dir() and new_bl.is_dir():
        shutil.rmtree(legacy_bl)

    # artifacts/rewrite.diff already under artifacts/ in proof — ok
    loose_diff = pkg / "rewrite.diff"
    if loose_diff.is_file():
        _move(loose_diff, pkg / "artifacts" / "rewrite.diff")

    # Stage JSON results
    for legacy_name, stage in STAGE_JSON_LEGACY.items():
        src = pkg / legacy_name
        if not src.is_file():
            continue
        art = "handover.json" if stage == "handover" else "result.json"
        dest = stage_dir(run_dir, instance_id, stage) / art
        _move(src, dest)

    # Stage logs from logs/stages/<stage>.log
    logs_stages = pkg / "logs" / "stages"
    if logs_stages.is_dir():
        for stage in PIPELINE_STAGES:
            if stage == "eval":
                continue
            src = logs_stages / f"{stage}.log"
            if src.is_file():
                dest = stage_log_path(run_dir, instance_id, stage)
                _move(src, dest)

    # Maven logs
    maven_dir = pkg / "logs" / "maven"
    if maven_dir.is_dir():
        for stage in MAVEN_STAGES:
            candidates = sorted(maven_dir.glob(f"{stage}*.log"))
            if not candidates:
                continue
            dest = stage_dir(run_dir, instance_id, stage) / "maven.log"
            if not dest.exists():
                _move(candidates[0], dest)
            for extra in candidates[1:]:
                # keep extras beside primary with suffix
                _move(extra, dest.parent / f"maven-{extra.name}")

    # Ensure banners for stages that have results
    for _legacy_name, (stage, art) in _STAGE_ARTIFACT.items():
        result = stage_dir(run_dir, instance_id, stage) / art
        if result.is_file():
            log = stage_log_path(run_dir, instance_id, stage)
            if not log.is_file() or log.stat().st_size == 0:
                write_stage_log_banner(
                    run_dir, instance_id, stage, status="ok", note="migrated"
                )

    # Eval mirror
    eval_src = run_dir / "eval" / f"{instance_id}.json"
    if eval_src.is_file():
        dest = stage_dir(run_dir, instance_id, "eval") / "result.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copy2(eval_src, dest)

    # Patch handover context paths if still legacy
    ho = stage_dir(run_dir, instance_id, "handover") / HANDOVER_NAME
    if ho.is_file():
        try:
            doc = json.loads(ho.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            doc = None
        if isinstance(doc, dict):
            ctx = doc.setdefault("context", {})
            ctx["workspace_path"] = f"{instance_id}/src/workspace"
            ctx["baseline_path"] = f"{instance_id}/src/baseline"
            ho.write_text(
                json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )

    # Remove empty leftover logs dirs
    for leftover in (pkg / "logs" / "stages", pkg / "logs" / "maven", pkg / "logs"):
        if leftover.is_dir() and not any(leftover.iterdir()):
            leftover.rmdir()


def migrate_run_root(run_dir: Path) -> None:
    old_agent = run_dir / "agent_batch_summary.json"
    new_agent = run_dir / AGENT_SUMMARY_NAME
    if old_agent.is_file() and not new_agent.is_file():
        _move(old_agent, new_agent)
    # update log_ref inside agent summary if present
    if new_agent.is_file():
        try:
            data = json.loads(new_agent.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("log_ref") == "agent_batch.jsonl":
                pass
            new_agent.write_text(
                json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        except json.JSONDecodeError:
            pass

    eval_summary_src = run_dir / "eval" / "summary.json"
    eval_summary_dst = run_dir / EVAL_SUMMARY_NAME
    if eval_summary_src.is_file():
        shutil.copy2(eval_summary_src, eval_summary_dst)


def migrate_run(run_dir: Path) -> int:
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        print(f"error: not a directory: {run_dir}", file=sys.stderr)
        return 2
    migrate_run_root(run_dir)
    ids = list_instance_ids(run_dir)
    if not ids:
        # before move, list may still find legacy workspace
        for child in sorted(run_dir.iterdir()):
            if child.is_dir() and child.name not in {
                "logs",
                "eval",
                "artifacts",
            }:
                if (child / "workspace").is_dir() or (
                    child / SRC_DIRNAME / WORKSPACE_DIRNAME
                ).is_dir():
                    ids.append(child.name)
    for instance_id in ids:
        print(f"[migrate] {instance_id}")
        migrate_instance(run_dir, instance_id)
    write_dashboard(run_dir)
    print(f"[migrate] wrote {run_dir / 'dashboard.json'}")
    print(f"[migrate] instances={len(list_instance_ids(run_dir))}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    return migrate_run(args.run_dir)


if __name__ == "__main__":
    raise SystemExit(main())
