"""Offline tests for multi-condition experiment report compare section."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "generate_experiment_report.py"


def _load_report_module():
    spec = importlib.util.spec_from_file_location("generate_experiment_report", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixture(condition_id: str, *, pass_at_1: float, prompt: int, completion: int) -> dict:
    return {
        "schema_version": 2,
        "run_id": f"run-{condition_id}",
        "condition_id": condition_id,
        "model": "fixture-model",
        "n_instances": 2,
        "eval": {
            "mode": "maximal",
            "success_count": int(round(pass_at_1 * 15)),
            "pass_at_1": pass_at_1,
            "total": 15,
            "per_repo": [],
        },
        "efficiency": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "wall_time_s": 100.0,
            "tokens_per_success": 1.0,
        },
        "tools": {
            "tool_calls": 10,
            "tool_ok": 9,
            "tool_fail": 1,
            "tool_calls_by_name": {},
        },
        "calibration": {"f1": 0.5, "tp": 1, "fp": 1, "fn": 0, "tn": 0},
        "outcomes": {"counts": {"passed": 1}},
    }


def test_multi_condition_render_includes_compare() -> None:
    mod = _load_report_module()
    html = mod.render(
        [
            _fixture("agent_devstral", pass_at_1=0.4, prompt=100, completion=10),
            _fixture(
                "agent_claude_vertex", pass_at_1=0.4667, prompt=200, completion=20
            ),
        ]
    )
    assert 'id="condition-compare"' in html
    assert 'id="viz-board"' in html
    assert 'id="mb-viz-data"' in html
    assert "cdn.jsdelivr.net/npm/d3@" in html
    assert "chart-streak" in html
    assert "agent_devstral" in html
    assert "agent_claude_vertex" in html
    assert "40.0%" in html
    assert "46.7%" in html
    assert "Prompt tokens" in html
    assert "Calibration F1" in html


def test_single_condition_omits_compare() -> None:
    mod = _load_report_module()
    html = mod.render(
        [_fixture("agent_devstral", pass_at_1=0.4, prompt=100, completion=10)]
    )
    assert 'id="condition-compare"' not in html
    assert 'id="viz-board"' in html
    assert "agent_devstral" in html


def test_viz_payload_includes_repos() -> None:
    mod = _load_report_module()
    fixture = _fixture("agent_devstral", pass_at_1=0.4, prompt=100, completion=10)
    fixture["eval"]["per_repo"] = [
        {
            "instance_id": "org__demo",
            "amazon_success": True,
            "agent_status": "passed",
            "total_tokens": 1000,
            "turns": 3,
            "wall_time_s": 12.0,
        }
    ]
    payload = mod._viz_payload([fixture])
    assert payload["repo_ids"] == ["org__demo"]
    assert payload["conditions"][0]["repos"][0]["short"] == "demo"


def test_missing_metrics_file_errors(tmp_path: Path) -> None:
    empty = tmp_path / "empty_run"
    empty.mkdir()
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(empty),
            "--out",
            str(tmp_path / "x.html"),
        ],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    combined = (proc.stderr or "") + (proc.stdout or "")
    assert "missing" in combined.lower()
