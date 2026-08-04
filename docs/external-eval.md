# External MigrationBench evaluation

This pipeline **stops at handover** (`handover.json` per repo for a residual
agent). Official MigrationBench min/max scoring is **not** implemented here.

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

### Output layout

```text
runs/<run_id>/eval/
  predictions.json           # batch input for Amazon run_eval
  run_eval.log               # one Amazon log for the whole batch
  summary.json               # rollup (success_count / failure_reasons)
  <owner>__<repo>.json       # per-repo detail (why Success=False)
```

Amazon itself only logs booleans (`Success = False`). Our wrapper adds per-repo
JSON with diagnostics: POM Java props, compiled class majors vs `{61}`, local
`mvn clean verify` exit + error tail, and structured `failure_reasons`.

Skip the local Maven re-check (faster, less detail):

```bash
MIGBENCH_EVAL_SKIP_MVN=1 ./scripts/run-external-eval.sh runs/<run_id>
# or:
python3 scripts/write-eval-reports.py runs/<run_id> --skip-mvn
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
