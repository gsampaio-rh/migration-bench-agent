"""CLI entrypoint for OpenRewrite migrate stage."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.rewrite.adapters.maven_openrewrite import MavenOpenRewriteRunner
from migbench_pipeline.rewrite.core import DEFAULT_RECIPE_ID, rewrite_run
from migbench_pipeline.rewrite.errors import RewriteError
from migbench_pipeline.rewrite.runner import RewriteRunner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migbench-rewrite",
        description=(
            "Apply mechanical OpenRewrite Java 8→17 recipes to an ingested run."
        ),
    )
    parser.add_argument(
        "--run-dir",
        required=True,
        help="Path to an ingest run directory containing ingest_manifest.json",
    )
    parser.add_argument(
        "--recipe",
        default=DEFAULT_RECIPE_ID,
        help=f"OpenRewrite recipe id (default: {DEFAULT_RECIPE_ID})",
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
    runner: RewriteRunner | None = None,
) -> int:
    """CLI entry. ``runner`` is injectable for offline tests; production uses Maven."""
    parser = build_parser()
    args = parser.parse_args(argv)
    run_dir = Path(args.run_dir)
    active_runner: RewriteRunner = (
        runner if runner is not None else MavenOpenRewriteRunner()
    )

    try:
        result = rewrite_run(
            run_dir,
            recipe_id=args.recipe,
            runner=active_runner,
            instance_ids=args.instance_ids,
        )
    except RewriteError as exc:
        print(f"rewrite error: {exc}", file=sys.stderr)
        return 1

    failed = any(item["status"] == "failed" for item in result["workspaces"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
