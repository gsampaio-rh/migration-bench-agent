"""Offline handover contract tests."""

from __future__ import annotations

import json
from pathlib import Path

from migbench_pipeline.handover.core import handover_run
from migbench_pipeline.handover.tasks import (
    dedup_spring_tasks,
    priority_for,
    tasks_from_residual,
)
from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ledger.core import ledger_run
from migbench_pipeline.observer.core import observe_run
from migbench_pipeline.residual.core import residual_run
from migbench_pipeline.rewrite.core import rewrite_run
from migbench_pipeline.rewrite.runner import RunnerResult
from migbench_pipeline.run_layout import write_repo_json


class TelemetryStub:
    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        pom = workspace_path / "pom.xml"
        text = pom.read_text(encoding="utf-8")
        pom.write_text(
            text.replace("1.8", "17").replace(">8<", ">17<"),
            encoding="utf-8",
        )
        return RunnerResult(
            status="changed",
            telemetry={
                "passes": [
                    {
                        "name": "java",
                        "recipes": ["r"],
                        "exit_code": 0,
                        "changes_detected": True,
                        "error": None,
                        "timed_out": False,
                    }
                ],
                "spring_detected": False,
                "spring_boot_version_before": None,
                "spring_boot_version_after": None,
                "java_props_before": {"java.version": "1.8"},
                "java_props_after": {"java.version": "17"},
            },
        )


def test_handover_has_tasks_from_workspace_tests(
    fixtures_dir: Path, runs_root: Path
) -> None:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="ho-1",
    )
    run_dir = runs_root / "ho-1"
    from migbench_pipeline.rewrite.hygiene import NoOpPostRewriteHygiene

    rewrite_run(run_dir, runner=TelemetryStub(), hygiene=NoOpPostRewriteHygiene())
    write_repo_json(
        run_dir,
        "known-alpha",
        "characterize_baseline.json",
        {
            "instance_id": "known-alpha",
            "exit_code": 0,
            "tests_passed": 1,
            "tests_failed": 0,
            "tests": [
                {
                    "class": "com.A",
                    "name": "ok",
                    "status": "passed",
                    "message": "",
                }
            ],
            "compiled_majors": [52],
        },
    )
    write_repo_json(
        run_dir,
        "known-alpha",
        "characterize_workspace.json",
        {
            "instance_id": "known-alpha",
            "exit_code": 1,
            "tests_passed": 0,
            "tests_failed": 1,
            "tests": [
                {
                    "class": "com.A",
                    "name": "ok",
                    "status": "error",
                    "message": "boom",
                }
            ],
            "compiled_majors": [61],
        },
    )
    observe_run(run_dir)
    ledger_run(run_dir)
    residual_run(run_dir)
    out = handover_run(run_dir)
    doc = json.loads(
        (
            run_dir / "known-alpha" / "stages" / "handover" / "handover.json"
        ).read_text(encoding="utf-8")
    )
    assert doc["schema_version"] == 3
    assert doc["goal"]["target"] == "java17_migrationbench"
    assert doc["goal"]["stop"] == {
        "require_all_verifiers": True,
        "require_all_error_tasks_done": True,
    }
    assert doc["budget"]["max_turns"] == 80
    assert doc["budget"]["escalate_after_consecutive_failed_quality_gates"] == 3
    assert doc["goal"]["verifiers"][0]["command"] == "mvn clean verify"
    assert doc["goal"]["verifiers"][1]["expect"]["class_majors"] == [61]
    assert not any(v["id"] == "spring_boot_floor" for v in doc["goal"]["verifiers"])
    assert doc["tasks"]
    assert any(t["kind"] in {"test_failure", "finding"} for t in doc["tasks"])
    assert all("related_task_ids" in t for t in doc["tasks"])
    assert all("depends_on" in t for t in doc["tasks"])
    assert doc["artifacts"]["residual_graph"].endswith(
        "stages/residual/result.json"
    )
    assert "blocking_facts" in doc["context"]
    assert "Do not invoke OpenRewrite" in doc["constraints"][3]
    assert out["run_id"] == "ho-1"
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["repos"][0]["handover_tasks"] >= 1


def test_priority_for_check_ids_differentiates_static_gaps() -> None:
    assert priority_for("static_gap", "spring_boot_major") < priority_for(
        "static_gap", "java17_bytecode"
    )
    assert priority_for("static_gap", "java17_bytecode") < priority_for(
        "static_gap", "spring_upgrade_noop"
    )
    assert priority_for("test_failure", "workspace_tests") < priority_for(
        "static_gap", "spring_boot_major"
    )


def test_dedup_spring_merges_noop_into_boot_major() -> None:
    tasks = [
        {
            "id": "r:static_gap:java17_bytecode:1",
            "kind": "static_gap",
            "check_id": "java17_bytecode",
            "priority": 30,
            "title": "majors bad",
            "severity": "error",
            "evidence_paths": ["r/characterize_workspace.json"],
            "related_task_ids": [],
            "depends_on": [],
        },
        {
            "id": "r:static_gap:spring_boot_major:2",
            "kind": "static_gap",
            "check_id": "spring_boot_major",
            "priority": 20,
            "title": "Spring Boot major 2",
            "severity": "error",
            "evidence_paths": ["r/workspace/pom.xml"],
            "related_task_ids": [],
            "depends_on": [],
        },
        {
            "id": "r:static_gap:spring_upgrade_noop:3",
            "kind": "static_gap",
            "check_id": "spring_upgrade_noop",
            "priority": 40,
            "title": "Spring upgrade noop",
            "severity": "warning",
            "evidence_paths": ["r/rewrite.json"],
            "related_task_ids": [],
            "depends_on": [],
        },
    ]
    out = dedup_spring_tasks(tasks)
    checks = [t["check_id"] for t in out]
    assert "spring_upgrade_noop" not in checks
    assert "spring_boot_major" in checks
    boot = next(t for t in out if t["check_id"] == "spring_boot_major")
    assert "r/rewrite.json" in boot["evidence_paths"]
    assert "r:static_gap:spring_upgrade_noop:3" in boot["related_task_ids"]
    assert "Spring upgrade noop" in boot["title"]


def test_tasks_from_residual_spring_hello_world_shape() -> None:
    residual = {
        "nodes": [
            {
                "id": "hw:static_gap:java17_bytecode:1",
                "kind": "static_gap",
                "check_id": "java17_bytecode",
                "severity": "error",
                "message": "compiled majors [52] != required {61}",
                "evidence_path": "hw/characterize_workspace.json",
            },
            {
                "id": "hw:static_gap:spring_boot_major:2",
                "kind": "static_gap",
                "check_id": "spring_boot_major",
                "severity": "error",
                "message": "Spring Boot major 2 (< 3); version='2.1.3.RELEASE'",
                "evidence_path": "hw/workspace/pom.xml",
            },
            {
                "id": "hw:static_gap:spring_upgrade_noop:3",
                "kind": "static_gap",
                "check_id": "spring_upgrade_noop",
                "severity": "warning",
                "message": "Spring upgrade noop or incomplete",
                "evidence_path": "hw/rewrite.json",
            },
        ]
    }
    tasks = tasks_from_residual(residual)
    assert len(tasks) == 2
    by_check = {t["check_id"]: t for t in tasks}
    assert set(by_check) == {"spring_boot_major", "java17_bytecode"}
    assert by_check["spring_boot_major"]["priority"] < by_check[
        "java17_bytecode"
    ]["priority"]
    assert by_check["java17_bytecode"]["depends_on"] == [
        "hw:static_gap:spring_boot_major:2"
    ]
    assert "hw:static_gap:spring_upgrade_noop:3" in by_check[
        "spring_boot_major"
    ]["related_task_ids"]


def test_handover_spring_residual_writes_verifiers_and_dedup(
    fixtures_dir: Path, runs_root: Path
) -> None:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="ho-spring",
    )
    run_dir = runs_root / "ho-spring"
    write_repo_json(
        run_dir,
        "known-alpha",
        "rewrite.json",
        {
            "status": "changed",
            "spring_detected": True,
            "spring_boot_version_before": "2.1.3.RELEASE",
            "spring_boot_version_after": "2.1.3.RELEASE",
            "java_props_after": {
                "java.version": "17",
                "maven.compiler.release": None,
                "maven.compiler.source": None,
                "maven.compiler.target": None,
            },
        },
    )
    write_repo_json(
        run_dir,
        "known-alpha",
        "characterize_workspace.json",
        {
            "instance_id": "known-alpha",
            "exit_code": 0,
            "tests_passed": 3,
            "tests_failed": 0,
            "compiled_majors": [52],
        },
    )
    write_repo_json(
        run_dir,
        "known-alpha",
        "residual_graph.json",
        {
            "instance_id": "known-alpha",
            "nodes": [
                {
                    "id": "known-alpha:static_gap:java17_bytecode:1",
                    "kind": "static_gap",
                    "check_id": "java17_bytecode",
                    "severity": "error",
                    "message": "compiled majors [52] != required {61}",
                    "evidence_path": "known-alpha/characterize_workspace.json",
                },
                {
                    "id": "known-alpha:static_gap:spring_boot_major:2",
                    "kind": "static_gap",
                    "check_id": "spring_boot_major",
                    "severity": "error",
                    "message": "Spring Boot major 2 (< 3)",
                    "evidence_path": "known-alpha/src/workspace/pom.xml",
                },
                {
                    "id": "known-alpha:static_gap:spring_upgrade_noop:3",
                    "kind": "static_gap",
                    "check_id": "spring_upgrade_noop",
                    "severity": "warning",
                    "message": "Spring upgrade noop",
                    "evidence_path": "known-alpha/rewrite.json",
                },
            ],
            "edges": [],
        },
    )
    handover_run(run_dir)
    doc = json.loads(
        (
            run_dir / "known-alpha" / "stages" / "handover" / "handover.json"
        ).read_text(encoding="utf-8")
    )
    assert doc["schema_version"] == 3
    assert len(doc["tasks"]) == 2
    assert [t["check_id"] for t in doc["tasks"]] == [
        "spring_boot_major",
        "java17_bytecode",
    ]
    verifier_ids = [v["id"] for v in doc["goal"]["verifiers"]]
    assert verifier_ids == [
        "mvn_verify",
        "class_majors",
        "dependency_floors",
        "spring_boot_floor",
    ]
    boot_v = next(v for v in doc["goal"]["verifiers"] if v["id"] == "spring_boot_floor")
    assert boot_v["expect"]["spring_boot_major_min"] == 3
    assert any("Spring Boot major" in c for c in doc["goal"]["success_criteria"])
    facts = doc["context"]["blocking_facts"]
    assert any("majors" in f for f in facts)
    assert any("Spring Boot" in f for f in facts)
    assert any("java props" in f for f in facts)


def test_handover_priorities_dep_reactor() -> None:
    from migbench_pipeline.handover import tasks as handover_tasks

    assert isinstance(handover_tasks._CHECK_PRIORITY["dep_version_gap"], int)
    assert isinstance(handover_tasks._CHECK_PRIORITY["reactor_sibling_resolve"], int)
    residual = {
        "nodes": [
            {
                "id": "x:static_gap:dep_version_gap:0",
                "kind": "static_gap",
                "check_id": "dep_version_gap",
                "severity": "error",
                "message": "dep gap",
                "evidence_path": None,
            },
            {
                "id": "x:static_gap:reactor_sibling_resolve:1",
                "kind": "static_gap",
                "check_id": "reactor_sibling_resolve",
                "severity": "error",
                "message": "reactor",
                "evidence_path": None,
            },
        ]
    }
    out = handover_tasks.tasks_from_residual(residual)
    by_check = {t["check_id"]: t for t in out}
    assert (
        by_check["dep_version_gap"]["priority"]
        == handover_tasks._CHECK_PRIORITY["dep_version_gap"]
    )
    assert (
        by_check["reactor_sibling_resolve"]["priority"]
        == handover_tasks._CHECK_PRIORITY["reactor_sibling_resolve"]
    )


def test_init_task_state_must_clear_error_residuals() -> None:
    from migbench_agent.artifacts.task_state import init_task_state

    state = init_task_state(
        {
            "tasks": [
                {
                    "id": "t1",
                    "check_id": "dep_version_gap",
                    "severity": "error",
                    "kind": "static_gap",
                },
                {
                    "id": "t2",
                    "check_id": "reactor_sibling_resolve",
                    "severity": "error",
                    "kind": "static_gap",
                },
                {
                    "id": "t3",
                    "check_id": "dep_version_gap",
                    "severity": "warning",
                    "kind": "static_gap",
                },
            ]
        }
    )
    by_id = {t["id"]: t for t in state["tasks"]}
    assert by_id["t1"]["must_clear"] is True
    assert by_id["t2"]["must_clear"] is True
    assert by_id["t3"]["must_clear"] is False


def test_blocking_facts_includes_dependency_bumps() -> None:
    from migbench_pipeline.handover.tasks import blocking_facts

    facts = blocking_facts(
        rewrite={
            "status": "changed",
            "dependency_bumps": [
                {"gav": "com.h2database:h2", "from_version": "1.4.200", "to_version": "2.3.232"},
                {"gav": "org.slf4j:slf4j-api", "from_version": "1.7.36", "to_version": "2.0.16"},
            ],
        },
        majors=[61],
        java_props={},
        tasks=[],
        regressions=[],
    )
    assert any("dependency floors applied" in f and "com.h2database:h2" in f for f in facts)


def test_blocking_facts_prioritizes_dep_floor_gaps() -> None:
    from migbench_pipeline.handover.tasks import blocking_facts

    facts = blocking_facts(
        rewrite={"status": "changed"},
        majors=[61],
        java_props={"java.version": "17"},
        tasks=[
            {
                "check_id": "dep_version_gap",
                "title": (
                    "dependency org.slf4j:slf4j-api version 1.7.36 "
                    "below floor 2.0.16"
                ),
            }
        ],
        regressions=[],
    )
    assert facts[0] == "dep floor gap: org.slf4j:slf4j-api 1.7.36 → 2.0.16"
    assert any("rewrite status" in f for f in facts)
