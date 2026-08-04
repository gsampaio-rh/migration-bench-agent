"""CLI entrypoint for post-rewrite observer stage."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.observer.core import observe_run
from migbench_pipeline.observer.errors import ObserveError
from migbench_pipeline.observer.runner import CheckRunner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migbench-observe",
        description=(
            "Deterministic post-rewrite observer (analysis/check). "
            "Not MigrationBench oracle eval."
        ),
    )
    parser.add_argument(
        "--run-dir",
        required=True,
        help="Path to a run directory with per-repo packages (*/workspace)",
    )
    parser.add_argument(
        "--instance-id",
        dest="instance_ids",
        action="append",
        default=None,
        help="Limit to one instance (repeatable). Default: all packages in run_dir.",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    checks: list[CheckRunner] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    run_dir = Path(args.run_dir)

    try:
        report = observe_run(
            run_dir, checks=checks, instance_ids=args.instance_ids
        )
    except ObserveError as exc:
        print(f"observe error: {exc}", file=sys.stderr)
        return 1

    if any(item["status"] == "failed" for item in report["workspaces"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
