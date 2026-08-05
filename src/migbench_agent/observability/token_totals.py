"""Running token/tool counters for an agent session (``token_totals``)."""

from __future__ import annotations

from typing import Any


def approx_tokens_from_chars(n_chars: int) -> int:
    return max(0, (n_chars + 3) // 4)


def empty_totals() -> dict[str, int]:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "llm_calls": 0,
        "tool_calls": 0,
    }


def accumulate_usage(totals: dict[str, int], usage: dict[str, Any]) -> None:
    """Add provider usage fields into ``totals`` (mutates in place)."""
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    total_tokens = usage.get("total_tokens")
    if isinstance(prompt_tokens, int):
        totals["prompt_tokens"] += prompt_tokens
    if isinstance(completion_tokens, int):
        totals["completion_tokens"] += completion_tokens
    if isinstance(total_tokens, int):
        totals["total_tokens"] += total_tokens
    totals["llm_calls"] += 1
