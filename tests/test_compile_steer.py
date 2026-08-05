"""Compile-steer: next_actions prioritize error_signature.path for Java symbols."""

from __future__ import annotations

from pathlib import Path

from migbench_agent.messages.prompts import fail_continue_user_message
from migbench_agent.tools.goal_checks import run_goal_check
from migbench_agent.tools.compile_steer import (
    is_java_compile_signature,
    maven_failure_next_actions,
    workspace_relative_java_path,
)
from migbench_agent.tools.maven_parse import parse_maven_error_signature

MAVEN_COMPILE = """
[INFO] --- maven-compiler-plugin:3.11.0:compile (default-compile) @ visor-sensors ---
[ERROR] COMPILATION ERROR :
[ERROR] /data/run/cloudiator__visor/src/workspace/visor-sensors/src/main/java/de/uniulm/omi/cloudiator/visor/sensors/bandwith/IperfSensor.java:[126,38] cannot find symbol
  symbol:   method getHostText()
  location: variable hostAndPort of type com.google.common.net.HostAndPort
"""


def test_workspace_relative_java_path_strips_run_prefixes() -> None:
    abs_path = (
        "/data/run/cloudiator__visor/src/workspace/visor-sensors/src/main/java/"
        "de/acme/IperfSensor.java"
    )
    assert workspace_relative_java_path(abs_path) == (
        "visor-sensors/src/main/java/de/acme/IperfSensor.java"
    )
    assert (
        workspace_relative_java_path("/workspace/src/main/java/com/acme/App.java")
        == "src/main/java/com/acme/App.java"
    )


def test_is_java_compile_signature_requires_java_path() -> None:
    sig = parse_maven_error_signature(MAVEN_COMPILE, "", exit_code=1)
    assert is_java_compile_signature(sig) is True
    assert is_java_compile_signature({"message": "cannot find symbol"}) is False
    assert (
        is_java_compile_signature(
            {"path": "pom.xml", "message": "cannot find symbol"}
        )
        is False
    )


def test_maven_failure_next_actions_steers_to_java_file() -> None:
    sig = parse_maven_error_signature(MAVEN_COMPILE, "", exit_code=1)
    actions = maven_failure_next_actions(sig)
    assert actions[0].startswith("read_file `visor-sensors/")
    assert "IperfSensor.java" in actions[0]
    assert "cannot find symbol" in actions[0]
    assert any("only edit POM" in a for a in actions)


def test_maven_failure_next_actions_surefire_fallback() -> None:
    actions = maven_failure_next_actions(
        {"message": "Tests run: 1, Failures: 1"},
        surefire_failures=["com.acme.FooTest#bar"],
    )
    assert "com.acme.FooTest#bar" in actions[0]
    assert "read_file" not in actions[0]


def test_fail_continue_compile_steer_names_java_path() -> None:
    sig = parse_maven_error_signature(MAVEN_COMPILE, "", exit_code=1)
    msg = fail_continue_user_message(
        failed_ids=["mvn_verify"],
        open_ids=[],
        last_quality_gate={
            "passed": False,
            "verifiers": [
                {
                    "id": "mvn_verify",
                    "ok": False,
                    "exit_code": 1,
                    "num_tests": 0,
                    "error_type": "MVN_VERIFY_FAILED",
                    "error_signature": sig,
                }
            ],
        },
    )
    assert "Next actions:" in msg
    assert "IperfSensor.java" in msg
    assert "only edit POM" in msg


def test_mvn_verify_tool_next_actions_compile_steer(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "pom.xml").write_text(
        "<project><modelVersion>4.0.0</modelVersion>"
        "<groupId>x</groupId><artifactId>x</artifactId>"
        "<version>1</version></project>",
        encoding="utf-8",
    )

    def runner(command: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
        return 1, MAVEN_COMPILE, ""

    result = run_goal_check(
        {
            "id": "mvn_verify",
            "command": "mvn clean verify",
            "expect": {"exit_code": 0, "num_tests_min": 1},
        },
        workspace=workspace,
        shell_runner=runner,
    )
    assert result["ok"] is False
    actions = result["next_actions"]
    assert any("IperfSensor.java" in a for a in actions)
    assert any("only edit POM" in a for a in actions)
