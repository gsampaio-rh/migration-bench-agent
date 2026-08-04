"""CLI entrypoint for MigrationBench oracle evaluation stage."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.eval.adapters.maven_migrationbench import (
    MavenMigrationBenchOracle,
)
from migbench_pipeline.eval.core import eval_run
from migbench_pipeline.eval.errors import EvalError
from migbench_pipeline.eval.oracle import EvalOracle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migbench-eval",
        description=(
            "Evaluate MigrationBench minimal and maximal oracle criteria "
            "for an ingest run."
        ),
    )
    parser.add_argument(
        "--run-dir",
        required=True,
        help="Path to an ingest run directory containing ingest_manifest.json",
    )
    parser.add_argument(
        "--target-java",
        type=int,
        default=17,
        help="Target Java major version (default: 17)",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    oracle: EvalOracle | None = None,
) -> int:
    """CLI entry. ``oracle`` is injectable for offline tests."""
    parser = build_parser()
    args = parser.parse_args(argv)
    run_dir = Path(args.run_dir)
    active_oracle: EvalOracle = (
        oracle if oracle is not None else MavenMigrationBenchOracle()
    )

    try:
        report = eval_run(
            run_dir,
            target_java=args.target_java,
            oracle=active_oracle,
        )
    except EvalError as exc:
        print(f"eval error: {exc}", file=sys.stderr)
        return 1

    if any(item["error"] is not None for item in report["workspaces"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
