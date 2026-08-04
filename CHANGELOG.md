# Changelog

## 1.1.1 — 2026-08-04

Behavior-preserving Option B package layout for `migbench_agent` (no CLI/env/artifact contract changes).

- Packages: `llm/`, `tools/`, `policy/`, `workspace/`, `artifacts/`
- Harness injection: optional `tool_executor_factory` / `trace`; no concrete LLM adapter imports in `harness.py`
- Removed unused top-level compatibility shims after in-repo imports moved to the new packages
- Provider names unchanged: `fake`, `openai_compatible`, `vertex_claude`

## 1.1.0 — 2026-08-04

Run layout v2, experiment metrics, and Genius Bar–style HTML report dashboard.

### Run layout v2
- Stage-paired packages under `stages/<stage>/…` with canonical paths in `run_layout.py`
- Root indexes: `agent_summary.json`, `eval_summary.json`, `dashboard.json`
- Migration helper: `scripts/migrate_run_layout.py` (proof reorganized in place, not re-executed)
- Consumers updated: agent paths, sandbox-run, batch, export predictions, write-eval-reports
- Docs: `docs/run-layout.md`

### Experiment metrics & report
- Spec + config: `docs/experiments/migbench-agent-compare/`, `configs/migbench-agent-compare/`
- `scripts/collect_run_metrics.py` → `runs/<run_id>/metrics.json` (schema v2: efficacy, tokens, tools, outcomes, calibration)
- `scripts/generate_experiment_report.py` → `runs/<run_id>/report.html` (KPI strip, calibration board, expandable per-repo stations, filters/search)

### Proof note
- Pilot RUN_ID `20260804T160044Z-v1.0.0-devstral-pipeline15`: agent 13/15 passed, Amazon maximal 6/15 (`pass_at_1=0.4`); layout migrated under v1.1 tooling — artifacts stay in `runs/` (not committed)

## 1.0.0 — 2026-08-04

Shipped residual-agent stack proven on helloWorld (Devstral smoke + Amazon maximal eval).

- Handover schema **v3** (budget, `goal.stop`, `spring_boot_floor` when Spring detected)
- `migbench-agent` repair loop (Fake + OpenAI-compatible); stop = all verifiers ∧ error tasks
- No OpenRewrite tool / no in-agent external MigrationBench eval
- Rich tracing: `trace.jsonl` + `llm_turns/` (no `agent_events` alias)
- External eval wrapper records `migration_bench.mode` (`maximal` default) in
  `eval/eval_config.json`, `summary.json`, and per-repo JSON
- Smoke: `runs/smoke-devstral-20260804T151534Z` — agent `passed`, Amazon maximal `Success=True` (1/1)

## 0.2.0

Initial residual agent + handover v3 (pre-smoke).

## 0.1.x

Deterministic pipeline through handover (ingest → rewrite → observe → ledger → residual).
