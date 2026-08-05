"""HS catch-up: Maven error_signature, Surefire digest, sticky survival."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from migbench_agent.artifacts.dirs import init_agent_dir
from migbench_agent.artifacts.task_state import init_task_state, write_task_state
from migbench_agent.config import CLEAR_AFTER_MUTATING_TURNS
from migbench_agent.messages import sticky_user_payload
from migbench_agent.context import prepare_messages_for_model
from migbench_agent.tools.maven_parse import (
    parse_maven_error_signature,
    parse_surefire_failures,
)
from migbench_agent.tools.goal_checks import run_goal_check
from migbench_agent.tools.executor import SHELL_TAIL_LINES, ToolExecutor
from migbench_agent.workspace.paths import resolve_from_handover
from migbench_pipeline.handover.tasks import (
    agent_budget,
    agent_constraints,
    goal_stop,
    goal_success_criteria,
    goal_verifiers,
)

MAVEN_COMPILE_FIXTURE = """
[INFO] Scanning for projects...
[INFO] -------------------< com.acme:oauth2-with-jira >-------------------
[INFO] Building oauth2-with-jira 1.0.0
[INFO] --------------------------------[ jar ]---------------------------------
[INFO] --- maven-compiler-plugin:3.11.0:compile (default-compile) @ oauth2-with-jira ---
[INFO] -------------------------------------------------------------
[ERROR] COMPILATION ERROR : 
[INFO] -------------------------------------------------------------
[ERROR] /workspace/src/main/java/com/acme/App.java:[10,15] cannot find symbol
  symbol:   class MissingType
  location: class com.acme.App
[INFO] 1 error
[INFO] -------------------------------------------------------------
[ERROR] Failed to execute goal org.apache.maven.plugins:maven-compiler-plugin:3.11.0:compile (default-compile) on project oauth2-with-jira: Compilation failure
"""

SUREFIRE_TWO_FAILURES = (
    "[INFO] -------------------------------------------------------\n"
    "[INFO]  T E S T S\n"
    "[INFO] -------------------------------------------------------\n"
    "[ERROR] Tests run: 4, Failures: 2, Errors: 0, Skipped: 0\n"
    "com.acme.AlphaTest.testOne  Time elapsed: 0.01 s  <<< FAILURE!\n"
    "com.acme.BetaTest.testTwo  Time elapsed: 0.02 s  <<< FAILURE!\n"
    + "\n".join([f"Downloading from central: https://repo{i}.example/x" for i in range(25)])
    + "\n"
)


def _handover() -> dict[str, Any]:
    budget = agent_budget()
    return {
        "schema_version": 3,
        "run_id": "hs-test",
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
            }
        ],
        "artifacts": {},
        "constraints": agent_constraints(),
    }


def _layout(tmp: Path) -> tuple[dict[str, Any], Any]:
    run_dir = tmp / "hs-test"
    ws = run_dir / "demo" / "workspace"
    base = run_dir / "demo" / "baseline"
    ws.mkdir(parents=True)
    base.mkdir(parents=True)
    (ws / "pom.xml").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<project>
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>3.2.0</version>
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


def test_shell_compile_failure_has_error_signature(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, MAVEN_COMPILE_FIXTURE, ""

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=1
    )
    obs = ex.execute("shell", {"command": "mvn -q compile"})
    assert obs["ok"] is False
    assert obs["exit_code"] == 1
    sig = obs["error_signature"]
    assert isinstance(sig, dict)
    assert "COMPILATION ERROR" in sig["message"]
    assert sig["module"] == "oauth2-with-jira"


def test_mvn_verify_tool_nested_error_signature(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, "[ERROR] Failed to execute goal on project demo: boom\n", ""

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=1
    )
    obs = ex.execute("mvn_verify", {})
    assert obs["ok"] is False
    nested = obs["result"]
    assert "ERROR" in nested["error_signature"]["message"]


def test_check_class_majors_and_spring_boot_floor_tools(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(
        paths=paths,
        handover=handover,
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        turn=1,
    )
    majors = ex.execute("check_class_majors", {})
    assert majors["ok"] is True
    assert majors["result"]["class_majors"] == [61]
    boot = ex.execute("check_spring_boot_floor", {})
    assert boot["ok"] is True
    assert boot["result"]["spring_boot_major"] == 3


def test_run_goal_verifiers_tool_suite(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    ex = ToolExecutor(
        paths=paths,
        handover=handover,
        majors_override=[61],
        mvn_exit_override=0,
        num_tests_override=1,
        turn=1,
    )
    obs = ex.execute("run_goal_verifiers", {})
    assert obs["ok"] is True
    by_id = {r["id"]: r for r in obs["results"]}
    assert set(by_id) >= {"mvn_verify", "class_majors", "spring_boot_floor"}
    assert all(by_id[k]["ok"] for k in ("mvn_verify", "class_majors", "spring_boot_floor"))


def test_truncated_shell_log_equals_full_stdout(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    huge = "\n".join(f"line-{i}" for i in range(SHELL_TAIL_LINES + 40))

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 0, huge, ""

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=2
    )
    obs = ex.execute("shell", {"command": "mvn -q test"})
    assert obs["truncated"] is True
    assert obs["log_path"]
    log_path = Path(obs["log_path"])
    assert log_path.is_file()
    assert "tool_logs" in log_path.parts
    assert log_path.read_text(encoding="utf-8") == huge
    assert len(obs["stdout_tail"]) < len(huge)
    assert obs["stdout_tail"] in huge


def test_surefire_two_failures_before_download_noise(tmp_path: Path) -> None:
    failures = parse_surefire_failures(SUREFIRE_TWO_FAILURES)
    assert failures == [
        "com.acme.AlphaTest#testOne",
        "com.acme.BetaTest#testTwo",
    ]
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, SUREFIRE_TWO_FAILURES, ""

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=1
    )
    obs = ex.execute("shell", {"command": "mvn test"})
    assert obs["surefire_failures"] == failures
    serialized = json.dumps(obs)
    i1 = serialized.find("com.acme.AlphaTest#testOne")
    i2 = serialized.find("com.acme.BetaTest#testTwo")
    idown = serialized.find("Downloading from")
    assert i1 >= 0 and i2 >= 0 and idown >= 0
    assert i1 < idown and i2 < idown


def test_sticky_failure_survives_clear_and_compact(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    init_agent_dir(paths.agent_dir)
    task_state = init_task_state(handover)
    sig = parse_maven_error_signature(MAVEN_COMPILE_FIXTURE, "", exit_code=1)
    task_state["last_failure_signature"] = {
        k: sig[k]
        for k in ("module", "goal", "message", "path", "exit_code")
        if k in sig
    }
    task_state["observed_class_majors"] = [52, 61]
    write_task_state(paths.agent_dir, task_state)
    persisted = json.loads(
        (paths.agent_dir / "task_state.json").read_text(encoding="utf-8")
    )
    assert persisted["last_failure_signature"]["module"] == "oauth2-with-jira"

    last_gate = {"passed": False, "verifiers": [], "open_error_tasks": []}
    sticky = sticky_user_payload(
        handover, task_state, last_quality_gate=last_gate
    )
    snap = json.loads(sticky.split("\n", 1)[1])
    assert snap["last_failure_signature"] == task_state["last_failure_signature"]
    assert snap["observed_class_majors"] == [52, 61]
    assert snap["last_quality_gate"] == last_gate
    assert any(
        t.get("check_id") == "spring_boot_major" for t in snap["open_error_tasks"]
    )

    huge = "x" * 8000
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "initial"},
        {"role": "assistant", "content": None, "tool_calls": [], "_turn": 1},
        {"role": "tool", "name": "shell", "content": huge, "_turn": 1},
        {"role": "assistant", "content": None, "tool_calls": [], "_turn": 5},
        {"role": "tool", "name": "shell", "content": "recent", "_turn": 5},
    ]
    mutating = list(range(1, CLEAR_AFTER_MUTATING_TURNS + 3))
    old = os.environ.get("MIGBENCH_AGENT_CONTEXT_CHARS")
    os.environ["MIGBENCH_AGENT_CONTEXT_CHARS"] = "5000"
    try:
        prepared = prepare_messages_for_model(
            messages,
            handover=handover,
            task_state=task_state,
            last_quality_gate=None,
            mutating_turn_indices=mutating,
        )
    finally:
        if old is None:
            os.environ.pop("MIGBENCH_AGENT_CONTEXT_CHARS", None)
        else:
            os.environ["MIGBENCH_AGENT_CONTEXT_CHARS"] = old

    joined = json.dumps(prepared)
    assert "last_failure_signature" in joined
    assert "oauth2-with-jira" in joined
    assert huge not in joined


def test_non_maven_failure_best_effort_signature(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, "", "plain failure"

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=1
    )
    obs = ex.execute("shell", {"command": "false"})
    assert obs["error_signature"]["message"]
    assert "plain failure" in obs["error_signature"]["message"]


def test_successful_shell_omits_error_signature(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 0, "ok", ""

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=1
    )
    obs = ex.execute("shell", {"command": "true"})
    assert "error_signature" not in obs or obs.get("error_signature") is None


def test_empty_maven_failure_message_mentions_unparseable(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, "   \n  ", ""

    ex = ToolExecutor(
        paths=paths, handover=handover, shell_runner=runner, turn=1
    )
    obs = ex.execute("shell", {"command": "mvn"})
    assert re.search(
        r"(?i)(unparseable|empty)", obs["error_signature"]["message"]
    )


def test_class_majors_observed_in_sticky(tmp_path: Path) -> None:
    handover, _paths = _layout(tmp_path)
    task_state = init_task_state(handover)
    task_state["observed_class_majors"] = [52, 61]
    snap = json.loads(
        sticky_user_payload(handover, task_state).split("\n", 1)[1]
    )
    assert snap["observed_class_majors"] == [52, 61]


def test_verifier_direct_enrichment_on_mvn_verify(tmp_path: Path) -> None:
    handover, paths = _layout(tmp_path)
    verifier = next(
        v for v in handover["goal"]["verifiers"] if v["id"] == "mvn_verify"
    )

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, MAVEN_COMPILE_FIXTURE, ""

    result = run_goal_check(
        verifier, workspace=paths.workspace, shell_runner=runner
    )
    assert result["ok"] is False
    assert "COMPILATION ERROR" in result["error_signature"]["message"]
