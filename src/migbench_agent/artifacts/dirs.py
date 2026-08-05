"""Create agent artifact directories (``agent/``, ``agent/tool_logs/``)."""

from __future__ import annotations

from pathlib import Path


def init_agent_dir(agent_dir: Path) -> None:
    """Create ``agent/`` and ``agent/tool_logs/`` under a repo package."""
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "tool_logs").mkdir(parents=True, exist_ok=True)
