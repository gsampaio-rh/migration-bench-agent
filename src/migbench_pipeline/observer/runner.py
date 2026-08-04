"""Injectable observer check protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class CheckRunner(Protocol):
    """Run one deterministic check against a workspace."""

    check_id: str

    def run(
        self, workspace_path: Path, *, instance_id: str
    ) -> list[dict[str, Any]]:
        """Return finding dicts with keys check_id, severity, message, evidence_path."""
        ...
