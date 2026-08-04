"""MigrationBench instance ingest."""

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ingest.errors import IngestError

__all__ = ["ingest_instances", "IngestError"]
