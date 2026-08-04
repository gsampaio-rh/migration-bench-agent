#!/usr/bin/env bash
# Runs entirely inside the sandbox container (Podman):
#   1) create runs/<run_id>/ and materialize HF-selected repos into /bench
#   2) pipeline through residual (eval is external — docs/external-eval.md)
# Maven cache lives in the named volume at /root/.m2 — not on the host home.
set -euo pipefail

log() {
  echo "[container-pipeline $(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"
}

export MIGBENCH_FIXTURES_DIR="${MIGBENCH_FIXTURES_DIR:-/bench}"
export MIGBENCH_BENCH_DIR="${MIGBENCH_BENCH_DIR:-/bench}"
export MIGBENCH_RUNS_ROOT="${MIGBENCH_RUNS_ROOT:-/workspace/runs}"
export MIGBENCH_VERBOSE="${MIGBENCH_VERBOSE:-1}"
export MIGBENCH_FETCH_COUNT="${MIGBENCH_FETCH_COUNT:-1}"

APP_VERSION="$(
  python3 - <<'PY'
from migbench_pipeline import __version__
print(__version__)
PY
)"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
export MIGBENCH_RUN_ID="${MIGBENCH_RUN_ID:-${STAMP}-v${APP_VERSION}}"
RUN_DIR="${MIGBENCH_RUNS_ROOT}/${MIGBENCH_RUN_ID}"
mkdir -p "$RUN_DIR/logs/stages"
FETCH_LOG="$RUN_DIR/logs/fetch.log"

log "run_dir=$RUN_DIR"
log "fetch bench into ${MIGBENCH_BENCH_DIR} (volume migbench-bench; not host home)"
log "fetch log=$FETCH_LOG"
set -o pipefail
/workspace/scripts/fetch-bench.sh 2>&1 | tee "$FETCH_LOG"

log "run pipeline through residual (OpenRewrite uses /root/.m2 volume migbench-m2)"
exec /workspace/scripts/sandbox-run.sh
