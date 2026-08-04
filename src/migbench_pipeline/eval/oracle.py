"""Injectable MigrationBench evaluation oracle protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class EvalOracle(Protocol):
    """Evaluate MigrationBench criteria for one workspace."""

    def evaluate(
        self, workspace_path: Path, *, target_java: int
    ) -> dict[str, dict[str, bool | str | None]]:
        """Return mapping criterion_id -> {passed, detail} for all five criteria."""
        ...
