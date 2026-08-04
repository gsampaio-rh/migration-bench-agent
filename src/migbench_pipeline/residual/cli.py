"""CLI entrypoint for residual task graph emission."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.residual.core import residual_run
from migbench_pipeline.residual.errors import ResidualError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="migbench-residual",
        description=(
            "Emit per-repo residual_graph.json of remaining deterministic "
            "work units from ledger evidence (does not execute with LLM)."
        ),
    )
    parser.add_argument("--run-dir", required=True)
    parser.add_argument(
        "--instance-id",
        dest="instance_ids",
        action="append",
        default=None,
        help="Limit to one instance (repeatable). Default: all packages in run_dir.",
    )
    args = parser.parse_args(argv)
    try:
        residual_run(Path(args.run_dir), instance_ids=args.instance_ids)
    except ResidualError as exc:
        print(f"residual error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
