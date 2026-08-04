"""Shared pytest fixtures for migbench-pipeline."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "migration-bench-java-selected"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip integration tests when MIGBENCH_OFFLINE=1 (default CI mode)."""
    if not os.environ.get("MIGBENCH_OFFLINE"):
        return
    skip_integration = pytest.mark.skip(reason="MIGBENCH_OFFLINE=1 skips integration")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip_integration)


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture
def runs_root(tmp_path: Path) -> Path:
    return tmp_path / "runs"
