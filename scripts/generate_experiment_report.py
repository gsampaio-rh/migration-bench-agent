#!/usr/bin/env python3
"""Generate a Genius Bar–style dashboard report from metrics.json into the run dir."""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path


def _load_metrics(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            rows.append(data)
    return rows


def _esc(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _fmt_int(n: object) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "—"


def _fmt_num(n: object, digits: int = 2) -> str:
    try:
        return f"{float(n):,.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _fmt_pct(n: object) -> str:
    try:
        return f"{100 * float(n):.1f}%"
    except (TypeError, ValueError):
        return "—"


def _short_id(instance_id: str) -> str:
    if "__" in instance_id:
        return instance_id.split("__", 1)[1]
    return instance_id


def _owner(instance_id: str) -> str:
    if "__" in instance_id:
        return instance_id.split("__", 1)[0]
    return ""


def _status_chip(amazon: object, agent: object) -> tuple[str, str]:
    """Return (css_class, label) for a repo station."""
    if amazon is True:
        return "ok", "Amazon pass"
    if agent == "budget_exhausted":
        return "warn", "Budget exhausted"
    if agent == "escalated":
        return "warn", "Escalated"
    if agent == "passed" and amazon is False:
        return "miss", "Agent pass · Amazon fail"
    if amazon is False:
        return "fail", "Amazon fail"
    return "neutral", str(agent or "unknown")


def _tool_bars(by_name: dict) -> str:
    if not by_name:
        return '<p class="muted">No tool activity recorded.</p>'
    total = max(1, sum(int(v) for v in by_name.values()))
    parts = ['<div class="tool-bars">']
    for name, count in sorted(by_name.items(), key=lambda kv: -int(kv[1])):
        pct = 100 * int(count) / total
        parts.append(
            '<div class="tool-row">'
            f'<span class="tool-name">{_esc(name)}</span>'
            '<div class="tool-track"><div class="tool-fill" '
            f'style="width:{pct:.1f}%"></div></div>'
            f'<span class="tool-count">{_fmt_int(count)}</span>'
            "</div>"
        )
    parts.append("</div>")
    return "\n".join(parts)


def _fmt_counts(counts: object) -> str:
    if not isinstance(counts, dict) or not counts:
        return ""
    return ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))


def _kpi(label: str, value: str, hint: str = "") -> str:
    hint_html = f'<span class="kpi-hint">{_esc(hint)}</span>' if hint else ""
    return (
        f'<div class="kpi">'
        f'<div class="kpi-label">{_esc(label)}</div>'
        f'<div class="kpi-value">{value}</div>'
        f"{hint_html}"
        f"</div>"
    )


def _render_condition(m: dict, index: int) -> str:
    ev = m.get("eval") or {}
    eff = m.get("efficiency") or {}
    tools = m.get("tools") or {}
    cal = m.get("calibration") or {}
    outcomes = m.get("outcomes") or {}
    repos = ev.get("per_repo") or []
    run_id = m.get("run_id") or ""
    condition = m.get("condition_id") or "condition"
    model = m.get("model") or "—"

    success = int(ev.get("success_count") or 0)
    total = int(ev.get("total") or len(repos) or 0)
    pass_at_1 = ev.get("pass_at_1")
    recomputed = sum(1 for r in repos if r.get("amazon_success") is True)
    xcheck_ok = recomputed == success

    # Sort: fails first for Genius Bar triage, then by tokens
    def sort_key(r: dict) -> tuple:
        amazon = r.get("amazon_success")
        fail_rank = 0 if amazon is False else (2 if amazon is True else 1)
        return (fail_rank, -int(r.get("total_tokens") or 0))

    stations = []
    for r in sorted(repos, key=sort_key):
        iid = str(r.get("instance_id") or "")
        chip_cls, chip_label = _status_chip(r.get("amazon_success"), r.get("agent_status"))
        by_name = r.get("tool_calls_by_name") or {}
        sid = f"c{index}-{html.escape(iid, quote=True)}"
        stations.append(
            f"""
<article class="station" data-status="{chip_cls}" data-id="{_esc(iid).lower()}">
  <button class="station-head" type="button" aria-expanded="false" aria-controls="{sid}-body" id="{sid}-btn">
    <div class="station-left">
      <span class="station-badge">{_esc(chip_label)}</span>
      <div>
        <h3 class="station-title">{_esc(_short_id(iid))}</h3>
        <p class="station-sub">{_esc(_owner(iid))} · {_esc(iid)}</p>
      </div>
    </div>
    <div class="station-stats">
      <div><span class="micro">Tokens</span><strong>{_fmt_int(r.get("total_tokens"))}</strong></div>
      <div><span class="micro">Turns</span><strong>{_fmt_int(r.get("turns"))}</strong></div>
      <div><span class="micro">Tools</span><strong>{_fmt_int(r.get("tool_calls"))}</strong></div>
      <div><span class="micro">Time</span><strong>{_fmt_num(r.get("wall_time_s"), 0)}s</strong></div>
      <span class="chevron" aria-hidden="true"></span>
    </div>
  </button>
  <div class="station-body" id="{sid}-body" hidden>
    <div class="detail-grid">
      <div class="detail-block">
        <h4>Outcome</h4>
        <dl>
          <div><dt>Amazon maximal</dt><dd>{_esc(r.get("amazon_success"))}</dd></div>
          <div><dt>Agent status</dt><dd>{_esc(r.get("agent_status"))}</dd></div>
          <div><dt>Wall time</dt><dd>{_fmt_num(r.get("wall_time_s"), 1)} s</dd></div>
          <div><dt>Time to first tool</dt><dd>{_fmt_num(r.get("time_to_first_tool_s"), 2)} s</dd></div>
        </dl>
      </div>
      <div class="detail-block">
        <h4>LLM tokens</h4>
        <dl>
          <div><dt>Input (prompt)</dt><dd>{_fmt_int(r.get("prompt_tokens"))}</dd></div>
          <div><dt>Output (completion)</dt><dd>{_fmt_int(r.get("completion_tokens"))}</dd></div>
          <div><dt>Total</dt><dd>{_fmt_int(r.get("total_tokens"))}</dd></div>
          <div><dt>Prompt / completion</dt><dd>{_fmt_num(r.get("prompt_completion_ratio"), 1)}×</dd></div>
          <div><dt>LLM calls</dt><dd>{_fmt_int(r.get("llm_calls"))}</dd></div>
          <div><dt>Tokens / turn</dt><dd>{_fmt_num(r.get("tokens_per_turn"), 0)}</dd></div>
        </dl>
      </div>
      <div class="detail-block">
        <h4>Tools &amp; verifiers</h4>
        <dl>
          <div><dt>Tool calls</dt><dd>{_fmt_int(r.get("tool_calls"))}</dd></div>
          <div><dt>Tool ok / fail</dt><dd>{_fmt_int(r.get("tool_ok"))} / {_fmt_int(r.get("tool_fail"))}</dd></div>
          <div><dt>Fail rate</dt><dd>{_fmt_pct(r.get("tool_fail_rate"))}</dd></div>
          <div><dt>Tools / turn</dt><dd>{_fmt_num(r.get("tools_per_turn"), 2)}</dd></div>
          <div><dt>Verifier runs / fail</dt><dd>{_fmt_int(r.get("verifier_runs"))} / {_fmt_int(r.get("verifier_fail"))}</dd></div>
        </dl>
        {_tool_bars(by_name)}
      </div>
    </div>
  </div>
</article>
"""
        )

    filter_bar = """
<div class="filter-bar" role="group" aria-label="Filter repositories">
  <button type="button" class="filter active" data-filter="all">All</button>
  <button type="button" class="filter" data-filter="ok">Amazon pass</button>
  <button type="button" class="filter" data-filter="miss">Agent≠Amazon</button>
  <button type="button" class="filter" data-filter="fail">Amazon fail</button>
  <button type="button" class="filter" data-filter="warn">Budget / escalate</button>
  <label class="search-wrap">
    <span class="sr-only">Search repos</span>
    <input type="search" class="repo-search" placeholder="Search a repository…" />
  </label>
</div>
"""

    return f"""
<section class="session" data-condition="{_esc(condition)}">
  <header class="session-hero">
    <p class="eyebrow">Genius session · migration bench</p>
    <h1>{_esc(condition)}</h1>
    <p class="lede">
      {_esc(model)} · run <code>{_esc(run_id)}</code> · Amazon
      <strong>{_esc(ev.get("mode") or "maximal")}</strong> · N={total}
    </p>
  </header>

  <div class="kpi-strip" aria-label="Key metrics">
    {_kpi("Amazon pass@1", _fmt_pct(pass_at_1), f"{success} of {total} repos")}
    {_kpi("Agent passed", _fmt_pct(outcomes.get("rate_passed")), _fmt_counts(outcomes.get("counts")))}
    {_kpi("Tokens in", _fmt_int(eff.get("prompt_tokens")), "prompt")}
    {_kpi("Tokens out", _fmt_int(eff.get("completion_tokens")), "completion")}
    {_kpi("Tokens / success", _fmt_int(eff.get("tokens_per_success")), "cost efficiency")}
    {_kpi("Tool fail rate", _fmt_pct(tools.get("tool_fail_rate")), f"{_fmt_int(tools.get('tool_fail'))} fails")}
    {_kpi("Calibration F1", _fmt_num(cal.get("f1"), 2), f"FP rate {_fmt_pct(cal.get('fp_rate'))}")}
    {_kpi("Wall time", f"{_fmt_num(eff.get('wall_time_s'), 0)}s", f"mean {_fmt_num(eff.get('mean_wall_time_s'), 0)}s")}
  </div>

  <div class="panel-row">
    <section class="panel">
      <h2>Session board</h2>
      <p class="muted">How this condition spent its time at the bench.</p>
      <dl class="facts">
        <div><dt>LLM calls</dt><dd>{_fmt_int(eff.get("llm_calls"))}</dd></div>
        <div><dt>Mean turns</dt><dd>{_fmt_num(eff.get("mean_turns"), 1)}</dd></div>
        <div><dt>Tool calls</dt><dd>{_fmt_int(tools.get("tool_calls"))}</dd></div>
        <div><dt>Verifier runs</dt><dd>{_fmt_int(tools.get("verifier_runs"))} ({_fmt_int(tools.get("verifier_fail"))} fail)</dd></div>
        <div><dt>Budget exhausted</dt><dd>{_fmt_pct(outcomes.get("rate_budget_exhausted"))}</dd></div>
        <div><dt>Prompt / completion</dt><dd>{_fmt_num(eff.get("prompt_completion_ratio"), 1)}×</dd></div>
      </dl>
      <h3 class="subhead">Tools used</h3>
      {_tool_bars(tools.get("tool_calls_by_name") or {})}
    </section>
    <section class="panel">
      <h2>Calibration</h2>
      <p class="muted">Agent said “done” vs Amazon maximal Success.</p>
      <div class="conf-matrix" aria-label="Confusion matrix">
        <div class="cm-cell tp"><span>TP</span><strong>{_fmt_int(cal.get("tp"))}</strong></div>
        <div class="cm-cell fp"><span>FP</span><strong>{_fmt_int(cal.get("fp"))}</strong></div>
        <div class="cm-cell fn"><span>FN</span><strong>{_fmt_int(cal.get("fn"))}</strong></div>
        <div class="cm-cell tn"><span>TN</span><strong>{_fmt_int(cal.get("tn"))}</strong></div>
      </div>
      <dl class="facts">
        <div><dt>Precision</dt><dd>{_fmt_num(cal.get("precision"), 3)}</dd></div>
        <div><dt>Recall</dt><dd>{_fmt_num(cal.get("recall"), 3)}</dd></div>
        <div><dt>F1</dt><dd>{_fmt_num(cal.get("f1"), 3)}</dd></div>
        <div><dt>Accuracy</dt><dd>{_fmt_num(cal.get("accuracy"), 3)}</dd></div>
      </dl>
      <p class="note {"ok" if xcheck_ok else "bad"}">
        Cross-check success_count={success} · recomputed={recomputed}
        · {"verified" if xcheck_ok else "mismatch"}
      </p>
    </section>
  </div>

  <section class="repos">
    <div class="repos-head">
      <div>
        <h2>Repository stations</h2>
        <p class="muted">Open a station for the full metric sheet — Genius Bar style triage.</p>
      </div>
    </div>
    {filter_bar}
    <div class="station-list">
      {"".join(stations)}
    </div>
  </section>
</section>
"""


def _axis_cell(value: object, *, kind: str = "num") -> str:
    if kind == "pct":
        return _fmt_pct(value)
    if kind == "int":
        return _fmt_int(value)
    if kind == "f1":
        try:
            return f"{float(value):.4f}"
        except (TypeError, ValueError):
            return "—"
    return _fmt_num(value, 2)


def _render_compare(metrics_list: list[dict]) -> str:
    """Side-by-side comparison strip for ≥2 conditions."""
    if len(metrics_list) < 2:
        return ""
    headers = ["Axis"]
    rows_spec = [
        ("pass_at_1", "Amazon pass@1", "pct", lambda m: (m.get("eval") or {}).get("pass_at_1")),
        (
            "prompt_tokens",
            "Prompt tokens (in)",
            "int",
            lambda m: (m.get("efficiency") or {}).get("prompt_tokens"),
        ),
        (
            "completion_tokens",
            "Completion tokens (out)",
            "int",
            lambda m: (m.get("efficiency") or {}).get("completion_tokens"),
        ),
        (
            "tool_calls",
            "Tool calls",
            "int",
            lambda m: (m.get("tools") or {}).get("tool_calls"),
        ),
        (
            "wall_time_s",
            "Wall time (s)",
            "num",
            lambda m: (m.get("efficiency") or {}).get("wall_time_s"),
        ),
        (
            "calibration_f1",
            "Calibration F1",
            "f1",
            lambda m: (m.get("calibration") or {}).get("f1"),
        ),
    ]
    for m in metrics_list:
        cid = m.get("condition_id") or "condition"
        headers.append(str(cid))
    # optional delta vs first condition
    if len(metrics_list) == 2:
        headers.append("Δ (2 − 1)")

    head_html = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body_rows: list[str] = []
    for _key, label, kind, getter in rows_spec:
        cells = [f"<td>{_esc(label)}</td>"]
        values = [getter(m) for m in metrics_list]
        for v in values:
            cells.append(
                f'<td data-axis="{_esc(_key)}">{_axis_cell(v, kind=kind)}</td>'
            )
        if len(metrics_list) == 2:
            a, b = values[0], values[1]
            try:
                if kind == "pct":
                    delta = float(b) - float(a)
                    delta_s = f"{100 * delta:+.1f} pp"
                elif kind == "f1":
                    delta_s = f"{float(b) - float(a):+.4f}"
                else:
                    delta_s = f"{float(b) - float(a):+,.2f}"
            except (TypeError, ValueError):
                delta_s = "—"
            cells.append(f"<td class=\"delta\">{_esc(delta_s)}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")

    return f"""
<section id="condition-compare" class="compare">
  <div class="compare-head">
    <h2>Condition compare</h2>
    <p class="muted">Side-by-side on the experiment axes (Amazon pass@1, tokens, tools, wall time, calibration F1).</p>
  </div>
  <div class="compare-table-wrap">
    <table class="compare-table">
      <thead><tr>{head_html}</tr></thead>
      <tbody>
        {"".join(body_rows)}
      </tbody>
    </table>
  </div>
</section>
"""


def render(metrics_list: list[dict]) -> str:
    compare = _render_compare(metrics_list)
    bodies = [_render_condition(m, i) for i, m in enumerate(metrics_list)]
    title = "Migration Bench · Session Report"
    if len(metrics_list) == 1:
        title = f"{metrics_list[0].get('condition_id') or 'Session'} · Migration Bench"
    elif len(metrics_list) > 1:
        title = "Migration Bench · Condition Compare"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(title)}</title>
<style>
:root {{
  --bg: #f5f5f7;
  --surface: #ffffff;
  --ink: #1d1d1f;
  --muted: #6e6e73;
  --line: rgba(0,0,0,0.08);
  --blue: #0071e3;
  --blue-soft: #e8f1fc;
  --green: #30d158;
  --green-soft: #e8f8ee;
  --orange: #ff9f0a;
  --orange-soft: #fff4e0;
  --red: #ff453a;
  --red-soft: #ffe8e6;
  --shadow: 0 18px 50px rgba(0,0,0,0.08);
  --radius: 22px;
  --font: "SF Pro Text", "SF Pro Display", -apple-system, "Helvetica Neue", sans-serif;
  --display: "SF Pro Display", "New York", "Iowan Old Style", Georgia, serif;
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{
  margin: 0;
  font-family: var(--font);
  color: var(--ink);
  background:
    radial-gradient(1200px 500px at 10% -10%, #dcecff 0%, transparent 55%),
    radial-gradient(900px 400px at 90% 0%, #f0f0f5 0%, transparent 50%),
    var(--bg);
  line-height: 1.45;
}}
.wrap {{
  width: min(1180px, calc(100% - 2.5rem));
  margin: 0 auto;
  padding: 2.5rem 0 4rem;
}}
.topbar {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 1rem;
  margin-bottom: 1.5rem;
}}
.brand {{
  font-size: 0.8rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
}}
.topbar a {{
  color: var(--blue);
  text-decoration: none;
  font-size: 0.95rem;
}}
.session-hero {{
  padding: 2.4rem 2.2rem 2rem;
  background: linear-gradient(180deg, #fff 0%, #fbfbfd 100%);
  border: 1px solid var(--line);
  border-radius: 28px;
  box-shadow: var(--shadow);
  margin-bottom: 1.25rem;
}}
.eyebrow {{
  margin: 0 0 0.6rem;
  color: var(--blue);
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}}
.session-hero h1 {{
  margin: 0;
  font-family: var(--display);
  font-size: clamp(2rem, 4vw, 3rem);
  font-weight: 650;
  letter-spacing: -0.03em;
}}
.lede {{
  margin: 0.75rem 0 0;
  color: var(--muted);
  font-size: 1.05rem;
  max-width: 48rem;
}}
.lede code {{
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 0.9em;
  background: var(--bg);
  padding: 0.12rem 0.4rem;
  border-radius: 6px;
}}
.kpi-strip {{
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0.85rem;
  margin-bottom: 1.25rem;
}}
.kpi {{
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 20px;
  padding: 1.1rem 1.15rem 1rem;
  min-height: 7.2rem;
  transition: transform 160ms ease, box-shadow 160ms ease;
}}
.kpi:hover {{
  transform: translateY(-2px);
  box-shadow: var(--shadow);
}}
.kpi-label {{
  color: var(--muted);
  font-size: 0.78rem;
  font-weight: 600;
  letter-spacing: 0.02em;
}}
.kpi-value {{
  margin-top: 0.45rem;
  font-family: var(--display);
  font-size: 1.85rem;
  letter-spacing: -0.03em;
  font-weight: 650;
}}
.kpi-hint {{
  display: block;
  margin-top: 0.35rem;
  color: var(--muted);
  font-size: 0.78rem;
}}
.panel-row {{
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 0.85rem;
  margin-bottom: 1.75rem;
}}
.panel {{
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 1.4rem 1.5rem 1.5rem;
}}
.panel h2, .repos-head h2 {{
  margin: 0;
  font-family: var(--display);
  font-size: 1.45rem;
  letter-spacing: -0.02em;
}}
.subhead {{
  margin: 1.25rem 0 0.6rem;
  font-size: 0.95rem;
}}
.muted {{ color: var(--muted); margin: 0.35rem 0 1rem; }}
.facts {{
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.65rem 1rem;
  margin: 0;
}}
.facts > div, .detail-block dl > div {{
  display: flex;
  justify-content: space-between;
  gap: 1rem;
  border-bottom: 1px solid var(--line);
  padding: 0.45rem 0;
}}
.facts dt, .detail-block dt {{
  color: var(--muted);
  font-size: 0.86rem;
}}
.facts dd, .detail-block dd {{
  margin: 0;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}}
.conf-matrix {{
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.55rem;
  margin: 0.8rem 0 1rem;
}}
.cm-cell {{
  border-radius: 16px;
  padding: 0.9rem 1rem;
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}}
.cm-cell span {{ font-size: 0.8rem; font-weight: 700; letter-spacing: 0.04em; }}
.cm-cell strong {{ font-size: 1.5rem; font-family: var(--display); }}
.cm-cell.tp {{ background: var(--green-soft); }}
.cm-cell.fp {{ background: var(--orange-soft); }}
.cm-cell.fn {{ background: var(--blue-soft); }}
.cm-cell.tn {{ background: #efeff4; }}
.note {{
  margin: 1rem 0 0;
  font-size: 0.85rem;
  color: var(--muted);
}}
.note.ok {{ color: #248a3d; }}
.note.bad {{ color: var(--red); font-weight: 600; }}
.tool-bars {{ display: grid; gap: 0.45rem; margin-top: 0.6rem; }}
.tool-row {{
  display: grid;
  grid-template-columns: 7.5rem 1fr 2.5rem;
  gap: 0.6rem;
  align-items: center;
}}
.tool-name {{ font-size: 0.82rem; color: var(--muted); }}
.tool-track {{
  height: 8px;
  background: #ececf0;
  border-radius: 999px;
  overflow: hidden;
}}
.tool-fill {{
  height: 100%;
  background: linear-gradient(90deg, #5ac8fa, var(--blue));
  border-radius: 999px;
}}
.tool-count {{
  text-align: right;
  font-variant-numeric: tabular-nums;
  font-size: 0.85rem;
  font-weight: 600;
}}
.repos-head {{ margin-bottom: 0.8rem; }}
.compare {{
  background: var(--surface);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 1.4rem 1.5rem 1.6rem;
  margin-bottom: 1.5rem;
}}
.compare-head h2 {{ margin: 0 0 0.25rem; font-family: var(--display); font-size: 1.55rem; }}
.compare-table-wrap {{ overflow-x: auto; margin-top: 1rem; }}
.compare-table {{
  width: 100%;
  border-collapse: collapse;
  font-variant-numeric: tabular-nums;
}}
.compare-table th, .compare-table td {{
  text-align: left;
  padding: 0.65rem 0.75rem;
  border-bottom: 1px solid var(--line);
  font-size: 0.95rem;
}}
.compare-table th {{
  color: var(--muted);
  font-weight: 600;
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}}
.compare-table td.delta {{ color: var(--blue); font-weight: 600; }}
.filter-bar {{
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  margin-bottom: 0.9rem;
}}
.filter {{
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink);
  border-radius: 999px;
  padding: 0.45rem 0.9rem;
  font: inherit;
  font-size: 0.88rem;
  cursor: pointer;
}}
.filter.active, .filter:hover {{
  background: var(--ink);
  color: #fff;
  border-color: var(--ink);
}}
.search-wrap {{ margin-left: auto; }}
.repo-search {{
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: 999px;
  padding: 0.55rem 1rem;
  min-width: 16rem;
  font: inherit;
}}
.repo-search:focus {{
  outline: 2px solid rgba(0,113,227,0.35);
  border-color: var(--blue);
}}
.station-list {{ display: grid; gap: 0.7rem; }}
.station {{
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 20px;
  overflow: hidden;
  transition: box-shadow 180ms ease;
}}
.station:hover {{ box-shadow: var(--shadow); }}
.station-head {{
  width: 100%;
  display: flex;
  justify-content: space-between;
  gap: 1rem;
  align-items: center;
  padding: 1rem 1.15rem;
  border: 0;
  background: transparent;
  text-align: left;
  cursor: pointer;
  font: inherit;
  color: inherit;
}}
.station-left {{
  display: flex;
  gap: 0.85rem;
  align-items: center;
  min-width: 0;
}}
.station-badge {{
  flex: 0 0 auto;
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  padding: 0.35rem 0.6rem;
  border-radius: 999px;
  background: #efeff4;
}}
.station[data-status="ok"] .station-badge {{ background: var(--green-soft); color: #1b7a34; }}
.station[data-status="miss"] .station-badge {{ background: var(--orange-soft); color: #9a6700; }}
.station[data-status="fail"] .station-badge {{ background: var(--red-soft); color: #c4312b; }}
.station[data-status="warn"] .station-badge {{ background: var(--blue-soft); color: #0058b0; }}
.station-title {{
  margin: 0;
  font-size: 1.05rem;
  letter-spacing: -0.02em;
}}
.station-sub {{
  margin: 0.15rem 0 0;
  color: var(--muted);
  font-size: 0.8rem;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 28rem;
}}
.station-stats {{
  display: flex;
  gap: 1.1rem;
  align-items: center;
  flex: 0 0 auto;
}}
.station-stats .micro {{
  display: block;
  color: var(--muted);
  font-size: 0.68rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}}
.station-stats strong {{
  font-variant-numeric: tabular-nums;
  font-size: 0.95rem;
}}
.chevron {{
  width: 0.55rem;
  height: 0.55rem;
  border-right: 2px solid var(--muted);
  border-bottom: 2px solid var(--muted);
  transform: rotate(45deg);
  transition: transform 160ms ease;
  margin-left: 0.2rem;
}}
.station.open .chevron {{ transform: rotate(-135deg); }}
.station-body {{
  border-top: 1px solid var(--line);
  padding: 1rem 1.15rem 1.25rem;
  background: linear-gradient(180deg, #fbfbfd, #fff);
}}
.detail-grid {{
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1rem;
}}
.detail-block h4 {{
  margin: 0 0 0.4rem;
  font-size: 0.92rem;
}}
.detail-block dl {{ margin: 0; }}
.footer {{
  margin-top: 2.5rem;
  color: var(--muted);
  font-size: 0.85rem;
}}
.footer code {{
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 0.84em;
}}
.sr-only {{
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0,0,0,0);
  border: 0;
}}
@media (max-width: 980px) {{
  .kpi-strip {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .panel-row, .detail-grid {{ grid-template-columns: 1fr; }}
  .station-stats > div:nth-child(n+3) {{ display: none; }}
  .search-wrap {{ margin-left: 0; width: 100%; }}
  .repo-search {{ width: 100%; min-width: 0; }}
}}
</style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div class="brand">Migration Bench · Agent Session</div>
      <a href="#condition-compare">Jump to compare</a>
    </div>
    {compare}
    {"".join(bodies)}
    <footer class="footer" id="stations">
      <p>Source of truth: <code>metrics.json</code> in this run directory.
      Regenerate with
      <code>python3 scripts/collect_run_metrics.py &lt;run_dir&gt;</code>
      then
      <code>python3 scripts/generate_experiment_report.py &lt;run_dir&gt;</code>.</p>
    </footer>
  </div>
<script>
(() => {{
  const root = document;
  root.querySelectorAll(".station-head").forEach((btn) => {{
    btn.addEventListener("click", () => {{
      const station = btn.closest(".station");
      const body = station.querySelector(".station-body");
      const open = station.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      body.hidden = !open;
    }});
  }});

  const applyFilters = (session) => {{
    const active = session.querySelector(".filter.active")?.dataset.filter || "all";
    const q = (session.querySelector(".repo-search")?.value || "").trim().toLowerCase();
    session.querySelectorAll(".station").forEach((st) => {{
      const status = st.dataset.status;
      const id = st.dataset.id || "";
      const statusOk = active === "all" || status === active;
      const textOk = !q || id.includes(q);
      st.style.display = statusOk && textOk ? "" : "none";
    }});
  }};

  root.querySelectorAll(".session").forEach((session) => {{
    session.querySelectorAll(".filter").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        session.querySelectorAll(".filter").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        applyFilters(session);
      }});
    }});
    session.querySelector(".repo-search")?.addEventListener("input", () => applyFilters(session));
  }});
}})();
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "run_dirs",
        type=Path,
        nargs="*",
        help="Run dir(s); reads <run>/metrics.json, writes <run>/report.html",
    )
    parser.add_argument(
        "--metrics",
        type=Path,
        nargs="+",
        default=None,
        help="Explicit metrics.json path(s) (alternative to run_dirs)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Override output path (default: <first_run>/report.html)",
    )
    args = parser.parse_args()
    metric_paths: list[Path] = []
    if args.metrics:
        metric_paths.extend(args.metrics)
    for run_dir in args.run_dirs:
        candidate = run_dir / "metrics.json"
        if not candidate.is_file():
            raise SystemExit(
                f"error: missing {candidate} — run collect_run_metrics.py first"
            )
        metric_paths.append(candidate)
    if not metric_paths:
        raise SystemExit("usage: generate_experiment_report.py <run_dir> [...]")
    metrics_list = _load_metrics(metric_paths)
    if not metrics_list:
        raise SystemExit("error: no metrics loaded")
    out = args.out
    if out is None:
        out = metric_paths[0].resolve().parent / "report.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(metrics_list), encoding="utf-8")
    print(f"[report] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
