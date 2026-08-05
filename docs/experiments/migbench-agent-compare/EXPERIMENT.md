# migbench-agent-compare

Date: 2026-08-04  
Scope: Compare residual agents on locked MigrationBench java-selected corpus (N=15).

## Research Question

How do residual-agent conditions trade off Amazon maximal success against token/time cost on a fixed 15-repo corpus?

## Hypotheses

1. **H1:** Residual agent raises `pass_at_1` (Amazon maximal) vs pipeline-only.
2. **H2:** Highest `pass_at_1` is not always best `tokens_per_success`.
3. **H3:** Calibration F1 (agent `passed` vs Amazon Success) is &lt; 1.0; FP dominates.
4. **H0:** `pass_at_1` deltas fall inside bootstrap noise.

## Conditions

| Condition | Description | RUN_ID |
|---|---|---|
| `pipeline_only` | Handover then Amazon maximal (no agent) — future baseline | — |
| `agent_devstral` | Proof run (Devstral) | `20260804T160044Z-v1.0.0-devstral-pipeline15` |
| `agent_claude_vertex` | Claude on Vertex (`vertex_claude`) | `20260804T184908Z-v1.1.0-claude-vertex15` |

Held constant: corpus `bench/selected.json` seed 20260804, handover v3, max_turns=80, maximal eval.

## Metrics

Primary comparison axes for agent conditions. Aggregate + per-repo in `metrics.json` (`eval.per_repo[]`).  
Operational agent log stays separate: `agent_batch.jsonl` + `agent_summary.json` (status/exit only — not experiment metrics).

### A — Task efficacy (Amazon ground truth)

| Metric | Definition | Source |
|---|---|---|
| `maximal_success` | 1 if Amazon Final eval Success=True | `stages/eval/result.json` / `eval/<id>.json` |
| `pass_at_1` | mean maximal_success over corpus | `eval_summary.json` |
| `delta_vs_pipeline` | pass_at_1(agent) − pass_at_1(pipeline_only) | two runs |

Accuracy **of the migration task** = `pass_at_1`. Do not call agent `status=passed` “accuracy”.

### B — Agent outcome / failure modes

| Metric | Definition | Source |
|---|---|---|
| `agent_status` | `passed` \| `budget_exhausted` \| `escalated` \| `blocked_input` \| … | `agent/result.json` |
| `rate_passed` / `rate_budget_exhausted` / `rate_escalated` / `rate_blocked_input` / `rate_other` | counts / N | `agent_summary.json` |
| `stop_reason` | terminal status distribution | batch + result |

### C — LLM usage (tokens in / out)

| Metric | Definition | Source |
|---|---|---|
| `prompt_tokens` (input) | sum prompt/input tokens | `token_totals` / trace `usage` |
| `completion_tokens` (output) | sum completion/output tokens | same |
| `total_tokens` | prompt + completion | same |
| `llm_calls` | count of LLM round-trips | `token_totals.llm_calls` |
| `tokens_per_turn` | total_tokens / turns | derived |
| `tokens_per_success` | Σ tokens / max(1, maximal successes) | derived |
| `prompt_completion_ratio` | prompt_tokens / max(1, completion_tokens) | derived |

### D — Tool-use / ACI

| Metric | Definition | Source |
|---|---|---|
| `tool_calls` | count of tool invocations | `token_totals.tool_calls` / `tool_end` events |
| `tool_ok` / `tool_fail` | tool_end with `ok=true/false` | `trace.jsonl` |
| `tool_fail_rate` | tool_fail / tool_calls | derived |
| `tool_calls_by_name` | counts per tool (`shell`, `edit_file`, `mvn_verify`, `check_*`, …) | `trace.jsonl` `name` |
| `tool_latency_ms_sum` / `mean` | from `tool_end.latency_ms` | `trace.jsonl` |
| `tools_per_turn` | tool_calls / turns | derived |
| `verifier_runs` / `verifier_fail` | goal-check tool calls (`mvn_verify`, `check_*`, `run_goal_verifiers`) and failures | trace + `result.verifiers` |

### E — Time / trajectory

| Metric | Definition | Source |
|---|---|---|
| `turns` | agent loop turns | `result.json` |
| `wall_time_s` | session_end − session_start | `trace.jsonl` |
| `mean_turns` / `p50_turns` / `p95_turns` | corpus aggregates | derived |
| `time_to_first_tool_s` | optional | first `tool_start` − `session_start` |

### F — Calibration (agent self-stop ↔ Amazon)

Unit: repo. Prediction+ = `agent_status==passed`. Gold+ = Amazon maximal Success.

| Metric | Definition |
|---|---|
| TP / FP / FN / TN | confusion cells |
| precision / recall / F1 / accuracy | standard binary metrics |

FP = agent thinks done, Amazon fails (dominant error on pilot: FP=7).

### G — Patch / process (secondary)

| Metric | Definition | Notes |
|---|---|---|
| `patch_loc_changed` | LOC touched vs handover workspace | future; git diff |
| `denylist_hits` | shell denials (eval/OpenRewrite) | trace tool errors |
| `context_clears` | if harness emits clear events | future |

### What we compare across conditions

For each condition (model / harness), report at minimum:

1. **Efficacy:** `pass_at_1`, success_count/N  
2. **Cost:** `prompt_tokens`, `completion_tokens`, `total_tokens`, `tokens_per_success`  
3. **Work:** `turns`, `llm_calls`, `tool_calls`, `tool_fail_rate`, `tool_calls_by_name`  
4. **Failures:** status rates (`budget_exhausted`, …)  
5. **Calibration:** F1 + FP rate  
6. **Time:** `wall_time_s` (sum + mean)

## Pilot provenance

`agent_devstral` RUN_ID=`20260804T160044Z-v1.0.0-devstral-pipeline15` (layout v2 migrated, not re-run):
- agent: passed=13 failed=2 (source: `agent_summary.json`)
- Amazon maximal: success_count=6/15 (`pass_at_1=0.4`)

`agent_claude_vertex` RUN_ID=`20260804T184908Z-v1.1.0-claude-vertex15`:
- agent: passed=14 failed=1 (budget_exhausted)
- Amazon maximal: success_count=7/15 (`pass_at_1=0.4667`)
- model: `claude-sonnet-4-5@20250929` via `vertex_claude`

## Artifacts (under the run dir)

| File | Role |
|---|---|
| `agent_batch.jsonl` | Ops: append-only agent batch log (status, exit, model) |
| `agent_summary.json` | Ops: thin rollup of the batch |
| `metrics.json` | Experiment: efficacy/tokens/tools/calibration + `eval.per_repo[]` |
| `report.html` | Experiment HTML from `metrics.json` |

```bash
python3 scripts/collect_run_metrics.py runs/<run_id> --condition-id agent_devstral
python3 scripts/collect_run_metrics.py runs/<claude_run_id> --condition-id agent_claude_vertex
python3 scripts/generate_experiment_report.py \
  --metrics runs/<devstral>/metrics.json runs/<claude>/metrics.json \
  --out /tmp/migbench-compare.html
```

## Limitations

N=15, single-shot LLM, maximal ≠ “clean code”, host JDK may affect Amazon local eval.
