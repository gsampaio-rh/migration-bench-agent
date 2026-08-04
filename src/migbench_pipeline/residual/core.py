"""Emit residual_graph.json: remaining deterministic work units + dependencies."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from migbench_pipeline.residual.errors import ResidualError

LEDGER_NAME = "ledger.json"
GRAPH_NAME = "residual_graph.json"


def residual_run(run_dir: Path) -> dict[str, Any]:
    """Build residual task graph from ``ledger.json`` (observer-backed).

    Nodes are remaining deterministic work units derived from ledger findings /
    failures — not LLM work orders. Does not execute the graph.
    """
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise ResidualError(f"run directory does not exist: {run_dir}")

    ledger = _load_ledger(run_dir / LEDGER_NAME)
    run_id = ledger["run_id"]
    entries = ledger["entries"]

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []

    for entry in entries:
        instance_nodes = _nodes_for_entry(entry)
        nodes.extend(instance_nodes)

        # Within an instance: process-failure node (if any) precedes finding nodes.
        failure_ids = [n["id"] for n in instance_nodes if n["kind"] == "process_failure"]
        finding_ids = [n["id"] for n in instance_nodes if n["kind"] == "finding"]
        for failure_id in failure_ids:
            for finding_id in finding_ids:
                edges.append({"from": failure_id, "to": finding_id})

        # Findings ordered by check_id for stable dependency chain within instance.
        finding_nodes = [n for n in instance_nodes if n["kind"] == "finding"]
        finding_nodes.sort(key=lambda n: (n["check_id"], n["id"]))
        for earlier, later in zip(finding_nodes, finding_nodes[1:]):
            edges.append({"from": earlier["id"], "to": later["id"]})

    graph = {
        "run_id": run_id,
        "nodes": nodes,
        "edges": edges,
        "source_artifacts": {"ledger": LEDGER_NAME},
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    path = run_dir / GRAPH_NAME
    path.write_text(json.dumps(graph, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def _load_ledger(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ResidualError(f"missing {path.name} in {path.parent}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ResidualError(f"invalid {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ResidualError(f"{path.name} must be a JSON object")
    run_id = data.get("run_id")
    entries = data.get("entries")
    if not isinstance(run_id, str) or not run_id:
        raise ResidualError("ledger.json missing run_id")
    if not isinstance(entries, list):
        raise ResidualError("ledger.json entries must be a list")
    return {"run_id": run_id, "entries": entries}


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
                "evidence_path": (entry.get("evidence") or {}).get("observer_report"),
            }
        )

    findings = entry.get("findings") or []
    if not isinstance(findings, list):
        raise ResidualError(f"ledger entry {instance_id} findings must be a list")

    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        severity = finding.get("severity")
        # Residual work = warning/error only; info is observational noise.
        if severity not in {"warning", "error"}:
            continue
        check_id = finding.get("check_id") or "unknown"
        nodes.append(
            {
                "id": f"{instance_id}:finding:{check_id}:{index}",
                "instance_id": instance_id,
                "kind": "finding",
                "check_id": check_id,
                "severity": severity,
                "message": finding.get("message") or "",
                "evidence_path": finding.get("evidence_path"),
            }
        )
    return nodes
