"""Harness lifecycle hooks (deterministic; not LLM soft rules).

Fired at fixed points in ``run_agent`` — modules named by the moment:

- ``post_tool`` — after each tool observation
- ``on_tool_streak`` — after consecutive tool-only turns (warn / force yield)
- ``on_yield`` — when the agent yields or force-yield runs the quality gate

Context prepare/compact stays in ``migbench_agent.context`` (hygiene, not a hook).
"""

from migbench_agent.hooks.on_tool_streak import (
    emit_yield_starvation_warn,
    should_force_yield,
    should_warn_yield,
)
from migbench_agent.hooks.on_yield import append_fail_continue, run_quality_gate
from migbench_agent.hooks.post_tool import record_observation_signals

__all__ = [
    "append_fail_continue",
    "emit_yield_starvation_warn",
    "record_observation_signals",
    "run_quality_gate",
    "should_force_yield",
    "should_warn_yield",
]
