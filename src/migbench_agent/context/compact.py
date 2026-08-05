"""Aggressive message compact when the char budget is exceeded."""

from __future__ import annotations

import copy
from typing import Any

from migbench_agent.messages import (
    compact_sticky_suffix,
    sticky_user_payload,
    system_instructions,
)

_TAIL_N = 12
_SLIM_TAIL_KEYS = frozenset({"stdout_tail", "stderr_tail"})


def _role(msg: dict[str, Any]) -> str:
    return str(msg.get("role") or "")


def _safe_recent_tail(
    messages: list[dict[str, Any]], n: int = _TAIL_N
) -> list[dict[str, Any]]:
    """Return a recent window that never starts on an orphan ``tool`` message."""
    if len(messages) <= n:
        return list(messages)
    start = len(messages) - n
    while start > 0 and _role(messages[start]) == "tool":
        start -= 1
    return list(messages[start:])


def _roles_valid(messages: list[dict[str, Any]]) -> bool:
    """False if any ``user``/``system`` is immediately followed by ``tool``."""
    for prev, cur in zip(messages, messages[1:]):
        if _role(prev) in {"user", "system"} and _role(cur) == "tool":
            return False
    return True


def _drop_leading_orphan_tools(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Last-resort: strip leading ``tool`` msgs after sticky until roles are valid."""
    out = list(messages)
    while len(out) >= 2 and not _roles_valid(out):
        # Find first illegal user/system → tool and drop that tool
        dropped = False
        for i in range(1, len(out)):
            if _role(out[i - 1]) in {"user", "system"} and _role(out[i]) == "tool":
                del out[i]
                dropped = True
                break
        if not dropped:
            break
    return out


def _slim_quality_gate(qg: dict[str, Any] | None) -> dict[str, Any] | None:
    """Copy gate without bulky verifier stdout/stderr tails."""
    if qg is None:
        return None
    slim = copy.deepcopy(qg)
    for key in ("verifiers", "verifier_results"):
        items = slim.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                for tail_key in _SLIM_TAIL_KEYS:
                    item.pop(tail_key, None)
    return slim


def aggressive_compact(
    messages: list[dict[str, Any]],
    *,
    handover: dict[str, Any],
    task_state: dict[str, Any],
    last_quality_gate: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Keep system + fresh sticky + recent tail (role-safe)."""
    system = next(
        (m for m in messages if m.get("role") == "system"),
        {"role": "system", "content": system_instructions(handover)},
    )
    recent = _safe_recent_tail(messages, _TAIL_N)
    sticky = {
        "role": "user",
        "content": sticky_user_payload(
            handover,
            task_state,
            last_quality_gate=_slim_quality_gate(last_quality_gate),
        )
        + compact_sticky_suffix(),
    }
    compacted = [system, sticky, *recent]
    if not _roles_valid(compacted):
        compacted = _drop_leading_orphan_tools(compacted)
    return compacted
