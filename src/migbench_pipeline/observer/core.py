"""Core observer stage: deterministic post-rewrite analysis/check."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from migbench_pipeline.observer.checks import default_checks
from migbench_pipeline.observer.errors import ObserveError
from migbench_pipeline.observer.runner import CheckRunner
from migbench_pipeline.run_layout import (
    INGEST_NAME,
    OBSERVE_NAME,
    REWRITE_NAME,
    read_repo_json,
    select_instance_ids,
    write_repo_json,
    write_summary,
)
from migbench_pipeline.util.dependency_floors import (
    FloorsApplyResult,
    apply_dependency_floors,
)

FINDING_KEYS = {"check_id", "severity", "message", "evidence_path"}
WORKSPACE_KEYS = {"instance_id", "workspace_path", "status", "findings", "error"}
SEVERITIES = {"info", "warning", "error"}


def observe_run(
    run_dir: Path,
    *,
    checks: Sequence[CheckRunner] | None = None,
    instance_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Observe each per-repo workspace; write only ``<id>/observe.json``.

    Updates root ``summary.json``.
    """
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise ObserveError(f"run directory does not exist: {run_dir}")

    try:
        selected_ids = select_instance_ids(run_dir, instance_ids)
    except KeyError as exc:
        raise ObserveError(f"unknown instance_id: {exc.args[0]}") from exc
    if not selected_ids:
        raise ObserveError("no repo packages with workspace/ found under run directory")

    run_id = _resolve_run_id(run_dir, selected_ids)
    active_checks: Sequence[CheckRunner] = (
        list(checks) if checks is not None else default_checks(run_dir)
    )
    checks_run = [check.check_id for check in active_checks]

    results: list[dict[str, Any]] = []
    for instance_id in selected_ids:
        item = _process_instance(run_dir, instance_id, active_checks)
        results.append(item)
        write_repo_json(run_dir, instance_id, OBSERVE_NAME, item)

    write_summary(run_dir, run_id=run_id, extra={"stage": "observe"})
    return {
        "run_id": run_id,
        "workspaces": results,
        "checks_run": checks_run,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_run_id(run_dir: Path, instance_ids: list[str]) -> str:
    for instance_id in instance_ids:
        ingest = read_repo_json(run_dir, instance_id, INGEST_NAME)
        if ingest and isinstance(ingest.get("run_id"), str) and ingest["run_id"]:
            return ingest["run_id"]
    return run_dir.name


def _process_instance(
    run_dir: Path, instance_id: str, checks: Sequence[CheckRunner]
) -> dict[str, Any]:
    ingest = read_repo_json(run_dir, instance_id, INGEST_NAME) or {}
    workspace_path_raw = ingest.get("workspace_path")
    if isinstance(workspace_path_raw, str) and workspace_path_raw:
        workspace_path = Path(workspace_path_raw)
    else:
        workspace_path = run_dir / instance_id / "workspace"

    if not workspace_path.is_dir():
        return _failed(
            instance_id,
            str(workspace_path),
            f"workspace path does not exist: {workspace_path}",
        )

    # Re-apply floors so observe/residual/handover see current cross-POM bumps.
    floors_result = apply_dependency_floors(workspace_path)
    _merge_floors_into_rewrite(run_dir, instance_id, floors_result)

    findings: list[dict[str, Any]] = []
    try:
        for check in checks:
            findings.extend(
                _normalize_findings(
                    check.run(workspace_path, instance_id=instance_id),
                    check.check_id,
                )
            )
    except Exception as exc:  # noqa: BLE001 — per-workspace isolation
        return _failed(instance_id, str(workspace_path), str(exc))

    status = _status_from_findings(findings)
    result = {
        "instance_id": instance_id,
        "workspace_path": str(workspace_path),
        "status": status,
        "findings": findings,
        "error": None,
    }
    if set(result) != WORKSPACE_KEYS:
        raise ObserveError("internal error: unexpected workspace keys")
    return result


def _merge_floors_into_rewrite(
    run_dir: Path, instance_id: str, floors_result: FloorsApplyResult
) -> None:
    """Persist observe-time floor bumps onto rewrite.json telemetry."""
    bumps = getattr(floors_result, "bumps", None) or []
    bump_error = getattr(floors_result, "error", None)
    if not bumps and not bump_error:
        return
    rewrite = read_repo_json(run_dir, instance_id, REWRITE_NAME)
    if rewrite is None:
        return
    existing = list(rewrite.get("dependency_bumps") or [])
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for bump in existing + list(bumps):
        if not isinstance(bump, dict):
            continue
        slim = {
            k: bump[k]
            for k in ("gav", "from_version", "to_version")
            if k in bump
        }
        gav = slim.get("gav")
        if not isinstance(gav, str) or not gav or gav in seen:
            continue
        seen.add(gav)
        merged.append(slim)
    rewrite["dependency_bumps"] = merged
    if bump_error:
        rewrite["dependency_bump_error"] = bump_error
    write_repo_json(run_dir, instance_id, REWRITE_NAME, rewrite)


def _failed(instance_id: str, workspace_path: str, error: str) -> dict[str, Any]:
    return {
        "instance_id": instance_id,
        "workspace_path": workspace_path,
        "status": "failed",
        "findings": [],
        "error": error,
    }


def _normalize_findings(
    raw: list[dict[str, Any]], check_id: str
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != FINDING_KEYS:
            raise ObserveError(f"invalid finding from check {check_id}")
        if item["severity"] not in SEVERITIES:
            raise ObserveError(f"invalid severity from check {check_id}")
        if not isinstance(item["message"], str):
            raise ObserveError(f"invalid message from check {check_id}")
        if item["evidence_path"] is not None and not isinstance(
            item["evidence_path"], str
        ):
            raise ObserveError(f"invalid evidence_path from check {check_id}")
        normalized.append(item)
    return normalized


def _status_from_findings(findings: list[dict[str, Any]]) -> str:
    if any(item["severity"] in {"warning", "error"} for item in findings):
        return "findings"
    return "ok"
