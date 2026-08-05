"""Gate L2: exclusive majors, clean-build before passed, fail-continue UX."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from migbench_agent.harness import run_agent
from migbench_agent.llm import FakeProvider
from migbench_agent.tools.goal_checks import run_goal_check
from migbench_agent.workspace.paths import resolve_from_handover
from migbench_pipeline.handover.tasks import (
    agent_budget,
    agent_constraints,
    goal_stop,
    goal_success_criteria,
    goal_verifiers,
)


def _handover(*, spring: bool = True, budget_turns: int = 80) -> dict[str, Any]:
    budget = agent_budget()
    budget["max_turns"] = budget_turns
    return {
        "schema_version": 3,
        "run_id": "gate-l2",
        "instance_id": "demo",
        "budget": budget,
        "goal": {
            "target": "java17_migrationbench",
            "success_criteria": goal_success_criteria(spring_detected=spring),
            "stop": goal_stop(),
            "verifiers": goal_verifiers(spring_detected=spring),
        },
        "context": {
            "workspace_path": "demo/workspace",
            "baseline_path": "demo/baseline",
            "spring_detected": spring,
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


def _pom(boot: str = "3.2.0") -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<project>
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>{boot}</version>
  </parent>
  <artifactId>demo</artifactId>
  <properties>
    <java.version>17</java.version>
  </properties>
</project>
"""


def _layout(tmp: Path, boot: str = "3.2.0") -> tuple[dict[str, Any], Any]:
    run_dir = tmp / "gate-l2"
    ws = run_dir / "demo" / "workspace"
    base = run_dir / "demo" / "baseline"
    ws.mkdir(parents=True)
    base.mkdir(parents=True)
    (ws / "pom.xml").write_text(_pom(boot), encoding="utf-8")
    handover = _handover()
    path = run_dir / "demo" / "handover.json"
    path.write_text(json.dumps(handover, indent=2), encoding="utf-8")
    return resolve_from_handover(path)


def _first_fail_continue_user(agent_dir: Path) -> str:
    """Find first non-sticky post-yield fail-continue user message in llm turns."""
    turns_dir = agent_dir / "llm_turns"
    for req_path in sorted(turns_dir.glob("turn-*-request.json")):
        payload = json.loads(req_path.read_text(encoding="utf-8"))
        messages = payload.get("messages") or []
        for msg in messages:
            if msg.get("role") != "user":
                continue
            if msg.get("_sticky"):
                continue
            content = str(msg.get("content") or "")
            if "Failed checks:" in content or "Quality gate blocked" in content:
                return content
    # Fallback: scan trace
    for line in (agent_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines():
        if "Quality gate blocked" in line or "Failed checks:" in line:
            return line
    raise AssertionError("fail-continue user message not found")


def test_class_majors_exclusive_set(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    verifier = next(
        v for v in handover["goal"]["verifiers"] if v["id"] == "class_majors"
    )
    mixed = run_goal_check(
        verifier, workspace=paths.workspace, majors_override=[52, 61]
    )
    assert mixed["ok"] is False
    only = run_goal_check(
        verifier, workspace=paths.workspace, majors_override=[61]
    )
    assert only["ok"] is True
    empty = run_goal_check(
        verifier, workspace=paths.workspace, majors_override=[]
    )
    assert empty["ok"] is False


def test_pass_blocked_when_mvn_verify_fails(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    handover["budget"]["max_turns"] = 2
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
        majors_override=[61],
        mvn_exit_override=1,
        shell_runner=lambda c, cwd, t: (1, "fail", ""),
    )
    assert result["status"] != "passed"


def test_pass_blocked_when_mixed_majors(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    handover["budget"]["max_turns"] = 2
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
        majors_override=[52, 61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] != "passed"


def test_fail_continue_lists_failed_verifier_ids(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    handover["budget"]["max_turns"] = 3
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
        majors_override=[52, 61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] != "passed"
    assert result["turns"] > 1
    msg = _first_fail_continue_user(paths.agent_dir)
    assert "class_majors" in msg
    assert "Quality gate blocked" in msg
    assert "Amazon" not in msg
    assert "MigrationBench" not in msg


def test_fail_continue_lists_mvn_verify(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    # Clear bytecode task dependency path: keep spring task open via boot2? use boot3
    # but force mvn fail; majors ok so spring/tasks may still block — still need mvn_verify listed
    handover["budget"]["max_turns"] = 3
    # Mark spring task already done-friendly: boot 3.2 + majors 61 + mvn fail
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
        majors_override=[61],
        mvn_exit_override=1,
        shell_runner=lambda c, cwd, t: (1, "[ERROR] boom", ""),
    )
    assert result["status"] != "passed"
    assert result["turns"] > 1
    msg = _first_fail_continue_user(paths.agent_dir)
    assert "mvn_verify" in msg


def test_fail_continue_lists_spring_boot_floor(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    handover["budget"]["max_turns"] = 3
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] != "passed"
    msg = _first_fail_continue_user(paths.agent_dir)
    assert "spring_boot_floor" in msg


def test_open_error_tasks_block_pass_even_if_verifiers_ok(tmp_path: Path) -> None:
    """All verifiers ok but must_clear tasks remain → not passed.

    With boot3 + majors 61 + mvn 0, reconcile should clear tasks — so force a
    non-reconciled check_id that verifiers cannot clear.
    """
    handover, paths = _layout(tmp_path, boot="3.2.0")
    handover["tasks"].append(
        {
            "id": "demo:manual:orphan",
            "kind": "static_gap",
            "check_id": "orphan_custom_check",
            "priority": 10,
            "title": "orphan",
            "severity": "error",
            "evidence_paths": [],
            "related_task_ids": [],
            "depends_on": [],
        }
    )
    handover["budget"]["max_turns"] = 2
    path = paths.handover_path
    path.write_text(json.dumps(handover, indent=2), encoding="utf-8")
    handover, paths = resolve_from_handover(path)
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] != "passed"
