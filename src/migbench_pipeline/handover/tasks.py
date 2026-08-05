"""Handover task assembly: priorities, Spring dedup, semantic depends_on."""

from __future__ import annotations

from typing import Any

REQUIRED_CLASS_MAJOR = 61
SPRING_BOOT_MAJOR_MIN = 3

_KIND_PRIORITY = {
    "process_failure": 0,
    "test_failure": 10,
    "static_gap": 20,
    "finding": 50,
}
_CHECK_PRIORITY = {
    "workspace_tests": 10,
    "regression_vs_baseline": 11,
    "baseline_tests": 15,
    "spring_boot_major": 20,
    # Dep floors / reactor hygiene before bytecode polish.
    "dep_version_gap": 22,
    "reactor_sibling_resolve": 24,
    "java17_bytecode": 30,
    "spring_upgrade_noop": 40,
}

_SPRING_PRIMARY_CHECK = "spring_boot_major"
_SPRING_NOOP_CHECK = "spring_upgrade_noop"


def tasks_from_residual(residual: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = residual.get("nodes") or []
    tasks: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        kind = str(node.get("kind") or "finding")
        check_id = node.get("check_id")
        check_key = str(check_id) if check_id else ""
        evidence = node.get("evidence_path")
        evidence_paths = [evidence] if isinstance(evidence, str) else []
        tasks.append(
            {
                "id": node.get("id"),
                "kind": kind,
                "check_id": check_id,
                "priority": priority_for(kind, check_key),
                "title": (node.get("message") or kind)[:200],
                "severity": node.get("severity") or "error",
                "evidence_paths": evidence_paths,
                "related_task_ids": [],
                "depends_on": [],
            }
        )
    tasks = dedup_spring_tasks(tasks)
    apply_semantic_depends_on(tasks)
    tasks.sort(key=lambda t: (t["priority"], t.get("id") or ""))
    return tasks


def priority_for(kind: str, check_id: str) -> int:
    if check_id in _CHECK_PRIORITY:
        return _CHECK_PRIORITY[check_id]
    return _KIND_PRIORITY.get(kind, 90)


def dedup_spring_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge spring_upgrade_noop into spring_boot_major when both exist."""
    primary = next(
        (t for t in tasks if t.get("check_id") == _SPRING_PRIMARY_CHECK), None
    )
    noop = next(
        (t for t in tasks if t.get("check_id") == _SPRING_NOOP_CHECK), None
    )
    if primary is None or noop is None:
        return tasks

    for path in noop.get("evidence_paths") or []:
        if path not in primary["evidence_paths"]:
            primary["evidence_paths"].append(path)
    related = list(primary.get("related_task_ids") or [])
    noop_id = noop.get("id")
    if isinstance(noop_id, str) and noop_id not in related:
        related.append(noop_id)
    primary["related_task_ids"] = related
    if noop.get("title") and noop["title"] not in (primary.get("title") or ""):
        primary["title"] = f"{primary['title']} | {noop['title']}"[:200]

    return [t for t in tasks if t.get("check_id") != _SPRING_NOOP_CHECK]


def apply_semantic_depends_on(tasks: list[dict[str, Any]]) -> None:
    """Boot major before bytecode gate when both residual gaps remain."""
    by_check = {
        t.get("check_id"): t
        for t in tasks
        if isinstance(t.get("check_id"), str)
    }
    boot = by_check.get(_SPRING_PRIMARY_CHECK)
    bytecode = by_check.get("java17_bytecode")
    if not boot or not bytecode:
        return
    boot_id = boot.get("id")
    if not isinstance(boot_id, str):
        return
    deps = list(bytecode.get("depends_on") or [])
    if boot_id not in deps:
        deps.append(boot_id)
    bytecode["depends_on"] = deps


def blocking_facts(
    *,
    rewrite: dict[str, Any],
    majors: list[Any],
    java_props: dict[str, Any],
    tasks: list[dict[str, Any]],
    regressions: list[dict[str, Any]],
) -> list[str]:
    facts: list[str] = []
    # Remaining Amazon dep gaps first (facts capped at 5).
    for gap_fact in _dep_floor_gap_facts(tasks):
        facts.append(gap_fact)
    if majors and set(majors) != {REQUIRED_CLASS_MAJOR}:
        facts.append(
            f"compiled majors {majors} != required {{{REQUIRED_CLASS_MAJOR}}}"
        )
    boot_after = rewrite.get("spring_boot_version_after")
    boot_before = rewrite.get("spring_boot_version_before")
    if rewrite.get("spring_detected") and boot_after:
        facts.append(
            f"Spring Boot after rewrite: {boot_after} (before={boot_before})"
        )
    java_version = java_props.get("java.version")
    release = java_props.get("maven.compiler.release")
    source = java_props.get("maven.compiler.source")
    target = java_props.get("maven.compiler.target")
    if java_version is not None or any(
        v is not None for v in (release, source, target)
    ):
        facts.append(
            "java props: "
            f"java.version={java_version!r} "
            f"release={release!r} source={source!r} target={target!r}"
        )
    if rewrite.get("status"):
        facts.append(f"rewrite status={rewrite.get('status')}")
    if regressions:
        facts.append(f"{len(regressions)} characterization regression(s)")
    bumps = rewrite.get("dependency_bumps") or []
    if isinstance(bumps, list) and bumps:
        unique_gavs: list[str] = []
        seen: set[str] = set()
        for bump in bumps:
            if not isinstance(bump, dict):
                continue
            gav = bump.get("gav")
            if not isinstance(gav, str) or not gav or gav in seen:
                continue
            seen.add(gav)
            unique_gavs.append(gav)
        if unique_gavs:
            shown = unique_gavs[:3]
            suffix = "…" if len(unique_gavs) > 3 else ""
            facts.append(
                "dependency floors applied: " + ", ".join(shown) + suffix
            )
    if not facts and tasks:
        facts.append(f"{len(tasks)} residual task(s) remain")
    return facts[:5]


def _dep_floor_gap_facts(tasks: list[dict[str, Any]]) -> list[str]:
    """Build high-priority facts from residual dep_version_gap tasks."""
    facts: list[str] = []
    for task in tasks:
        if task.get("check_id") != "dep_version_gap":
            continue
        title = str(task.get("title") or "")
        # Observer messages look like:
        # "dependency below floor: org.slf4j:slf4j-api 1.7.36 < 2.0.16"
        parsed = _parse_dep_gap_title(title)
        if parsed is not None:
            gav, from_v, to_v = parsed
            facts.append(f"dep floor gap: {gav} {from_v} → {to_v}")
        elif title:
            facts.append(f"dep floor gap: {title[:160]}")
        if len(facts) >= 3:
            break
    return facts


def _parse_dep_gap_title(title: str) -> tuple[str, str, str] | None:
    # "dependency GAV version FROM below floor TO"
    parts = title.split()
    if (
        len(parts) >= 7
        and parts[0] == "dependency"
        and parts[2] == "version"
        and parts[4] == "below"
        and parts[5] == "floor"
    ):
        return parts[1], parts[3], parts[6]
    return None


def goal_verifiers(*, spring_detected: bool = False) -> list[dict[str, Any]]:
    verifiers: list[dict[str, Any]] = [
        {
            "id": "mvn_verify",
            "command": "mvn clean verify",
            "expect": {"exit_code": 0, "num_tests_min": 1},
        },
        {
            "id": "class_majors",
            "command": None,
            "expect": {"class_majors": [REQUIRED_CLASS_MAJOR]},
        },
        {
            "id": "dependency_floors",
            "command": None,
            "expect": {"floor_gaps_empty": True},
        },
    ]
    if spring_detected:
        verifiers.append(
            {
                "id": "spring_boot_floor",
                "command": None,
                "expect": {"spring_boot_major_min": SPRING_BOOT_MAJOR_MIN},
            }
        )
    return verifiers


def goal_success_criteria(*, spring_detected: bool = False) -> list[str]:
    criteria = [
        (
            "Complete the Java 17 migration: satisfy every verifier and clear "
            "every error residual task, upgrading frameworks and dependencies "
            "as required"
        ),
        "mvn clean verify exits 0 with num_tests>0 (Surefire discovery)",
        f"compiled class majors exactly {{{REQUIRED_CLASS_MAJOR}}}",
        "no dependency floor gaps remain (Amazon dep versions)",
    ]
    if spring_detected:
        criteria.append(
            f"Spring Boot major version is at least {SPRING_BOOT_MAJOR_MIN}"
        )
    return criteria


def goal_stop() -> dict[str, bool]:
    return {
        "require_all_verifiers": True,
        "require_all_error_tasks_done": True,
    }


def agent_budget() -> dict[str, int]:
    return {
        "max_turns": 80,
        "escalate_after_consecutive_failed_quality_gates": 3,
        "yield_starvation_warn_after": 8,
        "yield_starvation_force_after": 12,
    }


def agent_constraints() -> list[str]:
    return [
        (
            "Complete the Java 17 migration: satisfy every verifier and clear "
            "every error residual task, upgrading frameworks and dependencies "
            "as required"
        ),
        "Prefer the smallest patch surface that achieves the migration goal",
        "Do not modify baseline/",
        (
            "Do not invoke OpenRewrite or re-run the static rewrite stack; "
            "it already ran"
        ),
    ]
