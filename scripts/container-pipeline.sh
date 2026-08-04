#!/usr/bin/env bash
# Runs entirely inside the sandbox container (Podman):
#   1) materialize HF-selected repos into /bench (named volume)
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

log "fetch bench into ${MIGBENCH_BENCH_DIR} (volume migbench-bench; not host home)"
/workspace/scripts/fetch-bench.sh

log "run pipeline through residual (OpenRewrite uses /root/.m2 volume migbench-m2)"
exec /workspace/scripts/sandbox-run.sh
