"""Offline eval tests (stub EvalOracle only — no Maven/network)."""

from __future__ import annotations

import ast
import importlib
import json
from pathlib import Path

import pytest

from migbench_pipeline.ingest.core import ingest_instances
from migbench_pipeline.eval.cli import main as eval_main
from migbench_pipeline.eval.core import CRITERION_IDS, eval_run
from migbench_pipeline.eval.errors import EvalError

REPO_ROOT = Path(__file__).resolve().parents[1]
BANNED_TERMS = ("verify_report", "migbench-verify", "VerifyOracle", "verify_run")


def _criteria(
    *,
    build: bool = True,
    class_major: bool = True,
    methods: bool = True,
    count: bool = True,
    deps: bool = True,
) -> dict[str, dict[str, bool | str | None]]:
    flags = {
        "build_and_test": build,
        "class_major_version": class_major,
        "test_methods_invariant": methods,
        "test_count_non_decreasing": count,
        "dependency_latest_major": deps,
    }
    return {
        cid: {"passed": flags[cid], "detail": None if flags[cid] else f"{cid} failed"}
        for cid in CRITERION_IDS
    }


class FixedOracle:
    def __init__(self, payload: dict[str, dict[str, bool | str | None]]) -> None:
        self._payload = payload
        self.calls: list[Path] = []

    def evaluate(
        self, workspace_path: Path, *, target_java: int
    ) -> dict[str, dict[str, bool | str | None]]:
        assert target_java == 17
        self.calls.append(workspace_path)
        return self._payload


class RaisingOracle:
    def evaluate(
        self, workspace_path: Path, *, target_java: int
    ) -> dict[str, dict[str, bool | str | None]]:
        if workspace_path.name == "known-beta":
            raise RuntimeError("oracle boom")
        return _criteria()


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


def test_minimal_pass_maximal_fail_exit_zero(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ev-min")
    oracle = FixedOracle(_criteria(deps=False))
    report = eval_run(run_dir, target_java=17, oracle=oracle)
    on_disk = json.loads((run_dir / "eval_report.json").read_text(encoding="utf-8"))
    assert report == on_disk

    entry = report["workspaces"][0]
    assert entry["error"] is None
    assert entry["minimal_passed"] is True
    assert entry["maximal_passed"] is False
    assert set(entry["criteria"]) == set(CRITERION_IDS)
    assert eval_main(["--run-dir", str(run_dir)], oracle=oracle) == 0


def test_maximal_pass_implies_minimal(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ev-max")
    report = eval_run(run_dir, oracle=FixedOracle(_criteria()))
    entry = report["workspaces"][0]
    assert entry["maximal_passed"] is True
    assert entry["minimal_passed"] is True
    assert entry["criteria"]["dependency_latest_major"]["passed"] is True


def test_criterion_fail_is_exit_zero(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-beta"], "ev-crit-fail")
    oracle = FixedOracle(_criteria(build=False, deps=False))
    report = eval_run(run_dir, oracle=oracle)
    assert report["workspaces"][0]["minimal_passed"] is False
    assert report["workspaces"][0]["error"] is None
    assert eval_main(["--run-dir", str(run_dir)], oracle=oracle) == 0


def test_missing_manifest_no_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    with pytest.raises(EvalError, match="missing ingest_manifest"):
        eval_run(run_dir, oracle=FixedOracle(_criteria()))
    assert not (run_dir / "eval_report.json").exists()
    assert eval_main(["--run-dir", str(run_dir)], oracle=FixedOracle(_criteria())) == 1


def test_empty_workspaces_no_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty-ws"
    run_dir.mkdir()
    (run_dir / "ingest_manifest.json").write_text(
        json.dumps(
            {
                "run_id": "x",
                "workspaces": [],
                "instance_ids": [],
                "dataset_id": "AmazonScience/migration-bench-java-selected",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(EvalError, match="non-empty"):
        eval_run(run_dir, oracle=FixedOracle(_criteria()))
    assert not (run_dir / "eval_report.json").exists()


def test_missing_workspace_path_no_oracle_call(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ev-missing")
    manifest_path = run_dir / "ingest_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["workspaces"][0]["path"] = str(run_dir / "workspaces" / "gone")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    oracle = FixedOracle(_criteria())
    report = eval_run(run_dir, oracle=oracle)
    assert oracle.calls == []
    entry = report["workspaces"][0]
    assert entry["error"] is not None
    assert all(entry["criteria"][cid]["passed"] is False for cid in CRITERION_IDS)
    assert all(entry["criteria"][cid]["detail"] is None for cid in CRITERION_IDS)
    assert eval_main(["--run-dir", str(run_dir)], oracle=oracle) == 1


def test_multi_workspace_oracle_exception(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(
        fixtures_dir, runs_root, ["known-alpha", "known-beta"], "ev-partial"
    )
    report = eval_run(run_dir, oracle=RaisingOracle())
    assert [w["instance_id"] for w in report["workspaces"]] == [
        "known-alpha",
        "known-beta",
    ]
    assert report["workspaces"][0]["error"] is None
    assert report["workspaces"][1]["error"] == "oracle boom"
    assert (run_dir / "eval_report.json").is_file()
    assert not (run_dir / "verify_report.json").exists()
    assert eval_main(["--run-dir", str(run_dir)], oracle=RaisingOracle()) == 1


def test_rerun_overwrites_eval_report(fixtures_dir: Path, runs_root: Path) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ev-rerun")
    first = eval_run(run_dir, oracle=FixedOracle(_criteria(deps=False)))
    (run_dir / "eval_report.json").write_text('{"stale": true}\n', encoding="utf-8")
    second = eval_run(run_dir, oracle=FixedOracle(_criteria()))
    on_disk = json.loads((run_dir / "eval_report.json").read_text(encoding="utf-8"))
    assert "stale" not in on_disk
    assert list(on_disk.keys()) == sorted(on_disk.keys())
    assert first["workspaces"][0]["maximal_passed"] is False
    assert second["workspaces"][0]["maximal_passed"] is True
    assert on_disk == second


def test_ignores_rewrite_result_presence(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ev-ignore-rw")
    oracle = FixedOracle(_criteria(deps=False))
    without = eval_run(run_dir, oracle=oracle)
    (run_dir / "rewrite_result.json").write_text("not-json-junk{{{", encoding="utf-8")
    with_junk = eval_run(run_dir, oracle=oracle)
    assert without["workspaces"][0]["minimal_passed"] == with_junk["workspaces"][0][
        "minimal_passed"
    ]
    assert without["workspaces"][0]["maximal_passed"] == with_junk["workspaces"][0][
        "maximal_passed"
    ]


def test_legacy_verify_report_untouched(
    fixtures_dir: Path, runs_root: Path
) -> None:
    run_dir = _make_run(fixtures_dir, runs_root, ["known-alpha"], "ev-legacy")
    legacy = run_dir / "verify_report.json"
    legacy.write_text('{"legacy": true}\n', encoding="utf-8")
    before = legacy.read_text(encoding="utf-8")
    report = eval_run(run_dir, oracle=FixedOracle(_criteria()))
    assert legacy.read_text(encoding="utf-8") == before
    assert (run_dir / "eval_report.json").is_file()
    assert report["workspaces"][0]["maximal_passed"] is True


def test_cli_stderr_prefix_on_preflight(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = tmp_path / "no-manifest"
    run_dir.mkdir()
    assert eval_main(["--run-dir", str(run_dir)], oracle=FixedOracle(_criteria())) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert err[0].startswith("eval error:")


def test_verify_module_removed() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("migbench_pipeline.verify")


def test_terminology_guard_src_and_readme() -> None:
    paths = list((REPO_ROOT / "src" / "migbench_pipeline").rglob("*.py"))
    paths.append(REPO_ROOT / "README.md")
    offenders: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for term in BANNED_TERMS:
            if term in text:
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{term}")
    assert offenders == []


def test_readme_has_eval_section_not_verify_oracle() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Eval (feat-eval)" in readme
    assert "## Verify (feat-verify)" not in readme


def test_tests_do_not_import_eval_adapters() -> None:
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not any("eval.adapters" in mod for mod in imported)
