"""Core ledger: durable per-instance record from observer_report.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from migbench_pipeline.ledger.errors import LedgerError

OBSERVER_REPORT_NAME = "observer_report.json"
INGEST_MANIFEST_NAME = "ingest_manifest.json"
REWRITE_RESULT_NAME = "rewrite_result.json"
LEDGER_NAME = "ledger.json"
ENTRY_KEYS = {
    "instance_id",
    "workspace_path",
    "status",
    "findings",
    "error",
    "passed",
    "evidence",
}


def ledger_run(run_dir: Path) -> dict[str, Any]:
    """Build ``ledger.json`` from ``observer_report.json`` (before eval).

    Does not read ``eval_report.json``. Does not synthesize a residual graph.
    """
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise LedgerError(f"run directory does not exist: {run_dir}")

    observer = _load_json_object(run_dir / OBSERVER_REPORT_NAME, required=True)
    run_id = observer.get("run_id")
    workspaces = observer.get("workspaces")
    if not isinstance(run_id, str) or not run_id:
        raise LedgerError("observer_report.json missing run_id")
    if not isinstance(workspaces, list) or not workspaces:
        raise LedgerError("observer_report.json workspaces must be a non-empty list")

    ingest_present = (run_dir / INGEST_MANIFEST_NAME).is_file()
    rewrite_present = (run_dir / REWRITE_RESULT_NAME).is_file()
    if ingest_present:
        _load_json_object(run_dir / INGEST_MANIFEST_NAME, required=True)
    if rewrite_present:
        _load_json_object(run_dir / REWRITE_RESULT_NAME, required=True)

    entries = [_build_entry(run_dir, workspace) for workspace in workspaces]

    ledger = {
        "run_id": run_id,
        "entries": entries,
        "source_artifacts": {
            "observer_report": OBSERVER_REPORT_NAME,
            "ingest_manifest": INGEST_MANIFEST_NAME if ingest_present else None,
            "rewrite_result": REWRITE_RESULT_NAME if rewrite_present else None,
        },
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    path = run_dir / LEDGER_NAME
    path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def _load_json_object(path: Path, *, required: bool) -> dict[str, Any]:
    if not path.is_file():
        raise LedgerError(f"missing {path.name} in {path.parent}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LedgerError(f"invalid {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise LedgerError(f"{path.name} must be a JSON object")
    return data


def _build_entry(run_dir: Path, workspace: Any) -> dict[str, Any]:
    if not isinstance(workspace, dict):
        raise LedgerError("observer_report workspace entry must be an object")
    for key in ("instance_id", "workspace_path", "status", "findings", "error"):
        if key not in workspace:
            raise LedgerError(f"observer_report workspace missing {key}")

    instance_id = workspace["instance_id"]
    status = workspace["status"]
    if status not in {"ok", "findings", "failed"}:
        raise LedgerError(f"invalid observer status: {status!r}")

    diff_rel = f"artifacts/rewrite/{instance_id}.diff"
    entry = {
        "instance_id": instance_id,
        "workspace_path": workspace["workspace_path"],
        "status": status,
        "findings": workspace["findings"],
        "error": workspace["error"],
        "passed": status == "ok",
        "evidence": {
            "observer_report": OBSERVER_REPORT_NAME,
            "rewrite_diff": diff_rel if (run_dir / diff_rel).is_file() else None,
        },
    }
    if set(entry) != ENTRY_KEYS:
        raise LedgerError("internal error: unexpected ledger entry keys")
    return entry
