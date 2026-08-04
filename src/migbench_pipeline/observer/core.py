"""Core observer stage: deterministic post-rewrite analysis/check."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from migbench_pipeline.observer.checks import default_checks
from migbench_pipeline.observer.errors import ObserveError
from migbench_pipeline.observer.runner import CheckRunner

MANIFEST_NAME = "ingest_manifest.json"
REPORT_NAME = "observer_report.json"
FINDING_KEYS = {"check_id", "severity", "message", "evidence_path"}
WORKSPACE_KEYS = {"instance_id", "workspace_path", "status", "findings", "error"}
SEVERITIES = {"info", "warning", "error"}


def observe_run(
    run_dir: Path,
    *,
    checks: Sequence[CheckRunner] | None = None,
) -> dict[str, Any]:
    """Observe post-rewrite workspaces and write ``observer_report.json``.

    Does not read ``eval_report.json``. Overwrites any prior observer report.
    """
    run_dir = run_dir.resolve()
    manifest = _load_manifest(run_dir)
    workspaces = manifest["workspaces"]
    run_id = manifest["run_id"]

    active_checks: Sequence[CheckRunner] = (
        list(checks) if checks is not None else default_checks(run_dir)
    )
    checks_run = [check.check_id for check in active_checks]

    results: list[dict[str, Any]] = []
    for entry in workspaces:
        results.append(_process_workspace(entry, active_checks))

    report = {
        "run_id": run_id,
        "workspaces": results,
        "checks_run": checks_run,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    report_path = run_dir / REPORT_NAME
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return json.loads(report_path.read_text(encoding="utf-8"))


def _load_manifest(run_dir: Path) -> dict[str, Any]:
    if not run_dir.is_dir():
        raise ObserveError(f"run directory does not exist: {run_dir}")
    manifest_path = run_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ObserveError(f"missing {MANIFEST_NAME} in {run_dir}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ObserveError(f"invalid {MANIFEST_NAME}: {exc}") from exc
    if not isinstance(data, dict):
        raise ObserveError(f"{MANIFEST_NAME} must be a JSON object")

    workspaces = data.get("workspaces")
    if not isinstance(workspaces, list) or not workspaces:
        raise ObserveError("ingest_manifest.json workspaces must be a non-empty list")

    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ObserveError("ingest_manifest.json missing run_id")

    return {"run_id": run_id, "workspaces": workspaces}


def _process_workspace(
    entry: Any, checks: Sequence[CheckRunner]
) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return _failed("<invalid>", "", "workspace entry must be an object")

    instance_id = entry.get("instance_id")
    workspace_path_raw = entry.get("path")
    if not isinstance(instance_id, str) or not instance_id:
        return _failed(
            str(instance_id),
            str(workspace_path_raw or ""),
            "workspace entry missing instance_id",
        )
    if not isinstance(workspace_path_raw, str) or not workspace_path_raw:
        return _failed(instance_id, "", "workspace entry missing path")

    workspace_path = Path(workspace_path_raw)
    if not workspace_path.is_dir():
        return _failed(
            instance_id,
            str(workspace_path),
            f"workspace path does not exist: {workspace_path}",
        )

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
        if item["evidence_path"] is not None and not isinstance(item["evidence_path"], str):
            raise ObserveError(f"invalid evidence_path from check {check_id}")
        normalized.append(item)
    return normalized


def _status_from_findings(findings: list[dict[str, Any]]) -> str:
    if any(item["severity"] in {"warning", "error"} for item in findings):
        return "findings"
    return "ok"
