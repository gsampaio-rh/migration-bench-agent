#!/usr/bin/env bash
# Score a completed pipeline run with Amazon MigrationBench (official eval).
#
# Layout written under the run:
#   eval/predictions.json
#   eval/run_eval.log              # one Amazon log for the whole batch
#   eval/<instance_id>.json        # per-repo result + failure detail
#   eval/summary.json              # rollup
#
# Prerequisites:
#   - clone of https://github.com/amazon-science/MigrationBench
#   - Docker when MIGBENCH_EVAL_DOCKER=1 (default); or local Java/Maven when =0
#
# Usage:
#   MIGBENCH_MB_ROOT=/path/to/MigrationBench \
#     ./scripts/run-external-eval.sh runs/<run_id>
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="${1:-}"
if [[ -z "$RUN_DIR" ]]; then
  echo "usage: $0 <run_dir>" >&2
  exit 2
fi
RUN_DIR="$(cd "$RUN_DIR" && pwd)"

MB_ROOT="${MIGBENCH_MB_ROOT:-}"
if [[ -z "$MB_ROOT" || ! -d "$MB_ROOT" ]]; then
  echo "error: set MIGBENCH_MB_ROOT to an amazon-science/MigrationBench checkout" >&2
  exit 1
fi
MB_ROOT="$(cd "$MB_ROOT" && pwd)"

EVAL_DIR="$RUN_DIR/eval"
mkdir -p "$EVAL_DIR"

# Predictions live under eval/ (not artifacts/).
"$ROOT/scripts/export-migrationbench-predictions.sh" "$RUN_DIR"
PRED="$EVAL_DIR/predictions.json"
if [[ ! -f "$PRED" ]]; then
  # export script default path — move/copy into eval/
  if [[ -f "$RUN_DIR/summary-predictions.json" ]]; then
    mv "$RUN_DIR/summary-predictions.json" "$PRED"
  else
    echo "error: missing predictions at $PRED" >&2
    exit 1
  fi
fi

USE_DOCKER="${MIGBENCH_EVAL_DOCKER:-1}"
WORKERS="${MIGBENCH_EVAL_WORKERS:-1}"

echo "[external-eval] predictions=$PRED"
echo "[external-eval] MigrationBench=$MB_ROOT"
echo "[external-eval] output=$EVAL_DIR"

cd "$MB_ROOT"
export PYTHONPATH="${MB_ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"

ARGS=(--predictions_filename "$PRED" --max_workers "$WORKERS")
if [[ "$USE_DOCKER" == "1" ]]; then
  ARGS+=(--use_docker)
fi

set +e
python3 -m migration_bench.run_eval "${ARGS[@]}" 2>&1 | tee "$EVAL_DIR/run_eval.log"
RC=${PIPESTATUS[0]}
set -e

# Structured per-repo reports (Amazon log is boolean-only).
python3 "$ROOT/scripts/write-eval-reports.py" "$RUN_DIR"

echo "[external-eval] run_eval exit=$RC"
echo "[external-eval] log=$EVAL_DIR/run_eval.log"
echo "[external-eval] per-repo JSON under $EVAL_DIR/<instance_id>.json"
exit "$RC"
