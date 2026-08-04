"""Production Maven characterize runner (``mvn -B test``)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from migbench_pipeline.characterize.runner import CharacterizeExecResult
from migbench_pipeline.util.maven_exec import run_maven


class MavenCharacterizeRunner:
    """Run ``mvn -B test`` and return exit + truncated error tail."""

    def __init__(self, *, mvn_bin: str = "mvn", timeout_seconds: int = 1800) -> None:
        self._mvn_bin = mvn_bin
        self._timeout_seconds = timeout_seconds

    def run(
        self, project_dir: Path, *, label: str, log_dir: Path
    ) -> CharacterizeExecResult:
        if shutil.which(self._mvn_bin) is None:
            return CharacterizeExecResult(
                exit_code=127,
                log_relpath=None,
                error_tail=f"{self._mvn_bin!r} not found on PATH",
            )

        import os

        previous = os.environ.get("MIGBENCH_LOG_DIR")
        log_dir.mkdir(parents=True, exist_ok=True)
        os.environ["MIGBENCH_LOG_DIR"] = str(log_dir)
        try:
            try:
                completed = run_maven(
                    [self._mvn_bin, "-B", "test"],
                    cwd=project_dir,
                    timeout_seconds=self._timeout_seconds,
                    label=label,
                )
            except subprocess.TimeoutExpired:
                return CharacterizeExecResult(
                    exit_code=124,
                    log_relpath=f"logs/maven/{_safe(label)}.log",
                    error_tail="mvn test timed out",
                )
            except OSError as exc:
                return CharacterizeExecResult(
                    exit_code=127,
                    log_relpath=None,
                    error_tail=f"failed to launch Maven: {exc}",
                )
        finally:
            if previous is None:
                os.environ.pop("MIGBENCH_LOG_DIR", None)
            else:
                os.environ["MIGBENCH_LOG_DIR"] = previous

        combined = (completed.stdout or "") + (completed.stderr or "")
        lines = combined.splitlines()
        error_lines = [ln for ln in lines if "ERROR" in ln or "FAILURE" in ln]
        tail = "\n".join((error_lines[-40:] if error_lines else lines[-40:]))
        return CharacterizeExecResult(
            exit_code=completed.returncode,
            log_relpath=f"logs/maven/{_safe(label)}.log",
            error_tail=tail[:4000],
        )


def _safe(label: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_") or "maven"
