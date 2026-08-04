"""Built-in deterministic CheckRunner implementations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class WorkspacePresentCheck:
    """Placeholder check_id for CLI default order; missing paths are process failures."""

    check_id = "workspace_present"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        # Missing directories are handled as status=failed before checks run.
        return []


class RewriteDiffPresentCheck:
    """Observe rewrite diff evidence relative to rewrite_result.json (if any)."""

    check_id = "rewrite_diff_present"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        rewrite_path = self._run_dir / "rewrite_result.json"
        rewrite = _load_rewrite_result(rewrite_path)
        if rewrite is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": "rewrite_result.json not recorded for this run",
                    "evidence_path": None,
                }
            ]

        entry = _find_workspace(rewrite, instance_id)
        if entry is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": f"no rewrite_result entry for {instance_id}",
                    "evidence_path": None,
                }
            ]

        status = entry.get("status")
        diff_rel = f"artifacts/rewrite/{instance_id}.diff"
        diff_exists = (self._run_dir / diff_rel).is_file()

        if status == "changed":
            if diff_exists:
                return [
                    {
                        "check_id": self.check_id,
                        "severity": "info",
                        "message": "rewrite status=changed and diff artifact present",
                        "evidence_path": diff_rel,
                    }
                ]
            return [
                {
                    "check_id": self.check_id,
                    "severity": "warning",
                    "message": "rewrite status=changed but diff artifact missing",
                    "evidence_path": None,
                }
            ]

        # unchanged, failed, or diff_path null → no finding from this check
        return []


def _load_rewrite_result(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def _find_workspace(
    rewrite: dict[str, Any], instance_id: str
) -> dict[str, Any] | None:
    workspaces = rewrite.get("workspaces")
    if not isinstance(workspaces, list):
        return None
    for item in workspaces:
        if isinstance(item, dict) and item.get("instance_id") == instance_id:
            return item
    return None


def default_checks(run_dir: Path) -> list[WorkspacePresentCheck | RewriteDiffPresentCheck]:
    return [WorkspacePresentCheck(), RewriteDiffPresentCheck(run_dir)]
