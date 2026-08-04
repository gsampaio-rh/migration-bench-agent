"""Build per-repo ``handover.json`` — the single agent input contract."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from migbench_pipeline.handover.errors import HandoverError
from migbench_pipeline.run_layout import (
    CHARACTERIZE_BASELINE_NAME,
    CHARACTERIZE_WORKSPACE_NAME,
    HANDOVER_NAME,
    INGEST_NAME,
    LEDGER_NAME,
    OBSERVE_NAME,
    RESIDUAL_NAME,
    REWRITE_NAME,
    read_repo_json,
    rewrite_diff_rel,
    select_instance_ids,
    write_repo_json,
    write_summary,
)

SCHEMA_VERSION = 1
_KIND_PRIORITY = {
    "process_failure": 0,
    "static_gap": 1,
    "test_failure": 2,
    "finding": 3,
}


def handover_run(
    run_dir: Path,
    *,
    instance_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Assemble ``handover.json`` from residual + characterize + rewrite."""
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise HandoverError(f"run directory does not exist: {run_dir}")

    try:
        selected_ids = select_instance_ids(run_dir, instance_ids)
    except KeyError as exc:
        raise HandoverError(f"unknown instance_id: {exc.args[0]}") from exc
    if not selected_ids:
        raise HandoverError(
            "no repo packages with workspace/ found under run directory"
        )

    run_id = _resolve_run_id(run_dir, selected_ids)
    docs: list[dict[str, Any]] = []
    for instance_id in selected_ids:
        residual = read_repo_json(run_dir, instance_id, RESIDUAL_NAME)
        if residual is None:
            raise HandoverError(f"missing {RESIDUAL_NAME} for {instance_id}")
        doc = _build_handover(run_dir, run_id, instance_id, residual)
        write_repo_json(run_dir, instance_id, HANDOVER_NAME, doc)
        docs.append(doc)

    write_summary(run_dir, run_id=run_id, extra={"stage": "handover"})
    return {
        "run_id": run_id,
        "handovers": docs,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_run_id(run_dir: Path, instance_ids: list[str]) -> str:
    for instance_id in instance_ids:
        ingest = read_repo_json(run_dir, instance_id, INGEST_NAME)
        if ingest and isinstance(ingest.get("run_id"), str) and ingest["run_id"]:
            return ingest["run_id"]
    return run_dir.name


def _build_handover(
    run_dir: Path,
    run_id: str,
    instance_id: str,
    residual: dict[str, Any],
) -> dict[str, Any]:
    rewrite = read_repo_json(run_dir, instance_id, REWRITE_NAME) or {}
    baseline_char = read_repo_json(
        run_dir, instance_id, CHARACTERIZE_BASELINE_NAME
    )
    workspace_char = read_repo_json(
        run_dir, instance_id, CHARACTERIZE_WORKSPACE_NAME
    )
    tasks = _tasks_from_residual(residual)
    regressions = _regressions(baseline_char, workspace_char)
    diff_rel = rewrite_diff_rel(instance_id)

    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "instance_id": instance_id,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "goal": {
            "target": "java17_migrationbench",
            "success_criteria": [
                "mvn clean verify exit 0",
                "compiled class majors exactly {61}",
            ],
        },
        "context": {
            "workspace_path": f"{instance_id}/workspace",
            "baseline_path": f"{instance_id}/baseline",
            "rewrite_status": rewrite.get("status"),
            "spring_detected": bool(rewrite.get("spring_detected")),
            "spring_boot_version_before": rewrite.get(
                "spring_boot_version_before"
            ),
            "spring_boot_version_after": rewrite.get(
                "spring_boot_version_after"
            ),
            "java_props_after": rewrite.get("java_props_after"),
            "compiled_majors_after": (workspace_char or {}).get(
                "compiled_majors"
            )
            or [],
        },
        "characterization": {
            "baseline": _char_summary(
                baseline_char, f"{instance_id}/{CHARACTERIZE_BASELINE_NAME}"
            ),
            "workspace": _char_summary(
                workspace_char, f"{instance_id}/{CHARACTERIZE_WORKSPACE_NAME}"
            ),
            "regressions": regressions,
        },
        "tasks": tasks,
        "artifacts": {
            "ingest": (
                f"{instance_id}/{INGEST_NAME}"
                if read_repo_json(run_dir, instance_id, INGEST_NAME)
                else None
            ),
            "rewrite": (
                f"{instance_id}/{REWRITE_NAME}" if rewrite else None
            ),
            "rewrite_diff": (
                diff_rel if (run_dir / diff_rel).is_file() else None
            ),
            "observe": (
                f"{instance_id}/{OBSERVE_NAME}"
                if read_repo_json(run_dir, instance_id, OBSERVE_NAME)
                else None
            ),
            "ledger": (
                f"{instance_id}/{LEDGER_NAME}"
                if read_repo_json(run_dir, instance_id, LEDGER_NAME)
                else None
            ),
            "residual_graph": f"{instance_id}/{RESIDUAL_NAME}",
            "characterize_baseline": (
                f"{instance_id}/{CHARACTERIZE_BASELINE_NAME}"
                if baseline_char
                else None
            ),
            "characterize_workspace": (
                f"{instance_id}/{CHARACTERIZE_WORKSPACE_NAME}"
                if workspace_char
                else None
            ),
        },
        "constraints": [
            "Prefer minimal edits to satisfy success_criteria",
            "Do not modify baseline/",
            (
                "Static rewrite already attempted; do not re-run full "
                "OpenRewrite stack unless a task says so"
            ),
        ],
    }


def _char_summary(
    char: dict[str, Any] | None, path: str
) -> dict[str, Any] | None:
    if char is None:
        return None
    return {
        "path": path,
        "exit_code": char.get("exit_code"),
        "tests_passed": char.get("tests_passed"),
        "tests_failed": char.get("tests_failed"),
    }


def _tasks_from_residual(residual: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = residual.get("nodes") or []
    tasks: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        kind = str(node.get("kind") or "finding")
        evidence = node.get("evidence_path")
        evidence_paths = [evidence] if isinstance(evidence, str) else []
        tasks.append(
            {
                "id": node.get("id"),
                "kind": kind,
                "priority": _KIND_PRIORITY.get(kind, 9),
                "title": (node.get("message") or kind)[:200],
                "severity": node.get("severity") or "error",
                "evidence_paths": evidence_paths,
            }
        )
    tasks.sort(key=lambda t: (t["priority"], t.get("id") or ""))
    return tasks


def _regressions(
    baseline: dict[str, Any] | None, workspace: dict[str, Any] | None
) -> list[dict[str, Any]]:
    if not baseline or not workspace:
        return []
    base_map = {
        (t.get("class"), t.get("name")): t
        for t in (baseline.get("tests") or [])
        if isinstance(t, dict)
    }
    rows: list[dict[str, Any]] = []
    for test in workspace.get("tests") or []:
        if not isinstance(test, dict):
            continue
        key = (test.get("class"), test.get("name"))
        base = base_map.get(key) or {}
        base_status = base.get("status")
        work_status = test.get("status")
        if base_status == "passed" and work_status in {"failed", "error"}:
            rows.append(
                {
                    "class": test.get("class"),
                    "name": test.get("name"),
                    "baseline_status": base_status,
                    "workspace_status": work_status,
                    "message": (test.get("message") or "")[:300],
                }
            )
        elif work_status in {"failed", "error"}:
            rows.append(
                {
                    "class": test.get("class"),
                    "name": test.get("name"),
                    "baseline_status": base_status,
                    "workspace_status": work_status,
                    "message": (test.get("message") or "")[:300],
                }
            )
    return rows
