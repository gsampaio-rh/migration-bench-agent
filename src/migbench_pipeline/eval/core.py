"""Core eval stage: dual minimal/maximal MigrationBench oracle criteria."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from migbench_pipeline.eval.errors import EvalError
from migbench_pipeline.eval.oracle import EvalOracle

MANIFEST_NAME = "ingest_manifest.json"
REPORT_NAME = "eval_report.json"

CRITERION_IDS: tuple[str, ...] = (
    "build_and_test",
    "class_major_version",
    "test_methods_invariant",
    "test_count_non_decreasing",
    "dependency_latest_major",
)
MINIMAL_CRITERION_IDS: tuple[str, ...] = CRITERION_IDS[:4]


def eval_run(
    run_dir: Path,
    *,
    target_java: int = 17,
    oracle: EvalOracle,
) -> dict[str, Any]:
    """Evaluate MigrationBench min/max criteria for each workspace in a run.

    Always writes ``eval_report.json`` when integrity preflight succeeds.
    Overwrites any prior eval report. Does not read ``rewrite_result.json``.
    """
    run_dir = run_dir.resolve()
    manifest = _load_manifest(run_dir)
    workspaces = manifest["workspaces"]
    run_id = manifest["run_id"]

    results: list[dict[str, Any]] = []
    for entry in workspaces:
        results.append(_process_workspace(entry, target_java=target_java, oracle=oracle))

    report = {
        "run_id": run_id,
        "target_java": target_java,
        "workspaces": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    report_path = run_dir / REPORT_NAME
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return json.loads(report_path.read_text(encoding="utf-8"))


def _load_manifest(run_dir: Path) -> dict[str, Any]:
    if not run_dir.is_dir():
        raise EvalError(f"run directory does not exist: {run_dir}")
    manifest_path = run_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise EvalError(f"missing {MANIFEST_NAME} in {run_dir}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EvalError(f"invalid {MANIFEST_NAME}: {exc}") from exc
    if not isinstance(data, dict):
        raise EvalError(f"{MANIFEST_NAME} must be a JSON object")

    workspaces = data.get("workspaces")
    if not isinstance(workspaces, list) or not workspaces:
        raise EvalError("ingest_manifest.json workspaces must be a non-empty list")

    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise EvalError("ingest_manifest.json missing run_id")

    return {"run_id": run_id, "workspaces": workspaces}


def _process_workspace(
    entry: Any,
    *,
    target_java: int,
    oracle: EvalOracle,
) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return _process_failure("<invalid>", "", "workspace entry must be an object")

    instance_id = entry.get("instance_id")
    workspace_path_raw = entry.get("path")
    if not isinstance(instance_id, str) or not instance_id:
        return _process_failure(
            str(instance_id),
            str(workspace_path_raw or ""),
            "workspace entry missing instance_id",
        )
    if not isinstance(workspace_path_raw, str) or not workspace_path_raw:
        return _process_failure(instance_id, "", "workspace entry missing path")

    workspace_path = Path(workspace_path_raw)
    if not workspace_path.is_dir():
        return _process_failure(
            instance_id,
            str(workspace_path),
            f"workspace path does not exist: {workspace_path}",
        )

    try:
        raw = oracle.evaluate(workspace_path, target_java=target_java)
    except Exception as exc:  # noqa: BLE001 — per-workspace isolation
        return _process_failure(instance_id, str(workspace_path), str(exc))

    try:
        criteria = _normalize_criteria(raw)
    except EvalError as exc:
        return _process_failure(instance_id, str(workspace_path), str(exc))

    minimal_passed = all(criteria[cid]["passed"] for cid in MINIMAL_CRITERION_IDS)
    maximal_passed = all(criteria[cid]["passed"] for cid in CRITERION_IDS)
    return {
        "instance_id": instance_id,
        "workspace_path": str(workspace_path),
        "criteria": criteria,
        "minimal_passed": minimal_passed,
        "maximal_passed": maximal_passed,
        "error": None,
    }


def _process_failure(
    instance_id: str, workspace_path: str, error: str
) -> dict[str, Any]:
    return {
        "instance_id": instance_id,
        "workspace_path": workspace_path,
        "criteria": {
            cid: {"passed": False, "detail": None} for cid in CRITERION_IDS
        },
        "minimal_passed": False,
        "maximal_passed": False,
        "error": error,
    }


def _normalize_criteria(raw: Any) -> dict[str, dict[str, bool | str | None]]:
    if not isinstance(raw, dict):
        raise EvalError("oracle.evaluate must return a dict of criteria")
    normalized: dict[str, dict[str, bool | str | None]] = {}
    for cid in CRITERION_IDS:
        if cid not in raw:
            raise EvalError(f"oracle result missing criterion: {cid}")
        item = raw[cid]
        if not isinstance(item, dict) or "passed" not in item:
            raise EvalError(f"oracle criterion {cid!r} must be {{passed, detail}}")
        passed = item["passed"]
        if not isinstance(passed, bool):
            raise EvalError(f"oracle criterion {cid!r}.passed must be bool")
        detail = item.get("detail")
        if detail is not None and not isinstance(detail, str):
            raise EvalError(f"oracle criterion {cid!r}.detail must be str|null")
        normalized[cid] = {"passed": passed, "detail": detail}
    return normalized
