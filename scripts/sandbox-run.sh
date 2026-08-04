#!/usr/bin/env bash
# Pipeline: ingest → characterize_baseline → rewrite → characterize_workspace
#           → observe → ledger → residual → handover
# Official MigrationBench scoring is external (see docs/external-eval.md).
# Run id = UTC timestamp + app version.
# Stage logs live under each repo: <run>/<instance_id>/logs/stages/*.log
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BENCH_DIR="${MIGBENCH_FIXTURES_DIR:-/bench}"
RUNS_ROOT="${MIGBENCH_RUNS_ROOT:-$ROOT/runs}"
MAX_DEFAULT_INSTANCES="${MIGBENCH_MAX_INSTANCES:-2}"
export MIGBENCH_VERBOSE="${MIGBENCH_VERBOSE:-1}"

APP_VERSION="$(
  python3 - <<'PY'
from migbench_pipeline import __version__
print(__version__)
PY
)"
STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN_ID="${MIGBENCH_RUN_ID:-${STAMP}-v${APP_VERSION}}"
RUN_DIR="$RUNS_ROOT/$RUN_ID"
STAGING_DIR="$RUNS_ROOT/.staging-${RUN_ID}"
META_STAGES_JSONL="$STAGING_DIR/stages.jsonl"

mkdir -p "$RUNS_ROOT" "$STAGING_DIR"
: >"$STAGING_DIR/pipeline.log"
: >"$META_STAGES_JSONL"

log() {
  local ts line
  ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  line="[sandbox $ts] $*"
  echo "$line"
  if [[ -n "${PIPELINE_LOG:-}" ]]; then
    echo "$line" >>"$PIPELINE_LOG"
  fi
}

PIPELINE_LOG="$STAGING_DIR/pipeline.log"

write_run_summary() {
  local finished_at pipeline_exit total_elapsed
  finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  pipeline_exit="${1:-1}"
  total_elapsed="${2:-0}"
  mkdir -p "$RUN_DIR"
  python3 - "$RUN_DIR" "$RUN_ID" "$APP_VERSION" "$STARTED_AT" "$finished_at" \
    "$pipeline_exit" "$total_elapsed" "$META_STAGES_JSONL" <<'PY'
import json
import sys
from pathlib import Path

from migbench_pipeline.run_layout import write_summary

run_dir = Path(sys.argv[1])
run_id = sys.argv[2]
app_version = sys.argv[3]
started_at = sys.argv[4]
finished_at = sys.argv[5]
pipeline_exit = int(sys.argv[6])
total_elapsed = int(sys.argv[7])
stages_path = Path(sys.argv[8])

stages = []
if stages_path.is_file():
    for line in stages_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            stages.append(json.loads(line))

summary = write_summary(
    run_dir,
    run_id=run_id,
    pipeline_exit=pipeline_exit,
    extra={
        "app_version": app_version,
        "started_at": started_at,
        "finished_at": finished_at,
        "total_elapsed_s": total_elapsed,
        "ends_at": "handover",
        "stages": stages,
        "external_eval": "docs/external-eval.md",
    },
)
print(f"wrote {run_dir / 'summary.json'} repos={len(summary.get('repos') or [])}")
PY
}

# Fan-out a shared stage log (ingest) into every repo package.
fanout_stage_log() {
  local name="$1"
  local src="$2"
  local id dest
  [[ -f "$src" ]] || return 0
  for id in "${IDS[@]}"; do
    dest="$RUN_DIR/$id/logs/stages/${name}.log"
    mkdir -p "$(dirname "$dest")"
    cp -f "$src" "$dest"
  done
}

# Run one stage for one repo; log under <repo>/logs/stages/<name>.log
stage_repo() {
  local instance_id="$1"
  local name="$2"
  shift 2
  local start end elapsed rc stage_log rel_log
  stage_log="$RUN_DIR/$instance_id/logs/stages/${name}.log"
  rel_log="${instance_id}/logs/stages/${name}.log"
  mkdir -p "$(dirname "$stage_log")"
  : >"$stage_log"
  log "STAGE $name [$instance_id]: start $*"
  log "STAGE $name [$instance_id]: log=$rel_log"
  start="$(date +%s)"
  set +e
  "$@" 2>&1 | tee -a "$stage_log" "$PIPELINE_LOG"
  rc=${PIPESTATUS[0]}
  set -e
  end="$(date +%s)"
  elapsed=$((end - start))
  log "STAGE $name [$instance_id]: done exit=$rc elapsed=${elapsed}s"
  printf '%s\n' \
    "{\"name\":\"$name\",\"instance_id\":\"$instance_id\",\"exit\":$rc,\"elapsed_s\":$elapsed,\"log\":\"$rel_log\"}" \
    >>"$META_STAGES_JSONL"
  return "$rc"
}

# One-shot stage (ingest creates the whole run); then fan-out log per repo.
stage_ingest() {
  local name="ingest"
  local start end elapsed rc stage_log
  mkdir -p "$STAGING_DIR/stages"
  stage_log="$STAGING_DIR/stages/${name}.log"
  : >"$stage_log"
  log "STAGE $name: start $*"
  log "STAGE $name: log=staging (fan-out to each <repo>/logs/stages/ after success)"
  start="$(date +%s)"
  set +e
  "$@" 2>&1 | tee -a "$stage_log" "$PIPELINE_LOG"
  rc=${PIPESTATUS[0]}
  set -e
  end="$(date +%s)"
  elapsed=$((end - start))
  log "STAGE $name: done exit=$rc elapsed=${elapsed}s"
  if [[ "$rc" -eq 0 ]]; then
    fanout_stage_log "$name" "$stage_log"
    for id in "${IDS[@]}"; do
      printf '%s\n' \
        "{\"name\":\"$name\",\"instance_id\":\"$id\",\"exit\":0,\"elapsed_s\":$elapsed,\"log\":\"${id}/logs/stages/${name}.log\"}" \
        >>"$META_STAGES_JSONL"
    done
  else
    printf '%s\n' \
      "{\"name\":\"$name\",\"exit\":$rc,\"elapsed_s\":$elapsed,\"log\":\"staging/stages/${name}.log\"}" \
      >>"$META_STAGES_JSONL"
  fi
  return "$rc"
}

if [[ ! -d "$BENCH_DIR" ]]; then
  echo "error: bench fixtures dir missing: $BENCH_DIR" >&2
  echo "hint: use ./scripts/podman-run.sh (fetch inside Podman volume)" >&2
  exit 1
fi

if [[ "$BENCH_DIR" == "/bench" && ! -d "/bench" && -d "$ROOT/bench" ]]; then
  BENCH_DIR="$ROOT/bench"
fi

if [[ -z "$(find "$BENCH_DIR" -mindepth 1 -maxdepth 1 -type d ! -name '.git' 2>/dev/null | head -1)" ]]; then
  echo "error: no instance directories under $BENCH_DIR — run ./scripts/podman-run.sh" >&2
  exit 1
fi

resolve_instance_ids() {
  if [[ -n "${MIGBENCH_INSTANCE_IDS:-}" ]]; then
    # shellcheck disable=SC2206
    IDS=(${MIGBENCH_INSTANCE_IDS//,/ })
    return
  fi
  mapfile -t IDS < <(
    find "$BENCH_DIR" -mindepth 1 -maxdepth 1 -type d ! -name '.git' \
      | while read -r dir; do
          if [[ -f "$dir/pom.xml" ]]; then
            basename "$dir"
          fi
        done \
      | sort \
      | head -n "$MAX_DEFAULT_INSTANCES"
  )
  if [[ ${#IDS[@]} -eq 0 ]]; then
    echo "error: no Maven projects (pom.xml) found under $BENCH_DIR" >&2
    exit 1
  fi
}

resolve_instance_ids
PIPELINE_START="$(date +%s)"
PIPELINE_RC=1

log "pipeline begin run_id=$RUN_ID app_version=$APP_VERSION"
log "instances=${IDS[*]}"
log "fixtures=$BENCH_DIR runs_root=$RUNS_ROOT verbose=$MIGBENCH_VERBOSE"
log "stages: ingest→characterize_baseline→rewrite→characterize_workspace→observe→ledger→residual→handover"
log "stage logs: <run>/<instance_id>/logs/stages/ (no run-root logs/)"
log "expect slow stages: characterize + rewrite (Maven / OpenRewrite)"

INGEST_ARGS=(--runs-root "$RUNS_ROOT" --fixtures-dir "$BENCH_DIR" --run-id "$RUN_ID")
for id in "${IDS[@]}"; do
  INGEST_ARGS+=(--instance-id "$id")
done

set +e
stage_ingest migbench-ingest "${INGEST_ARGS[@]}"
INGEST_RC=$?
set -e

if [[ "$INGEST_RC" -ne 0 ]]; then
  log "ingest failed — persisting summary if any packages exist"
  write_run_summary "$INGEST_RC" "$(( $(date +%s) - PIPELINE_START ))"
  rm -rf "$STAGING_DIR"
  exit "$INGEST_RC"
fi

PIPELINE_RC=0
for id in "${IDS[@]}"; do
  set +e
  stage_repo "$id" characterize_baseline migbench-characterize \
    --run-dir "$RUN_DIR" --target baseline --instance-id "$id"
  rc=$?
  set -e
  if [[ "$rc" -ne 0 ]]; then PIPELINE_RC=$rc; fi

  set +e
  stage_repo "$id" rewrite migbench-rewrite \
    --run-dir "$RUN_DIR" --instance-id "$id"
  rc=$?
  set -e
  if [[ "$rc" -ne 0 ]]; then PIPELINE_RC=$rc; fi

  set +e
  stage_repo "$id" characterize_workspace migbench-characterize \
    --run-dir "$RUN_DIR" --target workspace --instance-id "$id"
  rc=$?
  set -e
  if [[ "$rc" -ne 0 ]]; then PIPELINE_RC=$rc; fi

  for pair in \
    "observe:migbench-observe" \
    "ledger:migbench-ledger" \
    "residual:migbench-residual" \
    "handover:migbench-handover"
  do
    name="${pair%%:*}"
    cmd="${pair##*:}"
    set +e
    stage_repo "$id" "$name" "$cmd" --run-dir "$RUN_DIR" --instance-id "$id"
    rc=$?
    set -e
    if [[ "$rc" -ne 0 ]]; then
      PIPELINE_RC=$rc
    fi
  done
done

TOTAL=$(( $(date +%s) - PIPELINE_START ))
log "pipeline end total_elapsed=${TOTAL}s pipeline_exit=$PIPELINE_RC (stopped at handover)"
write_run_summary "$PIPELINE_RC" "$TOTAL"

echo
log "Artifacts under $RUN_DIR:"
if [[ -f "$RUN_DIR/summary.json" ]]; then
  log "  OK  summary.json"
else
  log "  MISSING summary.json"
fi
if [[ -d "$RUN_DIR/logs" ]]; then
  log "  WARN unexpected run-root logs/ (should be per-repo only)"
fi
for repo in "$RUN_DIR"/*/workspace; do
  [[ -d "$repo" ]] || continue
  pkg="$(dirname "$repo")"
  id="$(basename "$pkg")"
  log "  OK  ${id}/{workspace,baseline,logs/stages,logs/maven,artifacts,*.json}"
done
log "Official MigrationBench eval is external — see docs/external-eval.md"
log "  ./scripts/export-migrationbench-predictions.sh $RUN_DIR"

rm -rf "$STAGING_DIR"
exit "$PIPELINE_RC"
