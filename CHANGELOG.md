# Changelog

## 1.1.3 — 2026-08-05

Agent hygiene reshape + durable architecture docs (no Amazon score change).

### Agent package layout
- Hooks by fire moment: `post_tool`, `on_tool_streak`, `on_yield`
- `context/` assemble (prepare/clear/sticky/compact); knobs in `config.py` / `budget.py`
- `policy/` = yield completion only; check I/O in `tools/goal_checks`
- Named check tools: `mvn_verify`, `check_class_majors`, `check_spring_boot_floor`, `run_goal_verifiers`
- `stop_eval` → `quality_gate` across API, sticky JSON, budget, trace events
- Task open/done queries on `artifacts.task_state`; session tracing in `observability/`

### Docs
- `docs/agent-architecture.md` + architecture audit (score B; known `tools ↔ policy` cycle debt)
- Synced `docs/residual-agent.md` and `docs/tech-debt.md` §C

## 1.1.2 — 2026-08-05

Amazon maximal uplift path on corpus-15 (Devstral floors15) plus resilience / floors / report polish.

### Agent resilience
- LLM request timeout default raised; retries on provider timeout (`MIGBENCH_AGENT_REQUEST_TIMEOUT`, `MIGBENCH_AGENT_REQUEST_MAX_ATTEMPTS`)
- Harness writes `status=provider_timeout` instead of silent `unknown`
- External eval runner prefers `$ROOT/.venv/bin/python`

### Pipeline floors & hygiene
- Cross-POM `${property}` resolution in dependency floors
- Floor coverage: `org.slf4j:slf4j-simple` (and related SLF4J gaps)
- LLM-facing copy packaged under `migbench_agent.messages` (Option B); policy/harness delegate

### Experiment report
- D3 “streak board” in `scripts/generate_experiment_report.py` (scores, tokens, repo×condition matrix, outcomes, effort scatter)
- Multi-condition compare HTML (e.g. Devstral vs Claude)

### Proof
- Run `runs/20260804T224654Z-v1.1.2-devstral-floors15`: Amazon maximal **10/15** (catchup baseline 6/15 under `…-v1.1.1-devstral-catchup15`)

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
