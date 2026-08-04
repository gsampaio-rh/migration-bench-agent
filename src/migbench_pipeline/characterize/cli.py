"""CLI entrypoint for characterize stage."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.characterize.core import characterize_run
from migbench_pipeline.characterize.errors import CharacterizeError
from migbench_pipeline.characterize.maven_runner import MavenCharacterizeRunner
from migbench_pipeline.characterize.runner import CharacterizeRunner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migbench-characterize",
        description=(
            "Deterministic Maven test snapshot for baseline (pre-rewrite) "
            "or workspace (post-rewrite)."
        ),
    )
    parser.add_argument("--run-dir", required=True)
    parser.add_argument(
        "--target",
        required=True,
        choices=("baseline", "workspace"),
        help="Which tree to characterize",
    )
    parser.add_argument(
        "--instance-id",
        dest="instance_ids",
        action="append",
        default=None,
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    runner: CharacterizeRunner | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    active: CharacterizeRunner = (
        runner if runner is not None else MavenCharacterizeRunner()
    )
    try:
        characterize_run(
            Path(args.run_dir),
            target=args.target,
            runner=active,
            instance_ids=args.instance_ids,
        )
    except CharacterizeError as exc:
        print(f"characterize error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
