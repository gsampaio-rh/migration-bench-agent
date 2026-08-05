"""Characterize stage: Maven test snapshot for baseline or workspace."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Sequence

from migbench_pipeline.characterize.errors import CharacterizeError
from migbench_pipeline.characterize.runner import CharacterizeRunner
from migbench_pipeline.characterize.surefire import parse_surefire_reports, summarize_tests
from migbench_pipeline.run_layout import (
    CHARACTERIZE_BASELINE_NAME,
    CHARACTERIZE_WORKSPACE_NAME,
    INGEST_NAME,
    baseline_dir,
    read_repo_json,
    select_instance_ids,
    stage_dir,
    workspace_dir,
    write_repo_json,
    write_stage_log_banner,
    write_summary,
)
from migbench_pipeline.util.pom_inspect import class_majors, read_pom_java_props
from migbench_pipeline.util.workspace_hygiene import wipe_workspace_targets

Target = Literal["baseline", "workspace"]


def characterize_run(
    run_dir: Path,
    *,
    target: Target,
    runner: CharacterizeRunner,
    instance_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run Maven tests against baseline or workspace; write characterize_*.json."""
    if target not in {"baseline", "workspace"}:
        raise CharacterizeError(f"invalid characterize target: {target!r}")

    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise CharacterizeError(f"run directory does not exist: {run_dir}")

    try:
        selected_ids = select_instance_ids(run_dir, instance_ids)
    except KeyError as exc:
        raise CharacterizeError(f"unknown instance_id: {exc.args[0]}") from exc
    if not selected_ids:
        raise CharacterizeError(
            "no repo packages with workspace/ found under run directory"
        )

    run_id = _resolve_run_id(run_dir, selected_ids)
    filename = (
        CHARACTERIZE_BASELINE_NAME
        if target == "baseline"
        else CHARACTERIZE_WORKSPACE_NAME
    )
    results: list[dict[str, Any]] = []
    for instance_id in selected_ids:
        item = _process_instance(run_dir, instance_id, target, runner)
        write_repo_json(run_dir, instance_id, filename, item)
        results.append(item)

    write_summary(
        run_dir,
        run_id=run_id,
        extra={"stage": f"characterize_{target}"},
    )
    return {
        "run_id": run_id,
        "target": target,
        "workspaces": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_run_id(run_dir: Path, instance_ids: list[str]) -> str:
    for instance_id in instance_ids:
        ingest = read_repo_json(run_dir, instance_id, INGEST_NAME)
        if ingest and isinstance(ingest.get("run_id"), str) and ingest["run_id"]:
            return ingest["run_id"]
    return run_dir.name


def _process_instance(
    run_dir: Path,
    instance_id: str,
    target: Target,
    runner: CharacterizeRunner,
) -> dict[str, Any]:
    project_dir = (
        baseline_dir(run_dir, instance_id)
        if target == "baseline"
        else workspace_dir(run_dir, instance_id)
    )
    if not project_dir.is_dir():
        return {
            "instance_id": instance_id,
            "target": target,
            "project_path": str(project_dir),
            "goal": "test",
            "exit_code": 2,
            "compiled_majors": [],
            "pom_java": {},
            "tests": [],
            "tests_passed": 0,
            "tests_failed": 0,
            "tests_error": 0,
            "tests_skipped": 0,
            "error_tail": f"project directory does not exist: {project_dir}",
            "log_path": None,
            "surefire_dir": None,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }

    stage_name = f"characterize_{target}"
    log_dir = stage_dir(run_dir, instance_id, stage_name)
    label = f"characterize_{target}/{instance_id}"
    write_stage_log_banner(run_dir, instance_id, stage_name, status="start")
    if target == "workspace":
        wipe_workspace_targets(project_dir)
    exec_result = runner.run(project_dir, label=label, log_dir=log_dir)
    write_stage_log_banner(
        run_dir,
        instance_id,
        stage_name,
        status="ok" if exec_result.exit_code == 0 else "fail",
    )
    tests = parse_surefire_reports(project_dir)
    counts = summarize_tests(tests)
    surefire = project_dir / "target" / "surefire-reports"
    surefire_rel = (
        f"{instance_id}/{target}/target/surefire-reports"
        if surefire.is_dir()
        else None
    )
    log_path = (
        f"{instance_id}/{exec_result.log_relpath}"
        if exec_result.log_relpath
        else None
    )
    return {
        "instance_id": instance_id,
        "target": target,
        "project_path": str(project_dir),
        "goal": "test",
        "exit_code": exec_result.exit_code,
        "compiled_majors": class_majors(project_dir),
        "pom_java": read_pom_java_props(project_dir / "pom.xml"),
        "tests": tests,
        "tests_passed": counts["passed"],
        "tests_failed": counts["failed"] + counts["error"],
        "tests_error": counts["error"],
        "tests_skipped": counts["skipped"],
        "error_tail": exec_result.error_tail,
        "log_path": log_path,
        "surefire_dir": surefire_rel,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
