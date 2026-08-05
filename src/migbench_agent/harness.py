"""Outer harness: repair loop; lifecycle hooks live in ``migbench_agent.hooks``."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from migbench_agent.artifacts.dirs import init_agent_dir
from migbench_agent.artifacts.task_state import (
    has_process_failure,
    init_task_state,
    open_error_tasks,
    write_result,
    write_task_state,
)
from migbench_agent.artifacts.trace import AgentTrace
from migbench_agent.errors import AgentError
from migbench_agent.hooks.on_tool_streak import (
    emit_yield_starvation_warn,
    should_force_yield,
    should_warn_yield,
)
from migbench_agent.hooks.on_yield import YieldCounters, run_quality_gate
from migbench_agent.hooks.post_tool import record_observation_signals
from migbench_agent.llm.port import Provider
from migbench_agent.budget import resolve_yield_starvation_thresholds
from migbench_agent.context import (
    build_initial_messages,
    prepare_messages_for_model,
)
from migbench_agent.tools.goal_checks import ShellRunner
from migbench_agent.tools import TOOL_SCHEMAS, ToolExecutor
from migbench_agent.workspace.paths import AgentPaths

ToolExecutorFactory = Callable[..., ToolExecutor]


def run_agent(
    *,
    handover: dict[str, Any],
    paths: AgentPaths,
    provider: Provider,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
    num_tests_override: int | None = None,
    verbose: bool = True,
    tool_executor_factory: ToolExecutorFactory | None = None,
    trace: AgentTrace | None = None,
) -> dict[str, Any]:
    if not paths.workspace.is_dir():
        raise AgentError(f"workspace missing: {paths.workspace}")

    init_agent_dir(paths.agent_dir)
    trace_path = paths.agent_dir / "trace.jsonl"
    if trace_path.exists():
        trace_path.write_text("", encoding="utf-8")

    task_state = init_task_state(handover)
    write_task_state(paths.agent_dir, task_state)
    if trace is None:
        trace = AgentTrace(paths.agent_dir, verbose=verbose)
    make_executor = tool_executor_factory or ToolExecutor

    model_name = getattr(provider, "model", None) or type(provider).__name__
    budget = handover.get("budget") or {}
    max_turns = int(budget.get("max_turns") or 80)
    escalate_after = int(
        budget.get("escalate_after_consecutive_failed_quality_gates") or 3
    )
    warn_after, force_after = resolve_yield_starvation_thresholds(budget)
    trace.session_start(
        model=str(model_name),
        max_turns=max_turns,
        workspace=str(paths.workspace),
    )

    if has_process_failure(task_state):
        result = {
            "status": "blocked_input",
            "reason": "process_failure error task present",
            "open_error_tasks": open_error_tasks(task_state),
        }
        write_result(paths.agent_dir, result)
        trace.emit({"type": "blocked_input", **result})
        trace.session_end(result)
        return result

    messages = build_initial_messages(handover, task_state)
    counters = YieldCounters(
        consecutive_failed=0,
        edits_since_quality_gate=False,
        consecutive_tool_only=0,
        warned_this_streak=False,
    )
    turns = 0
    mutating_turn_indices: list[int] = []
    last_quality_gate: dict[str, Any] | None = None

    def handle_quality_gate(*, forced: bool = False) -> dict[str, Any] | None:
        nonlocal task_state, last_quality_gate
        terminal, task_state, last_quality_gate = run_quality_gate(
            forced=forced,
            handover=handover,
            workspace=paths.workspace,
            agent_dir=paths.agent_dir,
            messages=messages,
            task_state=task_state,
            counters=counters,
            turns=turns,
            escalate_after=escalate_after,
            trace=trace,
            shell_runner=shell_runner,
            majors_override=majors_override,
            mvn_exit_override=mvn_exit_override,
            num_tests_override=num_tests_override,
        )
        return terminal

    while turns < max_turns:
        turns += 1
        prepared = prepare_messages_for_model(
            messages,
            handover=handover,
            task_state=task_state,
            last_quality_gate=last_quality_gate,
            mutating_turn_indices=mutating_turn_indices,
        )
        trace.llm_request(
            turn=turns,
            model=str(model_name),
            messages=prepared,
            tools=TOOL_SCHEMAS,
        )
        try:
            result = provider.complete(prepared, TOOL_SCHEMAS)
        except TimeoutError as exc:
            out = {
                "status": "provider_timeout",
                "reason": str(exc) or "LLM request timed out",
                "turns": turns,
                "open_error_tasks": [
                    {"id": t.get("id"), "check_id": t.get("check_id")}
                    for t in open_error_tasks(task_state)
                ],
                "token_totals": dict(trace.totals),
            }
            write_result(paths.agent_dir, out)
            trace.session_end(out)
            return out
        if getattr(result, "model", None):
            model_name = result.model
        trace.llm_response(turn=turns, result=result, model=str(model_name))

        if result.tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": result.content,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in result.tool_calls
                    ],
                    "_turn": turns,
                }
            )
            executor = make_executor(
                paths=paths,
                handover=handover,
                shell_runner=shell_runner,
                majors_override=majors_override,
                mvn_exit_override=mvn_exit_override,
                num_tests_override=num_tests_override,
                turn=turns,
            )
            for tc in result.tool_calls:
                if tc.name == "edit_file":
                    counters.edits_since_quality_gate = True
                    mutating_turn_indices.append(turns)
                started = trace.tool_start(
                    turn=turns,
                    call_id=tc.id,
                    name=tc.name,
                    arguments=tc.arguments,
                )
                observation = executor.execute(tc.name, tc.arguments)
                record_observation_signals(task_state, observation)
                write_task_state(paths.agent_dir, task_state)
                trace.tool_end(
                    turn=turns,
                    call_id=tc.id,
                    name=tc.name,
                    started=started,
                    observation=observation,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": json.dumps(observation),
                        "_turn": turns,
                    }
                )

            counters.consecutive_tool_only += 1
            if (
                should_warn_yield(
                    consecutive_tool_only=counters.consecutive_tool_only,
                    warn_after=warn_after,
                )
                and not counters.warned_this_streak
            ):
                counters.warned_this_streak = True
                emit_yield_starvation_warn(
                    messages=messages,
                    trace=trace,
                    task_state=task_state,
                    turn=turns,
                    max_turns=max_turns,
                    consecutive_tool_only=counters.consecutive_tool_only,
                    force_after=force_after,
                )
            if should_force_yield(
                consecutive_tool_only=counters.consecutive_tool_only,
                force_after=force_after,
            ):
                terminal = handle_quality_gate(forced=True)
                if terminal is not None:
                    return terminal
            continue

        messages.append(
            {
                "role": "assistant",
                "content": result.content or "",
                "_turn": turns,
            }
        )
        terminal = handle_quality_gate(forced=False)
        if terminal is not None:
            return terminal

    out = {
        "status": "budget_exhausted",
        "turns": turns,
        "open_error_tasks": [
            {"id": t.get("id"), "check_id": t.get("check_id")}
            for t in open_error_tasks(task_state)
        ],
        "token_totals": dict(trace.totals),
    }
    write_result(paths.agent_dir, out)
    trace.session_end(out)
    return out
