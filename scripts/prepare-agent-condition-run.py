#!/usr/bin/env python3
"""Prepare a new agent-condition run by reusing a proof pipeline/handover.

Restores each workspace from baseline + artifacts/rewrite.diff (post-rewrite /
pre-agent). Never copies agent-mutated src/workspace or Amazon eval rollups.

Example:
  python3 scripts/prepare-agent-condition-run.py \\
    --source-run runs/20260804T160044Z-v1.0.0-devstral-pipeline15 \\
    --dest-run runs/20260804T-claude-vertex-pipeline15
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

PIPELINE_STAGE_DIRS = (
    "ingest",
    "characterize_baseline",
    "characterize_workspace",
    "rewrite",
    "observe",
    "ledger",
    "residual",
    "handover",
)

FORBIDDEN_DEST_ROOT = (
    "eval",
    "eval_summary.json",
    "agent_batch.jsonl",
    "agent_batch.log",
    "agent_summary.json",
    "metrics.json",
    "report.html",
    "dashboard.json",
)


def _die(msg: str, code: int = 2) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def load_instance_ids(selected_json: Path, subset: Sequence[str] | None) -> list[str]:
    if not selected_json.is_file():
        _die(f"selected JSON not found: {selected_json}")
    doc = json.loads(selected_json.read_text(encoding="utf-8"))
    ids = doc.get("instance_ids")
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        _die(f"selected JSON missing instance_ids list: {selected_json}")
    ordered = list(ids)
    if subset:
        wanted = list(subset)
        unknown = [i for i in wanted if i not in set(ordered)]
        if unknown:
            _die(
                "instance id(s) not in selected JSON: " + ", ".join(unknown)
            )
        return wanted
    return ordered


def rewrite_status(source_pkg: Path) -> str | None:
    path = source_pkg / "stages" / "rewrite" / "result.json"
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    status = doc.get("status")
    return str(status) if status is not None else None


def copy_tree(src: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)


def _normalize_text_newlines(root: Path) -> None:
    """Match pipeline snapshot semantics: read_text() universal newlines → LF on disk.

    ``rewrite.diff`` is built from LF-normalized snapshots; CRLF baselines otherwise
    fail ``patch -p1``.
    """
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if b"\x00" in raw:
            continue
        if b"\r\n" not in raw and b"\r" not in raw:
            continue
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace(
            "\r", "\n"
        )
        path.write_bytes(text.encode("utf-8"))


def restore_workspace(source_pkg: Path, dest_pkg: Path, instance_id: str) -> None:
    baseline = source_pkg / "src" / "baseline"
    if not baseline.is_dir():
        _die(f"{instance_id}: missing src/baseline")
    dest_ws = dest_pkg / "src" / "workspace"
    dest_base = dest_pkg / "src" / "baseline"
    copy_tree(baseline, dest_base)

    diff_path = source_pkg / "artifacts" / "rewrite.diff"
    status = rewrite_status(source_pkg)
    if status == "changed" and not diff_path.is_file():
        _die(
            f"{instance_id}: rewrite status=changed but artifacts/rewrite.diff "
            "missing; refusing to copy agent-mutated workspace"
        )

    copy_tree(baseline, dest_ws)
    if not diff_path.is_file():
        return

    dest_art = dest_pkg / "artifacts"
    dest_art.mkdir(parents=True, exist_ok=True)
    dest_diff = dest_art / "rewrite.diff"
    shutil.copy2(diff_path, dest_diff)
    _normalize_text_newlines(dest_ws)
    proc = subprocess.run(
        ["patch", "-p1", "--batch", "--forward", "-i", str(dest_diff)],
        cwd=dest_ws,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        _die(f"{instance_id}: patch failed (exit {proc.returncode}): {detail}")


def copy_pipeline_stages(source_pkg: Path, dest_pkg: Path) -> None:
    for stage in PIPELINE_STAGE_DIRS:
        src = source_pkg / "stages" / stage
        if not src.exists():
            continue
        copy_tree(src, dest_pkg / "stages" / stage)


def rewrite_handover_run_id(dest_pkg: Path, dest_run_id: str) -> None:
    path = dest_pkg / "stages" / "handover" / "handover.json"
    if not path.is_file():
        return
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["run_id"] = dest_run_id
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def prepare_instance(
    source_run: Path,
    dest_run: Path,
    instance_id: str,
    *,
    dest_run_id: str,
) -> None:
    source_pkg = source_run / instance_id
    if not source_pkg.is_dir():
        _die(f"instance missing from source run: {instance_id}")
    handover = source_pkg / "stages" / "handover" / "handover.json"
    if not handover.is_file():
        _die(f"{instance_id}: missing stages/handover/handover.json")

    dest_pkg = dest_run / instance_id
    if dest_pkg.exists():
        shutil.rmtree(dest_pkg)
    dest_pkg.mkdir(parents=True)

    copy_pipeline_stages(source_pkg, dest_pkg)
    restore_workspace(source_pkg, dest_pkg, instance_id)
    rewrite_handover_run_id(dest_pkg, dest_run_id)

    # Never carry Devstral agent or Amazon stage eval into the new condition.
    for junk in (dest_pkg / "agent", dest_pkg / "stages" / "eval"):
        if junk.exists():
            shutil.rmtree(junk)


def write_corpus(dest_run: Path, instance_ids: list[str], source_run: Path) -> None:
    src_corpus = source_run / "corpus.json"
    if src_corpus.is_file():
        doc: dict[str, Any] = json.loads(src_corpus.read_text(encoding="utf-8"))
    else:
        doc = {}
    doc["instance_ids"] = list(instance_ids)
    doc["count"] = len(instance_ids)
    if "repos" in doc and isinstance(doc["repos"], list):
        wanted = set(instance_ids)
        doc["repos"] = [
            r
            for r in doc["repos"]
            if isinstance(r, dict) and r.get("instance_id") in wanted
        ]
    (dest_run / "corpus.json").write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def assert_dest_clean_of_forbidden(dest_run: Path) -> None:
    for name in FORBIDDEN_DEST_ROOT:
        path = dest_run / name
        if path.exists():
            _die(f"dest must not contain {name}; remove and re-run")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="prepare-agent-condition-run",
        description=(
            "Clone proof pipeline/handover into a new agent-condition run dir; "
            "restore workspaces from baseline+rewrite.diff."
        ),
    )
    parser.add_argument("--source-run", type=Path, required=True)
    parser.add_argument("--dest-run", type=Path, required=True)
    parser.add_argument(
        "--selected-json",
        type=Path,
        default=Path("bench/selected.json"),
    )
    parser.add_argument(
        "--instance-ids",
        type=str,
        default="",
        help="Optional space-separated subset of selected.json IDs",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite dest/<instance_id>/ packages if dest already exists",
    )
    args = parser.parse_args(argv)

    source_run = args.source_run.resolve()
    dest_run = args.dest_run.resolve()
    if not source_run.is_dir():
        _die(f"source run not found: {source_run}")

    subset = args.instance_ids.split() if args.instance_ids.strip() else None
    instance_ids = load_instance_ids(args.selected_json.resolve(), subset)

    missing = [i for i in instance_ids if not (source_run / i).is_dir()]
    if missing:
        _die("instance id(s) missing from source: " + ", ".join(missing))

    if dest_run.exists():
        non_empty = any(dest_run.iterdir())
        if non_empty and not args.force:
            _die(f"dest exists and is non-empty (use --force): {dest_run}")
    else:
        dest_run.mkdir(parents=True)

    dest_run_id = dest_run.name
    for instance_id in instance_ids:
        prepare_instance(
            source_run, dest_run, instance_id, dest_run_id=dest_run_id
        )

    write_corpus(dest_run, instance_ids, source_run)

    # Do not copy forbidden rollups from source; remove if somehow present.
    for name in FORBIDDEN_DEST_ROOT:
        path = dest_run / name
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    assert_dest_clean_of_forbidden(dest_run)

    print(
        f"prepared {len(instance_ids)} packages → {dest_run} "
        f"(from {source_run.name})",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
