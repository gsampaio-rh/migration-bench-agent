"""Offline residual agent tests (no live LLM, no external eval)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from migbench_agent.harness import run_agent
from migbench_agent.llm import FakeProvider
from migbench_agent.context import estimate_chars, prepare_messages_for_model
from migbench_agent.policy.yield_completion import (
    completion_yield_passed,
    reconcile_tasks,
    run_goal_verifiers,
)
from migbench_agent.tools import ToolExecutor
from migbench_agent.workspace.paths import AgentPaths, resolve_from_handover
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
        "run_id": "agent-test",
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
        "artifacts": {"residual_graph": "demo/residual_graph.json"},
        "constraints": agent_constraints(),
    }


def _pom(boot: str = "2.1.3.RELEASE") -> str:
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


def _layout(tmp: Path, boot: str = "2.1.3.RELEASE") -> tuple[dict[str, Any], AgentPaths]:
    run_dir = tmp / "agent-test"
    ws = run_dir / "demo" / "workspace"
    base = run_dir / "demo" / "baseline"
    ws.mkdir(parents=True)
    base.mkdir(parents=True)
    (ws / "pom.xml").write_text(_pom(boot), encoding="utf-8")
    handover = _handover()
    path = run_dir / "demo" / "handover.json"
    path.write_text(json.dumps(handover, indent=2), encoding="utf-8")
    doc, paths = resolve_from_handover(path)
    return doc, paths


def test_quality_gate_fails_on_boot2_even_if_majors_and_mvn_ok(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    results = run_goal_verifiers(
        handover,
        workspace=paths.workspace,
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
    )
    by_id = {r["id"]: r for r in results}
    assert by_id["mvn_verify"]["ok"] is True
    assert by_id["class_majors"]["ok"] is True
    assert by_id["spring_boot_floor"]["ok"] is False
    state = {
        "tasks": [
            {
                "id": t["id"],
                "check_id": t["check_id"],
                "must_clear": True,
                "status": "open",
            }
            for t in handover["tasks"]
        ]
    }
    state = reconcile_tasks(state, results)
    assert completion_yield_passed(handover, state, results) is False


def test_quality_gate_passes_boot3_majors_mvn(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    results = run_goal_verifiers(
        handover,
        workspace=paths.workspace,
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
    )
    state = {
        "tasks": [
            {
                "id": t["id"],
                "check_id": t["check_id"],
                "must_clear": True,
                "status": "open",
            }
            for t in handover["tasks"]
        ]
    }
    state = reconcile_tasks(state, results)
    assert all(t["status"] == "done" for t in state["tasks"])
    assert completion_yield_passed(handover, state, results) is True


def test_shell_denies_eval_commands(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute("shell", {"command": "python run_eval.py --docker"})
    assert out["ok"] is False
    assert "denied" in out["error"]


def test_shell_denies_run_external_eval_script(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute(
        "shell",
        {"command": "./scripts/run-external-eval.sh runs/some-run"},
    )
    assert out["ok"] is False
    assert "denied" in out["error"]


def test_shell_truncates_huge_output(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 0, "\n".join(f"line-{i}" for i in range(2000)), ""

    ex = ToolExecutor(paths=paths, handover=handover, shell_runner=runner, turn=1)
    out = ex.execute("shell", {"command": "mvn clean verify"})
    assert out["truncated"] is True
    assert out["stdout_tail"].count("\n") < 100
    assert "line-1999" in out["stdout_tail"]
    assert "line-0\n" not in out["stdout_tail"]
    assert Path(out["log_path"]).is_file()
    full = Path(out["log_path"]).read_text(encoding="utf-8")
    assert full.count("\n") >= 1999


def test_baseline_write_rejected(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    (paths.baseline / "pom.xml").write_text(_pom(), encoding="utf-8")
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute(
        "edit_file",
        {
            "path": str(paths.baseline / "pom.xml"),
            "old_string": "2.1.3.RELEASE",
            "new_string": "3.2.0",
        },
    )
    assert out["ok"] is False
    assert "forbidden" in out["error"] or "baseline" in out["error"]


def test_read_file_missing_path_returns_tool_error(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute("read_file", {"path": "does-not-exist.xml"})
    assert out["ok"] is False
    assert "cannot read" in out["error"]


def test_edit_file_missing_path_returns_tool_error(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute(
        "edit_file",
        {
            "path": "missing.java",
            "old_string": "a",
            "new_string": "b",
        },
    )
    assert out["ok"] is False
    assert "cannot edit" in out["error"]


def test_edit_file_pom_property_bump_ok(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute(
        "edit_file",
        {
            "path": "pom.xml",
            "old_string": "<java.version>17</java.version>",
            "new_string": "<java.version>21</java.version>",
        },
    )
    assert out["ok"] is True
    text = (paths.workspace / "pom.xml").read_text(encoding="utf-8")
    assert "<java.version>21</java.version>" in text


def test_edit_file_pom_broken_xml_rejected(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    before = (paths.workspace / "pom.xml").read_text(encoding="utf-8")
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute(
        "edit_file",
        {
            "path": "pom.xml",
            "old_string": "<artifactId>demo</artifactId>",
            "new_string": "<artifactId>demo</artifactId><unclosed>",
        },
    )
    assert out["ok"] is False
    assert "well-formed" in out["error"]
    assert (paths.workspace / "pom.xml").read_text(encoding="utf-8") == before


def test_edit_file_pom_duplicate_artifact_id_rejected(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    before = (paths.workspace / "pom.xml").read_text(encoding="utf-8")
    ex = ToolExecutor(paths=paths, handover=handover)
    out = ex.execute(
        "edit_file",
        {
            "path": "pom.xml",
            "old_string": "<artifactId>demo</artifactId>",
            "new_string": (
                "<artifactId>demo</artifactId>\n  <artifactId>demo-dup</artifactId>"
            ),
        },
    )
    assert out["ok"] is False
    assert "duplicate" in out["error"]
    assert "artifactId" in out["error"]
    assert (paths.workspace / "pom.xml").read_text(encoding="utf-8") == before


class _TimeoutProvider:
    """Provider that raises TimeoutError on first complete (after retries exhausted)."""

    model = "timeout-fake"

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        raise TimeoutError(
            "LLM request timed out after 3 attempts (timeout=300.0s)"
        )


def test_provider_timeout_writes_result_json(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=_TimeoutProvider(),  # type: ignore[arg-type]
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] == "provider_timeout"
    assert result.get("reason")
    written = json.loads(
        (paths.agent_dir / "result.json").read_text(encoding="utf-8")
    )
    assert written["status"] == "provider_timeout"
    trace_lines = (
        paths.agent_dir / "trace.jsonl"
    ).read_text(encoding="utf-8").strip().splitlines()
    assert trace_lines
    last = json.loads(trace_lines[-1])
    assert last.get("type") == "session_end"
    assert last.get("result_status") == "provider_timeout"


def test_fake_repair_passes(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="repair"),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] == "passed"
    pom = (paths.workspace / "pom.xml").read_text(encoding="utf-8")
    assert "3.2.0" in pom
    task_state = json.loads(
        (paths.agent_dir / "task_state.json").read_text(encoding="utf-8")
    )
    assert all(
        t["status"] == "done" for t in task_state["tasks"] if t["must_clear"]
    )


def test_fake_escalate(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="2.1.3.RELEASE")
    handover["budget"]["max_turns"] = 20
    handover["budget"]["escalate_after_consecutive_failed_quality_gates"] = 3
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="escalate"),
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        shell_runner=lambda c, cwd, t: (0, "ok", ""),
    )
    assert result["status"] == "escalated"
    assert "2.1.3.RELEASE" in (paths.workspace / "pom.xml").read_text(
        encoding="utf-8"
    )


def test_blocked_on_process_failure(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    handover["tasks"] = [
        {
            "id": "demo:process_failure",
            "kind": "process_failure",
            "check_id": None,
            "priority": 0,
            "title": "workspace process failure",
            "severity": "error",
            "evidence_paths": [],
            "related_task_ids": [],
            "depends_on": [],
        }
    ]
    result = run_agent(
        handover=handover,
        paths=paths,
        provider=FakeProvider(script="noop_yield"),
    )
    assert result["status"] == "blocked_input"


def test_context_prepare_does_not_keep_huge_tool_payloads() -> None:
    handover = _handover()
    task_state = {
        "tasks": [
            {
                "id": "t1",
                "check_id": "spring_boot_major",
                "must_clear": True,
                "status": "open",
            }
        ]
    }
    huge = "x" * 5000
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [],
            "_turn": 1,
        },
        {
            "role": "tool",
            "name": "shell",
            "content": huge,
            "_turn": 1,
        },
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [],
            "_turn": 5,
        },
        {
            "role": "tool",
            "name": "shell",
            "content": "recent",
            "_turn": 5,
        },
    ]
    prepared = prepare_messages_for_model(
        messages,
        handover=handover,
        task_state=task_state,
        last_quality_gate=None,
        mutating_turn_indices=[1, 2, 3, 4, 5],
    )
    joined = json.dumps(prepared)
    assert huge not in joined
    assert "cleared tool_result" in joined
    assert estimate_chars(prepared) < estimate_chars(messages)


def test_mvn_verify_fails_when_exit_ok_but_zero_tests(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    results = run_goal_verifiers(
        handover,
        workspace=paths.workspace,
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=0,
    )
    by_id = {r["id"]: r for r in results}
    assert by_id["mvn_verify"]["ok"] is False
    assert by_id["mvn_verify"]["error_type"] == "ZERO_TESTS_DISCOVERED"
    assert by_id["mvn_verify"]["num_tests"] == 0
    assert "next_actions" in by_id["mvn_verify"]


def test_mvn_verify_counts_surefire_xml(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path, boot="3.2.0")
    reports = paths.workspace / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-Demo.xml").write_text(
        """<?xml version="1.0"?>
<testsuite>
  <testcase classname="Demo" name="ok"/>
  <testcase classname="Demo" name="also"/>
</testsuite>
""",
        encoding="utf-8",
    )
    results = run_goal_verifiers(
        handover,
        workspace=paths.workspace,
        majors_override=[61],
        mvn_exit_override=0,
    )
    by_id = {r["id"]: r for r in results}
    assert by_id["mvn_verify"]["ok"] is True
    assert by_id["mvn_verify"]["num_tests"] == 2


def test_fail_continue_zero_tests_is_incisive(tmp_path: Path) -> None:
    from migbench_agent.messages.prompts import fail_continue_user_message

    msg = fail_continue_user_message(
        failed_ids=["mvn_verify"],
        open_ids=[],
        last_quality_gate={
            "passed": False,
            "verifiers": [
                {
                    "id": "mvn_verify",
                    "ok": False,
                    "exit_code": 0,
                    "num_tests": 0,
                    "surefire_reports": "none",
                    "error_type": "ZERO_TESTS_DISCOVERED",
                }
            ],
        },
    )
    assert "Quality gate blocked completion" in msg
    assert "Unmet criterion:" in msg
    assert "ZERO_TESTS_DISCOVERED" in msg
    assert "Do NOT:" in msg
    assert "num_tests" in msg
