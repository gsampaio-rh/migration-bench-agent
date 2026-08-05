"""Tests for scripts/compare-all-runs.py discovery helpers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compare_all_runs as mod  # noqa: E402


def test_discover_complete_runs_requires_eval_summary(tmp_path: Path) -> None:
    incomplete = tmp_path / "20260805T000000Z-v9.9.9-demo"
    incomplete.mkdir()
    (incomplete / "agent_summary.json").write_text(
        json.dumps({"passed": 1, "failed": 0, "other": 0, "total": 1}),
        encoding="utf-8",
    )
    snaps = mod.discover_complete_runs(tmp_path, min_instances=1)
    assert snaps == []


def test_efficiency_index_wins_per_mtok() -> None:
    idx = mod.efficiency_index(
        amazon_success=9, total_tokens=4_500_000, wall_time_s=1800
    )
    assert idx["wins_per_mtok"] == 2.0  # 9 / 4.5
    assert idx["wins_per_hour"] == 18.0  # 9 / 0.5h
    assert mod.efficiency_index(amazon_success=3, total_tokens=None)["wins_per_mtok"] is None


def test_infer_model_family_claude_vs_devstral() -> None:
    assert (
        mod.infer_model_family(
            run_id="x-v1.1.0-claude-vertex15",
            model="claude-sonnet-4-5@20250929",
            provider="vertex_claude",
        )
        == "Claude"
    )
    assert (
        mod.infer_model_family(
            run_id="x-v1.1.6-devstral-floors15-gate",
            model="RedHatAI/Devstral-Small-2-24B-Instruct-2512",
            provider="openai_compatible",
        )
        == "Devstral"
    )


def test_discover_complete_runs_loads_amazon_and_agent(tmp_path: Path) -> None:
    run = tmp_path / "20260805T120000Z-v1.2.3-devstral-demo"
    run.mkdir()
    (run / "eval_summary.json").write_text(
        json.dumps(
            {
                "success_count": 1,
                "total": 2,
                "repos": [
                    {"instance_id": "owner__a", "success": True},
                    {"instance_id": "owner__b", "success": False},
                ],
            }
        ),
        encoding="utf-8",
    )
    (run / "agent_batch.jsonl").write_text(
        json.dumps(
            {
                "instance_id": "owner__a",
                "status": "passed",
            }
        )
        + "\n"
        + json.dumps({"instance_id": "owner__b", "status": "escalated"})
        + "\n",
        encoding="utf-8",
    )
    (run / "agent_summary.json").write_text(
        json.dumps(
            {
                "provider": "openai_compatible",
                "model": "RedHatAI/Devstral-Small-2-24B-Instruct-2512",
            }
        ),
        encoding="utf-8",
    )
    snaps = mod.discover_complete_runs(tmp_path, min_instances=2)
    assert len(snaps) == 1
    s = snaps[0]
    assert s.version == "1.2.3"
    assert s.family == "Devstral"
    assert s.label == "v1.2.3 · Devstral"
    assert s.amazon_success == 1
    assert s.amazon_total == 2
    assert s.per_repo["owner__a"]["amazon"] is True
    assert s.per_repo["owner__a"]["agent"] == "passed"
    assert s.per_repo["owner__b"]["agent"] == "escalated"


def test_cli_default_min_instances_is_fifteen() -> None:
    """Board default excludes small Amazon n (e.g. 4-repo canaries)."""
    assert mod.build_parser().parse_args([]).min_instances == 15


def test_discover_filters_below_min_instances(tmp_path: Path) -> None:
    small = tmp_path / "20260805T120000Z-v1.1.5-canary"
    small.mkdir()
    (small / "eval_summary.json").write_text(
        json.dumps(
            {
                "success_count": 2,
                "total": 4,
                "repos": [
                    {"instance_id": f"o__{i}", "success": i < 2} for i in range(4)
                ],
            }
        ),
        encoding="utf-8",
    )
    assert mod.discover_complete_runs(tmp_path, min_instances=15) == []
    assert len(mod.discover_complete_runs(tmp_path, min_instances=4)) == 1


def test_render_html_includes_versions_and_charts(tmp_path: Path) -> None:
    run = tmp_path / "20260805T120000Z-v1.0.0-x"
    run.mkdir()
    (run / "eval_summary.json").write_text(
        json.dumps(
            {
                "success_count": 1,
                "total": 1,
                "repos": [{"instance_id": "o__r", "success": True}],
            }
        ),
        encoding="utf-8",
    )
    (run / "agent_batch.jsonl").write_text(
        json.dumps({"instance_id": "o__r", "status": "passed"}) + "\n",
        encoding="utf-8",
    )
    (run / "metrics.json").write_text(
        json.dumps(
            {
                "efficiency": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 100,
                    "total_tokens": 1100,
                    "wall_time_s": 42.0,
                    "mean_turns": 3.0,
                    "tokens_per_success": 1100.0,
                },
                "calibration": {"f1": 1.0, "accuracy": 1.0},
                "tools": {"tool_calls": 12},
                "eval": {
                    "per_repo": [
                        {
                            "instance_id": "o__r",
                            "amazon_success": True,
                            "agent_status": "passed",
                            "total_tokens": 1100,
                            "wall_time_s": 42.0,
                            "turns": 3,
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (run / "condition.json").write_text(
        json.dumps(
            {
                "provider": "vertex_claude",
                "model": "claude-sonnet-4-5@20250929",
                "condition_id": "agent_claude_vertex",
            }
        ),
        encoding="utf-8",
    )
    # Rename path cue alone is weak; condition.json must drive Claude family.
    snaps = mod.discover_complete_runs(tmp_path, min_instances=1)
    assert snaps[0].has_metrics is True
    assert snaps[0].family == "Claude"
    assert snaps[0].per_repo["o__r"]["total_tokens"] == 1100
    html = mod.render_html(snaps)
    assert "v1.0.0 · Claude" in html
    assert "fam-badge fam-claude" in html
    assert "All-runs experiment board" in html
    assert 'id="pair-a"' in html
    assert 'id="pair-b"' in html
    assert "Compare pair" in html
    assert "chart-tokens" in html
    assert 'id="chart-eff"' in html
    assert "Efficiency matrix" in html
    assert "efficiency_index" in html
    assert "function lineChart" in html
    assert "eff-matrix" in html
    assert "chart-scatter" in html
    assert "Eff (wins/MTok)" in html
    assert "scatter-version" in html
    assert "scatter-labels" in html
    assert "global-color-key" in html
    assert "Devstral run" in html
    assert "Claude run" in html
    assert "Amazon Success (True)" in html
    assert "Agent passed" in html
    assert '"total_tokens": 1100' in html
    assert '"family": "Claude"' in html
