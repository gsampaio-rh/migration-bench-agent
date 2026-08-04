"""Core ledger: durable per-instance record from per-repo observe.json."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from migbench_pipeline.ledger.errors import LedgerError
from migbench_pipeline.run_layout import (
    INGEST_NAME,
    LEDGER_NAME,
    OBSERVE_NAME,
    REWRITE_NAME,
    read_repo_json,
    rewrite_diff_rel,
    select_instance_ids,
    write_repo_json,
    write_summary,
)

ENTRY_KEYS = {
    "instance_id",
    "workspace_path",
    "status",
    "findings",
    "error",
    "passed",
    "evidence",
}


def ledger_run(
    run_dir: Path,
    *,
    instance_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Build per-repo ``ledger.json`` from each ``observe.json``.

    Updates root ``summary.json``. Does not synthesize a residual graph.
    """
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise LedgerError(f"run directory does not exist: {run_dir}")

    try:
        selected_ids = select_instance_ids(run_dir, instance_ids)
    except KeyError as exc:
        raise LedgerError(f"unknown instance_id: {exc.args[0]}") from exc
    if not selected_ids:
        raise LedgerError("no repo packages with workspace/ found under run directory")

    run_id = _resolve_run_id(run_dir, selected_ids)
    entries: list[dict[str, Any]] = []
    for instance_id in selected_ids:
        observe = read_repo_json(run_dir, instance_id, OBSERVE_NAME)
        if observe is None:
            raise LedgerError(f"missing {OBSERVE_NAME} for {instance_id}")
        entry = _build_entry(run_dir, observe)
        write_repo_json(run_dir, instance_id, LEDGER_NAME, entry)
        entries.append(entry)

    write_summary(run_dir, run_id=run_id, extra={"stage": "ledger"})
    return {
        "run_id": run_id,
        "entries": entries,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_run_id(run_dir: Path, instance_ids: list[str]) -> str:
    for instance_id in instance_ids:
        ingest = read_repo_json(run_dir, instance_id, INGEST_NAME)
        if ingest and isinstance(ingest.get("run_id"), str) and ingest["run_id"]:
            return ingest["run_id"]
    return run_dir.name


def _build_entry(run_dir: Path, observe: dict[str, Any]) -> dict[str, Any]:
    for key in ("instance_id", "workspace_path", "status", "findings", "error"):
        if key not in observe:
            raise LedgerError(f"observe.json missing {key}")

    instance_id = observe["instance_id"]
    status = observe["status"]
    if status not in {"ok", "findings", "failed"}:
        raise LedgerError(f"invalid observe status: {status!r}")

    diff_rel = rewrite_diff_rel(instance_id)
    ingest_present = read_repo_json(run_dir, instance_id, INGEST_NAME) is not None
    rewrite_present = read_repo_json(run_dir, instance_id, REWRITE_NAME) is not None
    entry = {
        "instance_id": instance_id,
        "workspace_path": observe["workspace_path"],
        "status": status,
        "findings": observe["findings"],
        "error": observe["error"],
        "passed": status == "ok",
        "evidence": {
            "observe": f"{instance_id}/{OBSERVE_NAME}",
            "ingest": f"{instance_id}/{INGEST_NAME}" if ingest_present else None,
            "rewrite": f"{instance_id}/{REWRITE_NAME}" if rewrite_present else None,
            "rewrite_diff": diff_rel if (run_dir / diff_rel).is_file() else None,
        },
    }
    if set(entry) != ENTRY_KEYS:
        raise LedgerError("internal error: unexpected ledger entry keys")
    return entry
