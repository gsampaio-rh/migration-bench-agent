"""Injectable Maven characterize runner."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class CharacterizeExecResult:
    exit_code: int
    log_relpath: str | None
    error_tail: str


class CharacterizeRunner(Protocol):
    def run(
        self, project_dir: Path, *, label: str, log_dir: Path
    ) -> CharacterizeExecResult:
        """Run Maven test goal in ``project_dir``."""
        ...
