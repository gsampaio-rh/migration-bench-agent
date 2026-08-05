"""F1 yield-starvation ladder: warn → force quality-gate → escalate."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from migbench_agent.harness import run_agent
from migbench_agent.llm import FakeProvider
from migbench_agent.budget import (
    DEFAULT_YIELD_STARVATION_FORCE_AFTER,
    DEFAULT_YIELD_STARVATION_WARN_AFTER,
    resolve_yield_starvation_thresholds,
)
from migbench_agent.workspace.paths import resolve_from_handover
from migbench_pipeline.handover.tasks import (
    agent_budget,
    agent_constraints,
    goal_stop,
    goal_success_criteria,
    goal_verifiers,
)


def _handover(*, budget_turns: int = 80) -> dict[str, Any]:
    budget = agent_budget()
    budget["max_turns"] = budget_turns
    return {
        "schema_version": 3,
        "run_id": "f1-test",
        "instance_id": "demo",
        "budget": budget,
        "goal": {
            "target": "java17_migrationbench",
            "success_criteria": goal_success_criteria(spring_detected=True),
            "stop": goal_stop(),
            "verifiers": goal_verifiers(spring_detected=True),
        },
        "context": {
            "workspace_path": "demo/workspace",
            "baseline_path": "demo/baseline",
            "spring_detected": True,
            "blocking_facts": ["test"],
        },
        "tasks": [
            {
                "id": "demo:static_gap:spring_boot_major:2",
                "kind": "static_gap",
                "check_id": "spring_boot_major",
                "priority": 20,
                "title": "Spring Boot major 2",
                "severity": "error",
                "evidence_paths": [],
                "related_task_ids": [],
                "depends_on": [],
            },
            {
                "id": "demo:static_gap:java17_bytecode:1",
                "kind": "static_gap",
                "check_id": "java17_bytecode",
                "priority": 30,
                "title": "majors bad",
                "severity": "error",
                "evidence_paths": [],
                "related_task_ids": [],
                "depends_on": ["demo:static_gap:spring_boot_major:2"],
            },
        ],
        "artifacts": {},
        "constraints": agent_constraints(),
    }


def _layout(tmp: Path, boot: str = "2.1.3.RELEASE") -> tuple[dict[str, Any], Any]:
    run_dir = tmp / "f1-test"
    ws = run_dir / "demo" / "workspace"
    base = run_dir / "demo" / "baseline"
    ws.mkdir(parents=True)
    base.mkdir(parents=True)
    (ws / "pom.xml").write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<project>
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>{boot}</version>
  </parent>
  <artifactId>demo</artifactId>
</project>
""",
        encoding="utf-8",
    )
    handover = _handover()
    path = run_dir / "demo" / "handover.json"
    path.write_text(json.dumps(handover, indent=2), encoding="utf-8")
    return resolve_from_handover(path)


def _trace_events(agent_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for line in (agent_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def test_defaults_match_agent_budget() -> None:
    ab = agent_budget()
    warn, force = resolve_yield_starvation_thresholds({})
    assert warn == ab["yield_starvation_warn_after"]
    assert force == ab["yield_starvation_force_after"]
    assert warn == DEFAULT_YIELD_STARVATION_WARN_AFTER
    assert force == DEFAULT_YIELD_STARVATION_FORCE_AFTER


def test_handover_budget_overrides_defaults() -> None:
    warn, force = resolve_yield_starvation_thresholds(
        {"yield_starvation_warn_after": 2, "yield_starvation_force_after": 4}
    )
    assert warn == 2
    assert force == 4


def test_env_overrides_handover(monkeypatch: Any) -> None:
    monkeypatch.setenv("MIGBENCH_AGENT_YIELD_WARN_AFTER", "3")
    monkeypatch.setenv("MIGBENCH_AGENT_YIELD_FORCE_AFTER", "6")
    warn, force = resolve_yield_starvation_thresholds(
        {"yield_starvation_warn_after": 2, "yield_starvation_force_after": 4}
    )
    assert warn == 3
    assert force == 6


def test_force_clamped_above_warn() -> None:
    warn, force = resolve_yield_starvation_thresholds(
        {"yield_starvation_warn_after": 5, "yield_starvation_force_after": 3}
    )
    assert warn == 5
    assert force >= warn + 1


def test_never_yield_warn_force_escalate(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    handover["budget"]["max_turns"] = 20
    handover["budget"]["yield_starvation_warn_after"] = 2
    handover["budget"]["yield_starvation_force_after"] = 3
    handover["budget"]["escalate_after_consecutive_failed_quality_gates"] = 2
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="never_yield"),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] == "escalated"
    assert result["status"] != "budget_exhausted"
    events = _trace_events(paths.agent_dir)
    types = [e.get("type") for e in events]
    assert "quality_gate" in types
    assert "yield_starvation_warn" in types
    warn_ev = next(e for e in events if e.get("type") == "yield_starvation_warn")
    gate_ev = next(e for e in events if e.get("type") == "quality_gate")
    assert warn_ev["turn"] < gate_ev["turn"]
    t_warn = warn_ev["turn"]
    assert any(
        e.get("type") == "llm_request" and e.get("turn", 0) > t_warn for e in events
    )
    msg = str(warn_ev.get("message") or warn_ev.get("detail") or "")
    assert re.search(r"(?i)(yield|starvation)", msg)
    assert re.search(r"(?i)(last_failure_signature|open_error_tasks|turns)", msg)


def test_tools_then_yield_resets_starvation_counter(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    handover["budget"]["max_turns"] = 12
    handover["budget"]["yield_starvation_warn_after"] = 2
    handover["budget"]["yield_starvation_force_after"] = 8
    handover["budget"]["escalate_after_consecutive_failed_quality_gates"] = 10
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="tools_then_yield", tools_before_yield=2),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] != "passed"  # boot2 still fails
    warns = [
        e for e in _trace_events(paths.agent_dir)
        if e.get("type") == "yield_starvation_warn"
    ]
    assert len(warns) >= 2
    assert warns[0]["turn"] == 2
    # After yield at turn 3, next warn after another 2 tool turns → turn 5
    assert warns[1]["turn"] == 5


def test_forced_quality_gate_can_still_pass(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    handover["budget"]["max_turns"] = 10
    handover["budget"]["yield_starvation_warn_after"] = 1
    handover["budget"]["yield_starvation_force_after"] = 2
    handover["budget"]["escalate_after_consecutive_failed_quality_gates"] = 5
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="never_yield"),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] == "passed"
    events = _trace_events(paths.agent_dir)
    gate = next(e for e in events if e.get("type") == "quality_gate")
    assert gate.get("forced") is True
