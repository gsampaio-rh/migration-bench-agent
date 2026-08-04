#!/usr/bin/env bash
# Materialize MigrationBench java-selected instances into ./bench/<instance_id>.
#
# Dataset catalog: HuggingFace AmazonScience/migration-bench-java-selected (CSV).
# Each row points at a GitHub repo + base_commit; we shallow-fetch that commit.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BENCH_DIR="${MIGBENCH_BENCH_DIR:-$ROOT/bench}"
CATALOG_URL="${MIGBENCH_CATALOG_URL:-https://huggingface.co/datasets/AmazonScience/migration-bench-java-selected/resolve/main/test.csv}"
MAX_REPOS="${MIGBENCH_FETCH_COUNT:-2}"
# Prefer smaller repos for smoke runs unless explicit ids are set.
PREFER_SMALL="${MIGBENCH_FETCH_PREFER_SMALL:-1}"
# Random sample from catalog (overrides prefer-small ordering when set).
FETCH_RANDOM="${MIGBENCH_FETCH_RANDOM:-0}"
FETCH_SEED="${MIGBENCH_FETCH_SEED:-}"

mkdir -p "$BENCH_DIR"
TMP_CSV="$(mktemp)"
cleanup() { rm -f "$TMP_CSV"; }
trap cleanup EXIT

echo "Downloading catalog: $CATALOG_URL"
curl -fsSL "$CATALOG_URL" -o "$TMP_CSV"

python3 - "$TMP_CSV" "$BENCH_DIR" "$MAX_REPOS" "$PREFER_SMALL" "$FETCH_RANDOM" "$FETCH_SEED" "${MIGBENCH_INSTANCE_IDS:-}" <<'PY'
import csv
import json
import os
import random
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

(
    csv_path,
    bench_dir,
    max_repos_s,
    prefer_small,
    fetch_random,
    fetch_seed,
    explicit,
) = sys.argv[1:8]
max_repos = int(max_repos_s)
bench = Path(bench_dir)
bench.mkdir(parents=True, exist_ok=True)

with open(csv_path, newline="", encoding="utf-8") as fh:
    rows = list(csv.DictReader(fh))

def instance_id(repo: str) -> str:
    return repo.replace("/", "__")

selection_mode = "explicit"
seed_used: int | None = None
if explicit.strip():
    wanted = {x.strip() for x in explicit.replace(",", " ").split() if x.strip()}
    selected = []
    for row in rows:
        iid = instance_id(row["repo"])
        short = row["repo"].split("/")[-1]
        if iid in wanted or row["repo"] in wanted or short in wanted:
            selected.append(row)
    if not selected:
        raise SystemExit(f"error: no catalog rows matched MIGBENCH_INSTANCE_IDS={explicit!r}")
else:
    selected = list(rows)
    if fetch_random == "1":
        selection_mode = "random"
        if fetch_seed.strip():
            seed_used = int(fetch_seed)
        else:
            seed_used = int(datetime.now(timezone.utc).timestamp())
        rng = random.Random(seed_used)
        if max_repos > len(selected):
            raise SystemExit(
                f"error: MIGBENCH_FETCH_COUNT={max_repos} > catalog size {len(selected)}"
            )
        selected = rng.sample(selected, max_repos)
    else:
        if prefer_small == "1":
            selection_mode = "prefer_small"
            selected = sorted(selected, key=lambda r: int(r.get("num_loc") or 10**9))
        else:
            selection_mode = "catalog_order"
        selected = selected[:max_repos]

for row in selected:
    repo = row["repo"]
    commit = row["base_commit"]
    iid = instance_id(repo)
    dest = bench / iid
    url = f"https://github.com/{repo}.git"
    print(f"==> fetching {repo}@{commit[:12]} -> {dest}")
    if dest.exists():
        # Refresh to exact commit when possible.
        subprocess.run(["git", "-C", str(dest), "fetch", "--depth", "1", "origin", commit], check=False)
        result = subprocess.run(
            ["git", "-C", str(dest), "checkout", "--force", commit],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(f"warn: checkout failed for {iid}, recloning", file=sys.stderr)
            import shutil
            shutil.rmtree(dest)
        else:
            continue
    dest.mkdir(parents=True, exist_ok=False)
    # Shallow clone then fetch the pinned commit (may need deepen).
    clone = subprocess.run(
        ["git", "-c", "credential.helper=", "clone", "--filter=blob:none", "--no-checkout", url, str(dest)],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if clone.returncode != 0:
        print(clone.stderr or clone.stdout, file=sys.stderr)
        raise SystemExit(f"error: git clone failed for {url}")
    fetched = subprocess.run(
        ["git", "-c", "credential.helper=", "-C", str(dest), "fetch", "--depth", "1", "origin", commit],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if fetched.returncode != 0:
        print(fetched.stderr or fetched.stdout, file=sys.stderr)
        raise SystemExit(f"error: git fetch {commit} failed for {repo}")
    subprocess.run(
        ["git", "-C", str(dest), "checkout", "--force", commit],
        check=True,
    )
    # Drop .git to keep fixture trees copy-friendly and smaller.
    git_dir = dest / ".git"
    if git_dir.exists():
        import shutil
        shutil.rmtree(git_dir)
    if not (dest / "pom.xml").is_file():
        print(f"warn: {iid} has no top-level pom.xml", file=sys.stderr)

print(f"Bench ready: {bench} ({len(selected)} instance(s)) mode={selection_mode}")
instance_ids = []
for row in selected:
    iid = instance_id(row["repo"])
    instance_ids.append(iid)
    print(f"  - {iid}")

manifest = {
    "catalog_url": os.environ.get(
        "MIGBENCH_CATALOG_URL",
        "https://huggingface.co/datasets/AmazonScience/migration-bench-java-selected/resolve/main/test.csv",
    ),
    "selection_mode": selection_mode,
    "fetch_seed": seed_used,
    "count": len(instance_ids),
    "instance_ids": instance_ids,
    "repos": [
        {
            "instance_id": instance_id(row["repo"]),
            "repo": row["repo"],
            "base_commit": row.get("base_commit"),
            "num_loc": row.get("num_loc"),
        }
        for row in selected
    ],
    "recorded_at": datetime.now(timezone.utc).isoformat(),
}
manifest_path = bench / "selected.json"
manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"wrote {manifest_path}")
PY
