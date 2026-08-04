"""CLI entrypoint for migbench-agent."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from migbench_agent.errors import AgentError
from migbench_agent.harness import run_agent
from migbench_agent.workspace.paths import resolve_from_handover, resolve_from_run
from migbench_agent.llm import build_provider


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="migbench-agent",
        description=(
            "Residual coding agent: consume handover.json v3, repair workspace, "
            "stop on verifiers+error tasks. Does not run external MigrationBench eval."
        ),
    )
    parser.add_argument("--run-dir", type=Path, help="Pipeline run directory")
    parser.add_argument("--instance-id", type=str, help="Repo instance id")
    parser.add_argument(
        "--handover",
        type=Path,
        help="Path to handover.json (alternative to --run-dir/--instance-id)",
    )
    parser.add_argument(
        "--provider",
        default="fake:repair",
        help=(
            "fake:repair | fake:escalate | fake:noop_yield | "
            "openai_compatible | vertex_claude"
        ),
    )
    parser.add_argument(
        "--verbose",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream ReAct/tool/token traces to stderr (default: on)",
    )
    args = parser.parse_args(argv)

    try:
        if args.handover:
            handover, paths = resolve_from_handover(args.handover)
        elif args.run_dir and args.instance_id:
            handover, paths = resolve_from_run(args.run_dir, args.instance_id)
        else:
            parser.error("provide --handover or both --run-dir and --instance-id")
            return 2

        provider = build_provider(args.provider)
        print(
            f"migbench-agent tracing → {paths.agent_dir}/trace.jsonl "
            f"and {paths.agent_dir}/llm_turns/",
            file=sys.stderr,
            flush=True,
        )
        result = run_agent(
            handover=handover,
            paths=paths,
            provider=provider,
            verbose=args.verbose,
        )
    except (AgentError, ValueError, RuntimeError) as exc:
        print(f"migbench-agent error: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2, sort_keys=True))
    if result.get("status") == "passed":
        return 0
    if result.get("status") == "blocked_input":
        return 3
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
