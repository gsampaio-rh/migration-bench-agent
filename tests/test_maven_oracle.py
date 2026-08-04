"""Offline unit tests for MavenMigrationBenchOracle helpers (no Maven/network)."""

from __future__ import annotations

from pathlib import Path

import pytest

from migbench_pipeline.eval.adapters.classfile import (
    all_classes_meet_target,
    read_class_major,
    target_java_to_class_major,
)
from migbench_pipeline.eval.adapters.test_inventory import (
    collect_test_methods,
    compare_inventories,
)
from migbench_pipeline.ingest.core import ingest_instances


def _write_minimal_class(path: Path, *, major: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # CAFEBABE + minor(0) + major
    path.write_bytes(b"\xca\xfe\xba\xbe" + b"\x00\x00" + major.to_bytes(2, "big") + b"\x00" * 8)


def test_target_java_to_class_major() -> None:
    assert target_java_to_class_major(8) == 52
    assert target_java_to_class_major(17) == 61


def test_read_class_major_and_scan(tmp_path: Path) -> None:
    class_path = tmp_path / "target" / "classes" / "A.class"
    _write_minimal_class(class_path, major=61)
    assert read_class_major(class_path) == 61
    ok, detail = all_classes_meet_target(tmp_path / "target" / "classes", target_java=17)
    assert ok is True
    assert "major>=61" in detail


def test_class_major_fails_when_below_target(tmp_path: Path) -> None:
    _write_minimal_class(tmp_path / "target" / "classes" / "Old.class", major=52)
    ok, detail = all_classes_meet_target(tmp_path / "target" / "classes", target_java=17)
    assert ok is False
    assert "below major 61" in detail


def test_collect_and_compare_test_methods(tmp_path: Path) -> None:
    src = (
        tmp_path
        / "src"
        / "test"
        / "java"
        / "com"
        / "example"
        / "AppTest.java"
    )
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(
        "\n".join(
            [
                "package com.example;",
                "import org.junit.jupiter.api.Test;",
                "class AppTest {",
                "  @Test",
                "  void hello() {}",
                "  @Test",
                "  void world() {}",
                "}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    methods = collect_test_methods(tmp_path)
    assert any(m.endswith("#hello") for m in methods)
    assert any(m.endswith("#world") for m in methods)

    inv_ok, count_ok, _, count_detail = compare_inventories(methods, methods)
    assert inv_ok and count_ok
    assert "baseline_count=2" in count_detail

    reduced = {m for m in methods if m.endswith("#hello")}
    inv_ok, count_ok, inv_detail, _ = compare_inventories(methods, reduced)
    assert inv_ok is False
    assert count_ok is False
    assert "missing" in inv_detail


def test_ingest_writes_baseline(
    fixtures_dir: Path, runs_root: Path
) -> None:
    manifest = ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="baseline-check",
    )
    run_dir = runs_root / "baseline-check"
    baseline = run_dir / "artifacts" / "baseline" / "known-alpha"
    workspace = Path(manifest["workspaces"][0]["path"])
    assert baseline.is_dir()
    assert (baseline / "pom.xml").read_bytes() == (workspace / "pom.xml").read_bytes()
    # Mutate workspace; baseline must stay pristine.
    (workspace / "pom.xml").write_text("mutated", encoding="utf-8")
    assert (baseline / "pom.xml").read_text(encoding="utf-8") != "mutated"


@pytest.mark.integration
def test_maven_oracle_integration_placeholder() -> None:
    """Reserved for Podman/sandbox runs; skipped under MIGBENCH_OFFLINE=1 via conftest."""
    pytest.skip("integration covered by scripts/sandbox-run.sh")
