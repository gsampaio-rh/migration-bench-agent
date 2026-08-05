"""First Java-compile quality gate must fail-continue once before escalate."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

from migbench_agent.hooks.on_yield import YieldCounters, run_quality_gate
from migbench_agent.observability import AgentTrace
from migbench_agent.policy.yield_completion import YieldCompletionResult


def _java_compile_verifiers() -> list[dict[str, Any]]:
    return [
        {
            "id": "mvn_verify",
            "ok": False,
            "exit_code": 1,
            "num_tests": 1,
            "error_type": "MVN_VERIFY_FAILED",
            "error_signature": {
                "path": (
                    "visor-sensors/src/main/java/de/acme/IperfSensor.java"
                ),
                "message": "cannot find symbol: method getHostText()",
                "goal": "compiler:compile",
                "module": "visor-sensors",
                "exit_code": 1,
            },
            "next_actions": [
                "read_file `visor-sensors/src/main/java/de/acme/IperfSensor.java` "
                "at the failing line; fix the Java compile error (cannot find symbol)",
                "re-run mvn_verify after the source fix; only edit POM if compile "
                "still fails for a missing dependency",
            ],
        }
    ]


def _pom_verifiers() -> list[dict[str, Any]]:
    return [
        {
            "id": "mvn_verify",
            "ok": False,
            "exit_code": 1,
            "num_tests": 0,
            "error_type": "MVN_VERIFY_FAILED",
            "error_signature": {
                "message": "[ERROR] Some problems were encountered while "
                "processing the POMs:",
                "exit_code": 1,
            },
            "next_actions": [
                "read error_signature / Surefire failures; fix then re-run "
                "mvn_verify",
            ],
        }
    ]


def _run_gate(
    *,
    tmp_path: Path,
    counters: YieldCounters,
    verifiers: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    escalate_after: int = 3,
) -> dict[str, Any] | None:
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    handover = {
        "goal": {"verifiers": [{"id": "mvn_verify"}]},
        "budget": {},
        "tasks": [],
        "context": {},
    }
    task_state: dict[str, Any] = {"tasks": []}
    completion = YieldCompletionResult(
        passed=False,
        verifier_results=verifiers,
        task_state=task_state,
    )
    trace = AgentTrace(agent_dir=agent_dir)
    with patch(
        "migbench_agent.hooks.on_yield.evaluate_yield_completion",
        return_value=completion,
    ):
        terminal, _, _ = run_quality_gate(
            forced=True,
            handover=handover,
            workspace=workspace,
            agent_dir=agent_dir,
            messages=messages,
            task_state=task_state,
            counters=counters,
            turns=48,
            escalate_after=escalate_after,
            trace=trace,
        )
    return terminal


def test_first_java_compile_at_threshold_fail_continues(tmp_path: Path) -> None:
    counters = YieldCounters(
        consecutive_failed=2,
        edits_since_quality_gate=True,
        consecutive_tool_only=0,
        warned_this_streak=False,
    )
    messages: list[dict[str, Any]] = []
    terminal = _run_gate(
        tmp_path=tmp_path,
        counters=counters,
        verifiers=_java_compile_verifiers(),
        messages=messages,
    )
    assert terminal is None
    assert counters.consecutive_failed == 3
    assert counters.java_compile_escalate_grace_used is True
    assert any(
        "Quality gate blocked completion" in str(m.get("content", ""))
        for m in messages
    )
    assert any("IperfSensor.java" in str(m.get("content", "")) for m in messages)


def test_second_java_compile_at_threshold_escalates(tmp_path: Path) -> None:
    counters = YieldCounters(
        consecutive_failed=3,
        edits_since_quality_gate=True,
        consecutive_tool_only=0,
        warned_this_streak=False,
        java_compile_escalate_grace_used=True,
    )
    messages: list[dict[str, Any]] = []
    terminal = _run_gate(
        tmp_path=tmp_path,
        counters=counters,
        verifiers=_java_compile_verifiers(),
        messages=messages,
    )
    assert terminal is not None
    assert terminal["status"] == "escalated"
    assert messages == []


def test_pom_failures_still_escalate_at_threshold(tmp_path: Path) -> None:
    counters = YieldCounters(
        consecutive_failed=2,
        edits_since_quality_gate=True,
        consecutive_tool_only=0,
        warned_this_streak=False,
    )
    messages: list[dict[str, Any]] = []
    terminal = _run_gate(
        tmp_path=tmp_path,
        counters=counters,
        verifiers=_pom_verifiers(),
        messages=messages,
    )
    assert terminal is not None
    assert terminal["status"] == "escalated"
    assert counters.java_compile_escalate_grace_used is False
