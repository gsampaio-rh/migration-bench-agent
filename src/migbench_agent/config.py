"""Agent harness knobs: defaults + env overrides.

Consumers (``budget``, ``context``, ``tools.goal_checks``, …)
read numbers here instead of each parsing ``os.environ``. Not provider
credentials (those stay under ``migbench_agent.llm``).
"""

from __future__ import annotations

import os
from typing import Any

# Context working-set limits
DEFAULT_CONTEXT_CHARS = 120_000
CLEAR_AFTER_MUTATING_TURNS = 3

# Yield-starvation ladder (aligned with handover.tasks.agent_budget())
DEFAULT_YIELD_STARVATION_WARN_AFTER = 8
DEFAULT_YIELD_STARVATION_FORCE_AFTER = 12

# Gate / tool Maven runs
DEFAULT_MVN_TIMEOUT_SEC = 600


def positive_int_from_env(name: str) -> int | None:
    """Return a positive int from env, or None if unset/invalid."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip().isdigit():
        return None
    value = int(raw)
    return value if value > 0 else None


def as_positive_int(value: Any, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def context_char_budget() -> int:
    """Max serialized message chars before aggressive compact."""
    raw = os.environ.get("MIGBENCH_AGENT_CONTEXT_CHARS")
    if raw and raw.isdigit():
        return int(raw)
    return DEFAULT_CONTEXT_CHARS


def mvn_timeout_sec() -> int:
    """Timeout for harness/tool ``mvn`` invocations."""
    parsed = positive_int_from_env("MIGBENCH_AGENT_MVN_TIMEOUT_SEC")
    return parsed if parsed is not None else DEFAULT_MVN_TIMEOUT_SEC
