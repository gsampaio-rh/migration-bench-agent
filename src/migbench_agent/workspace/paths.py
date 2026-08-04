"""Resolve run / workspace / agent artifact paths from handover."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from migbench_agent.errors import AgentError


@dataclass(frozen=True)
class AgentPaths:
    run_dir: Path
    instance_id: str
    handover_path: Path
    workspace: Path
    baseline: Path
    agent_dir: Path
    tool_logs_dir: Path


def load_handover(path: Path) -> dict[str, Any]:
    path = path.resolve()
    if not path.is_file():
        raise AgentError(f"handover not found: {path}")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AgentError(f"invalid handover JSON: {path}") from exc
    if not isinstance(doc, dict):
        raise AgentError("handover root must be an object")
    version = doc.get("schema_version")
    if not isinstance(version, int) or version < 3:
        raise AgentError(
            f"handover schema_version must be >= 3 (got {version!r}); "
            "re-run migbench-handover"
        )
    return doc


def _find_handover(run_dir: Path, instance_id: str) -> Path:
    candidates = (
        run_dir / instance_id / "stages" / "handover" / "handover.json",
        run_dir / instance_id / "handover.json",
    )
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def resolve_from_handover(handover_path: Path) -> tuple[dict[str, Any], AgentPaths]:
    handover_path = handover_path.resolve()
    doc = load_handover(handover_path)
    instance_id = doc.get("instance_id")
    if not isinstance(instance_id, str) or not instance_id:
        raise AgentError("handover missing instance_id")
    # v2: .../<id>/stages/handover/handover.json → run_dir = parents[3]
    # v1: .../<id>/handover.json → run_dir = parents[1]
    parts = handover_path.parts
    if (
        len(parts) >= 4
        and parts[-1] == "handover.json"
        and parts[-2] == "handover"
        and parts[-3] == "stages"
    ):
        run_dir = handover_path.parents[3]
    else:
        run_dir = handover_path.parent.parent
    return doc, _paths_for(run_dir, instance_id, doc, handover_path)


def resolve_from_run(
    run_dir: Path, instance_id: str
) -> tuple[dict[str, Any], AgentPaths]:
    run_dir = run_dir.resolve()
    handover_path = _find_handover(run_dir, instance_id)
    doc = load_handover(handover_path)
    return doc, _paths_for(run_dir, instance_id, doc, handover_path)


def _paths_for(
    run_dir: Path,
    instance_id: str,
    doc: dict[str, Any],
    handover_path: Path,
) -> AgentPaths:
    ctx = doc.get("context") or {}
    workspace_rel = ctx.get("workspace_path") or f"{instance_id}/src/workspace"
    baseline_rel = ctx.get("baseline_path") or f"{instance_id}/src/baseline"
    if not isinstance(workspace_rel, str) or not isinstance(baseline_rel, str):
        raise AgentError("context.workspace_path / baseline_path must be strings")
    workspace = (run_dir / workspace_rel).resolve()
    baseline = (run_dir / baseline_rel).resolve()
    # Compat: if context still points at legacy paths, fall back to src/
    if not workspace.is_dir():
        alt = (run_dir / instance_id / "src" / "workspace").resolve()
        if alt.is_dir():
            workspace = alt
    if not baseline.is_dir():
        alt = (run_dir / instance_id / "src" / "baseline").resolve()
        if alt.is_dir():
            baseline = alt
    agent_dir = (run_dir / instance_id / "agent").resolve()
    tool_logs = agent_dir / "tool_logs"
    return AgentPaths(
        run_dir=run_dir,
        instance_id=instance_id,
        handover_path=handover_path,
        workspace=workspace,
        baseline=baseline,
        agent_dir=agent_dir,
        tool_logs_dir=tool_logs,
    )


def ensure_under_workspace(path: Path, workspace: Path, baseline: Path) -> Path:
    resolved = path.resolve()
    workspace = workspace.resolve()
    baseline = baseline.resolve()
    try:
        resolved.relative_to(baseline)
        raise AgentError(f"path under baseline is forbidden: {resolved}")
    except ValueError:
        pass
    try:
        resolved.relative_to(workspace)
    except ValueError as exc:
        raise AgentError(
            f"path must be under workspace {workspace}: {resolved}"
        ) from exc
    return resolved
