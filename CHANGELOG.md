# Changelog

## 1.1.8 — 2026-08-05

Java-compile escalate grace: the first quality gate that surfaces a Java compile `error_signature` always fail-continues (injects compile-steer) even at the consecutive-failure threshold; a later failed gate may still escalate.

### Agent
- `hooks/on_yield.py`: one-shot grace on first `is_java_compile_signature` mvn_verify failure so L3 does not kill before the model sees Next actions

### Scoreboard
- Motivated by cloudiator canary (v1.1.7): steer correct on final QG but session ended same turn
- Re-canary `…-v1.1.8-devstral-cloudiator-canary`: agent passed@36 + Amazon maximal Docker **1/1**
- Remasure `…-v1.1.8-devstral-floors15-gate` Amazon Docker **9/15** (pass@1=0.60) — flat vs v1.1.6; recovered `cloudiator`, lost `oauth2` (wrong Spring Security symbol thrash)

## 1.1.7 — 2026-08-05

Compile-steer: when Maven already names a `.java` compile/symbol failure, quality-gate and fail-continue `next_actions` point at that file first; POM edits are the fallback.

### Agent
- New `tools/compile_steer.py`: `maven_failure_next_actions` uses `error_signature.path` for Java compile signatures (`cannot find symbol`, etc.)
- `mvn_verify` tool + fail-continue copy share the same steering (workspace-relative path for `read_file`)

### Scoreboard
- Targeted at recovering compile-stuck trajectories (e.g. Guava API one-liners) without repo-specific recipes; full Amazon remasure pending

## 1.1.6 — 2026-08-05

Regenerate Amazon-aligned handover in-pipeline; yield gate on live floor gaps; transport retry for disconnects. Full gate remasure: pipeline → agent → Amazon (no clone from v1.1.2).

### Pipeline / handover
- Observe re-applies dependency floors before checks; merges bumps into `rewrite.json`
- `blocking_facts` prioritizes remaining `dep_version_gap` lines (`dep floor gap: GAV from → to`)
- Handover `goal.verifiers` includes `dependency_floors`

### Agent
- Yield suite always runs live `dependency_floors` (even on old handovers)
- `RemoteDisconnected` / connection drops retry like timeouts → `provider_timeout`
- Fail-continue copy for floor gaps; system instructions mention Amazon dep floors

### Scoreboard
- Amazon maximal `Success` is the only bench pass; `agent_status` is harness stop telemetry
- Remasure `…-v1.1.6-devstral-floors15-gate` Amazon Docker **9/15** (pass@1=0.60) vs v1.1.4 **8/15** (+arteam) and v1.1.2 **10/15** (−cloudiator)
- `scripts/compare_all_runs.py` → root `compare-all-runs.html` (default `--min-instances 15`; Amazon + agent matrix + metrics charts)

## 1.1.5 — 2026-08-05

Pre-rerun fixes for gate regressions (compact protocol, Surefire discovery, POM edit safety). Re-agent of `arteam` / `cloudiator` still pending.

### Agent context
- `aggressive_compact` role-safe tail: never start window on orphan `tool` after sticky `user` (fixes HTTP 400 `Unexpected role 'tool' after role 'user'`)
- Compact sticky slims `last_quality_gate` verifier `stdout_tail` / `stderr_tail`

### Quality gate / characterize
- Surefire discovery scans `**/target/surefire-reports/TEST-*.xml` (multi-module); root-only path was false `ZERO_TESTS_DISCOVERED`

### Tools
- `edit_file` on `pom.xml` rejects non-well-formed XML and duplicate project-level Maven identity tags (`artifactId`, etc.) before write

### Docs / scoreboard
- Proof floors15 Amazon Docker remeasure = **10/15** (matches local). Gate v1.1.4 remains **8/15** until re-agent.

## 1.1.4 — 2026-08-05

Quality gate `num_tests>0`, assertive agent prompts, dependency-bump visibility.

### Quality gate
- `mvn_verify` requires exit_code=0 **and** Surefire `num_tests>0` (`ZERO_TESTS_DISCOVERED` otherwise)
- Fail-continue / system / tool copy: Goal / Unmet / Evidence / Next / Do NOT (community-grounded rewrite)

### Handover
- Rewrite `dependency_bumps` surfaced in `blocking_facts` (sticky)

### Eval wrapper
- `write-eval-reports.py` maps Amazon `--use_docker` Final-eval paths (`/data/migrated_repo`) to `owner__repo` via GitHub URL (was leaving `success: null`)

### Remeasure
- Run `runs/20260805T121600Z-v1.1.4-devstral-floors15-gate`: agent passed=6 / escalated=7 / unknown=2; Amazon maximal Docker **8/15** (`pass@1=0.533`) vs proof floors15 **10/15**. Compare: `compare-vs-floors15.html`. Regressions: `arteam`, `cloudiator`.

### Docs
- Prompt rubric under `.harness/docs/findings/`; tech-debt / architecture synced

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
