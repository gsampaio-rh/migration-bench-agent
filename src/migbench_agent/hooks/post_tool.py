"""Hook: after each tool observation (PostToolUse).

Persists sticky HS fields on ``task_state`` from the tool result.
"""

from __future__ import annotations

from typing import Any


def _signature_subset(sig: dict[str, Any]) -> dict[str, Any]:
    return {
        k: sig[k]
        for k in ("module", "goal", "message", "path", "exit_code")
        if k in sig and sig[k] is not None
    }


def record_observation_signals(
    task_state: dict[str, Any], observation: dict[str, Any]
) -> None:
    """Persist sticky failure signals from a tool observation (mutates task_state)."""
    sig = observation.get("error_signature")
    if isinstance(sig, dict) and sig:
        task_state["last_failure_signature"] = _signature_subset(sig)
    nested = observation.get("result")
    if isinstance(nested, dict):
        nsig = nested.get("error_signature")
        if isinstance(nsig, dict) and nsig:
            task_state["last_failure_signature"] = _signature_subset(nsig)
        if nested.get("id") == "class_majors" and "class_majors" in nested:
            task_state["observed_class_majors"] = list(nested["class_majors"])
    for item in observation.get("results") or []:
        if not isinstance(item, dict):
            continue
        if item.get("id") == "class_majors" and "class_majors" in item:
            task_state["observed_class_majors"] = list(item["class_majors"])
        isig = item.get("error_signature")
        if isinstance(isig, dict) and isig and not item.get("ok"):
            task_state["last_failure_signature"] = _signature_subset(isig)
