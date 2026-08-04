"""Core rewrite stage: apply OpenRewrite recipes to an ingest run."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from difflib import unified_diff
from pathlib import Path
from typing import Any

from migbench_pipeline.rewrite.errors import RewriteError
from migbench_pipeline.rewrite.runner import RewriteRunner, RunnerResult

DEFAULT_RECIPE_ID = "org.openrewrite.java.migrate.UpgradeToJava17"
MANIFEST_NAME = "ingest_manifest.json"
RESULT_NAME = "rewrite_result.json"
DIFF_REL_PREFIX = "artifacts/rewrite"


def rewrite_run(
    run_dir: Path,
    *,
    recipe_id: str = DEFAULT_RECIPE_ID,
    runner: RewriteRunner,
) -> dict[str, Any]:
    """Apply ``recipe_id`` to each workspace in an ingest run.

    Always writes ``rewrite_result.json`` when a valid manifest is processed.
    Overwrites any prior result and per-workspace diffs.
    """
    run_dir = run_dir.resolve()
    manifest = _load_manifest(run_dir)
    workspaces = manifest.get("workspaces")
    if not isinstance(workspaces, list) or not workspaces:
        raise RewriteError("ingest_manifest.json workspaces must be a non-empty list")

    run_id = manifest.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise RewriteError("ingest_manifest.json missing run_id")

    results: list[dict[str, Any]] = []
    for entry in workspaces:
        results.append(_process_workspace(run_dir, entry, recipe_id, runner))

    result = {
        "run_id": run_id,
        "recipe_id": recipe_id,
        "workspaces": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    result_path = run_dir / RESULT_NAME
    result_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return result


def _load_manifest(run_dir: Path) -> dict[str, Any]:
    if not run_dir.is_dir():
        raise RewriteError(f"run directory does not exist: {run_dir}")
    manifest_path = run_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise RewriteError(f"missing {MANIFEST_NAME} in {run_dir}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RewriteError(f"invalid {MANIFEST_NAME}: {exc}") from exc
    if not isinstance(data, dict):
        raise RewriteError(f"{MANIFEST_NAME} must be a JSON object")
    return data


def _process_workspace(
    run_dir: Path,
    entry: Any,
    recipe_id: str,
    runner: RewriteRunner,
) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {
            "instance_id": "<invalid>",
            "workspace_path": "",
            "status": "failed",
            "diff_path": None,
            "error": "workspace entry must be an object",
        }

    instance_id = entry.get("instance_id")
    workspace_path_raw = entry.get("path")
    if not isinstance(instance_id, str) or not instance_id:
        return {
            "instance_id": str(instance_id),
            "workspace_path": str(workspace_path_raw or ""),
            "status": "failed",
            "diff_path": None,
            "error": "workspace entry missing instance_id",
        }
    if not isinstance(workspace_path_raw, str) or not workspace_path_raw:
        return {
            "instance_id": instance_id,
            "workspace_path": "",
            "status": "failed",
            "diff_path": None,
            "error": "workspace entry missing path",
        }

    workspace_path = Path(workspace_path_raw)
    if not workspace_path.is_dir():
        return {
            "instance_id": instance_id,
            "workspace_path": str(workspace_path),
            "status": "failed",
            "diff_path": None,
            "error": f"workspace path does not exist: {workspace_path}",
        }

    before = _snapshot_files(workspace_path)
    try:
        outcome = runner.run(workspace_path, recipe_id)
    except Exception as exc:  # noqa: BLE001 — per-workspace isolation
        return {
            "instance_id": instance_id,
            "workspace_path": str(workspace_path),
            "status": "failed",
            "diff_path": None,
            "error": str(exc),
        }

    if not isinstance(outcome, RunnerResult):
        return {
            "instance_id": instance_id,
            "workspace_path": str(workspace_path),
            "status": "failed",
            "diff_path": None,
            "error": "runner returned invalid result type",
        }

    if outcome.status == "failed":
        return {
            "instance_id": instance_id,
            "workspace_path": str(workspace_path),
            "status": "failed",
            "diff_path": None,
            "error": outcome.error or "rewrite runner failed",
        }

    after = _snapshot_files(workspace_path)
    diff_text = _build_unified_diff(before, after)
    diff_rel = f"{DIFF_REL_PREFIX}/{instance_id}.diff"
    diff_abs = run_dir / diff_rel

    if diff_text:
        diff_abs.parent.mkdir(parents=True, exist_ok=True)
        diff_abs.write_text(diff_text, encoding="utf-8")
        return {
            "instance_id": instance_id,
            "workspace_path": str(workspace_path),
            "status": "changed",
            "diff_path": diff_rel,
            "error": None,
        }

    if diff_abs.exists():
        diff_abs.unlink()
    return {
        "instance_id": instance_id,
        "workspace_path": str(workspace_path),
        "status": "unchanged",
        "diff_path": None,
        "error": None,
    }


def _snapshot_files(workspace: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(workspace.rglob("*")):
        if path.is_file():
            relative = str(path.relative_to(workspace))
            snapshot[relative] = path.read_text(encoding="utf-8", errors="replace")
    return snapshot


def _build_unified_diff(before: dict[str, str], after: dict[str, str]) -> str:
    chunks: list[str] = []
    for relative in sorted(set(before) | set(after)):
        old = before.get(relative, "").splitlines(keepends=True)
        new = after.get(relative, "").splitlines(keepends=True)
        if old == new:
            continue
        diff = unified_diff(
            old,
            new,
            fromfile=f"a/{relative}",
            tofile=f"b/{relative}",
        )
        chunks.extend(diff)
    return "".join(chunks)
