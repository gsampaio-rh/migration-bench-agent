"""Offline fixture catalog for MigrationBench instances."""

from __future__ import annotations

from pathlib import Path

from migbench_pipeline.ingest.errors import IngestError

DATASET_ID = "AmazonScience/migration-bench-java-selected"


def resolve_instance_dir(fixtures_dir: Path, instance_id: str) -> Path:
    """Return the fixture directory for an instance id."""
    instance_dir = fixtures_dir / instance_id
    if not instance_dir.is_dir():
        raise IngestError(f"Unknown instance_id: {instance_id!r}")
    return instance_dir


def list_bundle_files(instance_dir: Path) -> list[Path]:
    """Relative file paths that must be materialized into the workspace."""
    files = sorted(
        path.relative_to(instance_dir)
        for path in instance_dir.rglob("*")
        if path.is_file()
    )
    if not files:
        raise IngestError(f"Fixture bundle is empty: {instance_dir}")
    return files
