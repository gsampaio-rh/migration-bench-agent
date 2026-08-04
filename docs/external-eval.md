# External MigrationBench evaluation

The deterministic pipeline emits `handover.json` (schema v3). Optional
`migbench-agent` repairs the workspace next. Official MigrationBench min/max
scoring is **not** part of either stage — run this eval **after** the agent
exits (the agent cannot access the scorer).

| Piece | Where |
|---|---|
| Dataset catalog | [Hugging Face MigrationBench](https://huggingface.co/collections/AmazonScience/migrationbench-68125452fc21a4564b92b6c3) (`migration-bench-java-selected`, etc.) |
| Official scorer | [amazon-science/MigrationBench](https://github.com/amazon-science/MigrationBench) (`run_eval.py`, Docker recommended) |
| Paper | [arXiv:2505.09569](https://arxiv.org/abs/2505.09569) |

## After a pipeline run

```bash
MIGBENCH_MB_ROOT=/path/to/MigrationBench \
  MIGBENCH_EVAL_DOCKER=0 \
  ./scripts/run-external-eval.sh runs/<run_id>
```

Mode (Amazon `--is_maximal_migration`; **default maximal**):

```bash
# maximal (default): build + Java 17 majors + tests + dep version check
MIGBENCH_EVAL_MAXIMAL=1 ./scripts/run-external-eval.sh runs/<run_id>

# minimal: build + Java 17 majors + tests only
MIGBENCH_EVAL_MAXIMAL=0 ./scripts/run-external-eval.sh runs/<run_id>
```

Amazon’s log does **not** print which mode ran. The wrapper records it in
`eval/eval_config.json`, `eval/summary.json` (`migration_bench.mode`), and each
per-repo JSON.

### Output layout

```text
runs/<run_id>/
  eval_summary.json          # Amazon rollup at run root (layout v2)
  eval/
    predictions.json         # batch input for Amazon run_eval
    eval_config.json         # mode=minimal|maximal + flags actually passed
    run_eval.log             # one Amazon log for the whole batch
    summary.json             # same rollup under eval/ (scorer tree)
    <owner>__<repo>.json     # per-repo detail (why Success=False)
  <id>/stages/eval/result.json  # per-repo mirror
```

Amazon itself only logs booleans (`Success = False`). Our wrapper adds per-repo
JSON with diagnostics: POM Java props, compiled class majors vs `{61}`, local
`mvn clean verify` exit + error tail, and structured `failure_reasons`.

Skip the local Maven re-check (faster, less detail):

```bash
MIGBENCH_EVAL_SKIP_MVN=1 ./scripts/run-external-eval.sh runs/<run_id>
# or:
python3 scripts/write-eval-reports.py runs/<run_id> --skip-mvn \
  --is-maximal-migration 1
```

## What we do **not** claim

- This repo has **no** in-tree MigrationBench oracle / `migbench-eval`.
- Observer / ledger / residual are local analysis for residual work — not
  MigrationBench minimal/maximal bars.

## Maximal vs hybrid (paper)

Maximal success requires dependency majors from Amazon’s reference list **and**
a green build. Paper hybrid systems use a static dep tool **plus** an agent to
fix breakages. A zero-LLM OpenRewrite-only stack should expect low maximal rates;
that is a property of the approach, not a missing local oracle.
