"""Core rewrite stage: apply OpenRewrite recipes to an ingest run."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from difflib import unified_diff
from pathlib import Path
from typing import Any, Sequence

from migbench_pipeline.rewrite.errors import RewriteError
from migbench_pipeline.rewrite.runner import RewriteRunner, RunnerResult
from migbench_pipeline.run_layout import (
    INGEST_NAME,
    REWRITE_NAME,
    read_repo_json,
    rewrite_diff_rel,
    select_instance_ids,
    stage_dir,
    workspace_dir,
    write_repo_json,
    write_stage_log_banner,
    write_summary,
)
from migbench_pipeline.rewrite.hygiene import (
    MavenPostRewriteHygiene,
    PostRewriteHygiene,
)
from migbench_pipeline.util.dependency_floors import apply_dependency_floors
from migbench_pipeline.util.pom_inspect import (
    read_pom_java_props,
    read_spring_boot_version,
)

DEFAULT_RECIPE_ID = "org.openrewrite.java.migrate.UpgradeToJava17"
_IGNORED_PATH_PARTS = frozenset(
    {
        "target",
        ".git",
        ".idea",
        ".settings",
        "node_modules",
        "__pycache__",
    }
)


def rewrite_run(
    run_dir: Path,
    *,
    recipe_id: str = DEFAULT_RECIPE_ID,
    runner: RewriteRunner,
    hygiene: PostRewriteHygiene | None = None,
    instance_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Apply ``recipe_id`` to each per-repo workspace.

    Writes only ``<instance_id>/rewrite.json`` (+ diff under artifacts/).
    Updates root ``summary.json``.
    """
    run_dir = run_dir.resolve()
    if not run_dir.is_dir():
        raise RewriteError(f"run directory does not exist: {run_dir}")

    try:
        selected_ids = select_instance_ids(run_dir, instance_ids)
    except KeyError as exc:
        raise RewriteError(f"unknown instance_id: {exc.args[0]}") from exc
    if not selected_ids:
        raise RewriteError("no repo packages with workspace/ found under run directory")

    active_hygiene: PostRewriteHygiene = (
        hygiene if hygiene is not None else MavenPostRewriteHygiene()
    )
    run_id = _resolve_run_id(run_dir, selected_ids)
    results: list[dict[str, Any]] = []
    for instance_id in selected_ids:
        item = _process_instance(
            run_dir, instance_id, recipe_id, runner, active_hygiene
        )
        results.append(item)
        write_repo_json(run_dir, instance_id, REWRITE_NAME, item)

    write_summary(
        run_dir,
        run_id=run_id,
        extra={"recipe_id": recipe_id, "stage": "rewrite"},
    )
    return {
        "run_id": run_id,
        "recipe_id": recipe_id,
        "workspaces": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def _resolve_run_id(run_dir: Path, instance_ids: list[str]) -> str:
    for instance_id in instance_ids:
        ingest = read_repo_json(run_dir, instance_id, INGEST_NAME)
        if ingest and isinstance(ingest.get("run_id"), str) and ingest["run_id"]:
            return ingest["run_id"]
    return run_dir.name


def _process_instance(
    run_dir: Path,
    instance_id: str,
    recipe_id: str,
    runner: RewriteRunner,
    hygiene: PostRewriteHygiene,
) -> dict[str, Any]:
    ingest = read_repo_json(run_dir, instance_id, INGEST_NAME) or {}
    workspace_path_raw = ingest.get("workspace_path")
    if isinstance(workspace_path_raw, str) and workspace_path_raw:
        workspace_path = Path(workspace_path_raw)
    else:
        workspace_path = workspace_dir(run_dir, instance_id)

    if not workspace_path.is_dir():
        return _rewrite_item(
            instance_id,
            str(workspace_path),
            status="failed",
            diff_path=None,
            error=f"workspace path does not exist: {workspace_path}",
        )

    before = _snapshot_files(workspace_path)
    repo_log = stage_dir(run_dir, instance_id, "rewrite")
    repo_log.mkdir(parents=True, exist_ok=True)
    write_stage_log_banner(run_dir, instance_id, "rewrite", status="start")
    previous_log_dir = os.environ.get("MIGBENCH_LOG_DIR")
    os.environ["MIGBENCH_LOG_DIR"] = str(repo_log)
    try:
        try:
            outcome = runner.run(workspace_path, recipe_id)
        except Exception as exc:  # noqa: BLE001 — per-workspace isolation
            write_stage_log_banner(
                run_dir, instance_id, "rewrite", status="fail", note=str(exc)[:200]
            )
            return _rewrite_item(
                instance_id,
                str(workspace_path),
                status="failed",
                diff_path=None,
                error=str(exc),
            )
    finally:
        if previous_log_dir is None:
            os.environ.pop("MIGBENCH_LOG_DIR", None)
        else:
            os.environ["MIGBENCH_LOG_DIR"] = previous_log_dir

    if not isinstance(outcome, RunnerResult):
        return _rewrite_item(
            instance_id,
            str(workspace_path),
            status="failed",
            diff_path=None,
            error="runner returned invalid result type",
        )

    telemetry = dict(outcome.telemetry or {})
    if outcome.status == "failed":
        write_stage_log_banner(
            run_dir,
            instance_id,
            "rewrite",
            status="fail",
            note=(outcome.error or "failed")[:200],
        )
        return _rewrite_item(
            instance_id,
            str(workspace_path),
            status="failed",
            diff_path=None,
            error=outcome.error or "rewrite runner failed",
            telemetry=telemetry,
        )
    write_stage_log_banner(run_dir, instance_id, "rewrite", status="ok")

    # Deterministic dep floors after OpenRewrite, before diff snapshot.
    floors_result = apply_dependency_floors(workspace_path)
    dependency_bumps = [
        {k: v for k, v in bump.items() if k in {"gav", "from_version", "to_version"}}
        for bump in floors_result.bumps
    ]
    dependency_bump_error = floors_result.error

    hygiene_result = hygiene.run(workspace_path)
    telemetry["reactor_hygiene"] = hygiene_result.as_dict()

    after = _snapshot_files(workspace_path)
    diff_text = _build_unified_diff(before, after)
    diff_rel = rewrite_diff_rel(instance_id)
    diff_abs = run_dir / diff_rel

    # Fill telemetry gaps for stub runners that omit fields.
    pom = workspace_path / "pom.xml"
    telemetry.setdefault("spring_detected", "spring" in pom.read_text(
        encoding="utf-8", errors="replace"
    ).lower() if pom.is_file() else False)
    telemetry.setdefault(
        "spring_boot_version_after", read_spring_boot_version(pom)
    )
    telemetry.setdefault("java_props_after", read_pom_java_props(pom))
    telemetry.setdefault("passes", [])
    telemetry["dependency_bumps"] = dependency_bumps
    if dependency_bump_error:
        telemetry["dependency_bump_error"] = dependency_bump_error

    if diff_text:
        diff_abs.parent.mkdir(parents=True, exist_ok=True)
        diff_abs.write_text(diff_text, encoding="utf-8")
        return _rewrite_item(
            instance_id,
            str(workspace_path),
            status="changed",
            diff_path=diff_rel,
            error=None,
            telemetry=telemetry,
        )

    if diff_abs.exists():
        diff_abs.unlink()
    return _rewrite_item(
        instance_id,
        str(workspace_path),
        status="unchanged",
        diff_path=None,
        error=None,
        telemetry=telemetry,
    )


def _rewrite_item(
    instance_id: str,
    workspace_path: str,
    *,
    status: str,
    diff_path: str | None,
    error: str | None,
    telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "instance_id": instance_id,
        "workspace_path": workspace_path,
        "status": status,
        "diff_path": diff_path,
        "error": error,
        "passes": (telemetry or {}).get("passes") or [],
        "spring_detected": bool((telemetry or {}).get("spring_detected")),
        "spring_boot_version_before": (telemetry or {}).get(
            "spring_boot_version_before"
        ),
        "spring_boot_version_after": (telemetry or {}).get(
            "spring_boot_version_after"
        ),
        "java_props_before": (telemetry or {}).get("java_props_before"),
        "java_props_after": (telemetry or {}).get("java_props_after"),
    }
    if telemetry and "dependency_bumps" in telemetry:
        item["dependency_bumps"] = list(telemetry.get("dependency_bumps") or [])
    if telemetry and telemetry.get("dependency_bump_error"):
        item["dependency_bump_error"] = telemetry["dependency_bump_error"]
    if telemetry and "reactor_hygiene" in telemetry:
        item["reactor_hygiene"] = dict(telemetry["reactor_hygiene"])
    return item


def _is_ignored_relative(relative: str) -> bool:
    return any(part in _IGNORED_PATH_PARTS for part in Path(relative).parts)


def _snapshot_files(workspace: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(workspace.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(workspace))
        if _is_ignored_relative(relative):
            continue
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
