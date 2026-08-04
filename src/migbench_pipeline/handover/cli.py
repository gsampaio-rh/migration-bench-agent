"""CLI entrypoint for handover stage."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from migbench_pipeline.handover.core import handover_run
from migbench_pipeline.handover.errors import HandoverError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="migbench-handover",
        description=(
            "Emit per-repo handover.json — the single agent-facing contract "
            "built from residual + characterize + rewrite artifacts."
        ),
    )
    parser.add_argument("--run-dir", required=True)
    parser.add_argument(
        "--instance-id",
        dest="instance_ids",
        action="append",
        default=None,
    )
    args = parser.parse_args(argv)
    try:
        handover_run(Path(args.run_dir), instance_ids=args.instance_ids)
    except HandoverError as exc:
        print(f"handover error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
