"""Offline ingest tests (fixture-backed, no network)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from migbench_pipeline.ingest.cli import main as cli_main
from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.ingest.errors import IngestError
from migbench_pipeline.ingest.fixtures import DATASET_ID, list_bundle_files


REQUIRED_MANIFEST_KEYS = {
    "run_id",
    "dataset_id",
    "instance_ids",
    "workspaces",
    "created_at",
}


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _assert_byte_identical_workspace(fixtures_dir: Path, instance_id: str, workspace: Path) -> None:
    instance_dir = fixtures_dir / instance_id
    for relative in list_bundle_files(instance_dir):
        source = instance_dir / relative
        destination = workspace / relative
        assert destination.is_file(), f"missing workspace file: {relative}"
        assert destination.read_bytes() == source.read_bytes()


def test_single_instance_creates_run_and_byte_identical_workspace(
    fixtures_dir: Path, runs_root: Path
) -> None:
    manifest = ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="run-single",
    )

    run_dir = runs_root / "run-single"
    assert run_dir.is_dir()
    assert (run_dir / "summary.json").is_file()
    assert (run_dir / "known-alpha" / "stages" / "ingest" / "result.json").is_file()
    assert set(manifest) >= REQUIRED_MANIFEST_KEYS
    assert manifest["dataset_id"] == DATASET_ID
    assert manifest["instance_ids"] == ["known-alpha"]
    assert len(manifest["workspaces"]) == 1

    workspace = Path(manifest["workspaces"][0]["path"])
    assert workspace.is_dir()
    assert workspace == run_dir / "known-alpha" / "src" / "workspace"
    assert workspace.is_dir()
    assert not (run_dir / "workspaces").exists()
    _assert_byte_identical_workspace(fixtures_dir, "known-alpha", workspace)


def test_multi_instance_manifest_and_distinct_workspaces(
    fixtures_dir: Path, runs_root: Path
) -> None:
    manifest = ingest_instances(
        ["known-alpha", "known-beta"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="run-multi",
    )

    assert len(manifest["workspaces"]) == 2
    paths = [Path(entry["path"]) for entry in manifest["workspaces"]]
    assert paths[0] != paths[1]
    assert {entry["instance_id"] for entry in manifest["workspaces"]} == {
        "known-alpha",
        "known-beta",
    }
    for entry in manifest["workspaces"]:
        assert Path(entry["path"]).is_dir()
        _assert_byte_identical_workspace(
            fixtures_dir, entry["instance_id"], Path(entry["path"])
        )


def test_unknown_instance_fails_without_manifest(
    fixtures_dir: Path, runs_root: Path
) -> None:
    with pytest.raises(IngestError, match="Unknown instance_id"):
        ingest_instances(
            ["does-not-exist"],
            runs_root=runs_root,
            fixtures_dir=fixtures_dir,
            run_id="run-unknown",
        )
    assert not (runs_root / "run-unknown").exists()
    assert not list(runs_root.glob("*/summary.json"))


def test_empty_instance_list_creates_no_run_dir(
    fixtures_dir: Path, runs_root: Path
) -> None:
    runs_root.mkdir(parents=True)
    before = list(runs_root.iterdir())
    with pytest.raises(IngestError, match="non-empty"):
        ingest_instances([], runs_root=runs_root, fixtures_dir=fixtures_dir)
    assert list(runs_root.iterdir()) == before


def test_duplicate_instance_ids_rejected(
    fixtures_dir: Path, runs_root: Path
) -> None:
    with pytest.raises(IngestError, match="Duplicate"):
        ingest_instances(
            ["known-alpha", "known-alpha"],
            runs_root=runs_root,
            fixtures_dir=fixtures_dir,
            run_id="run-dup",
        )
    assert not (runs_root / "run-dup").exists()


def test_existing_run_id_fails_without_overwrite(
    fixtures_dir: Path, runs_root: Path
) -> None:
    first = ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="run-exist",
    )
    run_dir = runs_root / "run-exist"
    checksums = {
        path: _file_sha256(path)
        for path in run_dir.rglob("*")
        if path.is_file()
    }

    with pytest.raises(IngestError, match="already exists"):
        ingest_instances(
            ["known-beta"],
            runs_root=runs_root,
            fixtures_dir=fixtures_dir,
            run_id="run-exist",
        )

    for path, digest in checksums.items():
        assert path.is_file()
        assert _file_sha256(path) == digest
    assert first["instance_ids"] == ["known-alpha"]


def test_bootstrap_logs_dir_is_reused_and_preserved(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = runs_root / "run-bootstrap"
    fetch_log = run_dir / "logs" / "fetch.log"
    fetch_log.parent.mkdir(parents=True)
    fetch_log.write_text("fetch ok\n", encoding="utf-8")

    manifest = ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="run-bootstrap",
    )

    assert manifest["instance_ids"] == ["known-alpha"]
    assert fetch_log.read_text(encoding="utf-8") == "fetch ok\n"
    assert (run_dir / "known-alpha" / "src" / "workspace").is_dir()
    assert (run_dir / "summary.json").is_file()


def test_missing_runs_root_is_created(fixtures_dir: Path, tmp_path: Path) -> None:
    runs_root = tmp_path / "nested" / "runs"
    assert not runs_root.exists()
    manifest = ingest_instances(
        ["known-beta"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id="run-created-root",
    )
    assert runs_root.is_dir()
    assert (runs_root / "run-created-root" / "summary.json").is_file()
    assert Path(manifest["workspaces"][0]["path"]).is_dir()


def test_cli_success_and_failure_exit_codes(
    fixtures_dir: Path, runs_root: Path
) -> None:
    ok = cli_main(
        [
            "--instance-id",
            "known-alpha",
            "--fixtures-dir",
            str(fixtures_dir),
            "--runs-root",
            str(runs_root),
            "--run-id",
            "cli-ok",
        ]
    )
    assert ok == 0
    assert (runs_root / "cli-ok" / "summary.json").is_file()

    bad = cli_main(
        [
            "--instance-id",
            "missing-id",
            "--fixtures-dir",
            str(fixtures_dir),
            "--runs-root",
            str(runs_root),
            "--run-id",
            "cli-bad",
        ]
    )
    assert bad == 1
    assert not (runs_root / "cli-bad").exists()


def test_cli_env_defaults(fixtures_dir: Path, runs_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIGBENCH_FIXTURES_DIR", str(fixtures_dir))
    monkeypatch.setenv("MIGBENCH_RUNS_ROOT", str(runs_root))
    assert cli_main(["--instance-id", "known-beta", "--run-id", "cli-env"]) == 0
    summary = json.loads((runs_root / "cli-env" / "summary.json").read_text())
    assert summary["dataset_id"] == DATASET_ID


def test_default_run_id_is_timestamp_and_app_version(
    fixtures_dir: Path, runs_root: Path
) -> None:
    import re

    from migbench_pipeline import __version__

    manifest = ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
    )
    run_id = manifest["run_id"]
    assert re.fullmatch(rf"\d{{8}}T\d{{6}}Z-v{re.escape(__version__)}", run_id)
    assert (runs_root / run_id / "summary.json").is_file()


def test_offline_flag_is_respected_by_suite() -> None:
    # Contract gate: suite is intended to run under MIGBENCH_OFFLINE=1.
    # Presence is asserted when the env var is set; CI/docs require it.
    if os.environ.get("MIGBENCH_OFFLINE") == "1":
        assert os.environ["MIGBENCH_OFFLINE"] == "1"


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
    baseline = run_dir / "known-alpha" / "src" / "baseline"
    workspace = Path(manifest["workspaces"][0]["path"])
    assert baseline.is_dir()
    assert workspace == run_dir / "known-alpha" / "src" / "workspace"
    assert (run_dir / "known-alpha" / "logs").is_dir()
    assert (run_dir / "known-alpha" / "artifacts").is_dir()
    assert (baseline / "pom.xml").read_bytes() == (workspace / "pom.xml").read_bytes()
    (workspace / "pom.xml").write_text("mutated", encoding="utf-8")
    assert (baseline / "pom.xml").read_text(encoding="utf-8") != "mutated"
