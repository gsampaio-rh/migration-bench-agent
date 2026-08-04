#!/usr/bin/env bash
# Host entrypoint: build + run the migbench pipeline with Podman.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

IMAGE="${MIGBENCH_IMAGE:-localhost/migbench-pipeline:sandbox}"
FETCH_COUNT="${MIGBENCH_FETCH_COUNT:-1}"
VERBOSE="${MIGBENCH_VERBOSE:-1}"
MAX_INSTANCES="${MIGBENCH_MAX_INSTANCES:-1}"
FETCH_RANDOM="${MIGBENCH_FETCH_RANDOM:-0}"
FETCH_SEED="${MIGBENCH_FETCH_SEED:-}"
PREFER_SMALL="${MIGBENCH_FETCH_PREFER_SMALL:-1}"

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

echo "[podman-run] starting pipeline container (fetch + ingest→…→handover)…"
echo "[podman-run] fetch_count=$FETCH_COUNT random=$FETCH_RANDOM seed=${FETCH_SEED:-auto} prefer_small=$PREFER_SMALL"
# Allocate a TTY only when stdin is a terminal (CI / agent shells are non-TTY).
PODMAN_TTY=()
if [[ -t 0 ]]; then
  PODMAN_TTY+=(-it)
else
  PODMAN_TTY+=(-i)
fi
exec podman run --rm "${PODMAN_TTY[@]}" \
  --name "migbench-pipeline-$$" \
  -e MIGBENCH_RUNS_ROOT=/workspace/runs \
  -e MIGBENCH_FIXTURES_DIR=/bench \
  -e MIGBENCH_BENCH_DIR=/bench \
  -e MIGBENCH_VERBOSE="$VERBOSE" \
  -e MIGBENCH_FETCH_COUNT="$FETCH_COUNT" \
  -e MIGBENCH_MAX_INSTANCES="$MAX_INSTANCES" \
  -e MIGBENCH_FETCH_RANDOM="$FETCH_RANDOM" \
  -e "MIGBENCH_FETCH_SEED=$FETCH_SEED" \
  -e MIGBENCH_FETCH_PREFER_SMALL="$PREFER_SMALL" \
  -e "MIGBENCH_INSTANCE_IDS=${MIGBENCH_INSTANCE_IDS:-}" \
  -e "MIGBENCH_RUN_ID=${MIGBENCH_RUN_ID:-}" \
  -e MAVEN_OPTS="-Dmaven.repo.local=/root/.m2/repository" \
  -v "$ROOT:/workspace:Z" \
  -v "$ROOT/runs:/workspace/runs:Z" \
  -v migbench-bench:/bench:Z \
  -v migbench-m2:/root/.m2:Z \
  "$IMAGE" \
  /bin/bash /workspace/scripts/container-pipeline.sh
