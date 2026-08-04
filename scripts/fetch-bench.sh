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

mkdir -p "$BENCH_DIR"
TMP_CSV="$(mktemp)"
cleanup() { rm -f "$TMP_CSV"; }
trap cleanup EXIT

echo "Downloading catalog: $CATALOG_URL"
curl -fsSL "$CATALOG_URL" -o "$TMP_CSV"

python3 - "$TMP_CSV" "$BENCH_DIR" "$MAX_REPOS" "$PREFER_SMALL" "${MIGBENCH_INSTANCE_IDS:-}" <<'PY'
import csv
import os
import subprocess
import sys
from pathlib import Path

csv_path, bench_dir, max_repos_s, prefer_small, explicit = sys.argv[1:6]
max_repos = int(max_repos_s)
bench = Path(bench_dir)
bench.mkdir(parents=True, exist_ok=True)

with open(csv_path, newline="", encoding="utf-8") as fh:
    rows = list(csv.DictReader(fh))

def instance_id(repo: str) -> str:
    return repo.replace("/", "__")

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
    selected = rows
    if prefer_small == "1":
        selected = sorted(selected, key=lambda r: int(r.get("num_loc") or 10**9))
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

print(f"Bench ready: {bench} ({len(selected)} instance(s))")
for row in selected:
    print(f"  - {instance_id(row['repo'])}")
PY
