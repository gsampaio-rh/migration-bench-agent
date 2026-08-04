"""CLI entrypoint for observer-backed ledger."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.ledger.core import ledger_run
from migbench_pipeline.ledger.errors import LedgerError


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="migbench-ledger",
        description=(
            "Build a structured ledger from observer_report.json "
            "(before MigrationBench eval)."
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args(argv)
    try:
        ledger_run(Path(args.run_dir))
    except LedgerError as exc:
        print(f"ledger error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
