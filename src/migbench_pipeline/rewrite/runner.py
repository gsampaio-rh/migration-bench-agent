"""Injectable OpenRewrite runner protocol."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol


OutcomeStatus = Literal["changed", "unchanged", "failed"]


@dataclass(frozen=True)
class RunnerResult:
    """Structured outcome from applying a recipe to one workspace."""

    status: OutcomeStatus
    error: str | None = None


class RewriteRunner(Protocol):
    """Apply an OpenRewrite recipe to a workspace in place."""

    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        """Mutate workspace sources for ``recipe_id`` and report outcome."""
        ...
