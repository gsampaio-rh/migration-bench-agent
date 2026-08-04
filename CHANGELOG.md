# Changelog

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
