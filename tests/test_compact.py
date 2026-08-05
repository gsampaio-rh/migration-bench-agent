"""Unit tests for role-safe aggressive_compact."""

from __future__ import annotations

from typing import Any

from migbench_agent.context.compact import (
    _roles_valid,
    _safe_recent_tail,
    _slim_quality_gate,
    aggressive_compact,
)


def _msg(role: str, content: str = "", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"role": role, "content": content}
    out.update(extra)
    return out


def _handover() -> dict[str, Any]:
    return {
        "goal": {"target": "java17"},
        "budget": {},
        "constraints": {},
        "context": {"blocking_facts": []},
        "artifacts": {},
    }


def test_safe_recent_tail_expands_to_owning_assistant() -> None:
    # Cut would land on tool; walk back to assistant
    messages = [
        _msg("system"),
        _msg("user", "u0"),
        _msg("assistant", "a0", tool_calls=[{"id": "1"}]),
        _msg("tool", "t0"),
        _msg("assistant", "a1", tool_calls=[{"id": "2"}]),
        _msg("tool", "t1"),
    ]
    # n=3 would start at tool t0 index 3
    tail = _safe_recent_tail(messages, n=3)
    assert _role_list(tail)[0] == "assistant"
    assert "tool" not in _role_list(tail)[:1]


def test_roles_valid_rejects_user_then_tool() -> None:
    assert _roles_valid([_msg("user"), _msg("assistant"), _msg("tool")])
    assert not _roles_valid([_msg("user"), _msg("tool")])
    assert not _roles_valid([_msg("system"), _msg("tool")])


def test_aggressive_compact_never_user_then_tool() -> None:
    # Gate-shaped failure: long history where [-12:] would start on tool
    messages: list[dict[str, Any]] = [_msg("system", "sys")]
    messages.append(_msg("user", "handover"))
    for i in range(20):
        messages.append(
            _msg("assistant", f"a{i}", tool_calls=[{"id": str(i)}])
        )
        messages.append(_msg("tool", f"t{i}"))
    # Force a cut that lands mid-pair: append one more tool without its assistant
    # in the naive [-12:] window by having exactly the pattern from production
    qg = {
        "passed": False,
        "verifiers": [
            {
                "id": "mvn_verify",
                "error_type": "ZERO_TESTS_DISCOVERED",
                "num_tests": 0,
                "stdout_tail": "x" * 5000,
                "stderr_tail": "y" * 5000,
            }
        ],
    }
    out = aggressive_compact(
        messages,
        handover=_handover(),
        task_state={"tasks": []},
        last_quality_gate=qg,
    )
    roles = _role_list(out)
    assert roles[0] == "system"
    assert roles[1] == "user"
    assert _roles_valid(out)
    for prev, cur in zip(roles, roles[1:]):
        assert not (prev in {"user", "system"} and cur == "tool")


def test_slim_quality_gate_drops_tails_keeps_error_fields() -> None:
    qg = {
        "passed": False,
        "verifiers": [
            {
                "error_type": "ZERO_TESTS_DISCOVERED",
                "num_tests": 0,
                "stdout_tail": "huge",
                "stderr_tail": "also",
            }
        ],
    }
    slim = _slim_quality_gate(qg)
    assert slim is not None
    v0 = slim["verifiers"][0]
    assert v0["error_type"] == "ZERO_TESTS_DISCOVERED"
    assert v0["num_tests"] == 0
    assert "stdout_tail" not in v0
    assert "stderr_tail" not in v0
    # original untouched
    assert "stdout_tail" in qg["verifiers"][0]


def _role_list(messages: list[dict[str, Any]]) -> list[str]:
    return [str(m.get("role") or "") for m in messages]
