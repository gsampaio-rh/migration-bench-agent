"""Offline rewrite tests (stub RewriteRunner only — no Maven/network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.rewrite.cli import main as rewrite_main
from migbench_pipeline.rewrite.core import DEFAULT_RECIPE_ID, rewrite_run
from migbench_pipeline.rewrite.errors import RewriteError
from migbench_pipeline.rewrite.hygiene import NoOpPostRewriteHygiene
from migbench_pipeline.rewrite.runner import RunnerResult

_OFFLINE_HYGIENE = NoOpPostRewriteHygiene()


def _rewrite(run_dir: Path, runner, **kwargs):
    return rewrite_run(
        run_dir, runner=runner, hygiene=_OFFLINE_HYGIENE, **kwargs
    )


def _rewrite_cli(argv: list[str], runner) -> int:
    return rewrite_main(argv, runner=runner, hygiene=_OFFLINE_HYGIENE)


class MutatingStubRunner:
    """Deterministically bumps compiler source/target in pom.xml."""

    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        assert recipe_id == DEFAULT_RECIPE_ID
        pom = workspace_path / "pom.xml"
        text = pom.read_text(encoding="utf-8")
        updated = text.replace(
            "<maven.compiler.source>1.8</maven.compiler.source>",
            "<maven.compiler.source>17</maven.compiler.source>",
        ).replace(
            "<maven.compiler.target>1.8</maven.compiler.target>",
            "<maven.compiler.target>17</maven.compiler.target>",
        )
        pom.write_text(updated, encoding="utf-8")
        return RunnerResult(status="changed")


class UnchangedStubRunner:
    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        return RunnerResult(status="unchanged")


class SelectiveFailStubRunner:
    def __init__(self, fail_id: str) -> None:
        self._fail_id = fail_id
        self._mutator = MutatingStubRunner()

    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        # v2: <id>/src/workspace ; legacy: <id>/workspace
        if workspace_path.name == "workspace" and workspace_path.parent.name == "src":
            instance_id = workspace_path.parents[1].name
        elif workspace_path.name == "workspace":
            instance_id = workspace_path.parent.name
        else:
            instance_id = workspace_path.name
        if instance_id == self._fail_id:
            return RunnerResult(status="failed", error=f"boom:{self._fail_id}")
        return self._mutator.run(workspace_path, recipe_id)


def _make_run(
    fixtures_dir: Path, runs_root: Path, instance_ids: list[str], run_id: str
) -> Path:
    ingest_instances(
        instance_ids,
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id=run_id,
    )
    return runs_root / run_id


def test_rewrite_run_changed_writes_diff_and_result(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-changed")
    result = _rewrite(run_dir, runner=MutatingStubRunner())

    assert result["run_id"] == "rw-changed"
    assert result["recipe_id"] == DEFAULT_RECIPE_ID
    assert "completed_at" in result
    assert len(result["workspaces"]) == 1
    entry = result["workspaces"][0]
    assert entry["status"] == "changed"
    assert entry["error"] is None
    assert entry["diff_path"] == "known-alpha/artifacts/rewrite.diff"
    assert entry["workspace_path"].endswith("known-alpha/src/workspace")

    diff_path = run_dir / entry["diff_path"]
    assert diff_path.is_file()
    diff_text = diff_path.read_text(encoding="utf-8")
    assert diff_text.strip()
    assert "---" in diff_text or diff_text.startswith("---")
    assert "+++" in diff_text
    assert "17" in (run_dir / "known-alpha" / "src" / "workspace" / "pom.xml").read_text()

    on_disk = json.loads((run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").read_text(encoding="utf-8"))
    assert on_disk["status"] == "changed"


def test_rewrite_unchanged_no_diff(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-unchanged")
    result = _rewrite(run_dir, runner=UnchangedStubRunner())
    assert result["workspaces"][0]["status"] == "unchanged"
    assert result["workspaces"][0]["diff_path"] is None
    assert result["workspaces"][0].get("dependency_bumps") == []
    assert not (run_dir / "known-alpha" / "artifacts" / "rewrite.diff").exists()
    assert _rewrite_cli(["--run-dir", str(run_dir)], runner=UnchangedStubRunner()) == 0


def test_dep_floor_bump_after_unchanged_rewrite(
    fixtures_dir: Path, runs_root: Path
) -> None:
    """AC3: floors apply after successful runner; diff includes h2 bump."""
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-dep-floor")
    pom = run_dir / "known-alpha" / "src" / "workspace" / "pom.xml"
    pom.write_text(
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>com.example</groupId>
          <artifactId>known-alpha</artifactId>
          <version>1.0.0</version>
          <properties>
            <maven.compiler.source>1.8</maven.compiler.source>
            <maven.compiler.target>1.8</maven.compiler.target>
          </properties>
          <dependencies>
            <dependency>
              <groupId>com.h2database</groupId>
              <artifactId>h2</artifactId>
              <version>1.4.200</version>
            </dependency>
          </dependencies>
        </project>
        """.strip()
        + "\n",
        encoding="utf-8",
    )
    result = _rewrite(run_dir, runner=UnchangedStubRunner())
    entry = result["workspaces"][0]
    assert entry["status"] == "changed"
    assert entry["dependency_bumps"]
    assert entry["dependency_bumps"][0]["gav"] == "com.h2database:h2"
    assert entry["dependency_bumps"][0]["from_version"] == "1.4.200"
    text = pom.read_text(encoding="utf-8")
    assert "2.3.232" in text
    assert "1.4.200" not in text
    diff = (run_dir / entry["diff_path"]).read_text(encoding="utf-8")
    assert "2.3.232" in diff
    on_disk = json.loads(
        (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").read_text(
            encoding="utf-8"
        )
    )
    assert on_disk["dependency_bumps"]


def test_dep_floor_not_applied_when_runner_fails(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-dep-floor-fail")
    pom = run_dir / "known-alpha" / "src" / "workspace" / "pom.xml"
    original = """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>com.example</groupId>
          <artifactId>known-alpha</artifactId>
          <version>1.0.0</version>
          <dependencies>
            <dependency>
              <groupId>com.h2database</groupId>
              <artifactId>h2</artifactId>
              <version>1.4.200</version>
            </dependency>
          </dependencies>
        </project>
        """.strip() + "\n"
    pom.write_text(original, encoding="utf-8")
    result = _rewrite(
        run_dir, runner=SelectiveFailStubRunner(fail_id="known-alpha")
    )
    entry = result["workspaces"][0]
    assert entry["status"] == "failed"
    assert "dependency_bumps" not in entry or entry.get("dependency_bumps") in (None, [])
    assert pom.read_text(encoding="utf-8") == original


def test_multi_workspace_partial_failure(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(
        fixtures_dir, runs_root, ["known-alpha", "known-beta"], "rw-partial"
    )
    result = _rewrite(
        run_dir, runner=SelectiveFailStubRunner(fail_id="known-beta")
    )
    by_id = {item["instance_id"]: item for item in result["workspaces"]}
    assert by_id["known-alpha"]["status"] == "changed"
    assert by_id["known-beta"]["status"] == "failed"
    assert "boom:known-beta" in (by_id["known-beta"]["error"] or "")
    assert (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").is_file()
    # Soft-fail: recorded status=failed still exits 0 (artifact written).
    assert (
        _rewrite_cli(
            ["--run-dir", str(run_dir)],
            runner=SelectiveFailStubRunner(fail_id="known-beta"),
        )
        == 0
    )
    assert (
        json.loads((run_dir / "known-beta" / "stages" / "rewrite" / "result.json").read_text(encoding="utf-8"))[
            "status"
        ]
        == "failed"
    )


def test_missing_manifest_no_result(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty-run"
    run_dir.mkdir()
    with pytest.raises(RewriteError, match="no repo packages"):
        _rewrite(run_dir, runner=UnchangedStubRunner())
    assert not (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").exists()
    assert _rewrite_cli(["--run-dir", str(run_dir)], runner=UnchangedStubRunner()) == 1


def test_empty_workspaces_no_result(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty-ws"
    run_dir.mkdir()
    with pytest.raises(RewriteError, match="no repo packages"):
        _rewrite(run_dir, runner=UnchangedStubRunner())
    assert not (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").exists()


def test_missing_workspace_path_recorded_failed(
    fixtures_dir: Path, runs_root: Path
) -> None:
    import shutil

    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-missing-ws")
    ingest_path = run_dir / "known-alpha" / "stages" / "ingest" / "result.json"
    ingest = json.loads(ingest_path.read_text(encoding="utf-8"))
    ingest["workspace_path"] = str(run_dir / "gone")
    ingest_path.write_text(json.dumps(ingest), encoding="utf-8")
    shutil.rmtree(run_dir / "known-alpha" / "src" / "workspace")
    (run_dir / "known-alpha" / "src" / "workspace").mkdir()
    # Keep package discoverable but point ingest at a missing path.
    ingest["workspace_path"] = str(run_dir / "gone")
    ingest_path.write_text(json.dumps(ingest), encoding="utf-8")

    result = _rewrite(run_dir, runner=MutatingStubRunner())
    assert result["workspaces"][0]["status"] == "failed"
    assert "does not exist" in (result["workspaces"][0]["error"] or "")
    assert (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").is_file()
    # Soft-fail: missing workspace is recorded; CLI exits 0.
    assert _rewrite_cli(["--run-dir", str(run_dir)], runner=MutatingStubRunner()) == 0


def test_rerun_overwrites_result_and_diff(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-rerun")
    first = _rewrite(run_dir, runner=MutatingStubRunner())
    assert first["workspaces"][0]["status"] == "changed"
    diff_path = run_dir / "known-alpha" / "artifacts" / "rewrite.diff"
    first_diff = diff_path.read_text(encoding="utf-8")

    # Restore pom to 1.8 so a second mutating run produces a fresh diff.
    pom = run_dir / "known-alpha" / "src" / "workspace" / "pom.xml"
    pom.write_text(
        pom.read_text(encoding="utf-8")
        .replace(
            "<maven.compiler.source>17</maven.compiler.source>",
            "<maven.compiler.source>1.8</maven.compiler.source>",
        )
        .replace(
            "<maven.compiler.target>17</maven.compiler.target>",
            "<maven.compiler.target>1.8</maven.compiler.target>",
        ),
        encoding="utf-8",
    )
    (run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").write_text('{"stale": true}\n', encoding="utf-8")
    diff_path.write_text("stale-diff\n", encoding="utf-8")

    second = _rewrite(run_dir, runner=MutatingStubRunner())
    assert second["workspaces"][0]["status"] == "changed"
    on_disk = json.loads((run_dir / "known-alpha" / "stages" / "rewrite" / "result.json").read_text(encoding="utf-8"))
    assert "stale" not in on_disk
    assert on_disk["status"] == "changed"
    assert on_disk["instance_id"] == "known-alpha"
    new_diff = diff_path.read_text(encoding="utf-8")
    assert new_diff != "stale-diff\n"
    assert "---" in new_diff
    assert new_diff == first_diff or "17" in new_diff


class TargetNoiseStubRunner:
    """Writes only under target/ — must not count as source change."""

    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        noise = workspace_path / "target" / "classes" / "Noise.class"
        noise.parent.mkdir(parents=True, exist_ok=True)
        noise.write_bytes(b"\xca\xfe\xba\xbe" + b"\x00" * 12)
        (workspace_path / "target" / "maven-status.txt").write_text(
            "built\n", encoding="utf-8"
        )
        return RunnerResult(status="unchanged")


def test_target_dir_noise_does_not_mark_changed(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "rw-target-noise")
    result = _rewrite(run_dir, runner=TargetNoiseStubRunner())
    assert result["workspaces"][0]["status"] == "unchanged"
    assert result["workspaces"][0]["diff_path"] is None
    assert not (run_dir / "known-alpha" / "artifacts" / "rewrite.diff").exists()
    # Post-rewrite hygiene wipes **/target (noise must not survive as source change).
    assert not (run_dir / "known-alpha" / "src" / "workspace" / "target").exists()


def test_cli_default_recipe_and_success_exit(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-beta"], "rw-cli")
    code = _rewrite_cli(["--run-dir", str(run_dir)], runner=MutatingStubRunner())
    assert code == 0
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary.get("recipe_id") == DEFAULT_RECIPE_ID
    assert (run_dir / "known-beta" / "stages" / "rewrite" / "result.json").is_file()


def test_tests_do_not_import_maven_adapter() -> None:
    import ast

    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    banned_suffix = "rewrite.adapters.maven_openrewrite"
    assert not any(mod.endswith(banned_suffix) for mod in imported)
