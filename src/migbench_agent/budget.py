"""Budget / yield-starvation threshold helpers (reads knobs from config)."""

from __future__ import annotations

from typing import Any

from migbench_agent.config import (
    DEFAULT_YIELD_STARVATION_FORCE_AFTER,
    DEFAULT_YIELD_STARVATION_WARN_AFTER,
    as_positive_int,
    positive_int_from_env,
)

# Re-export defaults for existing imports (tests, callers).
__all__ = [
    "DEFAULT_YIELD_STARVATION_FORCE_AFTER",
    "DEFAULT_YIELD_STARVATION_WARN_AFTER",
    "resolve_yield_starvation_thresholds",
]


def resolve_yield_starvation_thresholds(
    budget: dict[str, Any] | None = None,
) -> tuple[int, int]:
    """Return (warn_after, force_after) from env > handover budget > defaults.

    Ensures force_after >= warn_after + 1.
    """
    budget = budget or {}
    warn = positive_int_from_env("MIGBENCH_AGENT_YIELD_WARN_AFTER")
    if warn is None:
        warn = as_positive_int(
            budget.get("yield_starvation_warn_after"),
            DEFAULT_YIELD_STARVATION_WARN_AFTER,
        )
    force = positive_int_from_env("MIGBENCH_AGENT_YIELD_FORCE_AFTER")
    if force is None:
        force = as_positive_int(
            budget.get("yield_starvation_force_after"),
            DEFAULT_YIELD_STARVATION_FORCE_AFTER,
        )
    if force <= warn:
        force = warn + 1
    return warn, force
