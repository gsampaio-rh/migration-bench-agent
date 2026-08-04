# migbench-pipeline

Deterministic MigrationBench pipeline (**v1.1.1**): ingest → OpenRewrite 8→17 → **observer** → **ledger** → **residual** → **handover** (zero LLM), then optional **`migbench-agent`** residual repair loop.

**Official scoring is a separate process after the agent:** Amazon’s
[MigrationBench](https://github.com/amazon-science/MigrationBench) `run_eval.py`
via [docs/external-eval.md](docs/external-eval.md). The agent never invokes eval.
See [docs/residual-agent.md](docs/residual-agent.md).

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

- `<instance_id>/rewrite.json` — status (`changed` / `unchanged` / `failed`)
- `<instance_id>/artifacts/rewrite.diff` — unified diff when status is `changed`

### OpenRewrite production adapter

Pinned Maven Central coordinates (no floating `RELEASE` tags):

| Coordinate | Version | Role |
|---|---|---|
| `org.openrewrite.maven:rewrite-maven-plugin` | `6.45.0` | runner |
| `org.openrewrite.recipe:rewrite-migrate-java` | `3.41.0` | Java 8→17 |
| `org.openrewrite.recipe:rewrite-spring` | `6.36.0` | Spring Boot 3.x (when POM looks like Spring) |

Default recipe stack (when `--recipe` is omitted / `UpgradeToJava17` / `auto`):

1. `org.openrewrite.java.migrate.UpgradeToJava17`
   ([OpenRewrite docs](https://docs.openrewrite.org/recipes/java/migrate/upgradetojava17); MigrationBench paper baseline arXiv:2505.09569)
2. If `pom.xml` mentions Spring Boot / Spring Framework:
   `org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_3`
   ([migrate to Spring 3 guide](https://docs.openrewrite.org/running-recipes/popular-recipe-guides/migrate-to-spring-3))

Override with a single recipe id or a comma-separated list.

Disk before/after comparison **ignores** `target/`, `.git`, IDE junk — so Maven build
output cannot mark a workspace `changed`.

```bash
migbench-rewrite --run-dir runs/<run_id>
migbench-rewrite --run-dir runs/<run_id> \
  --recipe org.openrewrite.java.migrate.UpgradeToJava17
```

Under the hood (example Spring stack):

```bash
mvn -B org.openrewrite.maven:rewrite-maven-plugin:6.45.0:run \
  -Drewrite.activeRecipes=org.openrewrite.java.migrate.UpgradeToJava17,org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_3 \
  -Drewrite.recipeArtifactCoordinates=org.openrewrite.recipe:rewrite-migrate-java:3.41.0,org.openrewrite.recipe:rewrite-spring:6.36.0
```

Requires Maven on `PATH`. Not used by `MIGBENCH_OFFLINE=1` pytest.

## Observer (feat-observer)

Deterministic post-rewrite **analysis/check** of each workspace. Emits findings
and evidence refs. **observer ≠ MigrationBench eval** — local analysis only;
official scoring is external ([docs/external-eval.md](docs/external-eval.md)).

```bash
migbench-observe --run-dir runs/<run_id>
```

```python
from pathlib import Path
from migbench_pipeline.observer.core import observe_run

report = observe_run(Path("runs/<run_id>"))
```

Per-repo artifact: `<instance_id>/observe.json`. Default checks:
`workspace_present`, `rewrite_diff_present`.

## Ledger (feat-ledger)

Durable per-instance record from **observer** evidence (before residual).

```bash
migbench-ledger --run-dir runs/<run_id>
```

Per-repo artifact: `<instance_id>/ledger.json` (`passed` iff observe status was
`ok`; findings/error passthrough; evidence refs).

## Residual (feat-residual)

Emit a JSON task graph of remaining **deterministic** work units derived from
ledger findings (warning/error) and process failures. Does not execute with LLM.

```bash
migbench-residual --run-dir runs/<run_id>
```

Per-repo artifact: `<instance_id>/residual_graph.json` (`nodes` + `edges`).
Root keeps only `summary.json`.

## Eval (external)

Pipeline **ends at residual**. Do not treat any in-repo oracle as the
MigrationBench leaderboard score.

1. Export predictions:

```bash
MIGBENCH_MB_ROOT=/path/to/MigrationBench ./scripts/run-external-eval.sh runs/<run_id>
```

Writes `eval/run_eval.log` + `eval/<repo>.json` (failure details). Full steps:
[docs/external-eval.md](docs/external-eval.md).

Datasets: [HF MigrationBench](https://huggingface.co/collections/AmazonScience/migrationbench-68125452fc21a4564b92b6c3).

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
the `migbench-bench` volume, then runs ingest→rewrite→observe→ledger→residual.
Maven lines stream as `[mvn]`; stages print elapsed seconds. Do **not** run
`fetch-bench.sh` / `mvn` on the host for real runs. Official eval is external
([docs/external-eval.md](docs/external-eval.md)).

### Run layout (timestamp + app version)

Default `run_id` is `{UTC}Z-v{app_version}`, e.g. `20260804T125130Z-v0.1.0`
(override with `MIGBENCH_RUN_ID`). Stage artifacts and logs are **per repo**:

```text
runs/<timestamp>-v<version>/
  summary.json            # thin pipeline rollup only
  eval/                   # external Amazon MigrationBench scoring
    predictions.json
    run_eval.log          # one log for the batch
    summary.json
    <owner>__<repo>.json  # per-repo success + failure_reasons

  <owner>__<repo>/        # everything for that instance
    workspace/
    baseline/
    logs/
      stages/             # ingest, characterize_*, rewrite, observe, ledger, residual, handover
      maven/              # OpenRewrite / Maven streams
    artifacts/rewrite.diff
    ingest.json
    characterize_baseline.json
    rewrite.json
    characterize_workspace.json
    observe.json
    ledger.json
    residual_graph.json
    handover.json         # single agent-facing contract
```

Environment:

| Variable | Meaning |
|---|---|
| `MIGBENCH_INSTANCE_IDS` | Instance ids for fetch and/or run (`owner__repo` or `owner/repo`) |
| `MIGBENCH_FETCH_COUNT` | How many catalog rows to materialize when ids unset (default `1` in compose) |
| `MIGBENCH_FETCH_RANDOM` | `1` = random sample of `FETCH_COUNT` from catalog (writes `bench/selected.json`) |
| `MIGBENCH_FETCH_SEED` | Optional RNG seed for random fetch (reproducible corpus) |
| `MIGBENCH_FETCH_PREFER_SMALL` | `1` (default) sort by `num_loc` when not random |
| `MIGBENCH_MAX_INSTANCES` | Cap when auto-picking run instances (default `1` in compose) |
| `MIGBENCH_RUN_ID` | Optional fixed run id (default: timestamp + `v` + app version) |
| `MIGBENCH_VERBOSE` | `1` (default) streams Maven to console; always written to `<repo>/logs/maven/` |
| `MIGBENCH_LOG_DIR` | Set per repo during rewrite (Maven logs under that package) |
| `MIGBENCH_AGENT_*` | Live agent: `BASE_URL`, `MODEL`, `API_KEY` — see `scripts/podman-agent-run.sh` |

Artifacts land under `./runs/<run_id>/<repo>/` plus root `summary.json`.
