"""Tests for scripts/write-eval-reports.py migration_bench mode recording."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "write-eval-reports.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("write_eval_reports", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def wer():
    return _load_module()


def test_resolve_mode_defaults_to_maximal(wer, tmp_path: Path):
    meta = wer._resolve_migration_bench_meta(
        tmp_path, is_maximal_cli=None, require_major_cli=None
    )
    assert meta["mode"] == "maximal"
    assert meta["is_maximal_migration"] is True
    assert meta["require_compiled_java_major_version"] == 61


def test_resolve_mode_from_cli_minimal(wer, tmp_path: Path):
    meta = wer._resolve_migration_bench_meta(
        tmp_path, is_maximal_cli=0, require_major_cli=61
    )
    assert meta == {
        "mode": "minimal",
        "is_maximal_migration": False,
        "require_compiled_java_major_version": 61,
    }


def test_summary_records_migration_bench_mode(wer, tmp_path: Path, monkeypatch):
    run_dir = tmp_path / "run-x"
    repo = run_dir / "owner__repo"
    workspace = repo / "src" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "pom.xml").write_text(
        "<project><properties><java.version>17</java.version></properties></project>\n",
        encoding="utf-8",
    )
    eval_dir = run_dir / "eval"
    eval_dir.mkdir()
    # Empty log → success null, but mode must still be recorded.
    (eval_dir / "run_eval.log").write_text("", encoding="utf-8")

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "write-eval-reports.py",
            str(run_dir),
            "--skip-mvn",
            "--is-maximal-migration",
            "1",
        ],
    )
    assert wer.main() == 0

    config = json.loads((eval_dir / "eval_config.json").read_text(encoding="utf-8"))
    assert config["migration_bench"]["mode"] == "maximal"
    assert config["migration_bench"]["is_maximal_migration"] is True

    summary = json.loads((eval_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["migration_bench"]["mode"] == "maximal"
    assert summary["config_ref"] == "eval/eval_config.json"

    report = json.loads(
        (eval_dir / "owner__repo.json").read_text(encoding="utf-8")
    )
    assert report["migration_bench"]["mode"] == "maximal"


def _write_run(
    tmp_path: Path,
    *,
    instance_id: str,
    log_text: str,
    log_workspace_path: str | None = None,
) -> Path:
    run_dir = tmp_path / "run"
    workspace = run_dir / instance_id / "src" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "pom.xml").write_text(
        "<project><properties><java.version>17</java.version></properties></project>\n",
        encoding="utf-8",
    )
    eval_dir = run_dir / "eval"
    eval_dir.mkdir()
    if log_workspace_path is None:
        log_workspace_path = str(workspace)
    # Allow caller to embed path placeholders.
    rendered = log_text.replace("{WORKSPACE}", log_workspace_path).replace(
        "{INSTANCE}", instance_id
    )
    (eval_dir / "run_eval.log").write_text(rendered, encoding="utf-8")
    return run_dir


def _run_main(wer, monkeypatch, run_dir: Path) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["write-eval-reports.py", str(run_dir), "--skip-mvn"],
    )
    assert wer.main() == 0


def test_parse_dep_gaps_binds_to_next_final_eval(wer, tmp_path: Path) -> None:
    instance = "camunda-community-hub__camunda-bpm-junit5"
    log = """
WARNING - The following dependencies didn't achieve the required versions.
WARNING - [{'dependency': 'com.h2database:h2', 'expected-version': '2.3.232', 'transformed-version': '1.4.200', 'valid-version-update': False}]
WARNING - Repo (Build success, #tests) = (False, 1): `/tmp/x`.
WARNING - Final eval for `https://github.com/camunda-community-hub/camunda-bpm-junit5` ({WORKSPACE}): Success = False.
"""
    run_dir = _write_run(tmp_path, instance_id=instance, log_text=log)
    parsed = wer._parse_amazon_log(run_dir / "eval" / "run_eval.log")
    record = parsed[instance]
    assert record["dep_gaps"]
    assert record["dep_gaps"][0]["dependency"] == "com.h2database:h2"


def test_parse_resolve_errors_from_unable_to_resolve(wer, tmp_path: Path) -> None:
    instance = "orctom__laputa"
    log = """
WARNING - [0/10][FINAL] Unable to resolve maven dependency (cd /tmp/x; mvn dependency:resolve): <<<CmdData(stdout='[ERROR] Could not find artifact com.orctom.laputa:laputa-utils:jar:0.4-SNAPSHOT\\n', return_code=1)>>>
WARNING - Repo (Build success, #tests) = (False, -1): `/tmp/x`.
WARNING - Final eval for `https://github.com/orctom/laputa` ({WORKSPACE}): Success = False.
"""
    run_dir = _write_run(tmp_path, instance_id=instance, log_text=log)
    parsed = wer._parse_amazon_log(run_dir / "eval" / "run_eval.log")
    record = parsed[instance]
    assert any("laputa-utils" in a for a in record["resolve_errors"])


def test_failure_reasons_include_structured_codes(wer, tmp_path: Path, monkeypatch) -> None:
    # camunda-style h2 gap
    camunda = "camunda-community-hub__camunda-bpm-junit5"
    log_c = """
WARNING - The following dependencies didn't achieve the required versions.
WARNING - [{'dependency': 'com.h2database:h2', 'expected-version': '2.3.232', 'transformed-version': '1.4.200', 'valid-version-update': False}]
WARNING - Repo (Build success, #tests) = (False, 1): `/tmp/x`.
WARNING - Final eval for `https://github.com/camunda` ({WORKSPACE}): Success = False.
"""
    run_c = _write_run(tmp_path / "c", instance_id=camunda, log_text=log_c)
    _run_main(wer, monkeypatch, run_c)
    report_c = json.loads((run_c / "eval" / f"{camunda}.json").read_text(encoding="utf-8"))
    codes_c = {r["code"] for r in report_c["diagnostics"]["failure_reasons"]}
    assert "dep_version_gap" in codes_c
    gap = next(
        r for r in report_c["diagnostics"]["failure_reasons"] if r["code"] == "dep_version_gap"
    )
    assert gap["gaps"][0]["dependency"] == "com.h2database:h2"
    assert gap["gaps"][0]["expected-version"] == "2.3.232"
    assert gap["gaps"][0]["transformed-version"] == "1.4.200"

    # orctom-style SNAPSHOT resolve
    orctom = "orctom__laputa"
    log_o = """
WARNING - Unable to resolve maven dependency: Could not find artifact com.orctom.laputa:laputa-utils:jar:0.4-SNAPSHOT
WARNING - Repo (Build success, #tests) = (False, 0): `/tmp/x`.
WARNING - Final eval for `https://github.com/orctom/laputa` ({WORKSPACE}): Success = False.
"""
    run_o = _write_run(tmp_path / "o", instance_id=orctom, log_text=log_o)
    _run_main(wer, monkeypatch, run_o)
    report_o = json.loads((run_o / "eval" / f"{orctom}.json").read_text(encoding="utf-8"))
    codes_o = {r["code"] for r in report_o["diagnostics"]["failure_reasons"]}
    assert "sibling_snapshot_resolve" in codes_o


def test_stale_tmp_path_suffix_match(wer, tmp_path: Path, monkeypatch) -> None:
    instance = "owner__repo"
    run_dir = tmp_path / "run"
    workspace = run_dir / instance / "src" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "pom.xml").write_text(
        "<project><properties><java.version>17</java.version></properties></project>\n",
        encoding="utf-8",
    )
    eval_dir = run_dir / "eval"
    eval_dir.mkdir()
    stale = f"/var/folders/xx/tmpdead/{instance}/src/workspace"
    (eval_dir / "run_eval.log").write_text(
        f"""
WARNING - Repo (Build success, #tests) = (False, 3): `/tmp/x`.
WARNING - Final eval for `https://github.com/owner/repo` ({stale}): Success = False.
""".strip()
        + "\n",
        encoding="utf-8",
    )
    _run_main(wer, monkeypatch, run_dir)
    report = json.loads((eval_dir / f"{instance}.json").read_text(encoding="utf-8"))
    assert report["amazon"]["build_success"] is False
    assert report["amazon"]["num_tests"] == 3
    assert report["workspace_path"] == str(workspace.resolve())
    assert report["success"] is False


def test_success_true_omits_gap_and_resolve_codes(wer, tmp_path: Path, monkeypatch) -> None:
    instance = "owner__ok"
    log = """
WARNING - Repo (Build success, #tests) = (True, 5): `/tmp/x`.
WARNING - Final eval for `https://github.com/owner/ok` ({WORKSPACE}): Success = True.
"""
    run_dir = _write_run(tmp_path, instance_id=instance, log_text=log)
    _run_main(wer, monkeypatch, run_dir)
    report = json.loads((run_dir / "eval" / f"{instance}.json").read_text(encoding="utf-8"))
    codes = {r["code"] for r in report["diagnostics"]["failure_reasons"]}
    assert "dep_version_gap" not in codes
    assert "sibling_snapshot_resolve" not in codes


def test_migbench_agent_boundary_unchanged(wer) -> None:
    agent_root = ROOT / "src" / "migbench_agent"
    hits = []
    for path in agent_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "final_eval" in text:
            hits.append(str(path))
    assert hits == []
    script = SCRIPT.read_text(encoding="utf-8")
    assert "migbench_agent" not in script
    assert "import migbench_agent" not in script


def test_num_tests_sentinel_preserved(wer, tmp_path: Path, monkeypatch) -> None:
    instance = "owner__sentinel"
    log = """
WARNING - Repo (Build success, #tests) = (False, -2): `/tmp/x`.
WARNING - Final eval for `https://github.com/owner/sentinel` ({WORKSPACE}): Success = False.
"""
    run_dir = _write_run(tmp_path, instance_id=instance, log_text=log)
    _run_main(wer, monkeypatch, run_dir)
    report = json.loads((run_dir / "eval" / f"{instance}.json").read_text(encoding="utf-8"))
    assert report["amazon"]["num_tests"] == -2


def test_malformed_dep_gap_line_does_not_crash(wer, tmp_path: Path, monkeypatch) -> None:
    instance = "owner__badgap"
    log = """
WARNING - The following dependencies didn't achieve the required versions.
WARNING - not-a-python-list{{{{
WARNING - Repo (Build success, #tests) = (False, 0): `/tmp/x`.
WARNING - Final eval for `https://github.com/owner/badgap` ({WORKSPACE}): Success = False.
"""
    run_dir = _write_run(tmp_path, instance_id=instance, log_text=log)
    _run_main(wer, monkeypatch, run_dir)
    report = json.loads((run_dir / "eval" / f"{instance}.json").read_text(encoding="utf-8"))
    assert report["success"] is False
    codes = {r["code"] for r in report["diagnostics"]["failure_reasons"]}
    assert "dep_version_gap" not in codes


def test_parse_docker_migrated_root_maps_instance_id_from_url(wer, tmp_path: Path) -> None:
    """Amazon --use_docker logs every Final eval path as /data/migrated_repo."""
    log = """
WARNING - Repo (Build success, #tests) = (True, 1): `/tmp/a`.
WARNING - Final eval for `https://github.com/BjoernKW/oauth2-with-jira` (/data/migrated_repo): Success = True.
WARNING - Repo (Build success, #tests) = (False, 0): `/tmp/b`.
WARNING - Final eval for `https://github.com/arteam/simple-json-rpc` (/data/migrated_repo): Success = False.
"""
    run_dir = _write_run(
        tmp_path, instance_id="BjoernKW__oauth2-with-jira", log_text=log
    )
    # Second workspace so lookup exercises both ids from one shared Docker path.
    second = run_dir / "arteam__simple-json-rpc" / "src" / "workspace"
    second.mkdir(parents=True)
    (second / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    parsed = wer._parse_amazon_log(run_dir / "eval" / "run_eval.log")
    assert parsed["BjoernKW__oauth2-with-jira"]["success"] is True
    assert parsed["arteam__simple-json-rpc"]["success"] is False
    assert parsed["BjoernKW__oauth2-with-jira"]["log_workspace_path"] == "/data/migrated_repo"
