"""Hook: after consecutive tool-only turns (F1 yield-starvation ladder).

Warn, then the harness force-yields into ``on_yield``.
"""

from __future__ import annotations

from typing import Any

from migbench_agent.messages import yield_starvation_warn_message
from migbench_agent.observability import AgentTrace
from migbench_agent.artifacts.task_state import open_error_tasks


def should_warn_yield(*, consecutive_tool_only: int, warn_after: int) -> bool:
    return consecutive_tool_only >= warn_after


def should_force_yield(*, consecutive_tool_only: int, force_after: int) -> bool:
    return consecutive_tool_only >= force_after


def emit_yield_starvation_warn(
    *,
    messages: list[dict[str, Any]],
    trace: AgentTrace,
    task_state: dict[str, Any],
    turn: int,
    max_turns: int,
    consecutive_tool_only: int,
    force_after: int,
) -> None:
    """Append warn user message and emit trace event."""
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
