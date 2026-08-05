#!/usr/bin/env python3
"""Compare all complete experiment runs → root HTML board + charts.

A run is complete when it has Amazon ``eval_summary.json`` (success_count/total).
Loads ``metrics.json`` when present (tokens, wall time, turns, calibration, tools).

Usage:
  python3 scripts/compare_all_runs.py
  python3 scripts/compare_all_runs.py --min-instances 15
  python3 scripts/compare_all_runs.py --out compare-all-runs.html
"""

from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_VERSION_RE = re.compile(r"-v(\d+\.\d+\.\d+)")
_FAMILY_COLORS = {
    "Devstral": "#e09f3e",  # amber — distinct from Claude
    "Claude": "#5b9fd4",  # blue
    "Other": "#8b9aab",
}


@dataclass
class RunSnapshot:
    run_id: str
    path: Path
    version: str
    amazon_success: int
    amazon_total: int
    agent_counts: dict[str, int] = field(default_factory=dict)
    agent_total: int = 0
    per_repo: dict[str, dict[str, Any]] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    has_metrics: bool = False
    family: str = "Other"
    model: str = ""
    provider: str = ""

    @property
    def pass_at_1(self) -> float | None:
        if self.amazon_total <= 0:
            return None
        return self.amazon_success / self.amazon_total

    @property
    def label(self) -> str:
        ver = f"v{self.version}" if self.version != "?" else self.run_id
        return f"{ver} · {self.family}"

    @property
    def family_color(self) -> str:
        return _FAMILY_COLORS.get(self.family, _FAMILY_COLORS["Other"])


def _short_model(model: str) -> str:
    if not model:
        return ""
    # claude-sonnet-4-5@… → claude-sonnet-4-5; RedHatAI/Devstral-… → Devstral-…
    leaf = model.split("/")[-1]
    return leaf.split("@", 1)[0]


def infer_model_family(
    *, run_id: str, model: str = "", provider: str = "", condition_id: str = ""
) -> str:
    """Classify agent stack for board labels (Claude vs Devstral)."""
    blob = " ".join([run_id, model, provider, condition_id]).lower()
    if "devstral" in blob:
        return "Devstral"
    if "claude" in blob:
        return "Claude"
    return "Other"


def _resolve_run_model_meta(run_dir: Path, metrics: dict[str, Any]) -> tuple[str, str, str]:
    """Return (family, model, provider) from condition / metrics / agent_summary / run id."""
    condition = _load(run_dir / "condition.json")
    agent_summary = _load(run_dir / "agent_summary.json")
    model = (
        str(metrics.get("model") or "")
        or str(condition.get("model") or "")
        or str(agent_summary.get("model") or "")
    )
    provider = (
        str(condition.get("provider") or "")
        or str(agent_summary.get("provider") or "")
    )
    condition_id = str(
        metrics.get("condition_id") or condition.get("condition_id") or ""
    )
    family = infer_model_family(
        run_id=run_dir.name,
        model=model,
        provider=provider,
        condition_id=condition_id,
    )
    return family, model, provider


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _version_from_run_id(run_id: str) -> str:
    m = _VERSION_RE.search(run_id)
    return m.group(1) if m else "?"


def _agent_statuses(run_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    batch = run_dir / "agent_batch.jsonl"
    if batch.is_file():
        for line in batch.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            iid, status = row.get("instance_id"), row.get("status")
            if isinstance(iid, str) and isinstance(status, str):
                out[iid] = status
    for child in sorted(run_dir.iterdir()):
        if not child.is_dir():
            continue
        status = _load(child / "agent" / "result.json").get("status")
        if isinstance(status, str):
            out.setdefault(child.name, status)
    return out


def _enrich_per_repo_from_metrics(
    per_repo: dict[str, dict[str, Any]], metrics: dict[str, Any]
) -> None:
    for row in (metrics.get("eval") or {}).get("per_repo") or []:
        if not isinstance(row, dict):
            continue
        iid = row.get("instance_id")
        if not isinstance(iid, str):
            continue
        slot = per_repo.setdefault(iid, {})
        if "amazon_success" in row:
            val = row.get("amazon_success")
            slot["amazon"] = bool(val) if val is not None else None
        if isinstance(row.get("agent_status"), str):
            slot["agent"] = row["agent_status"]
        for key in (
            "total_tokens",
            "prompt_tokens",
            "completion_tokens",
            "wall_time_s",
            "turns",
            "tool_calls",
            "llm_calls",
        ):
            if key in row:
                slot[key] = row.get(key)


def discover_complete_runs(
    runs_root: Path, *, min_instances: int
) -> list[RunSnapshot]:
    snaps: list[RunSnapshot] = []
    if not runs_root.is_dir():
        return snaps
    for run_dir in sorted(runs_root.iterdir()):
        if not run_dir.is_dir():
            continue
        eval_summary = _load(run_dir / "eval_summary.json")
        if not eval_summary:
            continue
        try:
            amazon_total = int(eval_summary.get("total") or 0)
            amazon_success = int(eval_summary.get("success_count") or 0)
        except (TypeError, ValueError):
            continue
        if amazon_total < min_instances:
            continue

        agent_map = _agent_statuses(run_dir)
        agent_summary = _load(run_dir / "agent_summary.json")
        if agent_summary:
            agent_counts = {
                "passed": int(agent_summary.get("passed") or 0),
                "failed": int(agent_summary.get("failed") or 0),
                "other": int(agent_summary.get("other") or 0),
                "blocked_input": int(agent_summary.get("blocked_input") or 0),
            }
            agent_total = int(
                agent_summary.get("total") or sum(agent_counts.values())
            )
        else:
            c = Counter(agent_map.values())
            agent_counts = dict(c)
            agent_total = sum(c.values())

        amazon_map: dict[str, bool | None] = {}
        for row in eval_summary.get("repos") or []:
            if isinstance(row, dict) and isinstance(row.get("instance_id"), str):
                if "success" in row:
                    s = row["success"]
                    amazon_map[row["instance_id"]] = (
                        bool(s) if s is not None else None
                    )

        per_repo: dict[str, dict[str, Any]] = {
            iid: {"amazon": amazon_map.get(iid), "agent": agent_map.get(iid)}
            for iid in sorted(set(amazon_map) | set(agent_map))
        }

        metrics = _load(run_dir / "metrics.json")
        has_metrics = bool(metrics)
        if has_metrics:
            _enrich_per_repo_from_metrics(per_repo, metrics)
            # Prefer agent_batch from metrics when summary thin
            ab = metrics.get("agent_batch") or {}
            if ab and not agent_summary:
                agent_counts = {
                    "passed": int(ab.get("passed") or 0),
                    "failed": int(ab.get("failed") or 0),
                    "other": int(ab.get("other") or 0),
                    "blocked_input": int(ab.get("blocked_input") or 0),
                }
                agent_total = int(ab.get("total") or sum(agent_counts.values()))

        family, model, provider = _resolve_run_model_meta(run_dir, metrics)
        snaps.append(
            RunSnapshot(
                run_id=run_dir.name,
                path=run_dir,
                version=_version_from_run_id(run_dir.name),
                amazon_success=amazon_success,
                amazon_total=amazon_total,
                agent_counts=agent_counts,
                agent_total=agent_total,
                per_repo=per_repo,
                metrics=metrics,
                has_metrics=has_metrics,
                family=family,
                model=model,
                provider=provider,
            )
        )
    snaps.sort(key=lambda s: s.run_id)
    return snaps


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _fmt_num(n: object, digits: int = 1) -> str:
    try:
        return f"{float(n):,.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _fmt_int(n: object) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "—"


def _fmt_pct(n: object) -> str:
    try:
        return f"{100 * float(n):.1f}%"
    except (TypeError, ValueError):
        return "—"


def _eff(s: RunSnapshot, key: str) -> Any:
    return (s.metrics.get("efficiency") or {}).get(key)


def _cal(s: RunSnapshot, key: str) -> Any:
    return (s.metrics.get("calibration") or {}).get(key)


def _tools(s: RunSnapshot, key: str) -> Any:
    return (s.metrics.get("tools") or {}).get(key)


def efficiency_index(
    *, amazon_success: int, total_tokens: object, wall_time_s: object = None
) -> dict[str, float | None]:
    """Efficiency metrics (higher is better).

    Primary index: Amazon Success count per million tokens (wins/MTok).
    Also reports wins per wall-hour when wall_time_s is available.
    """
    wins_per_mtok: float | None = None
    wins_per_hour: float | None = None
    try:
        tok = float(total_tokens)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        tok = 0.0
    if tok > 0 and amazon_success >= 0:
        wins_per_mtok = round(amazon_success / (tok / 1_000_000.0), 4)
    try:
        wall = float(wall_time_s)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        wall = 0.0
    if wall > 0 and amazon_success >= 0:
        wins_per_hour = round(amazon_success / (wall / 3600.0), 4)
    return {"wins_per_mtok": wins_per_mtok, "wins_per_hour": wins_per_hour}


def _viz_payload(snaps: list[RunSnapshot]) -> dict[str, Any]:
    conditions = []
    for s in snaps:
        eff = s.metrics.get("efficiency") or {}
        cal = s.metrics.get("calibration") or {}
        tools = s.metrics.get("tools") or {}
        ag = s.agent_counts
        # Normalize escalated into failed bucket for stacked chart
        passed = int(ag.get("passed") or 0)
        failed = int(ag.get("failed") or ag.get("escalated") or 0)
        other = int(ag.get("other") or 0)
        blocked = int(ag.get("blocked_input") or 0)
        # If counts came from Counter with escalated key
        if "escalated" in ag and "failed" not in ag:
            failed = int(ag.get("escalated") or 0)
        eff_idx = efficiency_index(
            amazon_success=s.amazon_success,
            total_tokens=eff.get("total_tokens"),
            wall_time_s=eff.get("wall_time_s"),
        )
        conditions.append(
            {
                "label": s.label,
                "run_id": s.run_id,
                "version": s.version,
                "family": s.family,
                "family_color": s.family_color,
                "model": s.model,
                "model_short": _short_model(s.model),
                "provider": s.provider,
                "has_metrics": s.has_metrics,
                "amazon_success": s.amazon_success,
                "amazon_total": s.amazon_total,
                "pass_at_1": s.pass_at_1,
                "agent_passed": passed,
                "agent_failed": failed,
                "agent_other": other + blocked,
                "agent_total": s.agent_total,
                "prompt_tokens": eff.get("prompt_tokens"),
                "completion_tokens": eff.get("completion_tokens"),
                "total_tokens": eff.get("total_tokens"),
                "tokens_per_success": eff.get("tokens_per_success"),
                "efficiency_index": eff_idx["wins_per_mtok"],
                "wins_per_hour": eff_idx["wins_per_hour"],
                "wall_time_s": eff.get("wall_time_s"),
                "mean_wall_time_s": eff.get("mean_wall_time_s"),
                "mean_turns": eff.get("mean_turns"),
                "llm_calls": eff.get("llm_calls"),
                "tool_calls": tools.get("tool_calls"),
                "calibration_f1": cal.get("f1"),
                "calibration_accuracy": cal.get("accuracy"),
                "repos": [
                    {
                        "instance_id": iid,
                        "short": iid.split("__", 1)[-1],
                        "amazon": row.get("amazon"),
                        "agent": row.get("agent"),
                        "total_tokens": row.get("total_tokens"),
                        "wall_time_s": row.get("wall_time_s"),
                        "turns": row.get("turns"),
                    }
                    for iid, row in sorted(s.per_repo.items())
                ],
            }
        )
    repo_ids = sorted({r["instance_id"] for c in conditions for r in c["repos"]})
    return {"conditions": conditions, "repo_ids": repo_ids}


def _am_cell(val: object) -> str:
    if val is True:
        return '<td class="am am-true">T</td>'
    if val is False:
        return '<td class="am am-false">F</td>'
    return '<td class="am am-na">—</td>'


def _ag_cell(val: object) -> str:
    if not val:
        return '<td class="ag ag-na">—</td>'
    s = str(val)
    cls = {
        "passed": "ag-pass",
        "escalated": "ag-esc",
        "unknown": "ag-unk",
        "provider_timeout": "ag-unk",
        "budget_exhausted": "ag-esc",
    }.get(s, "ag-other")
    short = {
        "passed": "P",
        "escalated": "E",
        "unknown": "U",
        "provider_timeout": "TO",
        "budget_exhausted": "BE",
        "blocked_input": "BI",
    }.get(s, s[:2].upper())
    return f'<td class="ag {cls}" title="{_esc(s)}">{_esc(short)}</td>'


def _short_repo(iid: str) -> str:
    return iid.split("__", 1)[1] if "__" in iid else iid


def render_html(snaps: list[RunSnapshot]) -> str:
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not snaps:
        return (
            "<!doctype html><meta charset=utf-8><title>compare-all-runs</title>"
            "<p>No complete runs found (need eval_summary.json).</p>"
        )

    payload = _viz_payload(snaps)
    payload_json = json.dumps(payload, ensure_ascii=False)

    score_rows = []
    for s in snaps:
        fam_cls = f"fam-{s.family.lower()}"
        ei = efficiency_index(
            amazon_success=s.amazon_success,
            total_tokens=_eff(s, "total_tokens"),
            wall_time_s=_eff(s, "wall_time_s"),
        )
        score_rows.append(
            f'<tr data-run-id="{_esc(s.run_id)}" data-family="{_esc(s.family)}">'
            f"<td><strong>{_esc(s.label)}</strong>"
            f'<span class="fam-badge {fam_cls}">{_esc(s.family)}</span>'
            f"{'' if s.has_metrics else ' <span class=\"tag\">no metrics</span>'}"
            f"</td>"
            f'<td class="mono" title="{_esc(s.model)}">{_esc(_short_model(s.model) or "—")}</td>'
            f"<td class=\"mono\">{_esc(s.run_id)}</td>"
            f"<td class=\"num\">{s.amazon_success}/{s.amazon_total}</td>"
            f"<td class=\"num\">{_esc(_fmt_pct(s.pass_at_1))}</td>"
            f'<td class="num" title="Amazon wins per million tokens (↑ better)">'
            f"{_esc(_fmt_num(ei['wins_per_mtok'], 2))}</td>"
            f"<td class=\"num\">{_esc(_fmt_int(_eff(s, 'total_tokens')))}</td>"
            f"<td class=\"num\">{_esc(_fmt_int(_eff(s, 'prompt_tokens')))}</td>"
            f"<td class=\"num\">{_esc(_fmt_int(_eff(s, 'completion_tokens')))}</td>"
            f"<td class=\"num\">{_esc(_fmt_num(_eff(s, 'wall_time_s'), 0))}s</td>"
            f"<td class=\"num\">{_esc(_fmt_num(_eff(s, 'mean_turns'), 1))}</td>"
            f"<td class=\"num\">{_esc(_fmt_int(_tools(s, 'tool_calls')))}</td>"
            f"<td class=\"num\">{_esc(_fmt_num(_cal(s, 'f1'), 3))}</td>"
            f"<td class=\"num\">{s.agent_counts.get('passed', 0)}</td>"
            f"<td class=\"num\">{s.agent_counts.get('failed', s.agent_counts.get('escalated', 0))}</td>"
            f"<td class=\"num\">{s.agent_counts.get('other', 0)}</td>"
            "</tr>"
        )

    latest_ids = list(snaps[-1].per_repo.keys())
    all_ids = sorted({iid for s in snaps for iid in s.per_repo})
    ordered = [i for i in latest_ids if i in all_ids]
    ordered += [i for i in all_ids if i not in ordered]

    head_cells = ["<th>Instance</th>"]
    for s in snaps:
        fam_cls = f"fam-{s.family.lower()}"
        head_cells.append(
            f'<th colspan="2" class="run-head" data-run-id="{_esc(s.run_id)}" '
            f'title="{_esc(s.run_id)} · {_esc(s.model)}">'
            f"{_esc(s.label)}<br>"
            f'<span class="fam-badge {fam_cls}">{_esc(s.family)}</span> '
            f'<span class="sub">{s.amazon_success}/{s.amazon_total}</span></th>'
        )
    sub_heads = ["<th></th>"]
    for s in snaps:
        sub_heads.append(
            f'<th class="tiny" data-run-id="{_esc(s.run_id)}">Am</th>'
            f'<th class="tiny" data-run-id="{_esc(s.run_id)}">Ag</th>'
        )

    body_rows = []
    for iid in ordered:
        cells = [
            f'<td class="repo" title="{_esc(iid)}">{_esc(_short_repo(iid))}</td>'
        ]
        for s in snaps:
            row = s.per_repo.get(iid) or {}
            cells.append(
                _am_cell(row.get("amazon")).replace(
                    "<td ", f'<td data-run-id="{_esc(s.run_id)}" ', 1
                )
            )
            cells.append(
                _ag_cell(row.get("agent")).replace(
                    "<td ", f'<td data-run-id="{_esc(s.run_id)}" ', 1
                )
            )
        bools = [
            (s.per_repo.get(iid) or {}).get("amazon")
            for s in snaps
            if iid in s.per_repo and isinstance((s.per_repo.get(iid) or {}).get("amazon"), bool)
        ]
        flip = len(set(bools)) > 1
        body_rows.append(
            f"<tr{' class=\"flip\"' if flip else ''}>" + "".join(cells) + "</tr>"
        )

    pair_opts = "".join(
        f'<option value="{_esc(s.run_id)}">{_esc(s.label)} '
        f"({s.amazon_success}/{s.amazon_total})</option>"
        for s in snaps
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>compare-all-runs · Migration Bench</title>
  <script src="https://cdn.jsdelivr.net/npm/d3@7"></script>
  <style>
    :root {{
      --bg: #0c1015; --panel: #161d26; --text: #e8eef4; --muted: #8b9aab;
      --line: #2a3542; --ok: #3ecf8e; --bad: #f07178; --warn: #e6b450;
      --blue: #5b9fd4; --ink: #c3ced9;
      /* Amazon Success ≠ agent passed: green vs violet */
      --amazon: #3ecf8e; --agent-pass: #b48cf2; --esc: #e6b450;
      --unk: #9aa7b5; --flip: rgba(230,180,80,.12);
      --devstral: #e09f3e; --claude: #5b9fd4;
      --sans: "IBM Plex Sans", "Segoe UI", sans-serif;
      --mono: "IBM Plex Mono", ui-monospace, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 1.5rem 1.25rem 4rem; font-family: var(--sans);
      background: radial-gradient(1200px 600px at 10% -10%, #1a2a3a 0%, var(--bg) 55%);
      color: var(--text); line-height: 1.45;
    }}
    h1 {{ font-size: 1.7rem; margin: 0 0 .3rem; font-weight: 650; letter-spacing: -.02em; }}
    h2 {{ margin: 0 0 .75rem; font-size: 1.1rem; font-weight: 600; }}
    .muted {{ color: var(--muted); font-size: .9rem; }}
    .mono {{ font-family: var(--mono); font-size: .8rem; }}
    .tag {{
      font-size: .68rem; color: var(--warn); border: 1px solid var(--warn);
      border-radius: 999px; padding: .05rem .4rem; margin-left: .35rem;
      text-transform: uppercase; letter-spacing: .04em;
    }}
    .fam-badge {{
      display: inline-block; font-size: .68rem; font-weight: 650;
      border-radius: 999px; padding: .08rem .45rem; margin-left: .35rem;
      letter-spacing: .02em; border: 1px solid transparent;
      vertical-align: middle;
    }}
    .fam-devstral {{
      color: #1a1206; background: var(--devstral); border-color: #c98420;
    }}
    .fam-claude {{
      color: #061018; background: var(--claude); border-color: #3f7fad;
    }}
    .fam-other {{
      color: var(--ink); background: rgba(255,255,255,.08); border-color: var(--line);
    }}
    .pair-bar {{
      display: flex; flex-wrap: wrap; align-items: flex-end; gap: .65rem .9rem;
      margin: 0 0 1rem; padding: .85rem .95rem;
      background: rgba(0,0,0,.22); border: 1px solid var(--line); border-radius: 10px;
    }}
    .pair-bar .field {{ display: flex; flex-direction: column; gap: .25rem; min-width: 220px; }}
    .pair-bar label {{ font-size: .72rem; color: var(--muted); text-transform: uppercase;
      letter-spacing: .04em; }}
    .pair-bar select, .pair-bar button {{
      background: rgba(0,0,0,.35); color: var(--text); border: 1px solid var(--line);
      border-radius: 8px; padding: .4rem .6rem; font: inherit;
    }}
    .pair-bar button {{
      cursor: pointer; background: rgba(91,159,212,.18); border-color: var(--claude);
    }}
    .pair-bar button.secondary {{ background: rgba(255,255,255,.04); border-color: var(--line); }}
    .pair-bar button:disabled {{ opacity: .45; cursor: not-allowed; }}
    #pair-status {{ font-size: .85rem; color: var(--muted); flex: 1 1 180px; }}
    #pair-status.active {{ color: var(--text); }}
    #pair-flips {{ margin-top: .75rem; }}
    #pair-flips:empty {{ display: none; }}
    tr.hidden-run, th.hidden-run, td.hidden-run {{ display: none; }}
    .eff-matrix {{ width: 100%; border-collapse: collapse; font-size: .84rem; }}
    .eff-matrix th, .eff-matrix td {{
      border: 1px solid var(--line); padding: .45rem .55rem; text-align: center;
    }}
    .eff-matrix th {{
      color: var(--muted); font-weight: 600; font-size: .7rem;
      text-transform: uppercase; letter-spacing: .03em; background: rgba(0,0,0,.2);
    }}
    .eff-matrix td.run {{
      text-align: left; font-weight: 600; white-space: nowrap;
    }}
    .eff-matrix td.cell {{
      font-family: var(--mono); font-variant-numeric: tabular-nums; font-weight: 650;
      color: #0c1015;
    }}
    .eff-matrix td.cell.na {{ color: var(--muted); background: #2a3542; font-weight: 500; }}
    nav.toc {{
      display: flex; flex-wrap: wrap; gap: .5rem; margin: 1rem 0 0;
    }}
    nav.toc a {{
      color: var(--ink); text-decoration: none; font-size: .82rem;
      border: 1px solid var(--line); border-radius: 999px; padding: .25rem .7rem;
      background: rgba(255,255,255,.03);
    }}
    nav.toc a:hover {{ border-color: var(--blue); color: var(--text); }}
    section {{
      background: var(--panel); border: 1px solid var(--line);
      border-radius: 12px; padding: 1.15rem 1.25rem; margin-top: 1.1rem;
    }}
    .grid {{
      display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem;
    }}
    @media (max-width: 960px) {{ .grid {{ grid-template-columns: 1fr; }} }}
    .chart-card {{
      background: rgba(0,0,0,.18); border: 1px solid var(--line);
      border-radius: 10px; padding: .85rem .9rem;
    }}
    .chart-card h3 {{
      margin: 0 0 .2rem; font-size: .92rem; font-weight: 600;
    }}
    .chart {{ width: 100%; min-height: 220px; }}
    .chart-tall {{ min-height: 360px; }}
    .chart-legend {{
      display: flex; flex-wrap: wrap; gap: .55rem .9rem;
      margin-top: .55rem; font-size: .78rem; color: var(--muted);
    }}
    .chart-legend .swatch {{
      display: inline-block; width: .72rem; height: .72rem;
      border-radius: 2px; margin-right: .35rem; vertical-align: -1px;
    }}
    .chart-legend .item {{ white-space: nowrap; }}
    .color-key {{
      display: flex; flex-wrap: wrap; gap: .55rem 1.1rem;
      margin: 0 0 1rem; padding: .7rem .85rem;
      background: rgba(0,0,0,.18); border: 1px solid var(--line);
      border-radius: 10px; font-size: .82rem;
    }}
    .color-key .swatch {{
      display: inline-block; width: .75rem; height: .75rem;
      border-radius: 2px; margin-right: .4rem; vertical-align: -1px;
    }}
    .axis-label {{ fill: var(--muted); font-size: 11px; }}
    .chart-controls {{
      display: flex; flex-wrap: wrap; align-items: center; gap: .55rem .85rem;
      margin: .35rem 0 .55rem; font-size: .82rem; color: var(--muted);
    }}
    .chart-controls label {{ display: inline-flex; align-items: center; gap: .4rem; }}
    .chart-controls select {{
      background: rgba(0,0,0,.35); color: var(--text); border: 1px solid var(--line);
      border-radius: 8px; padding: .28rem .55rem; font: inherit;
    }}
    .point-label {{ fill: var(--ink); font-size: 10px; pointer-events: none; }}
    table {{ width: 100%; border-collapse: collapse; font-size: .88rem; }}
    th, td {{
      border-bottom: 1px solid var(--line); padding: .38rem .45rem;
      text-align: left; vertical-align: middle;
    }}
    th {{
      color: var(--muted); font-weight: 600; font-size: .72rem;
      text-transform: uppercase; letter-spacing: .03em;
    }}
    td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .run-head {{ text-align: center; }}
    .run-head .sub {{
      color: var(--amazon); font-size: .82rem; text-transform: none;
      letter-spacing: 0; font-family: var(--mono);
    }}
    th.tiny {{ text-align: center; width: 2.1rem; }}
    td.am, td.ag {{
      text-align: center; font-family: var(--mono); font-weight: 650; width: 2.1rem;
    }}
    .am-true {{ color: var(--amazon); }} .am-false {{ color: var(--bad); }}
    .am-na, .ag-na {{ color: var(--muted); }}
    .ag-pass {{ color: var(--agent-pass); }} .ag-esc {{ color: var(--esc); }}
    .ag-unk, .ag-other {{ color: var(--unk); }}
    tr.flip {{ background: var(--flip); }}
    td.repo {{ font-family: var(--mono); font-size: .82rem; white-space: nowrap; }}
    .wrap {{ overflow-x: auto; }}
    .legend {{ margin: .75rem 0 0; color: var(--muted); font-size: .84rem; }}
    .kpi-strip {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
      gap: .65rem; margin-top: .85rem;
    }}
    .kpi {{
      background: rgba(0,0,0,.22); border: 1px solid var(--line);
      border-radius: 10px; padding: .65rem .75rem;
    }}
    .kpi .k {{ color: var(--muted); font-size: .72rem; text-transform: uppercase;
      letter-spacing: .04em; }}
    .kpi .v {{ font-size: 1.15rem; font-weight: 650; margin-top: .15rem;
      font-variant-numeric: tabular-nums; }}
    code {{ font-family: var(--mono); font-size: .84em; }}
    .axis text, .legend-svg text {{ fill: var(--muted); font-size: 11px; }}
    .axis path, .axis line {{ stroke: var(--line); }}
  </style>
</head>
<body>
  <h1>All-runs experiment board</h1>
  <p class="muted">Generated {_esc(generated)} · {_esc(len(snaps))} complete run(s) ·
  Amazon = scoreboard gold · agent = harness telemetry ·
  model family badges mark <span class="fam-badge fam-devstral">Devstral</span> vs
  <span class="fam-badge fam-claude">Claude</span> ·
  <code>python3 scripts/compare_all_runs.py</code></p>
  <nav class="toc">
    <a href="#pair">Pair compare</a>
    <a href="#kpis">KPIs</a>
    <a href="#charts">Charts</a>
    <a href="#scoreboard">Scoreboard</a>
    <a href="#matrix">Instance matrix</a>
  </nav>

  <section id="pair">
    <h2>Compare two runs</h2>
    <p class="muted">Pick any two complete runs — charts, scoreboard, and matrix focus on that pair.
    Labels always show the model family (Devstral / Claude).</p>
    <div class="pair-bar">
      <div class="field">
        <label for="pair-a">Run A</label>
        <select id="pair-a" aria-label="Select run A">{pair_opts}</select>
      </div>
      <div class="field">
        <label for="pair-b">Run B</label>
        <select id="pair-b" aria-label="Select run B">{pair_opts}</select>
      </div>
      <button type="button" id="pair-apply">Compare pair</button>
      <button type="button" id="pair-clear" class="secondary">Show all runs</button>
      <div id="pair-status">Showing all runs.</div>
    </div>
    <div id="pair-flips"></div>
  </section>

  <section id="kpis">
    <h2>Latest vs best Amazon (among visible runs)</h2>
    <div class="kpi-strip" id="kpi-strip"></div>
  </section>

  <section id="charts">
    <h2>Charts</h2>
    <div class="color-key" id="global-color-key" aria-label="Color key">
      <span><span class="swatch" style="background:var(--devstral)"></span>Devstral run</span>
      <span><span class="swatch" style="background:var(--claude)"></span>Claude run</span>
      <span><span class="swatch" style="background:var(--amazon)"></span>Amazon Success (True)</span>
      <span><span class="swatch" style="background:var(--bad)"></span>Amazon Fail (False)</span>
      <span><span class="swatch" style="background:var(--agent-pass)"></span>Agent passed</span>
      <span><span class="swatch" style="background:var(--esc)"></span>Agent escalated / failed</span>
      <span><span class="swatch" style="background:var(--blue)"></span>Prompt tokens / turns / tools</span>
      <span><span class="swatch" style="background:var(--ink)"></span>Completion tokens / tokens-per-success</span>
      <span><span class="swatch" style="background:var(--warn)"></span>Wall time</span>
      <span><span class="swatch" style="background:#2a3542;border:1px solid var(--line)"></span>Missing / N/A</span>
    </div>
    <div class="grid">
      <div class="chart-card">
        <h3>Amazon pass@1</h3>
        <p class="muted">Official maximal Success rate by version.</p>
        <div id="chart-pass" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Agent outcomes</h3>
        <p class="muted">Passed / failed(escalated) / other — harness labels.</p>
        <div id="chart-agent" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Token spend</h3>
        <p class="muted">Prompt vs completion tokens (needs metrics.json).</p>
        <div id="chart-tokens" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Wall time</h3>
        <p class="muted">Total agent wall seconds per condition.</p>
        <div id="chart-wall" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Mean turns</h3>
        <p class="muted">Average turns per instance.</p>
        <div id="chart-turns" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Tokens per Amazon success</h3>
        <p class="muted">Line over versions (↓ better). Needs metrics.json.</p>
        <div id="chart-tps" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Calibration F1</h3>
        <p class="muted">Agent passed vs Amazon Success (prediction quality).</p>
        <div id="chart-f1" class="chart"></div>
      </div>
      <div class="chart-card">
        <h3>Tool calls</h3>
        <p class="muted">Total tool invocations per condition.</p>
        <div id="chart-tools" class="chart"></div>
      </div>
    </div>
    <div class="chart-card" style="margin-top:1rem">
      <h3>Efficiency matrix</h3>
      <p class="muted">Per-run heatmap · green = better on that metric · tokens/win is inverted (↓ better).
      Needs metrics.json for token/wall cells.</p>
      <div id="chart-eff" class="chart chart-tall"></div>
    </div>
    <div class="chart-card" style="margin-top:1rem">
      <h3>Amazon streak board</h3>
      <p class="muted">Per-repo Amazon Success across versions.</p>
      <div id="chart-streak" class="chart chart-tall"></div>
    </div>
    <div class="chart-card" style="margin-top:1rem">
      <h3>Effort scatter (tokens × wall time)</h3>
      <p class="muted">One point per repo; color = Amazon success. Filter by version to reduce clutter.</p>
      <div class="chart-controls">
        <label>Version
          <select id="scatter-version" aria-label="Filter scatter by version"></select>
        </label>
        <label><input type="checkbox" id="scatter-labels" checked/> Show repo names</label>
      </div>
      <div id="chart-scatter" class="chart chart-tall"></div>
    </div>
  </section>

  <section id="scoreboard">
    <h2>Scoreboard</h2>
    <div class="wrap">
      <table>
        <thead>
          <tr>
            <th>Version · family</th><th>Model</th><th>Run id</th>
            <th>Amazon</th><th>pass@1</th><th>Eff (wins/MTok)</th>
            <th>Total tok</th><th>Prompt</th><th>Completion</th>
            <th>Wall</th><th>Mean turns</th><th>Tools</th><th>Cal F1</th>
            <th>Ag P</th><th>Ag fail</th><th>Ag other</th>
          </tr>
        </thead>
        <tbody>{"".join(score_rows)}</tbody>
      </table>
    </div>
  </section>

  <section id="matrix">
    <h2>Per-instance matrix</h2>
    <div class="wrap">
      <table>
        <thead>
          <tr>{"".join(head_cells)}</tr>
          <tr>{"".join(sub_heads)}</tr>
        </thead>
        <tbody>{"".join(body_rows)}</tbody>
      </table>
    </div>
    <p class="legend">
      <span style="color:var(--amazon)">■ Amazon T</span> ·
      <span style="color:var(--bad)">■ Amazon F</span> ·
      <span style="color:var(--agent-pass)">■ Agent P</span> ·
      <span style="color:var(--esc)">■ Agent E</span> ·
      U/TO · Highlighted rows = Amazon flipped across runs.
    </p>
  </section>

  <script id="payload" type="application/json">{payload_json}</script>
  <script>
  const data = JSON.parse(document.getElementById("payload").textContent);
  const colors = {{
    amazon: "#3ecf8e", agentPass: "#b48cf2", bad: "#f07178",
    blue: "#5b9fd4", ink: "#c3ced9", warn: "#e6b450", muted: "#8b9aab",
    devstral: "#e09f3e", claude: "#5b9fd4"
  }};
  const allConds = data.conditions || [];
  let activeConds = allConds.slice();
  let drawScatterFn = null;

  function familyColor(c) {{
    return c.family_color || (c.family === "Claude" ? colors.claude
      : c.family === "Devstral" ? colors.devstral : colors.muted);
  }}
  function size(sel, h) {{
    const node = document.querySelector(sel);
    const w = Math.max(280, node.clientWidth || 320);
    return {{ node, w, h }};
  }}
  function clear(sel) {{
    const node = document.querySelector(sel);
    d3.select(node).selectAll("*").remove();
    const next = node && node.nextElementSibling;
    if (next && next.classList && next.classList.contains("chart-legend")) next.remove();
  }}
  function legend(sel, items) {{
    const node = document.querySelector(sel);
    if (!node) return;
    const old = node.nextElementSibling;
    if (old && old.classList && old.classList.contains("chart-legend")) old.remove();
    const wrap = document.createElement("div");
    wrap.className = "chart-legend";
    wrap.setAttribute("role", "list");
    items.forEach(it => {{
      const span = document.createElement("span");
      span.className = "item";
      span.setAttribute("role", "listitem");
      const sw = document.createElement("span");
      sw.className = "swatch";
      sw.style.background = it.color;
      if (it.border) sw.style.border = it.border;
      span.appendChild(sw);
      span.appendChild(document.createTextNode(it.label));
      wrap.appendChild(span);
    }});
    node.insertAdjacentElement("afterend", wrap);
  }}

  function barChart(sel, values, {{
    format = d => d, color = colors.blue, height = 220,
    yLabel = "", legendItems = null
  }} = {{}}) {{
    clear(sel);
    const box = size(sel, height);
    const margin = {{ top: 12, right: 12, bottom: 48, left: yLabel ? 56 : 48 }};
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const svg = d3.select(box.node).append("svg").attr("width", box.w).attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${{margin.left}},${{margin.top}})`);
    const rows = values.filter(d => d.v != null && !Number.isNaN(+d.v));
    if (!rows.length) {{
      d3.select(box.node).append("p").attr("class", "muted").text("No metrics for these runs.");
      return;
    }}
    const x = d3.scaleBand().domain(rows.map(d => d.label)).range([0, innerW]).padding(0.28);
    const ymax = d3.max(rows, d => +d.v) || 1;
    const y = d3.scaleLinear().domain([0, ymax * 1.12]).range([innerH, 0]);
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${{innerH}})`)
      .call(d3.axisBottom(x)).selectAll("text")
      .attr("transform", "rotate(-18)").style("text-anchor", "end");
    g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(4).tickFormat(format));
    if (yLabel) {{
      g.append("text").attr("class", "axis-label")
        .attr("transform", `rotate(-90)`)
        .attr("x", -innerH / 2).attr("y", -margin.left + 14)
        .attr("text-anchor", "middle").text(yLabel);
    }}
    g.selectAll("rect").data(rows).join("rect")
      .attr("x", d => x(d.label)).attr("y", d => y(+d.v))
      .attr("width", x.bandwidth()).attr("height", d => innerH - y(+d.v))
      .attr("rx", 4).attr("fill", d => d.color || color);
    if (legendItems) legend(sel, legendItems);
    else legend(sel, [{{ color, label: yLabel || "Value" }}]);
  }}

  function lineChart(sel, values, {{
    format = d => d, color = colors.ink, height = 220,
    yLabel = "", legendItems = null
  }} = {{}}) {{
    clear(sel);
    const box = size(sel, height);
    const margin = {{ top: 12, right: 16, bottom: 48, left: yLabel ? 56 : 48 }};
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const svg = d3.select(box.node).append("svg").attr("width", box.w).attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${{margin.left}},${{margin.top}})`);
    const rows = values.filter(d => d.v != null && !Number.isNaN(+d.v));
    if (!rows.length) {{
      d3.select(box.node).append("p").attr("class", "muted").text("No metrics for these runs.");
      return;
    }}
    const x = d3.scalePoint().domain(rows.map(d => d.label)).range([0, innerW]).padding(0.35);
    const ymax = d3.max(rows, d => +d.v) || 1;
    const y = d3.scaleLinear().domain([0, ymax * 1.12]).range([innerH, 0]);
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${{innerH}})`)
      .call(d3.axisBottom(x)).selectAll("text")
      .attr("transform", "rotate(-18)").style("text-anchor", "end");
    g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(4).tickFormat(format));
    if (yLabel) {{
      g.append("text").attr("class", "axis-label")
        .attr("transform", "rotate(-90)")
        .attr("x", -innerH / 2).attr("y", -margin.left + 14)
        .attr("text-anchor", "middle").text(yLabel);
    }}
    const line = d3.line()
      .x(d => x(d.label))
      .y(d => y(+d.v))
      .curve(d3.curveMonotoneX);
    g.append("path").datum(rows)
      .attr("fill", "none").attr("stroke", color).attr("stroke-width", 2.2)
      .attr("d", line);
    g.selectAll("circle").data(rows).join("circle")
      .attr("cx", d => x(d.label)).attr("cy", d => y(+d.v)).attr("r", 5)
      .attr("fill", d => d.color || color)
      .attr("stroke", "#0c1015").attr("stroke-width", 1.2)
      .append("title")
      .text(d => `${{d.label}}\\n${{yLabel || "value"}}=${{format(+d.v)}}`);
    if (legendItems) legend(sel, legendItems);
    else legend(sel, [{{ color, label: yLabel || "Value" }}]);
  }}

  function drawEffMatrix(conds) {{
    clear("#chart-eff");
    const host = document.querySelector("#chart-eff");
    if (!host) return;
    if (!conds.length) {{
      host.innerHTML = '<p class="muted">No runs.</p>';
      return;
    }}
    const cols = [
      {{
        key: "amazon", label: "Amazon", higherBetter: true,
        get: c => (c.amazon_total > 0 ? c.amazon_success / c.amazon_total : null),
        fmt: (_v, c) => `${{c.amazon_success}}/${{c.amazon_total}}`,
      }},
      {{
        key: "pass", label: "pass@1", higherBetter: true,
        get: c => c.pass_at_1,
        fmt: (v) => v == null ? "—" : d3.format(".0%")(v),
      }},
      {{
        key: "eff", label: "wins/MTok ↑", higherBetter: true,
        get: c => c.efficiency_index,
        fmt: (v) => v == null ? "—" : d3.format(".2f")(v),
      }},
      {{
        key: "wph", label: "wins/hour ↑", higherBetter: true,
        get: c => c.wins_per_hour,
        fmt: (v) => v == null ? "—" : d3.format(".1f")(v),
      }},
      {{
        key: "tps", label: "tokens/win ↓", higherBetter: false,
        get: c => c.tokens_per_success,
        fmt: (v) => v == null ? "—" : d3.format("~s")(v),
      }},
    ];
    const colorFor = (col, values, v) => {{
      if (v == null || Number.isNaN(+v)) return null;
      const nums = values.filter(x => x != null && !Number.isNaN(+x)).map(Number);
      if (nums.length < 2) return colors.amazon;
      const lo = d3.min(nums), hi = d3.max(nums);
      if (hi === lo) return colors.amazon;
      let t = (Number(v) - lo) / (hi - lo);
      if (!col.higherBetter) t = 1 - t;
      return d3.interpolateRgb("#5a3a3a", colors.amazon)(t);
    }};
    const table = document.createElement("table");
    table.className = "eff-matrix";
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    hr.innerHTML = "<th>Run</th>" + cols.map(c => `<th>${{c.label}}</th>`).join("");
    thead.appendChild(hr);
    table.appendChild(thead);
    const tbody = document.createElement("tbody");
    const colValues = Object.fromEntries(cols.map(col => [col.key, conds.map(c => col.get(c))]));
    conds.forEach(c => {{
      const tr = document.createElement("tr");
      const runTd = document.createElement("td");
      runTd.className = "run";
      const fam = (c.family || "Other");
      runTd.innerHTML = `${{c.label}} <span class="fam-badge fam-${{fam.toLowerCase()}}">${{fam}}</span>`;
      tr.appendChild(runTd);
      cols.forEach(col => {{
        const td = document.createElement("td");
        const raw = col.get(c);
        td.className = "cell" + (raw == null ? " na" : "");
        td.textContent = col.fmt(raw, c);
        const bg = colorFor(col, colValues[col.key], raw);
        if (bg) td.style.background = bg;
        td.title = `${{c.label}} · ${{col.label}} = ${{td.textContent}}`;
        tr.appendChild(td);
      }});
      tbody.appendChild(tr);
    }});
    table.appendChild(tbody);
    host.appendChild(table);
    legend("#chart-eff", [
      {{ color: colors.amazon, label: "Best on column (among visible)" }},
      {{ color: "#5a3a3a", label: "Worst on column" }},
      {{ color: "#2a3542", label: "No metrics", border: "1px solid #2a3542" }},
    ]);
  }}

  function renderKpis(conds) {{
    const root = d3.select("#kpi-strip");
    root.selectAll("*").remove();
    const withAm = conds.filter(c => c.pass_at_1 != null);
    const latest = withAm[withAm.length - 1];
    const best = withAm.length
      ? withAm.reduce((a, b) => (+a.pass_at_1 >= +b.pass_at_1 ? a : b), withAm[0])
      : null;
    const withTok = conds.filter(c => c.total_tokens != null);
    const latestTok = withTok[withTok.length - 1];
    const famCounts = {{ Devstral: 0, Claude: 0, Other: 0 }};
    conds.forEach(c => {{ famCounts[c.family] = (famCounts[c.family] || 0) + 1; }});
    const withEff = conds.filter(c => c.efficiency_index != null);
    const bestEff = withEff.length
      ? withEff.reduce((a, b) => (+a.efficiency_index >= +b.efficiency_index ? a : b), withEff[0])
      : null;
    const items = [
      {{ k: "Visible Amazon (latest)", v: latest ? `${{latest.amazon_success}}/${{latest.amazon_total}} · ${{latest.family}}` : "—" }},
      {{ k: "Best Amazon (visible)", v: best ? `${{best.label}} ${{best.amazon_success}}/${{best.amazon_total}}` : "—" }},
      {{ k: "Best efficiency", v: bestEff ? `${{bestEff.label}} ${{(+bestEff.efficiency_index).toFixed(2)}} wins/MTok` : "—" }},
      {{ k: "Latest tokens", v: latestTok ? d3.format(",")(latestTok.total_tokens) : "—" }},
      {{ k: "Latest wall", v: latestTok && latestTok.wall_time_s != null ? `${{Math.round(latestTok.wall_time_s)}}s` : "—" }},
      {{ k: "Visible runs", v: String(conds.length) }},
      {{ k: "Devstral / Claude", v: `${{famCounts.Devstral || 0}} / ${{famCounts.Claude || 0}}` }},
    ];
    items.forEach(it => {{
      const d = root.append("div").attr("class", "kpi");
      d.append("div").attr("class", "k").text(it.k);
      d.append("div").attr("class", "v").text(it.v);
    }});
  }}

  function drawAgentChart(conds) {{
    clear("#chart-agent");
    const box = size("#chart-agent", 220);
    const margin = {{ top: 12, right: 12, bottom: 48, left: 48 }};
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const rows = conds.map(c => ({{
      label: c.label,
      passed: +c.agent_passed || 0,
      failed: +c.agent_failed || 0,
      other: +c.agent_other || 0,
    }}));
    const keys = ["passed", "failed", "other"];
    const stack = d3.stack().keys(keys)(rows);
    const svg = d3.select(box.node).append("svg").attr("width", box.w).attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${{margin.left}},${{margin.top}})`);
    const x = d3.scaleBand().domain(rows.map(d => d.label)).range([0, innerW]).padding(0.28);
    const ymax = d3.max(rows, d => d.passed + d.failed + d.other) || 1;
    const y = d3.scaleLinear().domain([0, ymax * 1.08]).range([innerH, 0]);
    const col = d3.scaleOrdinal().domain(keys).range([colors.agentPass, colors.warn, colors.muted]);
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${{innerH}})`).call(d3.axisBottom(x))
      .selectAll("text").attr("transform", "rotate(-18)").style("text-anchor", "end");
    g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(4));
    g.append("text").attr("class", "axis-label")
      .attr("transform", "rotate(-90)")
      .attr("x", -innerH / 2).attr("y", -34)
      .attr("text-anchor", "middle").text("instances");
    g.selectAll("g.layer").data(stack).join("g").attr("fill", d => col(d.key))
      .selectAll("rect").data(d => d).join("rect")
      .attr("x", d => x(d.data.label)).attr("y", d => y(d[1]))
      .attr("height", d => Math.max(0, y(d[0]) - y(d[1])))
      .attr("width", x.bandwidth()).attr("rx", 2);
    legend("#chart-agent", [
      {{ color: colors.agentPass, label: "Agent passed" }},
      {{ color: colors.warn, label: "Agent failed / escalated" }},
      {{ color: colors.muted, label: "Other (timeout, blocked, …)" }},
    ]);
  }}

  function drawTokensChart(conds) {{
    clear("#chart-tokens");
    const box = size("#chart-tokens", 220);
    const margin = {{ top: 12, right: 12, bottom: 48, left: 56 }};
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const rows = conds.filter(c => c.prompt_tokens != null || c.completion_tokens != null);
    if (!rows.length) {{
      d3.select(box.node).append("p").attr("class", "muted").text("No token metrics.");
      return;
    }}
    const keys = ["prompt_tokens", "completion_tokens"];
    const svg = d3.select(box.node).append("svg").attr("width", box.w).attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${{margin.left}},${{margin.top}})`);
    const x0 = d3.scaleBand().domain(rows.map(d => d.label)).range([0, innerW]).padding(0.25);
    const x1 = d3.scaleBand().domain(keys).range([0, x0.bandwidth()]).padding(0.12);
    const ymax = d3.max(rows, d => Math.max(+d.prompt_tokens || 0, +d.completion_tokens || 0)) || 1;
    const y = d3.scaleLinear().domain([0, ymax * 1.1]).range([innerH, 0]);
    const col = d3.scaleOrdinal().domain(keys).range([colors.blue, colors.ink]);
    g.append("g").attr("class", "axis").attr("transform", `translate(0,${{innerH}})`).call(d3.axisBottom(x0))
      .selectAll("text").attr("transform", "rotate(-18)").style("text-anchor", "end");
    g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(4).tickFormat(d3.format("~s")));
    g.append("text").attr("class", "axis-label")
      .attr("transform", "rotate(-90)")
      .attr("x", -innerH / 2).attr("y", -42)
      .attr("text-anchor", "middle").text("tokens");
    const groups = g.selectAll("g.grp").data(rows).join("g")
      .attr("transform", d => `translate(${{x0(d.label)}},0)`);
    groups.selectAll("rect").data(d => keys.map(k => ({{ key: k, v: +d[k] || 0 }}))).join("rect")
      .attr("x", d => x1(d.key)).attr("y", d => y(d.v))
      .attr("width", x1.bandwidth()).attr("height", d => innerH - y(d.v))
      .attr("rx", 3).attr("fill", d => col(d.key));
    legend("#chart-tokens", [
      {{ color: colors.blue, label: "Prompt tokens" }},
      {{ color: colors.ink, label: "Completion tokens" }},
    ]);
  }}

  function drawStreak(conds) {{
    clear("#chart-streak");
    const repoIds = data.repo_ids || [];
    const box = size("#chart-streak", Math.max(280, 40 + repoIds.length * 18));
    if (!repoIds.length) {{
      d3.select(box.node).append("p").attr("class", "muted").text("No per-repo rows.");
      return;
    }}
    const margin = {{ top: 40, right: 12, bottom: 12, left: 140 }};
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const svg = d3.select(box.node).append("svg").attr("width", box.w).attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${{margin.left}},${{margin.top}})`);
    const x = d3.scaleBand().domain(conds.map(c => c.label)).range([0, innerW]).padding(0.18);
    const y = d3.scaleBand().domain(repoIds.map(id => id.split("__").slice(-1)[0])).range([0, innerH]).padding(0.2);
    const short = id => id.split("__").slice(-1)[0];
    g.append("g").attr("class", "axis").call(d3.axisTop(x))
      .selectAll("text").attr("transform", "rotate(-18)").style("text-anchor", "start");
    g.append("g").attr("class", "axis").call(d3.axisLeft(y));
    const cells = [];
    conds.forEach(c => {{
      const by = Object.fromEntries((c.repos || []).map(r => [r.instance_id, r]));
      repoIds.forEach(id => {{
        const r = by[id];
        cells.push({{ label: c.label, repo: short(id), amazon: r ? r.amazon : null }});
      }});
    }});
    g.selectAll("rect").data(cells).join("rect")
      .attr("x", d => x(d.label)).attr("y", d => y(d.repo))
      .attr("width", x.bandwidth()).attr("height", y.bandwidth()).attr("rx", 3)
      .attr("fill", d => d.amazon === true ? colors.amazon : d.amazon === false ? colors.bad : "#2a3542")
      .attr("opacity", d => d.amazon == null ? 0.45 : 0.9);
    legend("#chart-streak", [
      {{ color: colors.amazon, label: "Amazon Success = True" }},
      {{ color: colors.bad, label: "Amazon Success = False" }},
      {{ color: "#2a3542", label: "Missing / not in run", border: "1px solid #2a3542" }},
    ]);
  }}

  function setupScatter(conds) {{
    const allPoints = [];
    conds.forEach(c => {{
      (c.repos || []).forEach(r => {{
        if (r.total_tokens != null && r.wall_time_s != null) {{
          allPoints.push({{
            label: c.label, family: c.family, repo: r.short, tokens: +r.total_tokens,
            wall: +r.wall_time_s, amazon: r.amazon
          }});
        }}
      }});
    }});
    const sel = document.getElementById("scatter-version");
    const labelToggle = document.getElementById("scatter-labels");
    if (sel) {{
      const prev = sel.value;
      const opts = ["__all__", ...conds.map(c => c.label)];
      sel.innerHTML = "";
      opts.forEach(v => {{
        const o = document.createElement("option");
        o.value = v;
        o.textContent = v === "__all__" ? "All visible runs" : v;
        sel.appendChild(o);
      }});
      sel.value = opts.includes(prev) ? prev : (conds.length === 1 ? conds[0].label : "__all__");
      if (conds.length === 2) sel.value = "__all__";
    }}

    function drawScatter() {{
      clear("#chart-scatter");
      const box = size("#chart-scatter", 380);
      const version = sel ? sel.value : "__all__";
      const showLabels = !labelToggle || labelToggle.checked;
      const points = version === "__all__"
        ? allPoints
        : allPoints.filter(p => p.label === version);
      if (!allPoints.length) {{
        d3.select(box.node).append("p").attr("class", "muted")
          .text("No per-repo token/time rows (collect metrics.json).");
        return;
      }}
      if (!points.length) {{
        d3.select(box.node).append("p").attr("class", "muted")
          .text("No points for this version filter.");
        return;
      }}
      const margin = {{ top: 16, right: showLabels ? 110 : 20, bottom: 48, left: 56 }};
      const innerW = box.w - margin.left - margin.right;
      const innerH = box.h - margin.top - margin.bottom;
      const svg = d3.select(box.node).append("svg").attr("width", box.w).attr("height", box.h);
      const g = svg.append("g").attr("transform", `translate(${{margin.left}},${{margin.top}})`);
      const x = d3.scaleLinear().domain([0, d3.max(points, d => d.tokens) * 1.05]).range([0, innerW]);
      const y = d3.scaleLinear().domain([0, d3.max(points, d => d.wall) * 1.05]).range([innerH, 0]);
      g.append("g").attr("class", "axis").attr("transform", `translate(0,${{innerH}})`)
        .call(d3.axisBottom(x).ticks(5).tickFormat(d3.format("~s")));
      g.append("g").attr("class", "axis").call(d3.axisLeft(y).ticks(5).tickFormat(d => d + "s"));
      g.append("text").attr("class", "axis-label")
        .attr("x", innerW / 2).attr("y", innerH + 36)
        .attr("text-anchor", "middle").text("total tokens (per repo)");
      g.append("text").attr("class", "axis-label")
        .attr("transform", "rotate(-90)")
        .attr("x", -innerH / 2).attr("y", -42)
        .attr("text-anchor", "middle").text("wall time (s)");
      const dots = g.selectAll("g.pt").data(points).join("g").attr("class", "pt")
        .attr("transform", d => `translate(${{x(d.tokens)}},${{y(d.wall)}})`);
      dots.append("circle").attr("r", 4.5)
        .attr("fill", d => d.amazon === true ? colors.amazon : d.amazon === false ? colors.bad : colors.muted)
        .attr("stroke", d => d.family === "Claude" ? colors.claude : d.family === "Devstral" ? colors.devstral : "transparent")
        .attr("stroke-width", 1.5)
        .attr("opacity", 0.9)
        .append("title")
        .text(d => `${{d.label}} · ${{d.family}} · ${{d.repo}}\\ntokens=${{d.tokens}} wall=${{d.wall.toFixed(1)}}s amazon=${{d.amazon}}`);
      if (showLabels) {{
        dots.append("text").attr("class", "point-label")
          .attr("x", 7).attr("y", 3)
          .text(d => version === "__all__" ? `${{d.label}}:${{d.repo}}` : d.repo);
      }}
      legend("#chart-scatter", [
        {{ color: colors.devstral, label: "Ring = Devstral run" }},
        {{ color: colors.claude, label: "Ring = Claude run" }},
        {{ color: colors.amazon, label: "Amazon Success = True" }},
        {{ color: colors.bad, label: "Amazon Success = False" }},
      ]);
    }}
    drawScatterFn = drawScatter;
    if (sel && !sel._bound) {{
      sel.addEventListener("change", () => drawScatterFn && drawScatterFn());
      sel._bound = true;
    }}
    if (labelToggle && !labelToggle._bound) {{
      labelToggle.addEventListener("change", () => drawScatterFn && drawScatterFn());
      labelToggle._bound = true;
    }}
    drawScatter();
  }}

  function drawBoard(conds) {{
    activeConds = conds;
    renderKpis(conds);
    barChart("#chart-pass", conds.map(c => ({{
      label: c.label, v: c.pass_at_1, color: familyColor(c)
    }})), {{
      format: d3.format(".0%"), yLabel: "pass@1",
      legendItems: [
        {{ color: colors.devstral, label: "Devstral Amazon pass@1" }},
        {{ color: colors.claude, label: "Claude Amazon pass@1" }},
        {{ color: colors.amazon, label: "Amazon Success = True (elsewhere)" }},
      ]
    }});
    drawEffMatrix(conds);
    drawAgentChart(conds);
    drawTokensChart(conds);
    barChart("#chart-wall", conds.map(c => ({{ label: c.label, v: c.wall_time_s, color: familyColor(c) }})), {{
      format: d => d3.format("~s")(d) + "s", color: colors.warn, yLabel: "seconds",
      legendItems: [
        {{ color: colors.devstral, label: "Devstral wall" }},
        {{ color: colors.claude, label: "Claude wall" }},
      ]
    }});
    barChart("#chart-turns", conds.map(c => ({{ label: c.label, v: c.mean_turns, color: familyColor(c) }})), {{
      format: d3.format(".1f"), color: colors.blue, yLabel: "turns",
      legendItems: [
        {{ color: colors.devstral, label: "Devstral mean turns" }},
        {{ color: colors.claude, label: "Claude mean turns" }},
      ]
    }});
    lineChart("#chart-tps", conds.map(c => ({{
      label: c.label, v: c.tokens_per_success, color: familyColor(c)
    }})), {{
      format: d3.format("~s"), color: colors.ink, yLabel: "tokens / win",
      legendItems: [
        {{ color: colors.ink, label: "Tokens per Amazon Success (line, ↓ better)" }},
        {{ color: colors.devstral, label: "Devstral point" }},
        {{ color: colors.claude, label: "Claude point" }},
      ]
    }});
    barChart("#chart-f1", conds.map(c => ({{ label: c.label, v: c.calibration_f1, color: familyColor(c) }})), {{
      format: d3.format(".2f"), color: colors.agentPass, yLabel: "F1",
      legendItems: [
        {{ color: colors.devstral, label: "Devstral calibration F1" }},
        {{ color: colors.claude, label: "Claude calibration F1" }},
      ]
    }});
    barChart("#chart-tools", conds.map(c => ({{ label: c.label, v: c.tool_calls, color: familyColor(c) }})), {{
      format: d3.format("~s"), color: colors.blue, yLabel: "calls",
      legendItems: [
        {{ color: colors.devstral, label: "Devstral tool calls" }},
        {{ color: colors.claude, label: "Claude tool calls" }},
      ]
    }});
    drawStreak(conds);
    setupScatter(conds);
  }}

  function setTableFocus(runIds) {{
    const allow = runIds ? new Set(runIds) : null;
    document.querySelectorAll("[data-run-id]").forEach(el => {{
      const id = el.getAttribute("data-run-id");
      el.classList.toggle("hidden-run", !!(allow && !allow.has(id)));
    }});
  }}

  function renderPairFlips(a, b) {{
    const host = document.getElementById("pair-flips");
    if (!host || !a || !b) {{ if (host) host.innerHTML = ""; return; }}
    const byA = Object.fromEntries((a.repos || []).map(r => [r.instance_id, r]));
    const byB = Object.fromEntries((b.repos || []).map(r => [r.instance_id, r]));
    const ids = [...new Set([...Object.keys(byA), ...Object.keys(byB)])].sort();
    const flips = ids.filter(id => {{
      const aa = byA[id] && byA[id].amazon;
      const bb = byB[id] && byB[id].amazon;
      return typeof aa === "boolean" && typeof bb === "boolean" && aa !== bb;
    }});
    const da = (a.pass_at_1 != null && b.pass_at_1 != null)
      ? ((a.pass_at_1 - b.pass_at_1) * 100).toFixed(1)
      : "—";
    let html = `<p class="muted"><strong>${{a.label}}</strong> vs <strong>${{b.label}}</strong> · `
      + `Amazon ${{a.amazon_success}}/${{a.amazon_total}} vs ${{b.amazon_success}}/${{b.amazon_total}} `
      + `(Δ pass@1 A−B = ${{da}} pp) · ${{flips.length}} Amazon flip(s)</p>`;
    if (flips.length) {{
      html += `<div class="wrap"><table><thead><tr><th>Instance</th>`
        + `<th>${{a.family}} ${{a.version}}</th><th>${{b.family}} ${{b.version}}</th></tr></thead><tbody>`;
      flips.forEach(id => {{
        const short = id.split("__").slice(-1)[0];
        const aa = byA[id].amazon ? "T" : "F";
        const bb = byB[id].amazon ? "T" : "F";
        html += `<tr class="flip"><td class="repo">${{short}}</td>`
          + `<td class="am ${{aa === "T" ? "am-true" : "am-false"}}">${{aa}}</td>`
          + `<td class="am ${{bb === "T" ? "am-true" : "am-false"}}">${{bb}}</td></tr>`;
      }});
      html += "</tbody></table></div>";
    }}
    host.innerHTML = html;
  }}

  function applyPair() {{
    const aId = document.getElementById("pair-a").value;
    const bId = document.getElementById("pair-b").value;
    const status = document.getElementById("pair-status");
    if (!aId || !bId || aId === bId) {{
      status.textContent = "Pick two different runs.";
      status.classList.remove("active");
      return;
    }}
    const a = allConds.find(c => c.run_id === aId);
    const b = allConds.find(c => c.run_id === bId);
    if (!a || !b) return;
    drawBoard([a, b]);
    setTableFocus([aId, bId]);
    renderPairFlips(a, b);
    status.classList.add("active");
    status.innerHTML = `Pair focus: <span class="fam-badge fam-${{a.family.toLowerCase()}}">${{a.family}}</span> `
      + `${{a.label}} vs <span class="fam-badge fam-${{b.family.toLowerCase()}}">${{b.family}}</span> ${{b.label}}`;
  }}

  function clearPair() {{
    drawBoard(allConds);
    setTableFocus(null);
    renderPairFlips(null, null);
    const status = document.getElementById("pair-status");
    status.classList.remove("active");
    status.textContent = "Showing all runs.";
  }}

  // Default pair dropdowns: latest Devstral vs Claude when both exist
  (() => {{
    const aSel = document.getElementById("pair-a");
    const bSel = document.getElementById("pair-b");
    const claude = [...allConds].reverse().find(c => c.family === "Claude");
    const devstral = [...allConds].reverse().find(c => c.family === "Devstral");
    if (aSel && bSel && claude && devstral) {{
      aSel.value = devstral.run_id;
      bSel.value = claude.run_id;
    }} else if (aSel && bSel && allConds.length >= 2) {{
      aSel.value = allConds[allConds.length - 2].run_id;
      bSel.value = allConds[allConds.length - 1].run_id;
    }}
    document.getElementById("pair-apply").addEventListener("click", applyPair);
    document.getElementById("pair-clear").addEventListener("click", clearPair);
  }})();

  drawBoard(allConds);
  </script>
</body>
</html>
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-root", type=Path, default=ROOT / "runs")
    parser.add_argument("--out", type=Path, default=ROOT / "compare-all-runs.html")
    parser.add_argument(
        "--min-instances",
        type=int,
        default=15,
        help="Skip complete runs with amazon_total below this (default: 15).",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    snaps = discover_complete_runs(args.runs_root, min_instances=args.min_instances)
    out = args.out if args.out.is_absolute() else ROOT / args.out
    out.write_text(render_html(snaps), encoding="utf-8")
    print(f"wrote {out} ({len(snaps)} complete run(s))")
    for s in snaps:
        p1 = _fmt_pct(s.pass_at_1)
        tok = _fmt_int(_eff(s, "total_tokens"))
        wall = _fmt_num(_eff(s, "wall_time_s"), 0)
        print(
            f"  {s.label:8}  Amazon {s.amazon_success}/{s.amazon_total} ({p1})"
            f"  tok={tok}  wall={wall}s  metrics={'Y' if s.has_metrics else 'N'}"
            f"  {s.run_id}"
        )


if __name__ == "__main__":
    main()
