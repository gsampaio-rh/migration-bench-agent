#!/usr/bin/env python3
"""Write per-repo eval JSON reports under runs/<run_id>/eval/.

Amazon MigrationBench only logs booleans. This script:
1. Parses ``eval/run_eval.log`` for Final eval Success lines
2. Diagnoses each workspace (POM Java props, class majors, optional mvn verify)
3. Writes ``eval/<instance_id>.json`` + ``eval/summary.json``
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

FINAL_EVAL_RE = re.compile(
    r"Final eval for `(?P<url>[^`]+)` \((?P<path>[^)]+)\): Success = (?P<ok>True|False)\."
)
BUILD_TESTS_RE = re.compile(
    r"Repo \(Build success, #tests\) = \((?P<build>True|False), (?P<tests>-?\d+)\)"
)
REQUIRED_MAJOR = 61


def _read_pom_java_props(pom: Path) -> dict[str, str | None]:
    if not pom.is_file():
        return {"java.version": None, "maven.compiler.source": None, "maven.compiler.target": None}
    text = pom.read_text(encoding="utf-8", errors="replace")
    # Strip default namespace for simple finds.
    try:
        root = ET.fromstring(re.sub(r'\sxmlns="[^"]+"', "", text, count=1))
    except ET.ParseError:
        return {"java.version": None, "maven.compiler.source": None, "maven.compiler.target": None}

    props: dict[str, str | None] = {
        "java.version": None,
        "maven.compiler.source": None,
        "maven.compiler.target": None,
    }
    for prop in root.findall(".//properties"):
        for child in list(prop):
            tag = child.tag.split("}")[-1]
            if tag in props and child.text:
                props[tag] = child.text.strip()
    return props


def _class_majors(workspace: Path) -> list[int]:
    majors: set[int] = set()
    for path in workspace.glob("**/target/classes/**/*.class"):
        if path.name == "module-info.class":
            continue
        data = path.read_bytes()
        if len(data) >= 8 and data[:4] == b"\xca\xfe\xba\xbe":
            majors.add(int.from_bytes(data[6:8], "big"))
    return sorted(majors)


def _mvn_verify(workspace: Path, timeout: int) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            ["mvn", "-B", "clean", "verify"],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "mvn clean verify timed out"
    except OSError as exc:
        return 127, f"failed to launch mvn: {exc}"
    combined = (completed.stdout or "") + (completed.stderr or "")
    # Keep the useful error block.
    lines = combined.splitlines()
    error_lines = [ln for ln in lines if "ERROR" in ln or "FAILURE" in ln]
    tail = "\n".join((error_lines[-40:] if error_lines else lines[-40:]))
    return completed.returncode, tail


def _parse_amazon_log(log_path: Path) -> dict[str, dict]:
    """Map absolute workspace path → amazon fields from log order."""
    if not log_path.is_file():
        return {}
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    by_path: dict[str, dict] = {}
    pending_build: tuple[bool, int] | None = None
    for line in lines:
        build_match = BUILD_TESTS_RE.search(line)
        if build_match:
            pending_build = (
                build_match.group("build") == "True",
                int(build_match.group("tests")),
            )
            continue
        final_match = FINAL_EVAL_RE.search(line)
        if final_match:
            path = final_match.group("path")
            by_path[path] = {
                "github_url": final_match.group("url"),
                "success": final_match.group("ok") == "True",
                "amazon_build_success": pending_build[0] if pending_build else None,
                "amazon_num_tests": pending_build[1] if pending_build else None,
                "raw_final_line": line.strip(),
            }
            pending_build = None
    return by_path


def _failure_reasons(
    *,
    amazon_success: bool | None,
    amazon_build: bool | None,
    majors: list[int],
    mvn_exit: int | None,
    pom: dict[str, str | None],
) -> list[str]:
    reasons: list[str] = []
    if amazon_success is False:
        reasons.append("Amazon MigrationBench Final eval Success = False")
    if amazon_build is False:
        reasons.append(
            "Amazon build_success gate failed "
            "(mvn clean verify and/or compiled majors != {61})"
        )
    if majors and set(majors) != {REQUIRED_MAJOR}:
        reasons.append(
            f"compiled class majors {majors} != required {{{REQUIRED_MAJOR}}} (Java 17)"
        )
    if not majors:
        reasons.append("no compiled classes under target/classes (cannot prove Java 17)")
    java_ver = pom.get("java.version") or pom.get("maven.compiler.source")
    if java_ver and not any(token in java_ver for token in ("17", "21")):
        reasons.append(f"POM still targets Java {java_ver!r} (not 17)")
    if mvn_exit not in (None, 0):
        reasons.append(f"local mvn clean verify exited {mvn_exit}")
    return reasons


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument(
        "--skip-mvn",
        action="store_true",
        help="Do not re-run mvn clean verify (faster; weaker error detail)",
    )
    parser.add_argument("--mvn-timeout", type=int, default=900)
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve()
    eval_dir = run_dir / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    log_path = eval_dir / "run_eval.log"
    amazon_by_path = _parse_amazon_log(log_path)

    diagnose_mvn = not args.skip_mvn and os.environ.get("MIGBENCH_EVAL_SKIP_MVN", "0") != "1"
    reports: list[dict] = []

    for child in sorted(run_dir.iterdir()):
        if not child.is_dir() or child.name in {"logs", "artifacts", "eval"}:
            continue
        workspace = child / "workspace"
        if not workspace.is_dir():
            continue
        instance_id = child.name
        workspace_resolved = str(workspace.resolve())
        amazon = amazon_by_path.get(workspace_resolved, {})
        # Also match by suffix if Amazon path differs slightly.
        if not amazon:
            for path, payload in amazon_by_path.items():
                if path.endswith(f"/{instance_id}/workspace"):
                    amazon = payload
                    break

        pom = _read_pom_java_props(workspace / "pom.xml")
        majors = _class_majors(workspace)
        mvn_exit: int | None = None
        mvn_error_tail: str | None = None
        if diagnose_mvn:
            print(f"[eval-report] diagnosing {instance_id} (mvn clean verify)…", flush=True)
            mvn_exit, mvn_error_tail = _mvn_verify(workspace, args.mvn_timeout)
            majors = _class_majors(workspace) or majors

        owner_repo = instance_id.replace("__", "/", 1) if "__" in instance_id else instance_id
        github_url = amazon.get("github_url") or f"https://github.com/{owner_repo}"
        success = amazon.get("success")
        reasons = _failure_reasons(
            amazon_success=success,
            amazon_build=amazon.get("amazon_build_success"),
            majors=majors,
            mvn_exit=mvn_exit,
            pom=pom,
        )

        report = {
            "instance_id": instance_id,
            "github_url": github_url,
            "workspace_path": workspace_resolved,
            "success": success,
            "amazon": {
                "build_success": amazon.get("amazon_build_success"),
                "num_tests": amazon.get("amazon_num_tests"),
                "raw_final_line": amazon.get("raw_final_line"),
            },
            "diagnostics": {
                "pom": pom,
                "compiled_majors": majors,
                "required_major": REQUIRED_MAJOR,
                "majors_match_java17": majors == [REQUIRED_MAJOR],
                "mvn_clean_verify_exit": mvn_exit,
                "mvn_error_tail": mvn_error_tail,
                "failure_reasons": reasons,
            },
            "log_ref": "eval/run_eval.log",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        out = eval_dir / f"{instance_id}.json"
        out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        reports.append(report)
        print(f"[eval-report] wrote {out}", flush=True)

    summary = {
        "run_id": run_dir.name,
        "success_count": sum(1 for r in reports if r.get("success") is True),
        "total": len(reports),
        "repos": [
            {
                "instance_id": r["instance_id"],
                "success": r.get("success"),
                "failure_reasons": r["diagnostics"]["failure_reasons"],
            }
            for r in reports
        ],
        "log_ref": "eval/run_eval.log",
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    summary_path = eval_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"[eval-report] wrote {summary_path} "
        f"({summary['success_count']}/{summary['total']} success)",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
