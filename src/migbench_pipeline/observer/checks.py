"""Built-in deterministic CheckRunner implementations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from migbench_pipeline.run_layout import REWRITE_NAME, read_repo_json, rewrite_diff_rel


class WorkspacePresentCheck:
    """Placeholder check_id for CLI default order; missing paths are process failures."""

    check_id = "workspace_present"

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        return []


class RewriteDiffPresentCheck:
    """Observe rewrite diff evidence from per-repo ``rewrite.json``."""

    check_id = "rewrite_diff_present"

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir.resolve()

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        rewrite = read_repo_json(self._run_dir, instance_id, REWRITE_NAME)
        if rewrite is None:
            return [
                {
                    "check_id": self.check_id,
                    "severity": "info",
                    "message": "rewrite.json not recorded for this repo",
                    "evidence_path": None,
                }
            ]

        status = rewrite.get("status")
        diff_rel = rewrite_diff_rel(instance_id)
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

        return []


def default_checks(run_dir: Path) -> list[Any]:
    return [WorkspacePresentCheck(), RewriteDiffPresentCheck(run_dir)]
