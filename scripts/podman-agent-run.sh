#!/usr/bin/env bash
# Run sequential migbench-agent inside the Podman sandbox image.
#
# Prerequisites: pipeline already produced runs/<run_id>/*/handover.json
# LLM endpoint must be reachable from the container (host network optional).
#
# Usage:
#   MIGBENCH_AGENT_BASE_URL=https://... \
#   MIGBENCH_AGENT_MODEL=RedHatAI/Devstral-Small-2-24B-Instruct-2512 \
#     ./scripts/podman-agent-run.sh runs/<run_id>
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

RUN_DIR="${1:-}"
if [[ -z "$RUN_DIR" ]]; then
  echo "usage: $0 <run_dir>" >&2
  exit 2
fi
HOST_RUN_DIR="$(cd "$RUN_DIR" && pwd)"
# Map host path under $ROOT to the /workspace mount used inside the container.
case "$HOST_RUN_DIR" in
  "$ROOT"/*) CONTAINER_RUN_DIR="/workspace/${HOST_RUN_DIR#"$ROOT"/}" ;;
  *)
    echo "error: run_dir must be under repo root ($ROOT); got $HOST_RUN_DIR" >&2
    exit 2
    ;;
esac

IMAGE="${MIGBENCH_IMAGE:-localhost/migbench-pipeline:sandbox}"

if [[ -z "${MIGBENCH_AGENT_BASE_URL:-}" ]]; then
  echo "error: MIGBENCH_AGENT_BASE_URL required" >&2
  exit 2
fi

if ! command -v podman >/dev/null 2>&1; then
  echo "error: podman not found on PATH" >&2
  exit 1
fi
if ! podman info >/dev/null 2>&1; then
  echo "error: podman engine not reachable — try: podman machine start" >&2
  exit 1
fi

# Rebuild so image matches host sources (agent scripts + package).
echo "[podman-agent] building $IMAGE …"
podman build -f Containerfile -t "$IMAGE" .

# Networking for LLM endpoint:
# - default: container bridge (works for public HTTPS base URLs)
# - MIGBENCH_PODMAN_HOST_NET=1: --network=host
# - MIGBENCH_PODMAN_HOST_GATEWAY=1: add host.containers.internal (host-local LLM)
NETWORK_ARGS=()
if [[ "${MIGBENCH_PODMAN_HOST_NET:-0}" == "1" ]]; then
  NETWORK_ARGS+=(--network=host)
elif [[ "${MIGBENCH_PODMAN_HOST_GATEWAY:-0}" == "1" ]]; then
  NETWORK_ARGS+=(--add-host=host.containers.internal:host-gateway)
fi

echo "[podman-agent] host_run_dir=$HOST_RUN_DIR"
echo "[podman-agent] container_run_dir=$CONTAINER_RUN_DIR"
echo "[podman-agent] model=${MIGBENCH_AGENT_MODEL:-"(unset)"}"
echo "[podman-agent] sequential batch via scripts/run-agent-batch.sh"

PODMAN_TTY=()
if [[ -t 0 ]]; then
  PODMAN_TTY+=(-it)
else
  PODMAN_TTY+=(-i)
fi
# shellcheck disable=SC2086
exec podman run --rm "${PODMAN_TTY[@]}" \
  --name "migbench-agent-$$" \
  ${NETWORK_ARGS[@]+"${NETWORK_ARGS[@]}"} \
  -e MIGBENCH_RUNS_ROOT=/workspace/runs \
  -e "MIGBENCH_AGENT_BASE_URL=${MIGBENCH_AGENT_BASE_URL}" \
  -e "MIGBENCH_AGENT_API_KEY=${MIGBENCH_AGENT_API_KEY:-EMPTY}" \
  -e "MIGBENCH_AGENT_MODEL=${MIGBENCH_AGENT_MODEL:-}" \
  -e "MIGBENCH_AGENT_TEMPERATURE=${MIGBENCH_AGENT_TEMPERATURE:-0.0}" \
  -e "MIGBENCH_AGENT_REQUEST_TIMEOUT=${MIGBENCH_AGENT_REQUEST_TIMEOUT:-180}" \
  -e "MIGBENCH_AGENT_CONTEXT_CHARS=${MIGBENCH_AGENT_CONTEXT_CHARS:-120000}" \
  -e "MIGBENCH_AGENT_MVN_TIMEOUT_SEC=${MIGBENCH_AGENT_MVN_TIMEOUT_SEC:-600}" \
  -e "MIGBENCH_AGENT_PROVIDER=${MIGBENCH_AGENT_PROVIDER:-openai_compatible}" \
  -e "MIGBENCH_AGENT_CONTINUE_ON_FAIL=${MIGBENCH_AGENT_CONTINUE_ON_FAIL:-1}" \
  -e "MIGBENCH_AGENT_INSTANCE_IDS=${MIGBENCH_AGENT_INSTANCE_IDS:-}" \
  -e "MIGBENCH_AGENT_BATCH_MERGE=${MIGBENCH_AGENT_BATCH_MERGE:-0}" \
  -e "MIGBENCH_VERTEX_PROJECT=${MIGBENCH_VERTEX_PROJECT:-}" \
  -e "MIGBENCH_VERTEX_REGION=${MIGBENCH_VERTEX_REGION:-}" \
  -e "MIGBENCH_VERTEX_MODEL=${MIGBENCH_VERTEX_MODEL:-}" \
  -e "MIGBENCH_VERTEX_AUTH=${MIGBENCH_VERTEX_AUTH:-}" \
  -e "MIGBENCH_VERTEX_API_KEY=${MIGBENCH_VERTEX_API_KEY:-}" \
  -e "MIGBENCH_VERTEX_MAX_TOKENS=${MIGBENCH_VERTEX_MAX_TOKENS:-}" \
  -e "MIGBENCH_VERTEX_TEMPERATURE=${MIGBENCH_VERTEX_TEMPERATURE:-}" \
  -e MAVEN_OPTS="-Dmaven.repo.local=/root/.m2/repository" \
  -v "$ROOT:/workspace:Z" \
  -v "$ROOT/runs:/workspace/runs:Z" \
  -v migbench-m2:/root/.m2:Z \
  "$IMAGE" \
  /bin/bash /workspace/scripts/run-agent-batch.sh "$CONTAINER_RUN_DIR"
