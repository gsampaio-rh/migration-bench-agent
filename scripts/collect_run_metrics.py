#!/usr/bin/env python3
"""Collect experiment metrics.json for a completed (layout v2) run."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from migbench_pipeline.run_layout import (  # noqa: E402
    AGENT_SUMMARY_NAME,
    EVAL_SUMMARY_NAME,
    list_instance_ids,
    repo_dir,
)


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _agent_status(run_dir: Path, instance_id: str) -> str | None:
    p = repo_dir(run_dir, instance_id) / "agent" / "result.json"
    doc = _load(p)
    status = doc.get("status")
    return status if isinstance(status, str) else None


def _agent_tokens(run_dir: Path, instance_id: str) -> dict:
    doc = _load(repo_dir(run_dir, instance_id) / "agent" / "result.json")
    totals = doc.get("token_totals") or {}
    return {
        "total_tokens": int(totals.get("total_tokens") or 0),
        "prompt_tokens": int(totals.get("prompt_tokens") or 0),
        "completion_tokens": int(totals.get("completion_tokens") or 0),
        "llm_calls": int(totals.get("llm_calls") or 0),
        "tool_calls": int(totals.get("tool_calls") or 0),
        "turns": int(doc.get("turns") or 0),
    }


def _amazon_success(run_dir: Path, instance_id: str) -> bool | None:
    for p in (
        repo_dir(run_dir, instance_id) / "stages" / "eval" / "result.json",
        run_dir / "eval" / f"{instance_id}.json",
    ):
        doc = _load(p)
        if "success" in doc:
            return bool(doc["success"])
    return None


def _parse_iso(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _trace_stats(run_dir: Path, instance_id: str) -> dict:
    """Wall time + tool ok/fail + per-tool counts from trace.jsonl."""
    trace = repo_dir(run_dir, instance_id) / "agent" / "trace.jsonl"
    empty = {
        "wall_time_s": None,
        "time_to_first_tool_s": None,
        "tool_ok": 0,
        "tool_fail": 0,
        "tool_calls_by_name": {},
        "tool_latency_ms_sum": 0,
        "verifier_runs": 0,
        "verifier_fail": 0,
    }
    if not trace.is_file():
        return empty

    start = end = first_tool = None
    tool_ok = tool_fail = 0
    by_name: dict[str, int] = {}
    latency_sum = 0
    verifier_runs = verifier_fail = 0

    for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = ev.get("ts") or ev.get("timestamp")
        et = ev.get("type")
        if isinstance(ts, str):
            if et == "session_start":
                start = ts
            elif et == "session_end":
                end = ts
            elif et == "tool_start" and first_tool is None:
                first_tool = ts
        if et != "tool_end":
            continue
        name = ev.get("name") or ev.get("tool") or "unknown"
        by_name[name] = by_name.get(name, 0) + 1
        lat = ev.get("latency_ms")
        if isinstance(lat, (int, float)):
            latency_sum += int(lat)
        ok = ev.get("ok")
        if ok is False:
            tool_fail += 1
        else:
            tool_ok += 1
        if name in {
            "mvn_verify",
            "check_class_majors",
            "check_spring_boot_floor",
            "run_goal_verifiers",
        }:
            verifier_runs += 1
            if ok is False:
                verifier_fail += 1

    wall = None
    ttf = None
    t0 = _parse_iso(start) if start else None
    t1 = _parse_iso(end) if end else None
    tf = _parse_iso(first_tool) if first_tool else None
    if t0 and t1:
        wall = max(0.0, (t1 - t0).total_seconds())
    if t0 and tf:
        ttf = max(0.0, (tf - t0).total_seconds())

    return {
        "wall_time_s": wall,
        "time_to_first_tool_s": ttf,
        "tool_ok": tool_ok,
        "tool_fail": tool_fail,
        "tool_calls_by_name": by_name,
        "tool_latency_ms_sum": latency_sum,
        "verifier_runs": verifier_runs,
        "verifier_fail": verifier_fail,
    }


def collect(run_dir: Path, *, condition_id: str | None) -> dict:
    run_dir = run_dir.resolve()
    ids = list_instance_ids(run_dir)
    agent_sum = _load(run_dir / AGENT_SUMMARY_NAME) or _load(
        run_dir / "agent_batch_summary.json"
    )
    eval_sum = _load(run_dir / EVAL_SUMMARY_NAME) or _load(
        run_dir / "eval" / "summary.json"
    )
    mb = eval_sum.get("migration_bench") or {}
    mode = mb.get("mode") or "maximal"

    per_repo = []
    tp = fp = fn = tn = 0
    total_tokens = prompt_tokens = completion_tokens = 0
    llm_calls = tool_calls = 0
    tool_ok = tool_fail = 0
    verifier_runs = verifier_fail = 0
    tool_latency_sum = 0
    turns_sum = 0
    wall_times: list[float] = []
    status_counts: dict[str, int] = {}
    tools_by_name: dict[str, int] = {}

    for instance_id in ids:
        agent_status = _agent_status(run_dir, instance_id)
        amazon = _amazon_success(run_dir, instance_id)
        tok = _agent_tokens(run_dir, instance_id)
        tr = _trace_stats(run_dir, instance_id)
        wall = tr["wall_time_s"]
        pred_pos = agent_status == "passed"
        gold_pos = amazon is True
        if amazon is not None:
            if pred_pos and gold_pos:
                tp += 1
            elif pred_pos and not gold_pos:
                fp += 1
            elif (not pred_pos) and gold_pos:
                fn += 1
            else:
                tn += 1
        key = agent_status or "missing"
        status_counts[key] = status_counts.get(key, 0) + 1
        total_tokens += tok["total_tokens"]
        prompt_tokens += tok["prompt_tokens"]
        completion_tokens += tok["completion_tokens"]
        llm_calls += tok["llm_calls"]
        tool_calls += tok["tool_calls"]
        tool_ok += int(tr["tool_ok"])
        tool_fail += int(tr["tool_fail"])
        verifier_runs += int(tr["verifier_runs"])
        verifier_fail += int(tr["verifier_fail"])
        tool_latency_sum += int(tr["tool_latency_ms_sum"])
        turns_sum += tok["turns"]
        for name, count in (tr["tool_calls_by_name"] or {}).items():
            tools_by_name[name] = tools_by_name.get(name, 0) + int(count)
        if wall is not None:
            wall_times.append(wall)
        turns = max(1, tok["turns"])
        per_repo.append(
            {
                "instance_id": instance_id,
                "amazon_success": amazon,
                "agent_status": agent_status,
                **tok,
                "prompt_completion_ratio": round(
                    tok["prompt_tokens"] / max(1, tok["completion_tokens"]), 2
                ),
                "tokens_per_turn": round(tok["total_tokens"] / turns, 2),
                "tools_per_turn": round(tok["tool_calls"] / turns, 2),
                "tool_ok": tr["tool_ok"],
                "tool_fail": tr["tool_fail"],
                "tool_fail_rate": round(
                    tr["tool_fail"] / max(1, tr["tool_ok"] + tr["tool_fail"]), 4
                ),
                "tool_calls_by_name": tr["tool_calls_by_name"],
                "verifier_runs": tr["verifier_runs"],
                "verifier_fail": tr["verifier_fail"],
                "wall_time_s": wall,
                "time_to_first_tool_s": tr["time_to_first_tool_s"],
            }
        )

    success_count = int(eval_sum.get("success_count") or sum(
        1 for r in per_repo if r["amazon_success"] is True
    ))
    total = int(eval_sum.get("total") or len(ids))
    n = max(1, len(ids))
    pass_at_1 = (success_count / total) if total else 0.0
    denom = max(1, success_count)
    prec = tp / (tp + fp) if (tp + fp) else None
    rec = tp / (tp + fn) if (tp + fn) else None
    if prec is not None and rec is not None and (prec + rec) > 0:
        f1 = 2 * prec * rec / (prec + rec)
    else:
        f1 = None
    cal_n = tp + fp + fn + tn
    cal_acc = (tp + tn) / cal_n if cal_n else None
    tool_n = tool_ok + tool_fail

    def _rate(status: str) -> float:
        return round(status_counts.get(status, 0) / n, 4)

    metrics = {
        "schema_version": 2,
        "run_id": run_dir.name,
        "condition_id": condition_id or agent_sum.get("model") or "unknown",
        "model": agent_sum.get("model"),
        "corpus_ref": "bench/selected.json",
        "n_instances": len(ids),
        "eval": {
            "mode": mode,
            "success_count": success_count,
            "pass_at_1": round(pass_at_1, 4),
            "total": total,
            "per_repo": per_repo,
        },
        "outcomes": {
            "counts": status_counts,
            "rate_passed": _rate("passed"),
            "rate_budget_exhausted": _rate("budget_exhausted"),
            "rate_escalated": _rate("escalated"),
            "rate_blocked_input": _rate("blocked_input"),
            "rate_other": round(
                sum(
                    c
                    for s, c in status_counts.items()
                    if s
                    not in {
                        "passed",
                        "budget_exhausted",
                        "escalated",
                        "blocked_input",
                    }
                )
                / n,
                4,
            ),
        },
        "efficiency": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "prompt_completion_ratio": round(
                prompt_tokens / max(1, completion_tokens), 2
            ),
            "tokens_per_success": round(total_tokens / denom, 2),
            "tokens_per_turn": round(total_tokens / max(1, turns_sum), 2),
            "llm_calls": llm_calls,
            "wall_time_s": round(sum(wall_times), 2) if wall_times else None,
            "mean_wall_time_s": round(sum(wall_times) / len(wall_times), 2)
            if wall_times
            else None,
            "mean_turns": round(turns_sum / len(ids), 2) if ids else None,
        },
        "tools": {
            "tool_calls": tool_calls,
            "tool_ok": tool_ok,
            "tool_fail": tool_fail,
            "tool_fail_rate": round(tool_fail / max(1, tool_n), 4),
            "tools_per_turn": round(tool_calls / max(1, turns_sum), 2),
            "tool_calls_by_name": dict(sorted(tools_by_name.items())),
            "tool_latency_ms_sum": tool_latency_sum,
            "mean_tool_latency_ms": round(tool_latency_sum / max(1, tool_n), 2),
            "verifier_runs": verifier_runs,
            "verifier_fail": verifier_fail,
        },
        "calibration": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "precision": None if prec is None else round(prec, 4),
            "recall": None if rec is None else round(rec, 4),
            "f1": None if f1 is None else round(f1, 4),
            "accuracy": None if cal_acc is None else round(cal_acc, 4),
            "fp_rate": round(fp / n, 4),
        },
        "agent_batch": {
            "passed": agent_sum.get("passed"),
            "failed": agent_sum.get("failed"),
            "other": agent_sum.get("other"),
            "blocked_input": agent_sum.get("blocked_input"),
            "total": agent_sum.get("total"),
        },
        "provenance": {
            "agent_summary": AGENT_SUMMARY_NAME,
            "eval_summary": EVAL_SUMMARY_NAME,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        },
    }
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--condition-id", default=None)
    args = parser.parse_args()
    metrics = collect(args.run_dir, condition_id=args.condition_id)
    run_dir = args.run_dir.resolve()
    out_run = run_dir / "metrics.json"
    out_run.write_text(
        json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"[metrics] wrote {out_run}")
    # Per-instance rows live in metrics["eval"]["per_repo"] — no separate trials.jsonl.
    # Operational agent log remains agent_batch.jsonl + agent_summary.json.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
