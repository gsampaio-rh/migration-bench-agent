#!/usr/bin/env bash
# Score a completed pipeline run with Amazon MigrationBench (official eval).
#
# Layout written under the run:
#   eval/predictions.json
#   eval/eval_config.json          # mode (minimal|maximal) + flags actually passed
#   eval/run_eval.log              # one Amazon log for the whole batch
#   eval/<instance_id>.json        # per-repo result + failure detail
#   eval/summary.json              # rollup (includes migration_bench.mode)
#
# Prerequisites:
#   - clone of https://github.com/amazon-science/MigrationBench
#   - Docker when MIGBENCH_EVAL_DOCKER=1 (default); or local Java/Maven when =0
#
# Usage:
#   MIGBENCH_MB_ROOT=/path/to/MigrationBench \
#     ./scripts/run-external-eval.sh runs/<run_id>
#
# Mode (Amazon --is_maximal_migration):
#   MIGBENCH_EVAL_MAXIMAL=1  → maximal (default; dep version check + build)
#   MIGBENCH_EVAL_MAXIMAL=0  → minimal (build + Java 17 majors + tests only)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Prefer project venv (GitPython etc.); floors15 bogus 0/15 used bare PATH python3.
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT/.venv/bin/python"
else
  PYTHON_BIN="$(command -v python3 || true)"
fi
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "error: no executable $ROOT/.venv/bin/python and python3 not on PATH" >&2
  exit 1
fi
PYTHON_BIN="$(cd "$(dirname "$PYTHON_BIN")" && pwd)/$(basename "$PYTHON_BIN")"
echo "[external-eval] python=$PYTHON_BIN"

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
# Amazon default is maximal (1). Record explicitly — the scorer log does not.
IS_MAXIMAL="${MIGBENCH_EVAL_MAXIMAL:-1}"
if [[ "$IS_MAXIMAL" != "0" && "$IS_MAXIMAL" != "1" ]]; then
  echo "error: MIGBENCH_EVAL_MAXIMAL must be 0 (minimal) or 1 (maximal), got: $IS_MAXIMAL" >&2
  exit 2
fi
if [[ "$IS_MAXIMAL" == "1" ]]; then
  EVAL_MODE="maximal"
else
  EVAL_MODE="minimal"
fi
REQUIRE_MAJOR="${MIGBENCH_EVAL_REQUIRE_MAJOR:-61}"

# Persist the exact flags before Amazon runs (source of truth for reports).
"$PYTHON_BIN" - "$EVAL_DIR/eval_config.json" "$EVAL_MODE" "$IS_MAXIMAL" "$REQUIRE_MAJOR" "$USE_DOCKER" "$WORKERS" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path

out, mode, is_max, major, docker, workers = sys.argv[1:7]
payload = {
    "migration_bench": {
        "mode": mode,
        "is_maximal_migration": is_max == "1",
        "require_compiled_java_major_version": int(major),
    },
    "use_docker": docker == "1",
    "max_workers": int(workers),
    "recorded_at": datetime.now(timezone.utc).isoformat(),
}
Path(out).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"[external-eval] wrote {out} mode={mode}")
PY

echo "[external-eval] predictions=$PRED"
echo "[external-eval] MigrationBench=$MB_ROOT"
echo "[external-eval] mode=$EVAL_MODE (is_maximal_migration=$IS_MAXIMAL)"
echo "[external-eval] output=$EVAL_DIR"

cd "$MB_ROOT"
export PYTHONPATH="${MB_ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"

ARGS=(
  --predictions_filename "$PRED"
  --max_workers "$WORKERS"
  --is_maximal_migration "$IS_MAXIMAL"
  --require_compiled_java_major_version "$REQUIRE_MAJOR"
)
if [[ "$USE_DOCKER" == "1" ]]; then
  ARGS+=(--use_docker)
fi

set +e
"$PYTHON_BIN" -m migration_bench.run_eval "${ARGS[@]}" 2>&1 | tee "$EVAL_DIR/run_eval.log"
RC=${PIPESTATUS[0]}
set -e

# Structured per-repo reports (Amazon log is boolean-only).
"$PYTHON_BIN" "$ROOT/scripts/write-eval-reports.py" "$RUN_DIR" \
  --is-maximal-migration "$IS_MAXIMAL" \
  --require-compiled-java-major-version "$REQUIRE_MAJOR"

echo "[external-eval] run_eval exit=$RC"
echo "[external-eval] mode=$EVAL_MODE"
echo "[external-eval] log=$EVAL_DIR/run_eval.log"
echo "[external-eval] per-repo JSON under $EVAL_DIR/<instance_id>.json"
exit "$RC"
