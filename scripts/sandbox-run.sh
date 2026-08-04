#!/usr/bin/env bash
# Full pipeline: ingest → rewrite → observe → ledger → residual → eval
# Run id = UTC timestamp + app version. Full logs under runs/<run_id>/logs/.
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
LOG_DIR="$RUN_DIR/logs"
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
  # Always append to active pipeline log (staging, then run logs/).
  if [[ -n "${PIPELINE_LOG:-}" ]]; then
    echo "$line" >>"$PIPELINE_LOG"
  fi
}

PIPELINE_LOG="$STAGING_DIR/pipeline.log"

promote_logs() {
  mkdir -p "$LOG_DIR/maven" "$LOG_DIR/stages"
  if [[ -f "$STAGING_DIR/pipeline.log" ]]; then
    cat "$STAGING_DIR/pipeline.log" >>"$LOG_DIR/pipeline.log"
  fi
  if [[ -d "$STAGING_DIR/stages" ]]; then
    cp -f "$STAGING_DIR/stages/"*.log "$LOG_DIR/stages/" 2>/dev/null || true
  fi
  PIPELINE_LOG="$LOG_DIR/pipeline.log"
  export MIGBENCH_LOG_DIR="$LOG_DIR"
  log "logs durable under $LOG_DIR"
}

write_run_meta() {
  local finished_at eval_exit total_elapsed
  finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  eval_exit="${1:-1}"
  total_elapsed="${2:-0}"
  mkdir -p "$RUN_DIR"
  python3 - "$RUN_DIR" "$RUN_ID" "$APP_VERSION" "$STARTED_AT" "$finished_at" \
    "$eval_exit" "$total_elapsed" "$BENCH_DIR" "$META_STAGES_JSONL" "${IDS[@]:-}" <<'PY'
import json
import sys
from pathlib import Path

run_dir = Path(sys.argv[1])
run_id = sys.argv[2]
app_version = sys.argv[3]
started_at = sys.argv[4]
finished_at = sys.argv[5]
eval_exit = int(sys.argv[6])
total_elapsed = int(sys.argv[7])
bench_dir = sys.argv[8]
stages_path = Path(sys.argv[9])
instance_ids = sys.argv[10:]

stages = []
if stages_path.is_file():
    for line in stages_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            stages.append(json.loads(line))

meta = {
    "run_id": run_id,
    "app_version": app_version,
    "started_at": started_at,
    "finished_at": finished_at,
    "total_elapsed_s": total_elapsed,
    "eval_exit": eval_exit,
    "instance_ids": instance_ids,
    "fixtures_dir": bench_dir,
    "stages": stages,
    "logs": {
        "pipeline": "logs/pipeline.log",
        "stages_dir": "logs/stages/",
        "maven_dir": "logs/maven/",
    },
}
(run_dir / "run_meta.json").write_text(
    json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
print(f"wrote {run_dir / 'run_meta.json'}")
PY
}

stage() {
  local name="$1"
  shift
  local start end elapsed rc stage_log
  if [[ -d "$LOG_DIR/stages" ]]; then
    stage_log="$LOG_DIR/stages/${name}.log"
  else
    mkdir -p "$STAGING_DIR/stages"
    stage_log="$STAGING_DIR/stages/${name}.log"
  fi
  : >"$stage_log"
  log "STAGE $name: start $*"
  log "STAGE $name: log=$stage_log"
  start="$(date +%s)"
  set +e
  # Combined stdout+stderr → console + stage log + pipeline log; preserve exit code.
  "$@" 2>&1 | tee -a "$stage_log" "$PIPELINE_LOG"
  rc=${PIPESTATUS[0]}
  set -e
  end="$(date +%s)"
  elapsed=$((end - start))
  log "STAGE $name: done exit=$rc elapsed=${elapsed}s"
  printf '%s\n' "{\"name\":\"$name\",\"exit\":$rc,\"elapsed_s\":$elapsed,\"log\":\"logs/stages/${name}.log\"}" \
    >>"$META_STAGES_JSONL"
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
EVAL_RC=1

log "pipeline begin run_id=$RUN_ID app_version=$APP_VERSION"
log "instances=${IDS[*]}"
log "fixtures=$BENCH_DIR runs_root=$RUNS_ROOT verbose=$MIGBENCH_VERBOSE"
log "expect slow stages: rewrite (OpenRewrite) and eval (mvn test + versions)"

INGEST_ARGS=(--runs-root "$RUNS_ROOT" --fixtures-dir "$BENCH_DIR" --run-id "$RUN_ID")
for id in "${IDS[@]}"; do
  INGEST_ARGS+=(--instance-id "$id")
done

set +e
stage ingest migbench-ingest "${INGEST_ARGS[@]}"
INGEST_RC=$?
set -e

if [[ "$INGEST_RC" -ne 0 ]]; then
  log "ingest failed — persisting available logs/meta"
  mkdir -p "$RUN_DIR/logs/stages" "$RUN_DIR/logs/maven"
  promote_logs
  write_run_meta "$INGEST_RC" "$(( $(date +%s) - PIPELINE_START ))"
  rm -rf "$STAGING_DIR"
  exit "$INGEST_RC"
fi

promote_logs

set +e
stage rewrite migbench-rewrite --run-dir "$RUN_DIR"
stage observe migbench-observe --run-dir "$RUN_DIR"
stage ledger migbench-ledger --run-dir "$RUN_DIR"
stage residual migbench-residual --run-dir "$RUN_DIR"
log "STAGE eval: Maven output also under logs/maven/*.log"
stage eval migbench-eval --run-dir "$RUN_DIR" --target-java 17
EVAL_RC=$?
set -e

TOTAL=$(( $(date +%s) - PIPELINE_START ))
log "pipeline end total_elapsed=${TOTAL}s eval_exit=$EVAL_RC"
write_run_meta "$EVAL_RC" "$TOTAL"

echo
log "Artifacts under $RUN_DIR:"
for f in \
  run_meta.json \
  logs/pipeline.log \
  ingest_manifest.json \
  rewrite_result.json \
  observer_report.json \
  ledger.json \
  residual_graph.json \
  eval_report.json
do
  if [[ -e "$RUN_DIR/$f" ]]; then
    log "  OK  $f"
  else
    log "  MISSING $f"
  fi
done
log "Stage logs: $LOG_DIR/stages/"
log "Maven logs: $LOG_DIR/maven/"

rm -rf "$STAGING_DIR"
exit "$EVAL_RC"
