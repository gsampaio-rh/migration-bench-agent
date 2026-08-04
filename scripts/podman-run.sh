#!/usr/bin/env bash
# Host entrypoint: build + run the migbench pipeline with Podman.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

IMAGE="${MIGBENCH_IMAGE:-localhost/migbench-pipeline:sandbox}"
FETCH_COUNT="${MIGBENCH_FETCH_COUNT:-1}"
VERBOSE="${MIGBENCH_VERBOSE:-1}"
MAX_INSTANCES="${MIGBENCH_MAX_INSTANCES:-1}"

if ! command -v podman >/dev/null 2>&1; then
  echo "error: podman not found on PATH" >&2
  exit 1
fi

if ! podman info >/dev/null 2>&1; then
  echo "error: podman engine not reachable — try: podman machine start" >&2
  exit 1
fi

mkdir -p "$ROOT/runs"

echo "[podman-run] building $IMAGE (Containerfile) …"
podman build -f Containerfile -t "$IMAGE" .

# Ensure named volumes exist (idempotent).
podman volume create migbench-m2 >/dev/null 2>&1 || true
podman volume create migbench-bench >/dev/null 2>&1 || true

echo "[podman-run] starting pipeline container (fetch + ingest→…→residual)…"
exec podman run --rm -it \
  --name "migbench-pipeline-$$" \
  -e MIGBENCH_RUNS_ROOT=/workspace/runs \
  -e MIGBENCH_FIXTURES_DIR=/bench \
  -e MIGBENCH_BENCH_DIR=/bench \
  -e MIGBENCH_VERBOSE="$VERBOSE" \
  -e MIGBENCH_FETCH_COUNT="$FETCH_COUNT" \
  -e MIGBENCH_MAX_INSTANCES="$MAX_INSTANCES" \
  -e "MIGBENCH_INSTANCE_IDS=${MIGBENCH_INSTANCE_IDS:-}" \
  -e "MIGBENCH_RUN_ID=${MIGBENCH_RUN_ID:-}" \
  -e MAVEN_OPTS="-Dmaven.repo.local=/root/.m2/repository" \
  -v "$ROOT:/workspace:Z" \
  -v "$ROOT/runs:/workspace/runs:Z" \
  -v migbench-bench:/bench:Z \
  -v migbench-m2:/root/.m2:Z \
  "$IMAGE" \
  /bin/bash /workspace/scripts/container-pipeline.sh
