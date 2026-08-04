"""Maven-backed OpenRewrite adapter (production path; not used in offline tests)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from migbench_pipeline.rewrite.runner import RunnerResult
from migbench_pipeline.util.maven_exec import run_maven


class MavenOpenRewriteRunner:
    """Invoke ``mvn rewrite:run`` with an active recipe in a workspace.

    Requires Maven and network access to resolve OpenRewrite plugins on first use.
    Offline CI uses a stub ``RewriteRunner`` instead of this adapter.
    """

    def __init__(self, *, mvn_bin: str = "mvn", timeout_seconds: int = 1800) -> None:
        self._mvn_bin = mvn_bin
        self._timeout_seconds = timeout_seconds

    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        if shutil.which(self._mvn_bin) is None:
            return RunnerResult(
                status="failed",
                error=(
                    f"{self._mvn_bin!r} not found on PATH; "
                    "install Maven or inject a stub RewriteRunner for offline use"
                ),
            )

        command = [
            self._mvn_bin,
            "-B",
            "org.openrewrite.maven:rewrite-maven-plugin:run",
            f"-Drewrite.activeRecipes={recipe_id}",
            "-Drewrite.recipeArtifactCoordinates="
            "org.openrewrite.recipe:rewrite-migrate-java:RELEASE",
        ]
        try:
            completed = run_maven(
                command,
                cwd=workspace_path,
                timeout_seconds=self._timeout_seconds,
                label=f"rewrite/{workspace_path.name}",
            )
        except subprocess.TimeoutExpired as exc:
            return RunnerResult(status="failed", error=f"OpenRewrite timed out: {exc}")
        except OSError as exc:
            return RunnerResult(status="failed", error=f"failed to launch Maven: {exc}")

        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            return RunnerResult(
                status="failed",
                error=f"OpenRewrite Maven run failed (exit {completed.returncode}): {detail}",
            )

        # Disk-level before/after comparison in rewrite_run decides changed vs unchanged.
        return RunnerResult(status="unchanged")
