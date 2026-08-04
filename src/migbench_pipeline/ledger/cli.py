"""CLI entrypoint for observer-backed ledger."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.ledger.core import ledger_run
from migbench_pipeline.ledger.errors import LedgerError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migbench-ledger",
        description=(
            "Build per-repo ledger.json from each observe.json "
            "(before residual)."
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
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        ledger_run(Path(args.run_dir), instance_ids=args.instance_ids)
    except LedgerError as exc:
        print(f"ledger error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
