"""Per-repo package layout under ``runs/<run_id>/<instance_id>/``.

Run-root holds thin rollup files plus shared pipeline logs. Per-instance stage
artifacts and Maven logs live inside each package.

::

    runs/<run_id>/
      summary.json                  # simple rollup only
      corpus.json                   # optional locked selection record
      logs/
        fetch.log                   # bench materialization (podman path)
        pipeline.log                # sandbox orchestrator transcript
        stages.jsonl                # stage timing metadata
        stages/ingest.log           # shared ingest before per-repo fan-out
      eval/                         # optional external Amazon scoring
      <instance_id>/
        workspace/
        baseline/
        logs/
          stages/{ingest,characterize_*,rewrite,observe,ledger,residual,handover}.log
          maven/
        artifacts/rewrite.diff
        ingest.json
        characterize_baseline.json
        rewrite.json
        characterize_workspace.json
        observe.json
        ledger.json
        residual_graph.json
        handover.json
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

WORKSPACE_DIRNAME = "workspace"
BASELINE_DIRNAME = "baseline"
LOGS_DIRNAME = "logs"
STAGES_DIRNAME = "stages"
ARTIFACTS_DIRNAME = "artifacts"
DIFF_FILENAME = "rewrite.diff"
SUMMARY_NAME = "summary.json"
INGEST_NAME = "ingest.json"
REWRITE_NAME = "rewrite.json"
OBSERVE_NAME = "observe.json"
LEDGER_NAME = "ledger.json"
RESIDUAL_NAME = "residual_graph.json"
CHARACTERIZE_BASELINE_NAME = "characterize_baseline.json"
CHARACTERIZE_WORKSPACE_NAME = "characterize_workspace.json"
HANDOVER_NAME = "handover.json"

# Directories at run root that are not repo packages (bootstrap-safe for ingest).
RUN_ROOT_RESERVED = frozenset({"logs", "artifacts", "eval"})


def repo_dir(run_dir: Path, instance_id: str) -> Path:
    return run_dir / instance_id


def workspace_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / WORKSPACE_DIRNAME


def baseline_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / BASELINE_DIRNAME


def repo_logs_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / LOGS_DIRNAME


def repo_stages_log_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_logs_dir(run_dir, instance_id) / STAGES_DIRNAME


def repo_artifacts_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / ARTIFACTS_DIRNAME


def rewrite_diff_rel(instance_id: str) -> str:
    """Path relative to run_dir for the rewrite unified diff."""
    return f"{instance_id}/{ARTIFACTS_DIRNAME}/{DIFF_FILENAME}"


def list_instance_ids(run_dir: Path) -> list[str]:
    """Discover repo packages that have a ``workspace/`` directory."""
    if not run_dir.is_dir():
        return []
    ids: list[str] = []
    for child in sorted(run_dir.iterdir()):
        if not child.is_dir() or child.name in RUN_ROOT_RESERVED:
            continue
        if (child / WORKSPACE_DIRNAME).is_dir():
            ids.append(child.name)
    return ids


def select_instance_ids(
    run_dir: Path,
    instance_ids: Sequence[str] | None = None,
) -> list[str]:
    """Return discovered ids, or a validated subset in caller order."""
    available = list_instance_ids(run_dir)
    if instance_ids is None:
        return available
    available_set = set(available)
    selected: list[str] = []
    for instance_id in instance_ids:
        if instance_id not in available_set:
            raise KeyError(instance_id)
        selected.append(instance_id)
    return selected


def read_repo_json(
    run_dir: Path, instance_id: str, filename: str
) -> dict[str, Any] | None:
    path = repo_dir(run_dir, instance_id) / filename
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def write_repo_json(
    run_dir: Path, instance_id: str, filename: str, data: dict[str, Any]
) -> Path:
    path = repo_dir(run_dir, instance_id) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def write_summary(
    run_dir: Path,
    *,
    run_id: str,
    pipeline_exit: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write a thin run-root rollup from per-repo package files."""
    repos: list[dict[str, Any]] = []
    for instance_id in list_instance_ids(run_dir):
        rewrite = read_repo_json(run_dir, instance_id, REWRITE_NAME)
        observe = read_repo_json(run_dir, instance_id, OBSERVE_NAME)
        ledger = read_repo_json(run_dir, instance_id, LEDGER_NAME)
        residual = read_repo_json(run_dir, instance_id, RESIDUAL_NAME)
        handover = read_repo_json(run_dir, instance_id, HANDOVER_NAME)
        repos.append(
            {
                "instance_id": instance_id,
                "rewrite_status": (rewrite or {}).get("status"),
                "observe_status": (observe or {}).get("status"),
                "ledger_passed": (ledger or {}).get("passed"),
                "residual_nodes": len((residual or {}).get("nodes") or []),
                "handover_tasks": len((handover or {}).get("tasks") or []),
            }
        )

    summary: dict[str, Any] = {
        "run_id": run_id,
        "instance_ids": [r["instance_id"] for r in repos],
        "repos": repos,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    if pipeline_exit is not None:
        summary["pipeline_exit"] = pipeline_exit
    if extra:
        summary.update(extra)

    path = run_dir / SUMMARY_NAME
    path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return json.loads(path.read_text(encoding="utf-8"))
