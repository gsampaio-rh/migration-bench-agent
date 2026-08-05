"""Outer harness: repair loop, stop-eval, budget, escalate."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from migbench_agent.artifacts.state import (
    init_agent_dir,
    init_task_state,
    write_result,
    write_task_state,
)
from migbench_agent.artifacts.trace import AgentTrace
from migbench_agent.errors import AgentError
from migbench_agent.llm.port import Provider
from migbench_agent.policy.budget import resolve_yield_starvation_thresholds
from migbench_agent.messages import (
    fail_continue_user_message,
    sticky_user_payload,
    yield_starvation_warn_message,
)
from migbench_agent.policy.context import (
    build_initial_messages,
    prepare_messages_for_model,
)
from migbench_agent.policy.stop import (
    error_tasks_all_done,
    has_process_failure,
    open_error_tasks,
    reconcile_tasks,
    stop_eval_passed,
)
from migbench_agent.policy.verifiers import ShellRunner, run_all_verifiers
from migbench_agent.tools import TOOL_SCHEMAS, ToolExecutor
from migbench_agent.workspace.paths import AgentPaths

ToolExecutorFactory = Callable[..., ToolExecutor]


def _record_observation_signals(
    task_state: dict[str, Any], observation: dict[str, Any]
) -> None:
    """Persist sticky failure signals from a tool observation."""
    sig = observation.get("error_signature")
    if isinstance(sig, dict) and sig:
        task_state["last_failure_signature"] = {
            k: sig[k]
            for k in ("module", "goal", "message", "path", "exit_code")
            if k in sig and sig[k] is not None
        }
    nested = observation.get("result")
    if isinstance(nested, dict):
        nsig = nested.get("error_signature")
        if isinstance(nsig, dict) and nsig:
            task_state["last_failure_signature"] = {
                k: nsig[k]
                for k in ("module", "goal", "message", "path", "exit_code")
                if k in nsig and nsig[k] is not None
            }
        if nested.get("id") == "class_majors" and "class_majors" in nested:
            task_state["observed_class_majors"] = list(nested["class_majors"])
    for item in observation.get("results") or []:
        if not isinstance(item, dict):
            continue
        if item.get("id") == "class_majors" and "class_majors" in item:
            task_state["observed_class_majors"] = list(item["class_majors"])
        isig = item.get("error_signature")
        if isinstance(isig, dict) and isig and not item.get("ok"):
            task_state["last_failure_signature"] = {
                k: isig[k]
                for k in ("module", "goal", "message", "path", "exit_code")
                if k in isig and isig[k] is not None
            }


def _record_stop_eval_signals(
    task_state: dict[str, Any], verifier_results: list[dict[str, Any]]
) -> None:
    for item in verifier_results:
        if not isinstance(item, dict):
            continue
        if item.get("id") == "class_majors" and "class_majors" in item:
            task_state["observed_class_majors"] = list(item["class_majors"])
        if item.get("ok"):
            continue
        sig = item.get("error_signature")
        if isinstance(sig, dict) and sig:
            task_state["last_failure_signature"] = {
                k: sig[k]
                for k in ("module", "goal", "message", "path", "exit_code")
                if k in sig and sig[k] is not None
            }


def _append_fail_continue(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    verifier_results: list[dict[str, Any]],
    last_stop_eval: dict[str, Any],
    turn: int,
) -> None:
    failed_ids = [
        str(r.get("id"))
        for r in verifier_results
        if isinstance(r, dict) and not r.get("ok") and r.get("id")
    ]
    open_ids = [
        str(t.get("check_id") or t.get("id"))
        for t in open_error_tasks(task_state)
    ]
    messages.append(
        {
            "role": "user",
            "content": fail_continue_user_message(
                failed_ids=failed_ids,
                open_ids=open_ids,
                last_stop_eval=last_stop_eval,
            ),
            "_turn": turn,
        }
    )
    messages.append(
        {
            "role": "user",
            "content": sticky_user_payload(
                handover, task_state, last_stop_eval=last_stop_eval
            ),
            "_turn": turn,
            "_sticky": True,
        }
    )


def _emit_yield_starvation_warn(
    *,
    messages: list[dict[str, Any]],
    trace: AgentTrace,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    turn: int,
    max_turns: int,
    consecutive_tool_only: int,
    force_after: int,
) -> None:
    open_tasks = [
        {"id": t.get("id"), "check_id": t.get("check_id")}
        for t in open_error_tasks(task_state)
    ]
    turns_left = max(0, max_turns - turn)
    detail = {
        "open_error_tasks": open_tasks,
        "last_failure_signature": task_state.get("last_failure_signature"),
        "turns_left": turns_left,
        "consecutive_tool_only_turns": consecutive_tool_only,
        "force_yield_after": force_after,
    }
    message = yield_starvation_warn_message(
        consecutive_tool_only=consecutive_tool_only,
        open_tasks=open_tasks,
        last_failure_signature=task_state.get("last_failure_signature"),
        turns_left=turns_left,
    )
    trace.yield_starvation_warn(turn=turn, message=message, detail=detail)
    messages.append({"role": "user", "content": message, "_turn": turn})


def run_agent(
    *,
    handover: dict[str, Any],
    paths: AgentPaths,
    provider: Provider,
    shell_runner: ShellRunner | None = None,
    majors_override: list[int] | None = None,
    mvn_exit_override: int | None = None,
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
        budget.get("escalate_after_consecutive_failed_stop_evals") or 3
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
    consecutive_failed = 0
    consecutive_tool_only = 0
    warned_this_streak = False
    turns = 0
    mutating_turn_indices: list[int] = []
    last_stop_eval: dict[str, Any] | None = None
    edits_since_stop_eval = False

    def handle_stop_eval(*, forced: bool = False) -> dict[str, Any] | None:
        nonlocal task_state, last_stop_eval, consecutive_failed
        nonlocal edits_since_stop_eval, consecutive_tool_only, warned_this_streak
        consecutive_tool_only = 0
        warned_this_streak = False
        verifier_results = run_all_verifiers(
            handover,
            workspace=paths.workspace,
            shell_runner=shell_runner,
            majors_override=majors_override,
            mvn_exit_override=mvn_exit_override,
        )
        task_state = reconcile_tasks(task_state, verifier_results)
        _record_stop_eval_signals(task_state, verifier_results)
        write_task_state(paths.agent_dir, task_state)
        passed = stop_eval_passed(handover, task_state, verifier_results)
        last_stop_eval = {
            "passed": passed,
            "forced": forced,
            "verifiers": verifier_results,
            "open_error_tasks": [
                {"id": t.get("id"), "check_id": t.get("check_id")}
                for t in open_error_tasks(task_state)
            ],
        }
        trace.stop_eval(turn=turns, payload=last_stop_eval)

        if passed and error_tasks_all_done(task_state):
            out = {
                "status": "passed",
                "turns": turns,
                "verifiers": verifier_results,
                "token_totals": dict(trace.totals),
            }
            write_result(paths.agent_dir, out)
            trace.session_end(out)
            return out

        if edits_since_stop_eval:
            consecutive_failed += 1
            edits_since_stop_eval = False
        if consecutive_failed >= escalate_after:
            out = {
                "status": "escalated",
                "reason": (
                    f"{consecutive_failed} consecutive failed stop-evals "
                    "after edits"
                ),
                "turns": turns,
                "verifiers": verifier_results,
                "open_error_tasks": last_stop_eval["open_error_tasks"],
                "token_totals": dict(trace.totals),
            }
            write_result(paths.agent_dir, out)
            trace.session_end(out)
            return out

        _append_fail_continue(
            messages,
            handover=handover,
            task_state=task_state,
            verifier_results=verifier_results,
            last_stop_eval=last_stop_eval,
            turn=turns,
        )
        return None

    while turns < max_turns:
        turns += 1
        prepared = prepare_messages_for_model(
            messages,
            handover=handover,
            task_state=task_state,
            last_stop_eval=last_stop_eval,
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
            # Floors15: uncaught TimeoutError left no result.json → batch unknown.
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
                turn=turns,
            )
            for tc in result.tool_calls:
                if tc.name == "edit_file":
                    edits_since_stop_eval = True
                    mutating_turn_indices.append(turns)
                started = trace.tool_start(
                    turn=turns,
                    call_id=tc.id,
                    name=tc.name,
                    arguments=tc.arguments,
                )
                observation = executor.execute(tc.name, tc.arguments)
                _record_observation_signals(task_state, observation)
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

            consecutive_tool_only += 1
            if consecutive_tool_only >= warn_after and not warned_this_streak:
                warned_this_streak = True
                _emit_yield_starvation_warn(
                    messages=messages,
                    trace=trace,
                    handover=handover,
                    task_state=task_state,
                    turn=turns,
                    max_turns=max_turns,
                    consecutive_tool_only=consecutive_tool_only,
                    force_after=force_after,
                )
            if consecutive_tool_only >= force_after:
                terminal = handle_stop_eval(forced=True)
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
        terminal = handle_stop_eval(forced=False)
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
