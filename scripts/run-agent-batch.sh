#!/usr/bin/env bash
# Sequential migbench-agent over every instance in a pipeline run.
# Works on host or inside the Podman sandbox image.
#
# Usage:
#   MIGBENCH_AGENT_BASE_URL=https://... \
#   MIGBENCH_AGENT_MODEL=RedHatAI/Devstral-Small-2-24B-Instruct-2512 \
#     ./scripts/run-agent-batch.sh runs/<run_id>
#
# Optional:
#   MIGBENCH_AGENT_PROVIDER=openai_compatible   (default)
#   MIGBENCH_AGENT_CONTINUE_ON_FAIL=1           (default; continue after non-zero)
#   MIGBENCH_AGENT_INSTANCE_IDS="id1 id2"       (subset; default = all with handover)
#   MIGBENCH_AGENT_BATCH_MERGE=1                (keep prior jsonl rows; replace subset)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="${1:-}"
if [[ -z "$RUN_DIR" ]]; then
  echo "usage: $0 <run_dir>" >&2
  exit 2
fi
RUN_DIR="$(cd "$RUN_DIR" && pwd)"

PROVIDER="${MIGBENCH_AGENT_PROVIDER:-openai_compatible}"
CONTINUE_ON_FAIL="${MIGBENCH_AGENT_CONTINUE_ON_FAIL:-1}"
MODEL="${MIGBENCH_AGENT_MODEL:-}"
# Vertex path uses MIGBENCH_VERTEX_MODEL; fall back so summaries are not null.
if [[ -z "$MODEL" && ( "$PROVIDER" == "vertex_claude" || "$PROVIDER" == "vertex" ) ]]; then
  MODEL="${MIGBENCH_VERTEX_MODEL:-}"
fi
MERGE="${MIGBENCH_AGENT_BATCH_MERGE:-0}"
FILTER_RAW="${MIGBENCH_AGENT_INSTANCE_IDS:-}"

if [[ "$PROVIDER" == "openai_compatible" || "$PROVIDER" == "openai" || "$PROVIDER" == "live" ]]; then
  if [[ -z "${MIGBENCH_AGENT_BASE_URL:-}" ]]; then
    echo "error: MIGBENCH_AGENT_BASE_URL required for $PROVIDER" >&2
    exit 2
  fi
fi
if [[ "$PROVIDER" == "vertex_claude" || "$PROVIDER" == "vertex" ]]; then
  for var in MIGBENCH_VERTEX_PROJECT MIGBENCH_VERTEX_REGION MIGBENCH_VERTEX_MODEL MIGBENCH_VERTEX_AUTH; do
    if [[ -z "${!var:-}" ]]; then
      echo "error: $var required for $PROVIDER" >&2
      exit 2
    fi
  done
  if [[ "${MIGBENCH_VERTEX_AUTH}" == "api_key" && -z "${MIGBENCH_VERTEX_API_KEY:-}" ]]; then
    echo "error: MIGBENCH_VERTEX_API_KEY required when MIGBENCH_VERTEX_AUTH=api_key" >&2
    exit 2
  fi
fi

# Discover instance IDs (avoid heredoc-inside-process-substitution — breaks on
# some bash builds with "ambiguous redirect" and empty IDS).
IDS=()
while IFS= read -r line; do
  [[ -n "$line" ]] && IDS+=("$line")
done < <(
  RUN_DIR="$RUN_DIR" FILTER_RAW="$FILTER_RAW" python3 -c '
from pathlib import Path
import os
run = Path(os.environ["RUN_DIR"])
filter_raw = (os.environ.get("FILTER_RAW") or "").strip()
wanted = set(filter_raw.split()) if filter_raw else None

def has_handover(pkg: Path) -> bool:
    return (pkg / "stages" / "handover" / "handover.json").is_file() or (
        pkg / "handover.json"
    ).is_file()

ids = sorted(
    p.name
    for p in run.iterdir()
    if p.is_dir()
    and p.name not in {"eval", "logs", "artifacts"}
    and has_handover(p)
    and (wanted is None or p.name in wanted)
)
for i in ids:
    print(i)
if wanted is not None:
    missing = sorted(wanted - set(ids))
    if missing:
        raise SystemExit(
            "error: unknown/missing handover for: " + " ".join(missing)
        )
'
)

if [[ ${#IDS[@]} -eq 0 ]]; then
  echo "error: no instances with handover.json under $RUN_DIR" >&2
  exit 2
fi

BATCH_LOG="$RUN_DIR/agent_batch.jsonl"
SUMMARY="$RUN_DIR/agent_summary.json"
: >>"$RUN_DIR/agent_batch.log"

if [[ "$MERGE" == "1" && -f "$BATCH_LOG" ]]; then
  python3 - "$BATCH_LOG" "${IDS[@]}" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
drop = set(sys.argv[2:])
rows = []
if path.is_file():
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("instance_id") not in drop:
            rows.append(row)
path.write_text(
    "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows),
    encoding="utf-8",
)
print(f"[agent-batch] merge: kept {len(rows)} prior rows; replacing {len(drop)}")
PY
else
  : >"$BATCH_LOG"
fi

echo "[agent-batch] run_dir=$RUN_DIR"
echo "[agent-batch] provider=$PROVIDER model=${MODEL:-"(from env default)"}"
echo "[agent-batch] instances=${#IDS[@]} (sequential)${FILTER_RAW:+ filter}"
echo "[agent-batch] log=$BATCH_LOG merge=$MERGE"

for id in "${IDS[@]}"; do
  started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "[agent-batch] === $id start $started ==="
  set +e
  migbench-agent \
    --run-dir "$RUN_DIR" \
    --instance-id "$id" \
    --provider "$PROVIDER" \
    >>"$RUN_DIR/agent_batch.log" 2>&1
  rc=$?
  set -e
  finished="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  status="unknown"
  if [[ -f "$RUN_DIR/$id/agent/result.json" ]]; then
    status="$(python3 -c "import json; print(json.load(open('$RUN_DIR/$id/agent/result.json')).get('status','unknown'))")"
  fi
  python3 - "$BATCH_LOG" "$id" "$rc" "$status" "$started" "$finished" "$MODEL" "$PROVIDER" <<'PY'
import json, sys
from pathlib import Path
path, iid, rc, status, started, finished, model, provider = sys.argv[1:9]
row = {
    "instance_id": iid,
    "exit_code": int(rc),
    "status": status,
    "started_at": started,
    "finished_at": finished,
    "model": model or None,
    "provider": provider,
}
with Path(path).open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(row, sort_keys=True) + "\n")
PY
  echo "[agent-batch] === $id done status=$status exit=$rc ==="
  if [[ "$rc" -ne 0 && "$CONTINUE_ON_FAIL" != "1" ]]; then
    echo "error: agent failed for $id and MIGBENCH_AGENT_CONTINUE_ON_FAIL!=1" >&2
    exit "$rc"
  fi
done

# Rebuild summary from the full jsonl (supports merge / subset re-runs).
python3 - "$SUMMARY" "$RUN_DIR" "$BATCH_LOG" "$MODEL" "$PROVIDER" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path

summary_path = Path(sys.argv[1])
run_dir = sys.argv[2]
batch_log = Path(sys.argv[3])
model = sys.argv[4] or None
provider = sys.argv[5]
passed = failed = blocked = other = 0
for line in batch_log.read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    status = json.loads(line).get("status", "unknown")
    if status == "passed":
        passed += 1
    elif status == "blocked_input":
        blocked += 1
    elif status in {"escalated", "budget_exhausted"}:
        failed += 1
    else:
        other += 1
payload = {
    "run_dir": run_dir,
    "provider": provider,
    "model": model,
    "sequential": True,
    "passed": passed,
    "failed": failed,
    "blocked_input": blocked,
    "other": other,
    "total": passed + failed + blocked + other,
    "completed_at": datetime.now(timezone.utc).isoformat(),
    "log_ref": "agent_batch.jsonl",
}
summary_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps(payload, indent=2, sort_keys=True))
print(
    f"[agent-batch] summary={summary_path} passed={passed} failed={failed} "
    f"blocked={blocked} other={other}"
)
try:
    from migbench_pipeline.run_layout import write_dashboard
    write_dashboard(Path(run_dir))
    print(f"[agent-batch] dashboard={Path(run_dir) / 'dashboard.json'}")
except Exception as exc:  # noqa: BLE001
    print(f"[agent-batch] dashboard skip: {exc}")
PY
