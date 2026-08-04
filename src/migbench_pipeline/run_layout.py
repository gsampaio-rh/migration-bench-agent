"""Per-repo package layout under ``runs/<run_id>/<instance_id>/`` (layout v2).

::

    runs/<run_id>/
      corpus.json
      summary.json
      agent_summary.json
      agent_batch.jsonl
      eval_summary.json
      dashboard.json
      logs/{fetch,pipeline}.log
      eval/
      <instance_id>/
        src/{baseline,workspace}/
        artifacts/rewrite.diff
        stages/<stage>/{result.json|handover.json,stage.log,maven.log?}
        agent/
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

WORKSPACE_DIRNAME = "workspace"
BASELINE_DIRNAME = "baseline"
SRC_DIRNAME = "src"
LOGS_DIRNAME = "logs"
STAGES_DIRNAME = "stages"
ARTIFACTS_DIRNAME = "artifacts"
DIFF_FILENAME = "rewrite.diff"
SUMMARY_NAME = "summary.json"
AGENT_SUMMARY_NAME = "agent_summary.json"
EVAL_SUMMARY_NAME = "eval_summary.json"
DASHBOARD_NAME = "dashboard.json"
CORPUS_NAME = "corpus.json"

INGEST_NAME = "ingest.json"
REWRITE_NAME = "rewrite.json"
OBSERVE_NAME = "observe.json"
LEDGER_NAME = "ledger.json"
RESIDUAL_NAME = "residual_graph.json"
CHARACTERIZE_BASELINE_NAME = "characterize_baseline.json"
CHARACTERIZE_WORKSPACE_NAME = "characterize_workspace.json"
HANDOVER_NAME = "handover.json"

PIPELINE_STAGES = (
    "ingest",
    "characterize_baseline",
    "characterize_workspace",
    "rewrite",
    "observe",
    "ledger",
    "residual",
    "handover",
    "eval",
)

# Logical filename → (stage_dirname, artifact_filename under stages/<stage>/)
_STAGE_ARTIFACT: dict[str, tuple[str, str]] = {
    INGEST_NAME: ("ingest", "result.json"),
    CHARACTERIZE_BASELINE_NAME: ("characterize_baseline", "result.json"),
    CHARACTERIZE_WORKSPACE_NAME: ("characterize_workspace", "result.json"),
    REWRITE_NAME: ("rewrite", "result.json"),
    OBSERVE_NAME: ("observe", "result.json"),
    LEDGER_NAME: ("ledger", "result.json"),
    RESIDUAL_NAME: ("residual", "result.json"),
    HANDOVER_NAME: ("handover", "handover.json"),
}

RUN_ROOT_RESERVED = frozenset(
    {
        "logs",
        "artifacts",
        "eval",
        "output",
    }
)


def repo_dir(run_dir: Path, instance_id: str) -> Path:
    return run_dir / instance_id


def src_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / SRC_DIRNAME


def workspace_dir(run_dir: Path, instance_id: str) -> Path:
    return src_dir(run_dir, instance_id) / WORKSPACE_DIRNAME


def baseline_dir(run_dir: Path, instance_id: str) -> Path:
    return src_dir(run_dir, instance_id) / BASELINE_DIRNAME


def repo_stages_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / STAGES_DIRNAME


def stage_dir(run_dir: Path, instance_id: str, stage: str) -> Path:
    return repo_stages_dir(run_dir, instance_id) / stage


def stage_result_path(run_dir: Path, instance_id: str, stage: str) -> Path:
    if stage == "handover":
        return stage_dir(run_dir, instance_id, stage) / HANDOVER_NAME
    return stage_dir(run_dir, instance_id, stage) / "result.json"


def stage_log_path(run_dir: Path, instance_id: str, stage: str) -> Path:
    return stage_dir(run_dir, instance_id, stage) / "stage.log"


def stage_maven_log_path(run_dir: Path, instance_id: str, stage: str) -> Path:
    return stage_dir(run_dir, instance_id, stage) / "maven.log"


def handover_path(run_dir: Path, instance_id: str) -> Path:
    return stage_result_path(run_dir, instance_id, "handover")


def repo_artifacts_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / ARTIFACTS_DIRNAME


def rewrite_diff_rel(instance_id: str) -> str:
    return f"{instance_id}/{ARTIFACTS_DIRNAME}/{DIFF_FILENAME}"


def workspace_rel(instance_id: str) -> str:
    return f"{instance_id}/{SRC_DIRNAME}/{WORKSPACE_DIRNAME}"


def baseline_rel(instance_id: str) -> str:
    return f"{instance_id}/{SRC_DIRNAME}/{BASELINE_DIRNAME}"


# Legacy helpers kept for migrate / sandbox discovery during transition
def repo_logs_dir(run_dir: Path, instance_id: str) -> Path:
    return repo_dir(run_dir, instance_id) / LOGS_DIRNAME


def repo_stages_log_dir(run_dir: Path, instance_id: str) -> Path:
    """Deprecated: stage logs live under stages/<stage>/stage.log."""
    return repo_logs_dir(run_dir, instance_id) / STAGES_DIRNAME


def _stage_path_for_filename(run_dir: Path, instance_id: str, filename: str) -> Path:
    mapped = _STAGE_ARTIFACT.get(filename)
    if mapped is None:
        return repo_dir(run_dir, instance_id) / filename
    stage, art = mapped
    return stage_dir(run_dir, instance_id, stage) / art


def _legacy_path_for_filename(
    run_dir: Path, instance_id: str, filename: str
) -> Path:
    return repo_dir(run_dir, instance_id) / filename


def list_instance_ids(run_dir: Path) -> list[str]:
    """Discover packages with ``src/workspace`` or legacy ``workspace``."""
    if not run_dir.is_dir():
        return []
    ids: list[str] = []
    for child in sorted(run_dir.iterdir()):
        if not child.is_dir() or child.name in RUN_ROOT_RESERVED:
            continue
        if (child / SRC_DIRNAME / WORKSPACE_DIRNAME).is_dir() or (
            child / WORKSPACE_DIRNAME
        ).is_dir():
            ids.append(child.name)
    return ids


def select_instance_ids(
    run_dir: Path,
    instance_ids: Sequence[str] | None = None,
) -> list[str]:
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
    for path in (
        _stage_path_for_filename(run_dir, instance_id, filename),
        _legacy_path_for_filename(run_dir, instance_id, filename),
    ):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def write_repo_json(
    run_dir: Path, instance_id: str, filename: str, data: dict[str, Any]
) -> Path:
    path = _stage_path_for_filename(run_dir, instance_id, filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def write_stage_log_banner(
    run_dir: Path,
    instance_id: str,
    stage: str,
    *,
    status: str = "ok",
    note: str = "",
) -> Path:
    path = stage_log_path(run_dir, instance_id, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    line = f"[{ts}] stage={stage} status={status}"
    if note:
        line += f" note={note}"
    path.write_text(line + "\n", encoding="utf-8")
    return path


def write_summary(
    run_dir: Path,
    *,
    run_id: str,
    pipeline_exit: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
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


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_dashboard(run_dir: Path) -> dict[str, Any]:
    """Atomically rewrite ``dashboard.json`` from corpus/stages/agent/eval."""
    run_dir = run_dir.resolve()
    run_id = run_dir.name
    corpus: dict[str, Any] = {}
    corpus_path = run_dir / CORPUS_NAME
    if corpus_path.is_file():
        try:
            loaded = json.loads(corpus_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                corpus = loaded
        except json.JSONDecodeError:
            corpus = {}

    instance_ids = list_instance_ids(run_dir)
    locked = corpus.get("instance_ids")
    if isinstance(locked, list) and locked:
        corpus_total = len(locked)
    else:
        corpus_total = len(instance_ids)

    pipeline_done = 0
    repos: list[dict[str, Any]] = []
    for instance_id in instance_ids:
        last_stage = None
        for stage in PIPELINE_STAGES:
            if stage == "eval":
                continue
            if stage_result_path(run_dir, instance_id, stage).is_file() or (
                stage == "handover"
                and (
                    handover_path(run_dir, instance_id).is_file()
                    or (repo_dir(run_dir, instance_id) / HANDOVER_NAME).is_file()
                )
            ):
                last_stage = stage
        handover = read_repo_json(run_dir, instance_id, HANDOVER_NAME)
        agent_result = repo_dir(run_dir, instance_id) / "agent" / "result.json"
        agent_status = None
        if agent_result.is_file():
            try:
                agent_status = json.loads(
                    agent_result.read_text(encoding="utf-8")
                ).get("status")
            except json.JSONDecodeError:
                agent_status = "unknown"
        eval_success = None
        eval_stage = stage_dir(run_dir, instance_id, "eval") / "result.json"
        eval_root = run_dir / "eval" / f"{instance_id}.json"
        for ep in (eval_stage, eval_root):
            if ep.is_file():
                try:
                    eval_success = json.loads(ep.read_text(encoding="utf-8")).get(
                        "success"
                    )
                except json.JSONDecodeError:
                    pass
                break
        if handover:
            pipeline_done += 1
        repos.append(
            {
                "instance_id": instance_id,
                "pipeline": "done" if handover else "partial",
                "last_stage": last_stage,
                "agent": agent_status,
                "eval": eval_success,
            }
        )

    agent_summary: dict[str, Any] = {}
    for name in (AGENT_SUMMARY_NAME, "agent_batch_summary.json"):
        p = run_dir / name
        if p.is_file():
            try:
                agent_summary = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                agent_summary = {}
            break

    eval_summary: dict[str, Any] = {}
    for p in (run_dir / EVAL_SUMMARY_NAME, run_dir / "eval" / "summary.json"):
        if p.is_file():
            try:
                eval_summary = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                eval_summary = {}
            break

    if eval_summary.get("total") is not None:
        phase = "complete"
    elif agent_summary.get("total") is not None:
        phase = "eval" if not eval_summary else "complete"
        if agent_summary.get("total") and not eval_summary:
            phase = "agent"
    elif pipeline_done:
        phase = "agent" if agent_summary else "pipeline"
    else:
        phase = "pipeline"

    mb = eval_summary.get("migration_bench") or {}
    dashboard = {
        "run_id": run_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "phase": phase,
        "corpus": {
            "total": corpus_total,
            "ref": CORPUS_NAME if corpus_path.is_file() else None,
        },
        "pipeline": {
            "status": "done" if pipeline_done == corpus_total and corpus_total else (
                "partial" if pipeline_done else "pending"
            ),
            "counts": {"handover_done": pipeline_done, "total": corpus_total},
        },
        "agent": {
            "status": "done" if agent_summary.get("total") else "pending",
            "passed": agent_summary.get("passed"),
            "failed": agent_summary.get("failed"),
            "other": agent_summary.get("other"),
            "blocked_input": agent_summary.get("blocked_input"),
            "total": agent_summary.get("total"),
            "model": agent_summary.get("model"),
            "ref": AGENT_SUMMARY_NAME if (run_dir / AGENT_SUMMARY_NAME).is_file() else (
                "agent_batch_summary.json"
                if (run_dir / "agent_batch_summary.json").is_file()
                else None
            ),
        },
        "eval": {
            "status": "done" if eval_summary.get("total") is not None else "pending",
            "success_count": eval_summary.get("success_count"),
            "total": eval_summary.get("total"),
            "mode": mb.get("mode"),
            "ref": EVAL_SUMMARY_NAME if (run_dir / EVAL_SUMMARY_NAME).is_file() else (
                "eval/summary.json"
                if (run_dir / "eval" / "summary.json").is_file()
                else None
            ),
        },
        "repos": repos,
    }
    _atomic_write_json(run_dir / DASHBOARD_NAME, dashboard)
    return dashboard
