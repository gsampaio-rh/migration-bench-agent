"""Tests for target wipe and post-rewrite / characterize hygiene wiring."""

from __future__ import annotations

from pathlib import Path

from migbench_pipeline.characterize.core import characterize_run
from migbench_pipeline.characterize.runner import CharacterizeExecResult
from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.rewrite.core import rewrite_run
from migbench_pipeline.rewrite.hygiene import HygieneResult, NoOpPostRewriteHygiene
from migbench_pipeline.rewrite.runner import RunnerResult
from migbench_pipeline.util.workspace_hygiene import wipe_workspace_targets


def test_wipe_workspace_targets_removes_target_dirs(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    a = workspace / "a" / "target" / "classes"
    b = workspace / "b" / "target"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "x.class").write_bytes(b"\xca\xfe\xba\xbe" + b"\x00" * 4)
    (b / "foo").write_text("x\n", encoding="utf-8")
    wipe_workspace_targets(workspace)
    assert not (workspace / "a" / "target").exists()
    assert not (workspace / "b" / "target").exists()


class _RecordingHygiene:
    def __init__(self, result: HygieneResult | None = None) -> None:
        self.calls = 0
        self._result = result

    def run(self, workspace: Path) -> HygieneResult:
        self.calls += 1
        if self._result is not None:
            return self._result
        return NoOpPostRewriteHygiene().run(workspace)


class _UnchangedRunner:
    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        return RunnerResult(status="unchanged")


def _ingest(fixtures_dir: Path, runs_root: Path, run_id: str) -> Path:
    ingest_instances(
        ["known-alpha"],
        runs_root=runs_root,
        fixtures_dir=fixtures_dir,
        run_id=run_id,
    )
    return runs_root / run_id


def test_post_rewrite_hygiene_called_once(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _ingest(fixtures_dir, runs_root, "hygiene-once")
    hygiene = _RecordingHygiene()
    rewrite_run(run_dir, runner=_UnchangedRunner(), hygiene=hygiene)
    assert hygiene.calls == 1


def test_reactor_hygiene_single_and_multi_module(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _ingest(fixtures_dir, runs_root, "hygiene-flags")
    pom = run_dir / "known-alpha" / "src" / "workspace" / "pom.xml"
    # single-module
    result = rewrite_run(
        run_dir, runner=_UnchangedRunner(), hygiene=NoOpPostRewriteHygiene()
    )
    rh = result["workspaces"][0]["reactor_hygiene"]
    assert rh == {
        "ok": True,
        "install_attempted": False,
        "multi_module": False,
    }

    pom.write_text(
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>root</artifactId><version>1</version>
          <packaging>pom</packaging>
          <modules><module>child</module></modules>
        </project>
        """.strip()
        + "\n",
        encoding="utf-8",
    )
    result = rewrite_run(
        run_dir, runner=_UnchangedRunner(), hygiene=NoOpPostRewriteHygiene()
    )
    rh = result["workspaces"][0]["reactor_hygiene"]
    assert rh["ok"] is True
    assert rh["multi_module"] is True
    assert rh["install_attempted"] is True


def test_reactor_hygiene_failure_keeps_rewrite_status(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _ingest(fixtures_dir, runs_root, "hygiene-fail")
    failing = _RecordingHygiene(
        HygieneResult(
            ok=False,
            install_attempted=True,
            multi_module=True,
            error="boom-install",
        )
    )
    ok_hygiene = NoOpPostRewriteHygiene()
    success = rewrite_run(
        run_dir, runner=_UnchangedRunner(), hygiene=ok_hygiene
    )
    success_status = success["workspaces"][0]["status"]
    failed_hygiene = rewrite_run(
        run_dir, runner=_UnchangedRunner(), hygiene=failing
    )
    entry = failed_hygiene["workspaces"][0]
    assert entry["status"] == success_status
    assert entry["status"] != "failed"
    assert entry["reactor_hygiene"]["ok"] is False
    assert "boom-install" in entry["reactor_hygiene"]["error"]
    assert len(failed_hygiene["workspaces"]) == len(success["workspaces"])


def test_reactor_hygiene_skip_without_pom(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _ingest(fixtures_dir, runs_root, "hygiene-nopom")
    pom = run_dir / "known-alpha" / "src" / "workspace" / "pom.xml"
    pom.unlink()
    result = rewrite_run(
        run_dir, runner=_UnchangedRunner(), hygiene=NoOpPostRewriteHygiene()
    )
    assert result["workspaces"][0]["status"] == "unchanged"
    assert result["workspaces"][0]["reactor_hygiene"] == {
        "ok": True,
        "install_attempted": False,
        "multi_module": False,
    }


class _WipeAwareCharacterizeRunner:
    def __init__(self) -> None:
        self.target_existed_at_run: bool | None = None

    def run(self, project_dir: Path, *, label: str, log_dir: Path) -> CharacterizeExecResult:
        self.target_existed_at_run = (project_dir / "target").exists()
        return CharacterizeExecResult(exit_code=0, error_tail="", log_relpath=None)


def test_characterize_wipe_workspace_only(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _ingest(fixtures_dir, runs_root, "characterize-wipe")
    workspace = run_dir / "known-alpha" / "src" / "workspace"
    stale = workspace / "target" / "classes" / "stale.class"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"\xca\xfe\xba\xbe" + b"\x00" * 4)

    ws_runner = _WipeAwareCharacterizeRunner()
    characterize_run(run_dir, target="workspace", runner=ws_runner)
    assert ws_runner.target_existed_at_run is False
    assert not (workspace / "target").exists()

    # baseline must not wipe
    baseline = run_dir / "known-alpha" / "src" / "baseline"
    if not baseline.is_dir():
        # layout may use baseline/ at package root — discover via characterize helper
        from migbench_pipeline.run_layout import baseline_dir

        baseline = baseline_dir(run_dir, "known-alpha")
    baseline.mkdir(parents=True, exist_ok=True)
    b_stale = baseline / "target" / "classes" / "stale.class"
    b_stale.parent.mkdir(parents=True, exist_ok=True)
    b_stale.write_bytes(b"\xca\xfe\xba\xbe" + b"\x00" * 4)
    base_runner = _WipeAwareCharacterizeRunner()
    characterize_run(run_dir, target="baseline", runner=base_runner)
    assert base_runner.target_existed_at_run is True
    assert (baseline / "target").exists()
