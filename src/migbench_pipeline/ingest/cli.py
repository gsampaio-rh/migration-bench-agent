"""CLI entrypoint for MigrationBench ingest."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ingest.errors import IngestError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migbench-ingest",
        description=(
            "Ingest MigrationBench instances into a per-run workspace "
            "(fixture-backed offline mode)."
        ),
    )
    parser.add_argument(
        "--instance-id",
        dest="instance_ids",
        action="append",
        default=[],
        help="Instance id to ingest (repeatable). Required at least once.",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Optional explicit run id. Fails if the run dir already has packages (bootstrap logs/ ok).",
    )
    parser.add_argument(
        "--runs-root",
        default=None,
        help="Root directory for runs (default: MIGBENCH_RUNS_ROOT or ./runs).",
    )
    parser.add_argument(
        "--fixtures-dir",
        default=None,
        help=(
            "Fixture catalog directory (default: MIGBENCH_FIXTURES_DIR; "
            "required in offline fixture mode)."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    runs_root = Path(
        args.runs_root
        or os.environ.get("MIGBENCH_RUNS_ROOT")
        or "runs"
    )
    fixtures_raw = args.fixtures_dir or os.environ.get("MIGBENCH_FIXTURES_DIR")
    if not fixtures_raw:
        parser.error(
            "--fixtures-dir or MIGBENCH_FIXTURES_DIR is required "
            "(fixture-backed ingest)"
        )
    fixtures_dir = Path(fixtures_raw)

    try:
        manifest = ingest_instances(
            args.instance_ids,
            runs_root=runs_root,
            fixtures_dir=fixtures_dir,
            run_id=args.run_id,
        )
    except IngestError as exc:
        print(f"ingest error: {exc}", file=sys.stderr)
        return 1

    print(manifest["run_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
