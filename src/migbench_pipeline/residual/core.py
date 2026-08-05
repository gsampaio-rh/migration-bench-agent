"""Emit per-repo residual_graph.json: remaining deterministic work units."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from migbench_pipeline.residual.errors import ResidualError
from migbench_pipeline.run_layout import (
    CHARACTERIZE_BASELINE_NAME,
    CHARACTERIZE_WORKSPACE_NAME,
    INGEST_NAME,
    LEDGER_NAME,
    RESIDUAL_NAME,
    REWRITE_NAME,
    read_repo_json,
    rewrite_diff_rel,
    select_instance_ids,
    write_repo_json,
    write_summary,
)

_STATIC_GAP_CHECKS = frozenset(
    {
        "java17_bytecode",
        "spring_boot_major",
        "spring_upgrade_noop",
        "dep_version_gap",
        "reactor_sibling_resolve",
    }
)
_TEST_FAILURE_CHECKS = frozenset(
    {
        "workspace_tests",
        "regression_vs_baseline",
        "baseline_tests",
    }
)


def residual_run(
    run_dir: Path,
    *,
    instance_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Build per-repo residual graphs from each ``ledger.json``.

    Updates root ``summary.json``. Does not execute the graphs.
    """
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise ResidualError(f"run directory does not exist: {run_dir}")

    try:
        selected_ids = select_instance_ids(run_dir, instance_ids)
    except KeyError as exc:
        raise ResidualError(f"unknown instance_id: {exc.args[0]}") from exc
    if not selected_ids:
        raise ResidualError("no repo packages with workspace/ found under run directory")

    run_id = _resolve_run_id(run_dir, selected_ids)
    graphs: list[dict[str, Any]] = []
    for instance_id in selected_ids:
        ledger = read_repo_json(run_dir, instance_id, LEDGER_NAME)
        if ledger is None:
            raise ResidualError(f"missing {LEDGER_NAME} for {instance_id}")
        graph = _graph_for_entry(run_dir, run_id, ledger)
        write_repo_json(run_dir, instance_id, RESIDUAL_NAME, graph)
        graphs.append(graph)

    summary = write_summary(run_dir, run_id=run_id, extra={"stage": "residual"})
    return {
        "run_id": run_id,
        "graphs": graphs,
        "summary": summary,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_run_id(run_dir: Path, instance_ids: list[str]) -> str:
    for instance_id in instance_ids:
        ingest = read_repo_json(run_dir, instance_id, INGEST_NAME)
        if ingest and isinstance(ingest.get("run_id"), str) and ingest["run_id"]:
            return ingest["run_id"]
    return run_dir.name


def _graph_for_entry(
    run_dir: Path, run_id: str, entry: dict[str, Any]
) -> dict[str, Any]:
    instance_id = entry.get("instance_id")
    if not isinstance(instance_id, str) or not instance_id:
        raise ResidualError("ledger.json missing instance_id")

    nodes = _nodes_for_entry(entry)
    edges: list[dict[str, str]] = []

    failure_ids = [n["id"] for n in nodes if n["kind"] == "process_failure"]
    other_ids = [n["id"] for n in nodes if n["kind"] != "process_failure"]
    for failure_id in failure_ids:
        for other_id in other_ids:
            edges.append({"from": failure_id, "to": other_id})

    work_nodes = [n for n in nodes if n["kind"] != "process_failure"]
    work_nodes.sort(key=lambda n: (n["check_id"] or "", n["id"]))
    for earlier, later in zip(work_nodes, work_nodes[1:]):
        edges.append({"from": earlier["id"], "to": later["id"]})

    diff_rel = rewrite_diff_rel(instance_id)
    source_artifacts: dict[str, str | None] = {
        "ledger": f"{instance_id}/{LEDGER_NAME}",
        "rewrite": f"{instance_id}/{REWRITE_NAME}",
        "rewrite_diff": diff_rel if (run_dir / diff_rel).is_file() else None,
        "characterize_baseline": (
            f"{instance_id}/{CHARACTERIZE_BASELINE_NAME}"
            if read_repo_json(run_dir, instance_id, CHARACTERIZE_BASELINE_NAME)
            else None
        ),
        "characterize_workspace": (
            f"{instance_id}/{CHARACTERIZE_WORKSPACE_NAME}"
            if read_repo_json(run_dir, instance_id, CHARACTERIZE_WORKSPACE_NAME)
            else None
        ),
    }

    return {
        "run_id": run_id,
        "instance_id": instance_id,
        "nodes": nodes,
        "edges": edges,
        "source_artifacts": source_artifacts,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _nodes_for_entry(entry: dict[str, Any]) -> list[dict[str, Any]]:
    instance_id = entry["instance_id"]
    nodes: list[dict[str, Any]] = []

    if entry.get("status") == "failed" or entry.get("error"):
        nodes.append(
            {
                "id": f"{instance_id}:process_failure",
                "instance_id": instance_id,
                "kind": "process_failure",
                "check_id": None,
                "severity": "error",
                "message": entry.get("error") or "workspace process failure",
                "evidence_path": (entry.get("evidence") or {}).get("observe"),
            }
        )

    findings = entry.get("findings") or []
    if not isinstance(findings, list):
        raise ResidualError(f"ledger entry {instance_id} findings must be a list")

    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        severity = finding.get("severity")
        if severity not in {"warning", "error"}:
            continue
        check_id = finding.get("check_id") or "unknown"
        kind = _kind_for_check(check_id)
        nodes.append(
            {
                "id": f"{instance_id}:{kind}:{check_id}:{index}",
                "instance_id": instance_id,
                "kind": kind,
                "check_id": check_id,
                "severity": severity,
                "message": finding.get("message") or "",
                "evidence_path": finding.get("evidence_path"),
            }
        )
    return nodes


def _kind_for_check(check_id: str) -> str:
    if check_id in _STATIC_GAP_CHECKS:
        return "static_gap"
    if check_id in _TEST_FAILURE_CHECKS:
        return "test_failure"
    return "finding"
