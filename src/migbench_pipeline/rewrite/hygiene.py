"""Post-rewrite hygiene: wipe targets + optional multi-module reactor install."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from migbench_pipeline.util.maven_exec import run_maven
from migbench_pipeline.util.workspace_hygiene import (
    has_maven_modules,
    wipe_workspace_targets,
)

DEFAULT_INSTALL_TIMEOUT_SECONDS = 1800


@dataclass(frozen=True)
class HygieneResult:
    ok: bool
    install_attempted: bool
    multi_module: bool
    error: str | None = None

    def as_dict(self) -> dict:
        payload = {
            "ok": self.ok,
            "install_attempted": self.install_attempted,
            "multi_module": self.multi_module,
        }
        if self.error:
            payload["error"] = self.error
        return payload


class PostRewriteHygiene(Protocol):
    def run(self, workspace: Path) -> HygieneResult:
        """Apply post-rewrite hygiene to one workspace."""
        ...


class MavenPostRewriteHygiene:
    """Production hygiene: wipe targets; ``mvn install -DskipTests`` if multi-module."""

    def __init__(self, *, timeout_seconds: int = DEFAULT_INSTALL_TIMEOUT_SECONDS) -> None:
        self._timeout_seconds = timeout_seconds

    def run(self, workspace: Path) -> HygieneResult:
        pom = workspace / "pom.xml"
        if not pom.is_file():
            return HygieneResult(
                ok=True,
                install_attempted=False,
                multi_module=False,
            )
        multi_module = has_maven_modules(workspace)
        wipe_workspace_targets(workspace)
        if not multi_module:
            return HygieneResult(
                ok=True,
                install_attempted=False,
                multi_module=False,
            )
        try:
            completed = run_maven(
                ["mvn", "-B", "-q", "install", "-DskipTests"],
                cwd=workspace,
                timeout_seconds=self._timeout_seconds,
                label="post-rewrite-reactor-install",
            )
        except Exception as exc:  # noqa: BLE001 — soft-fail hygiene
            return HygieneResult(
                ok=False,
                install_attempted=True,
                multi_module=True,
                error=str(exc)[:500],
            )
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout or "")[-500:]
            return HygieneResult(
                ok=False,
                install_attempted=True,
                multi_module=True,
                error=tail or f"mvn install exit {completed.returncode}",
            )
        return HygieneResult(
            ok=True,
            install_attempted=True,
            multi_module=True,
        )


class NoOpPostRewriteHygiene:
    """Offline/test hygiene: wipe targets + report module flags; never runs Maven."""

    def run(self, workspace: Path) -> HygieneResult:
        pom = workspace / "pom.xml"
        if not pom.is_file():
            return HygieneResult(
                ok=True,
                install_attempted=False,
                multi_module=False,
            )
        multi_module = has_maven_modules(workspace)
        wipe_workspace_targets(workspace)
        return HygieneResult(
            ok=True,
            install_attempted=multi_module,
            multi_module=multi_module,
        )
