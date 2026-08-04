#!/usr/bin/env bash
# Build Amazon MigrationBench predictions.json from a completed pipeline run.
# Does NOT run the oracle — only exports inputs for their run_eval.py.
#
# Usage:
#   ./scripts/export-migrationbench-predictions.sh runs/<run_id>
#   ./scripts/export-migrationbench-predictions.sh runs/<run_id> --prefer-diff
#
# Output (default):
#   <run_dir>/eval/predictions.json
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="${1:-}"
PREFER_DIFF=0
if [[ -z "$RUN_DIR" ]]; then
  echo "usage: $0 <run_dir> [--prefer-diff]" >&2
  exit 2
fi
shift || true
for arg in "$@"; do
  case "$arg" in
    --prefer-diff) PREFER_DIFF=1 ;;
    *)
      echo "error: unknown arg: $arg" >&2
      exit 2
      ;;
  esac
done

RUN_DIR="$(cd "$RUN_DIR" && pwd)"
mkdir -p "$RUN_DIR/eval"
OUT="$RUN_DIR/eval/predictions.json"

python3 - "$RUN_DIR" "$OUT" "$PREFER_DIFF" <<'PY'
import json
import sys
from pathlib import Path

run_dir = Path(sys.argv[1]).resolve()
out_path = Path(sys.argv[2])
prefer_diff = sys.argv[3] == "1"

predictions = []
for child in sorted(run_dir.iterdir()):
    if not child.is_dir() or child.name in {"logs", "artifacts", "eval"}:
        continue
    workspace = child / "src" / "workspace"
    if not workspace.is_dir():
        workspace = child / "workspace"
    if not workspace.is_dir():
        continue
    instance_id = child.name
    if "__" not in instance_id:
        print(f"warn: skip unparseable instance_id={instance_id!r}", file=sys.stderr)
        continue
    owner, repo = instance_id.split("__", 1)
    github_url = f"https://github.com/{owner}/{repo}"
    item: dict = {"github_url": github_url, "instance_id": instance_id}

    rewrite_path = child / "stages" / "rewrite" / "result.json"
    if not rewrite_path.is_file():
        rewrite_path = child / "rewrite.json"
    rewrite = {}
    if rewrite_path.is_file():
        try:
            rewrite = json.loads(rewrite_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            rewrite = {}

    diff_rel = rewrite.get("diff_path") or f"{instance_id}/artifacts/rewrite.diff"
    diff_abs = (run_dir / diff_rel).resolve()

    if prefer_diff and diff_abs.is_file():
        item["git_diff_file"] = str(diff_abs)
    elif workspace.is_dir():
        item["migrated_root_dir"] = str(workspace.resolve())
    elif diff_abs.is_file():
        item["git_diff_file"] = str(diff_abs)
    else:
        item["git_diff"] = ""
        print(
            f"warn: no workspace/diff for {instance_id}; emitting empty git_diff",
            file=sys.stderr,
        )

    predictions.append(item)

out_path.write_text(
    json.dumps(predictions, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
print(f"wrote {out_path} ({len(predictions)} prediction(s))")
for p in predictions:
    mode = (
        "git_diff_file"
        if "git_diff_file" in p
        else "migrated_root_dir"
        if "migrated_root_dir" in p
        else "git_diff"
    )
    print(f"  - {p['github_url']} via {mode}")
PY

echo
echo "Next: score with Amazon MigrationBench (official eval), e.g.:"
echo "  python run_eval.py --predictions_filename $OUT --use_docker"
echo "Details: $ROOT/docs/external-eval.md"
