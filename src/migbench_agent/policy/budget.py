"""Budget / yield-starvation threshold helpers."""

from __future__ import annotations

import os
from typing import Any

# Defaults aligned with migbench_pipeline.handover.tasks.agent_budget()
DEFAULT_YIELD_STARVATION_WARN_AFTER = 8
DEFAULT_YIELD_STARVATION_FORCE_AFTER = 12


def resolve_yield_starvation_thresholds(
    budget: dict[str, Any] | None = None,
) -> tuple[int, int]:
    """Return (warn_after, force_after) from env > handover budget > defaults.

    Ensures force_after >= warn_after + 1.
    """
    budget = budget or {}
    warn = _int_from_env("MIGBENCH_AGENT_YIELD_WARN_AFTER")
    if warn is None:
        warn = _as_positive_int(
            budget.get("yield_starvation_warn_after"),
            DEFAULT_YIELD_STARVATION_WARN_AFTER,
        )
    force = _int_from_env("MIGBENCH_AGENT_YIELD_FORCE_AFTER")
    if force is None:
        force = _as_positive_int(
            budget.get("yield_starvation_force_after"),
            DEFAULT_YIELD_STARVATION_FORCE_AFTER,
        )
    if force <= warn:
        force = warn + 1
    return warn, force


def _int_from_env(name: str) -> int | None:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip().isdigit():
        return None
    value = int(raw)
    return value if value > 0 else None


def _as_positive_int(value: Any, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default
