"""Core ingest logic: materialize fixture instances into a run directory."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from migbench_pipeline import __version__
from migbench_pipeline.ingest.errors import IngestError
from migbench_pipeline.ingest.fixtures import (
    DATASET_ID,
    list_bundle_files,
    resolve_instance_dir,
)
from migbench_pipeline.run_layout import (
    INGEST_NAME,
    baseline_dir,
    repo_artifacts_dir,
    repo_logs_dir,
    workspace_dir,
    write_repo_json,
    write_summary,
)


def ingest_instances(
    instance_ids: list[str],
    *,
    runs_root: Path,
    fixtures_dir: Path,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Materialize instances into per-repo packages under a new run.

    Writes ``<instance_id>/ingest.json`` and a thin root ``summary.json``.
    Failures leave no success artifacts for the attempted run.
    """
    _validate_instance_ids(instance_ids)
    fixtures_dir = fixtures_dir.resolve()
    if not fixtures_dir.is_dir():
        raise IngestError(f"Fixtures directory does not exist: {fixtures_dir}")

    runs_root = runs_root.resolve()
    runs_root.mkdir(parents=True, exist_ok=True)

    resolved_run_id = run_id or _new_run_id()
    run_dir = runs_root / resolved_run_id
    if run_dir.exists():
        raise IngestError(
            f"Run directory already exists: {run_dir} "
            "(refusing to overwrite; choose a new run_id)"
        )

    bundles: list[tuple[str, Path, list[Path]]] = []
    for instance_id in instance_ids:
        instance_dir = resolve_instance_dir(fixtures_dir, instance_id)
        bundles.append((instance_id, instance_dir, list_bundle_files(instance_dir)))

    run_dir.mkdir(parents=False, exist_ok=False)
    workspaces: list[dict[str, str]] = []
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        for instance_id, instance_dir, relative_files in bundles:
            workspace = workspace_dir(run_dir, instance_id)
            baseline = baseline_dir(run_dir, instance_id)
            workspace.mkdir(parents=True, exist_ok=False)
            baseline.mkdir(parents=True, exist_ok=False)
            repo_logs_dir(run_dir, instance_id).mkdir(parents=True, exist_ok=True)
            repo_artifacts_dir(run_dir, instance_id).mkdir(parents=True, exist_ok=True)
            for relative in relative_files:
                source = instance_dir / relative
                for destination_root in (workspace, baseline):
                    destination = destination_root / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
            workspace_path = str(workspace.resolve())
            write_repo_json(
                run_dir,
                instance_id,
                INGEST_NAME,
                {
                    "run_id": resolved_run_id,
                    "instance_id": instance_id,
                    "dataset_id": DATASET_ID,
                    "workspace_path": workspace_path,
                    "created_at": created_at,
                },
            )
            workspaces.append(
                {"instance_id": instance_id, "path": workspace_path}
            )

        summary = write_summary(
            run_dir,
            run_id=resolved_run_id,
            extra={"dataset_id": DATASET_ID, "stage": "ingest"},
        )
        # Return shape kept for callers/tests: run metadata + workspace paths.
        return {
            "run_id": resolved_run_id,
            "dataset_id": DATASET_ID,
            "instance_ids": list(instance_ids),
            "workspaces": workspaces,
            "created_at": created_at,
            "summary": summary,
        }
    except Exception:
        if run_dir.exists():
            shutil.rmtree(run_dir)
        raise


def _validate_instance_ids(instance_ids: list[str]) -> None:
    if not instance_ids:
        raise IngestError("instance_ids must be a non-empty list")
    if any(not isinstance(item, str) or not item.strip() for item in instance_ids):
        raise IngestError("instance_ids must contain non-empty strings")
    if len(instance_ids) != len(set(instance_ids)):
        raise IngestError(
            "Duplicate instance ids are not allowed (reject, not dedupe)"
        )


def _new_run_id() -> str:
    """UTC timestamp + app version, e.g. ``20260804T123456Z-v0.1.0``."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-v{__version__}"
