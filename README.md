# migbench-pipeline

Deterministic MigrationBench pipeline (v0): ingest → OpenRewrite 8→17 → **observer** → **ledger** → **residual** → oracle **eval** (dual min/max). Zero LLM.

**observer ≠ eval:** post-rewrite analysis/check is not the MigrationBench oracle. Ledger + residual run from observer evidence **before** eval.

## Ingest (feat-ingest)

Materialize one or N instances from `AmazonScience/migration-bench-java-selected` into per-run workspaces.

### Offline fixture mode (default for tests / CI)

```bash
pip install -e ".[dev]"
MIGBENCH_OFFLINE=1 pytest -q

migbench-ingest \
  --instance-id known-alpha \
  --fixtures-dir tests/fixtures/migration-bench-java-selected \
  --runs-root ./runs
```

Environment overrides:

| Variable | Meaning |
|---|---|
| `MIGBENCH_RUNS_ROOT` | Default runs root (overridden by `--runs-root`) |
| `MIGBENCH_FIXTURES_DIR` | Default fixtures directory (overridden by `--fixtures-dir`) |
| `MIGBENCH_OFFLINE` | When set, tests must not use network (enforced by test suite) |

Behavior notes:

- Missing runs root: **created** (parents included).
- Empty / duplicate / unknown instance ids: **fail**, no success manifest.
- Explicit `run_id` that already exists: **fail**, existing run left unchanged.

## Rewrite (feat-rewrite)

Apply mechanical OpenRewrite recipes (Java 8→17) to workspaces from an ingest run.

### Offline / tests

Unit tests inject a stub `RewriteRunner` (no Maven, no network):

```bash
MIGBENCH_OFFLINE=1 pytest -q
```

Library API:

```python
from pathlib import Path
from migbench_pipeline.rewrite.core import rewrite_run, DEFAULT_RECIPE_ID

result = rewrite_run(Path("runs/<run_id>"), recipe_id=DEFAULT_RECIPE_ID, runner=stub)
```

Artifacts written under the run directory:

- `rewrite_result.json` — per-workspace status (`changed` / `unchanged` / `failed`)
- `artifacts/rewrite/<instance_id>.diff` — unified diff when status is `changed`

### OpenRewrite production adapter

Default recipe: `org.openrewrite.java.migrate.UpgradeToJava17`.

Production CLI uses the Maven OpenRewrite adapter
(`migbench_pipeline.rewrite.adapters.maven_openrewrite.MavenOpenRewriteRunner`):

```bash
migbench-rewrite --run-dir runs/<run_id>
# equivalent recipe override:
migbench-rewrite --run-dir runs/<run_id> \
  --recipe org.openrewrite.java.migrate.UpgradeToJava17
```

Under the hood the adapter runs (from each workspace):

```bash
mvn -B org.openrewrite.maven:rewrite-maven-plugin:run \
  -Drewrite.activeRecipes=org.openrewrite.java.migrate.UpgradeToJava17 \
  -Drewrite.recipeArtifactCoordinates=org.openrewrite.recipe:rewrite-migrate-java:RELEASE
```

Requires Maven on `PATH`. Not used by `MIGBENCH_OFFLINE=1` pytest.

## Observer (feat-observer)

Deterministic post-rewrite **analysis/check** of each workspace. Emits findings
and evidence refs. **observer ≠ eval** — this is not the MigrationBench oracle
(min/max r1–r5). Ledger and oracle eval come later.

```bash
migbench-observe --run-dir runs/<run_id>
```

```python
from pathlib import Path
from migbench_pipeline.observer.core import observe_run

report = observe_run(Path("runs/<run_id>"))
```

Artifact: `observer_report.json`. Default checks: `workspace_present`,
`rewrite_diff_present`. Does not require or read `eval_report.json`.

## Ledger (feat-ledger)

Durable per-instance record from **observer** evidence (before eval).

```bash
migbench-ledger --run-dir runs/<run_id>
```

Artifact: `ledger.json` (`passed` iff observer status was `ok`; findings/error
passthrough; evidence refs). Does not read `eval_report.json`.

## Residual (feat-residual)

Emit a JSON task graph of remaining **deterministic** work units derived from
ledger findings (warning/error) and process failures. Does not execute with LLM.

```bash
migbench-residual --run-dir runs/<run_id>
```

Artifact: `residual_graph.json` with `nodes` + `edges` (dependency-aware enough
to order process failures before findings within an instance).

## Eval (feat-eval)

Evaluate each workspace against MigrationBench dual success bars
([arXiv:2505.09569](https://arxiv.org/abs/2505.09569)):

| Bar | Criteria |
|---|---|
| **minimal** | `build_and_test`, `class_major_version`, `test_methods_invariant`, `test_count_non_decreasing` (r1–r4) |
| **maximal** | minimal + `dependency_latest_major` (r1–r5) |

`maximal_passed` implies `minimal_passed`. Criterion failure is reported as data
(`minimal_passed`/`maximal_passed` false with `error=null`); process failures
set `error` non-null and force CLI exit 1.

Integrity preflight (manifest/workspaces) runs before the oracle. Eval reads
**only** `ingest_manifest.json` (does not open `rewrite_result.json`).

### Offline / tests

Unit tests inject a stub `EvalOracle` (no Maven, no network):

```bash
MIGBENCH_OFFLINE=1 pytest -q
```

```python
from pathlib import Path
from migbench_pipeline.eval.core import eval_run

report = eval_run(Path("runs/<run_id>"), target_java=17, oracle=stub)
```

Artifact: `eval_report.json` under the run directory.

### Production adapter (MavenMigrationBenchOracle)

CLI default:
`migbench_pipeline.eval.adapters.maven_migrationbench.MavenMigrationBenchOracle`.

Deterministic approximations of MigrationBench r1–r5 (not bit-identical to
Amazon’s unpublished scorer):

| Criterion | Behavior |
|---|---|
| `build_and_test` | `mvn -B test` in the workspace |
| `class_major_version` | All `target/classes/**/*.class` majors ≥ target Java |
| `test_methods_invariant` | Baseline `@Test` methods ⊆ workspace (source scan) |
| `test_count_non_decreasing` | Workspace test count ≥ baseline |
| `dependency_latest_major` | `versions-maven-plugin:display-dependency-updates`; fail if major bumps reported |

Baseline trees are written at ingest under
`runs/<run_id>/artifacts/baseline/<instance_id>/` (pristine copy; rewrite must
not touch them). Missing Maven or missing baseline is a per-workspace
**process** failure (`error` set, CLI exit 1). Criterion-only fails keep
`error=null`.

```bash
migbench-eval --run-dir runs/<run_id>
migbench-eval --run-dir runs/<run_id> --target-java 17
```

Eval is a **late** stage (after observer + ledger + residual). It does not author the pre-eval ledger.

## Sandbox + real run (v0.1) — Podman

Everything heavy runs **inside Podman** (not host Maven):

| Data | Where | Ephemeral? |
|---|---|---|
| Container process | `podman compose run --rm` | Yes — dies after the run |
| Bench repos | Volume `migbench-bench` → `/bench` | No (cached). `podman volume rm migbench-bench` to wipe |
| Maven `.m2` | Volume `migbench-m2` → `/root/.m2` | No (cached). `podman volume rm migbench-m2` to wipe |
| Pipeline artifacts | Host bind `./runs` | On host only for inspection (JSON + logs), not deps |

```bash
podman machine start   # once per reboot if needed
./scripts/podman-run.sh
```

`podman-run.sh` uses `podman build` + `podman run` against `Containerfile`.
Equivalent manual form:

```bash
podman build -f Containerfile -t localhost/migbench-pipeline:sandbox .
podman volume create migbench-m2 2>/dev/null || true
podman volume create migbench-bench 2>/dev/null || true
MIGBENCH_FETCH_COUNT=1 MIGBENCH_VERBOSE=1 \
  podman run --rm -it \
    -v "$PWD:/workspace:Z" -v "$PWD/runs:/workspace/runs:Z" \
    -v migbench-bench:/bench:Z -v migbench-m2:/root/.m2:Z \
    -e MIGBENCH_FETCH_COUNT -e MIGBENCH_VERBOSE \
    localhost/migbench-pipeline:sandbox \
    /bin/bash /workspace/scripts/container-pipeline.sh
```

`scripts/container-pipeline.sh` (container entrypoint) fetches HF-selected repos into
the `migbench-bench` volume, then runs ingest→rewrite→observe→ledger→residual→eval.
Maven lines stream as `[mvn]`; stages print elapsed seconds. Do **not** run
`fetch-bench.sh` / `mvn` on the host for real runs.

### Run layout (timestamp + app version)

Default `run_id` is `{UTC}Z-v{app_version}`, e.g. `20260804T125130Z-v0.1.0`
(override with `MIGBENCH_RUN_ID`). Each run directory keeps **full logs**:

```text
runs/<timestamp>-v<version>/
  run_meta.json          # version, timestamps, stage exits, log index
  logs/pipeline.log      # entire pipeline console
  logs/stages/*.log      # per-stage stdout+stderr (ingest, rewrite, …)
  logs/maven/*.log       # every Maven invocation (rewrite + oracle)
  ingest_manifest.json
  rewrite_result.json
  observer_report.json
  ledger.json
  residual_graph.json
  eval_report.json
  artifacts/baseline/…
  workspaces/…
```

Environment:

| Variable | Meaning |
|---|---|
| `MIGBENCH_INSTANCE_IDS` | Instance ids for fetch and/or run (`owner__repo` or `owner/repo`) |
| `MIGBENCH_FETCH_COUNT` | How many catalog rows to materialize when ids unset (default `1` in compose) |
| `MIGBENCH_MAX_INSTANCES` | Cap when auto-picking run instances (default `1` in compose) |
| `MIGBENCH_RUN_ID` | Optional fixed run id (default: timestamp + `v` + app version) |
| `MIGBENCH_VERBOSE` | `1` (default) streams Maven to console; always written to `logs/maven/` |
| `MIGBENCH_LOG_DIR` | Set automatically by `sandbox-run.sh` to `runs/<id>/logs` |

Artifacts land under `./runs/<run_id>/` including `eval_report.json` and `logs/`.
