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
