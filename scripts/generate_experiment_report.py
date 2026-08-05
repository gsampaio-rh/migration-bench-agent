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


def _viz_payload(metrics_list: list[dict]) -> dict:
    """Serialize chart inputs for the embedded D3 board."""
    conditions = []
    repo_ids: list[str] = []
    seen: set[str] = set()
    for m in metrics_list:
        ev = m.get("eval") or {}
        eff = m.get("efficiency") or {}
        tools = m.get("tools") or {}
        cal = m.get("calibration") or {}
        outcomes = m.get("outcomes") or {}
        repos = ev.get("per_repo") or []
        for r in repos:
            iid = str(r.get("instance_id") or "")
            if iid and iid not in seen:
                seen.add(iid)
                repo_ids.append(iid)
        conditions.append(
            {
                "condition_id": m.get("condition_id") or "condition",
                "run_id": m.get("run_id") or "",
                "model": m.get("model") or "",
                "success_count": int(ev.get("success_count") or 0),
                "total": int(ev.get("total") or len(repos) or 0),
                "pass_at_1": ev.get("pass_at_1"),
                "prompt_tokens": eff.get("prompt_tokens"),
                "completion_tokens": eff.get("completion_tokens"),
                "tool_calls": tools.get("tool_calls"),
                "wall_time_s": eff.get("wall_time_s"),
                "calibration_f1": cal.get("f1"),
                "outcome_counts": outcomes.get("counts") or {},
                "repos": [
                    {
                        "instance_id": str(r.get("instance_id") or ""),
                        "short": _short_id(str(r.get("instance_id") or "")),
                        "amazon_success": r.get("amazon_success"),
                        "agent_status": r.get("agent_status"),
                        "total_tokens": r.get("total_tokens"),
                        "turns": r.get("turns"),
                        "wall_time_s": r.get("wall_time_s"),
                    }
                    for r in repos
                ],
            }
        )
    return {"conditions": conditions, "repo_ids": repo_ids}


def _render_viz(metrics_list: list[dict]) -> str:
    """Editorial D3 board (run-streak–inspired storytelling, light palette)."""
    payload = _viz_payload(metrics_list)
    n = sum(int(c.get("total") or 0) for c in payload["conditions"]) or 0
    wins = sum(int(c.get("success_count") or 0) for c in payload["conditions"])
    multi = len(metrics_list) > 1
    headline = (
        f"{len(metrics_list)} conditions. {n} repo-runs."
        if multi
        else f"{payload['conditions'][0]['total'] if payload['conditions'] else 0} repos. One streak."
    )
    payload_json = html.escape(json.dumps(payload, separators=(",", ":")), quote=False)
    return f"""
<section id="viz-board" class="viz">
  <header class="viz-hero">
    <p class="viz-kicker">MIGBENCH · STREAK BOARD</p>
    <h2 class="viz-title">{_esc(headline)}</h2>
    <p class="viz-lede">
      Amazon maximal wins drawn like a running streak — one repo at a time,
      no weather excuses. Charts are live D3 from <code>metrics.json</code>.
    </p>
    <p class="viz-source">
      SOURCE · METRICS.JSON · {wins} AMAZON WINS ACROSS CONDITIONS · BUILT WITH D3
    </p>
  </header>
  <div class="viz-grid">
    <figure class="viz-panel">
      <figcaption>
        <strong>Score lollipops</strong>
        <span>Amazon pass@1 · calibration F1</span>
      </figcaption>
      <div id="chart-scores" class="chart" role="img" aria-label="Score comparison chart"></div>
    </figure>
    <figure class="viz-panel">
      <figcaption>
        <strong>Token spend</strong>
        <span>Prompt vs completion</span>
      </figcaption>
      <div id="chart-tokens" class="chart" role="img" aria-label="Token spend chart"></div>
    </figure>
    <figure class="viz-panel viz-wide">
      <figcaption>
        <strong>Repo streak</strong>
        <span>Amazon pass / fail per condition — click a cell to jump</span>
      </figcaption>
      <div id="chart-streak" class="chart chart-tall" role="img" aria-label="Per-repo Amazon outcome streak"></div>
    </figure>
    <figure class="viz-panel">
      <figcaption>
        <strong>Agent outcomes</strong>
        <span>passed · escalated · budget · other</span>
      </figcaption>
      <div id="chart-outcomes" class="chart" role="img" aria-label="Agent outcome composition"></div>
    </figure>
    <figure class="viz-panel">
      <figcaption>
        <strong>Effort vs win</strong>
        <span>Tokens × Amazon success (first condition)</span>
      </figcaption>
      <div id="chart-effort" class="chart" role="img" aria-label="Tokens versus Amazon success"></div>
    </figure>
  </div>
</section>
<script id="mb-viz-data" type="application/json">{payload_json}</script>
"""


# Plain string (not f-string) so JS braces stay literal.
_VIZ_JS = r"""
(() => {
  const el = document.getElementById("mb-viz-data");
  if (!el || typeof d3 === "undefined") return;
  let data;
  try { data = JSON.parse(el.textContent || "{}"); } catch (_) { return; }
  const conditions = data.conditions || [];
  if (!conditions.length) return;

  const colors = {
    ink: "#1d1d1f",
    muted: "#6e6e73",
    line: "rgba(0,0,0,0.10)",
    blue: "#0071e3",
    green: "#1b7a34",
    greenSoft: "#30d158",
    red: "#c4312b",
    orange: "#9a6700",
    track: "#ececf0",
    series: ["#0071e3", "#1d1d1f", "#ff9f0a", "#30d158"],
  };

  const shortCond = (id) => String(id || "")
    .replace(/^agent_/, "")
    .replace(/_/g, " ");

  function size(sel, fallbackH) {
    const node = document.querySelector(sel);
    if (!node) return null;
    const w = Math.max(280, node.clientWidth || 320);
    return { node, w, h: fallbackH };
  }

  function clear(node) {
    d3.select(node).selectAll("*").remove();
  }

  // --- Score lollipops (pass@1 + F1) ---
  (function drawScores() {
    const box = size("#chart-scores", 220);
    if (!box) return;
    clear(box.node);
    const margin = { top: 12, right: 24, bottom: 28, left: 108 };
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const svg = d3.select(box.node).append("svg")
      .attr("viewBox", `0 0 ${box.w} ${box.h}`)
      .attr("width", "100%").attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
    const rows = conditions.flatMap((c, i) => ([
      { cond: shortCond(c.condition_id), metric: "Amazon pass@1", value: +c.pass_at_1 || 0, i },
      { cond: shortCond(c.condition_id), metric: "Calibration F1", value: +c.calibration_f1 || 0, i },
    ]));
    const y = d3.scaleBand().domain(rows.map((d) => `${d.cond}·${d.metric}`))
      .range([0, innerH]).padding(0.28);
    const x = d3.scaleLinear().domain([0, 1]).range([0, innerW]).nice();
    g.append("g").attr("class", "axis")
      .call(d3.axisBottom(x).ticks(5).tickFormat(d3.format(".0%")))
      .attr("transform", `translate(0,${innerH})`);
    g.selectAll(".track").data(rows).join("line")
      .attr("x1", 0).attr("x2", innerW)
      .attr("y1", (d) => y(`${d.cond}·${d.metric}`) + y.bandwidth() / 2)
      .attr("y2", (d) => y(`${d.cond}·${d.metric}`) + y.bandwidth() / 2)
      .attr("stroke", colors.track).attr("stroke-width", 6).attr("stroke-linecap", "round");
    g.selectAll(".stem").data(rows).join("line")
      .attr("x1", 0)
      .attr("x2", (d) => x(d.value))
      .attr("y1", (d) => y(`${d.cond}·${d.metric}`) + y.bandwidth() / 2)
      .attr("y2", (d) => y(`${d.cond}·${d.metric}`) + y.bandwidth() / 2)
      .attr("stroke", (d) => colors.series[d.i % colors.series.length])
      .attr("stroke-width", 3).attr("stroke-linecap", "round");
    g.selectAll(".dot").data(rows).join("circle")
      .attr("cx", (d) => x(d.value))
      .attr("cy", (d) => y(`${d.cond}·${d.metric}`) + y.bandwidth() / 2)
      .attr("r", 0)
      .attr("fill", (d) => colors.series[d.i % colors.series.length])
      .transition().duration(700).delay((_, i) => i * 60)
      .attr("r", 6);
    g.selectAll(".ylab").data(rows).join("text")
      .attr("x", -8)
      .attr("y", (d) => y(`${d.cond}·${d.metric}`) + y.bandwidth() / 2)
      .attr("dy", "0.35em")
      .attr("text-anchor", "end")
      .attr("fill", colors.muted)
      .attr("font-size", 11)
      .text((d) => `${d.cond} · ${d.metric}`);
  })();

  // --- Token grouped bars ---
  (function drawTokens() {
    const box = size("#chart-tokens", 220);
    if (!box) return;
    clear(box.node);
    const margin = { top: 18, right: 12, bottom: 36, left: 54 };
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const svg = d3.select(box.node).append("svg")
      .attr("viewBox", `0 0 ${box.w} ${box.h}`)
      .attr("width", "100%").attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
    const keys = ["prompt_tokens", "completion_tokens"];
    const labels = { prompt_tokens: "Prompt", completion_tokens: "Completion" };
    const x0 = d3.scaleBand().domain(conditions.map((c) => shortCond(c.condition_id)))
      .range([0, innerW]).padding(0.28);
    const x1 = d3.scaleBand().domain(keys).range([0, x0.bandwidth()]).padding(0.15);
    const ymax = d3.max(conditions, (c) => Math.max(+c.prompt_tokens || 0, +c.completion_tokens || 0)) || 1;
    const y = d3.scaleLinear().domain([0, ymax * 1.08]).range([innerH, 0]);
    g.append("g").call(d3.axisLeft(y).ticks(4).tickFormat(d3.format("~s")));
    g.append("g").attr("transform", `translate(0,${innerH})`)
      .call(d3.axisBottom(x0));
    const color = d3.scaleOrdinal().domain(keys).range([colors.blue, colors.ink]);
    const groups = g.selectAll(".grp").data(conditions).join("g")
      .attr("transform", (d) => `translate(${x0(shortCond(d.condition_id))},0)`);
    groups.selectAll("rect").data((d) => keys.map((k) => ({ key: k, value: +d[k] || 0 })))
      .join("rect")
      .attr("x", (d) => x1(d.key))
      .attr("y", innerH)
      .attr("width", x1.bandwidth())
      .attr("height", 0)
      .attr("fill", (d) => color(d.key))
      .attr("rx", 4)
      .transition().duration(700)
      .attr("y", (d) => y(d.value))
      .attr("height", (d) => innerH - y(d.value));
    const legend = svg.append("g").attr("transform", `translate(${margin.left},${6})`);
    keys.forEach((k, i) => {
      const lg = legend.append("g").attr("transform", `translate(${i * 100},0)`);
      lg.append("rect").attr("width", 10).attr("height", 10).attr("rx", 2).attr("fill", color(k));
      lg.append("text").attr("x", 14).attr("y", 9).attr("font-size", 11).attr("fill", colors.muted)
        .text(labels[k]);
    });
  })();

  // --- Repo streak matrix ---
  (function drawStreak() {
    const box = size("#chart-streak", Math.max(260, 28 + (data.repo_ids || []).length * 22));
    if (!box) return;
    clear(box.node);
    const repoIds = data.repo_ids || [];
    if (!repoIds.length) {
      d3.select(box.node).append("p").attr("class", "muted").text("No per-repo rows in metrics.");
      return;
    }
    const margin = { top: 28, right: 16, bottom: 12, left: 150 };
    const innerW = box.w - margin.left - margin.right;
    const rowH = 20;
    const innerH = repoIds.length * rowH;
    const height = innerH + margin.top + margin.bottom;
    const svg = d3.select(box.node).append("svg")
      .attr("viewBox", `0 0 ${box.w} ${height}`)
      .attr("width", "100%").attr("height", height);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
    const x = d3.scaleBand().domain(conditions.map((c) => c.condition_id)).range([0, innerW]).padding(0.2);
    const y = d3.scaleBand().domain(repoIds).range([0, innerH]).padding(0.22);
    svg.selectAll(".col").data(conditions).join("text")
      .attr("x", (d) => margin.left + x(d.condition_id) + x.bandwidth() / 2)
      .attr("y", 16)
      .attr("text-anchor", "middle")
      .attr("font-size", 11)
      .attr("fill", colors.muted)
      .text((d) => shortCond(d.condition_id));
    const lookup = {};
    conditions.forEach((c) => {
      lookup[c.condition_id] = {};
      (c.repos || []).forEach((r) => { lookup[c.condition_id][r.instance_id] = r; });
    });
    const cells = [];
    repoIds.forEach((rid) => {
      conditions.forEach((c) => {
        const r = (lookup[c.condition_id] || {})[rid] || {};
        cells.push({
          rid, cid: c.condition_id, amazon: r.amazon_success, agent: r.agent_status,
          short: r.short || rid.split("__").pop(),
        });
      });
    });
    g.selectAll(".ylab").data(repoIds).join("text")
      .attr("x", -8)
      .attr("y", (d) => y(d) + y.bandwidth() / 2)
      .attr("dy", "0.35em")
      .attr("text-anchor", "end")
      .attr("font-size", 11)
      .attr("fill", colors.ink)
      .text((d) => (d.includes("__") ? d.split("__")[1] : d));
    g.selectAll("rect").data(cells).join("rect")
      .attr("x", (d) => x(d.cid))
      .attr("y", (d) => y(d.rid))
      .attr("width", x.bandwidth())
      .attr("height", y.bandwidth())
      .attr("rx", 5)
      .attr("fill", (d) => d.amazon === true ? colors.greenSoft
        : d.amazon === false ? "#ffb3ae" : colors.track)
      .attr("stroke", (d) => d.amazon === true ? colors.green
        : d.amazon === false ? colors.red : "transparent")
      .attr("stroke-width", 1)
      .style("cursor", "pointer")
      .attr("opacity", 0)
      .transition().duration(500).delay((_, i) => i * 8)
      .attr("opacity", 1)
      .selection()
      .append("title")
      .text((d) => `${d.short}\n${shortCond(d.cid)}\nAmazon=${d.amazon}\nAgent=${d.agent || "—"}`);
    g.selectAll("rect").on("click", (_, d) => {
      const target = document.querySelector(`[data-id="${CSS.escape(d.rid.toLowerCase())}"]`);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        target.classList.add("open");
        const body = target.querySelector(".station-body");
        const btn = target.querySelector(".station-head");
        if (body) body.hidden = false;
        if (btn) btn.setAttribute("aria-expanded", "true");
      }
    });
  })();

  // --- Outcome stacked bars ---
  (function drawOutcomes() {
    const box = size("#chart-outcomes", 220);
    if (!box) return;
    clear(box.node);
    const margin = { top: 12, right: 16, bottom: 28, left: 108 };
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const keys = ["passed", "escalated", "budget_exhausted", "missing", "other"];
    const palette = {
      passed: colors.greenSoft, escalated: "#ff9f0a",
      budget_exhausted: colors.blue, missing: "#aeaeb2", other: colors.ink,
    };
    const rows = conditions.map((c) => {
      const counts = c.outcome_counts || {};
      const row = { cond: shortCond(c.condition_id) };
      keys.forEach((k) => { row[k] = +counts[k] || 0; });
      // fold unknown keys into other
      Object.entries(counts).forEach(([k, v]) => {
        if (!keys.includes(k)) row.other = (row.other || 0) + (+v || 0);
      });
      return row;
    });
    const stack = d3.stack().keys(keys)(rows);
    const svg = d3.select(box.node).append("svg")
      .attr("viewBox", `0 0 ${box.w} ${box.h}`)
      .attr("width", "100%").attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
    const y = d3.scaleBand().domain(rows.map((d) => d.cond)).range([0, innerH]).padding(0.3);
    const xmax = d3.max(rows, (d) => keys.reduce((s, k) => s + (d[k] || 0), 0)) || 1;
    const x = d3.scaleLinear().domain([0, xmax]).range([0, innerW]);
    g.append("g").attr("transform", `translate(0,${innerH})`).call(d3.axisBottom(x).ticks(4));
    g.selectAll(".ylab").data(rows).join("text")
      .attr("x", -8).attr("y", (d) => y(d.cond) + y.bandwidth() / 2)
      .attr("dy", "0.35em").attr("text-anchor", "end")
      .attr("font-size", 11).attr("fill", colors.muted).text((d) => d.cond);
    g.selectAll("g.layer").data(stack).join("g")
      .attr("fill", (d) => palette[d.key] || colors.ink)
      .selectAll("rect").data((d) => d).join("rect")
      .attr("y", (d) => y(d.data.cond))
      .attr("x", (d) => x(d[0]))
      .attr("height", y.bandwidth())
      .attr("width", 0)
      .transition().duration(700)
      .attr("width", (d) => Math.max(0, x(d[1]) - x(d[0])));
  })();

  // --- Effort scatter (first condition) ---
  (function drawEffort() {
    const box = size("#chart-effort", 220);
    if (!box) return;
    clear(box.node);
    const repos = conditions[0].repos || [];
    if (!repos.length) return;
    const margin = { top: 16, right: 16, bottom: 36, left: 44 };
    const innerW = box.w - margin.left - margin.right;
    const innerH = box.h - margin.top - margin.bottom;
    const svg = d3.select(box.node).append("svg")
      .attr("viewBox", `0 0 ${box.w} ${box.h}`)
      .attr("width", "100%").attr("height", box.h);
    const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
    const x = d3.scaleLinear()
      .domain([0, (d3.max(repos, (d) => +d.total_tokens || 0) || 1) * 1.05])
      .range([0, innerW]);
    const y = d3.scaleLinear()
      .domain([0, (d3.max(repos, (d) => +d.turns || 0) || 1) * 1.15])
      .range([innerH, 0]);
    g.append("g").attr("transform", `translate(0,${innerH})`)
      .call(d3.axisBottom(x).ticks(4).tickFormat(d3.format("~s")));
    g.append("g").call(d3.axisLeft(y).ticks(4));
    g.append("text").attr("x", innerW).attr("y", innerH + 30)
      .attr("text-anchor", "end").attr("font-size", 10).attr("fill", colors.muted)
      .text("tokens →");
    g.append("text").attr("x", -8).attr("y", -4)
      .attr("text-anchor", "end").attr("font-size", 10).attr("fill", colors.muted)
      .text("turns");
    g.selectAll("circle").data(repos).join("circle")
      .attr("cx", (d) => x(+d.total_tokens || 0))
      .attr("cy", (d) => y(+d.turns || 0))
      .attr("r", 0)
      .attr("fill", (d) => d.amazon_success === true ? colors.greenSoft
        : d.amazon_success === false ? "#ff453a" : "#aeaeb2")
      .attr("fill-opacity", 0.85)
      .attr("stroke", colors.ink).attr("stroke-width", 0.4)
      .transition().duration(600).delay((_, i) => i * 25)
      .attr("r", 6)
      .selection()
      .append("title")
      .text((d) => `${d.short}\ntokens=${d.total_tokens}\nturns=${d.turns}\namazon=${d.amazon_success}`);
  })();
})();
"""


def render(metrics_list: list[dict]) -> str:
    compare = _render_compare(metrics_list)
    viz = _render_viz(metrics_list)
    bodies = [_render_condition(m, i) for i, m in enumerate(metrics_list)]
    title = "Migration Bench · Session Report"
    if len(metrics_list) == 1:
        title = f"{metrics_list[0].get('condition_id') or 'Session'} · Migration Bench"
    elif len(metrics_list) > 1:
        title = "Migration Bench · Condition Compare"
    jump = (
        '<a href="#viz-board">Streak board</a>'
        + (' · <a href="#condition-compare">Compare table</a>' if len(metrics_list) > 1 else "")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(title)}</title>
<link rel="preconnect" href="https://cdn.jsdelivr.net"/>
<link rel="preconnect" href="https://fonts.googleapis.com"/>
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin/>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Serif:wght@500;600;700&display=swap" rel="stylesheet"/>
<style>
:root {{
  --bg: #eef1f4;
  --surface: #ffffff;
  --ink: #121417;
  --muted: #5a616a;
  --line: rgba(18,20,23,0.10);
  --blue: #0b5fff;
  --blue-soft: #e4edff;
  --green: #30d158;
  --green-soft: #e8f8ee;
  --orange: #ff9f0a;
  --orange-soft: #fff4e0;
  --red: #ff453a;
  --red-soft: #ffe8e6;
  --shadow: 0 18px 50px rgba(18,20,23,0.08);
  --radius: 22px;
  --font: "IBM Plex Sans", "Source Sans 3", "Helvetica Neue", sans-serif;
  --display: "IBM Plex Serif", "Source Serif 4", Georgia, serif;
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{
  margin: 0;
  font-family: var(--font);
  color: var(--ink);
  background:
    radial-gradient(1100px 480px at 8% -8%, #d4e2ff 0%, transparent 55%),
    radial-gradient(800px 380px at 96% 0%, #dfe7ef 0%, transparent 50%),
    linear-gradient(180deg, #f5f7fa 0%, var(--bg) 40%);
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
.viz {{
  margin-bottom: 1.75rem;
}}
.viz-hero {{
  padding: 2.2rem 2rem 1.6rem;
  border: 1px solid var(--line);
  border-radius: 28px;
  background:
    linear-gradient(135deg, rgba(11,95,255,0.07), transparent 42%),
    linear-gradient(180deg, #fff 0%, #f3f6fa 100%);
  box-shadow: var(--shadow);
  margin-bottom: 1rem;
}}
.viz-kicker {{
  margin: 0 0 0.55rem;
  font-size: 0.72rem;
  letter-spacing: 0.16em;
  font-weight: 700;
  color: var(--blue);
}}
.viz-title {{
  margin: 0;
  font-family: var(--display);
  font-size: clamp(2.1rem, 5vw, 3.4rem);
  letter-spacing: -0.035em;
  line-height: 1.05;
  font-weight: 700;
}}
.viz-lede {{
  margin: 0.85rem 0 0;
  max-width: 40rem;
  color: var(--muted);
  font-size: 1.05rem;
}}
.viz-lede code {{
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 0.9em;
  background: rgba(0,0,0,0.05);
  padding: 0.1rem 0.35rem;
  border-radius: 5px;
}}
.viz-source {{
  margin: 1.15rem 0 0;
  font-size: 0.72rem;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
  border-top: 1px solid var(--line);
  padding-top: 0.85rem;
}}
.viz-grid {{
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.85rem;
}}
.viz-panel {{
  margin: 0;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 1rem 1.1rem 0.85rem;
  min-height: 0;
}}
.viz-panel.viz-wide {{ grid-column: 1 / -1; }}
.viz-panel figcaption {{
  display: flex;
  justify-content: space-between;
  gap: 0.75rem;
  align-items: baseline;
  margin-bottom: 0.35rem;
}}
.viz-panel figcaption strong {{
  font-family: var(--display);
  font-size: 1.05rem;
  letter-spacing: -0.02em;
}}
.viz-panel figcaption span {{
  color: var(--muted);
  font-size: 0.78rem;
}}
.chart {{
  width: 100%;
  min-height: 220px;
}}
.chart-tall {{ min-height: 280px; }}
.chart .axis path, .chart .axis line {{ stroke: var(--line); }}
.chart .axis text {{ fill: var(--muted); font-size: 10px; font-family: var(--font); }}
.chart text {{ font-family: var(--font); }}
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
  .panel-row, .detail-grid, .viz-grid {{ grid-template-columns: 1fr; }}
  .viz-panel.viz-wide {{ grid-column: auto; }}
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
      <div>{jump}</div>
    </div>
    {viz}
    {compare}
    {"".join(bodies)}
    <footer class="footer" id="stations">
      <p>SOURCE · <code>metrics.json</code> · D3 streak board inspired by
      <a href="https://leeknowlton.github.io/run-streak/" rel="noopener">run-streak</a>.
      Regenerate with
      <code>python3 scripts/collect_run_metrics.py &lt;run_dir&gt;</code>
      then
      <code>python3 scripts/generate_experiment_report.py &lt;run_dir&gt;</code>.</p>
    </footer>
  </div>
<script src="https://cdn.jsdelivr.net/npm/d3@7"></script>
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
<script>
{_VIZ_JS}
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
