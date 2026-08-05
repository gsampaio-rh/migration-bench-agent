#!/usr/bin/env python3
"""Write per-repo eval JSON reports under runs/<run_id>/eval/.

Amazon MigrationBench only logs booleans. This script:
1. Parses ``eval/run_eval.log`` for Final eval Success lines
2. Diagnoses each workspace (POM Java props, class majors, optional mvn verify)
3. Writes ``eval/<instance_id>.json`` + ``eval/summary.json``
"""

from __future__ import annotations

import argparse
import ast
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
ARTIFACT_RE = re.compile(r"Could not find artifact ([^\s\\,'\"]+)")
DEP_GAP_HEADER = "didn't achieve the required versions"
REQUIRED_MAJOR = 61
STRUCTURED_REASON_CODES = frozenset(
    {
        "dep_version_gap",
        "sibling_snapshot_resolve",
        "mixed_class_majors",
        "amazon_build_failed",
        "amazon_success_false",
    }
)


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


def _instance_id_from_workspace_path(path: str) -> str | None:
    """Extract ``owner__repo`` from …/<id>/src/workspace or …/<id>/workspace."""
    parts = Path(path).parts
    if len(parts) < 2:
        return None
    if parts[-1] != "workspace":
        return None
    if len(parts) >= 3 and parts[-2] == "src":
        return parts[-3]
    return parts[-2]


def _instance_id_from_github_url(url: str) -> str | None:
    """Map ``https://github.com/owner/repo`` → ``owner__repo`` (Docker logs use /data/migrated_repo)."""
    text = (url or "").strip().rstrip("/")
    marker = "github.com/"
    idx = text.lower().find(marker)
    if idx < 0:
        return None
    rest = text[idx + len(marker) :]
    parts = [p for p in rest.split("/") if p]
    if len(parts) < 2:
        return None
    return f"{parts[0]}__{parts[1]}"


def _parse_dep_gap_line(line: str) -> list[dict] | None:
    """Parse the WARNING list-of-dicts line after a dep-gap header."""
    # Strip log prefix up to first '[' of the Python list.
    bracket = line.find("[{")
    if bracket < 0:
        bracket = line.find("[")
    if bracket < 0:
        return None
    payload = line[bracket:].strip()
    try:
        parsed = ast.literal_eval(payload)
    except (SyntaxError, ValueError):
        return None
    if not isinstance(parsed, list):
        return None
    gaps: list[dict] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        dep = item.get("dependency")
        if not isinstance(dep, str):
            continue
        gaps.append(
            {
                "dependency": dep,
                "expected-version": item.get("expected-version"),
                "transformed-version": item.get("transformed-version"),
                "valid-version-update": item.get("valid-version-update"),
            }
        )
    return gaps


def _parse_amazon_log(log_path: Path) -> dict[str, dict]:
    """Map workspace path and instance_id → amazon fields from log order."""
    if not log_path.is_file():
        return {}
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    by_key: dict[str, dict] = {}
    pending_build: tuple[bool, int] | None = None
    pending_dep_gaps: list[dict] = []
    pending_resolve_errors: list[str] = []
    expect_dep_gap_list = False

    for line in lines:
        if expect_dep_gap_list:
            expect_dep_gap_list = False
            parsed = _parse_dep_gap_line(line)
            if parsed is not None:
                pending_dep_gaps = parsed
            # Malformed line: keep going without crashing.
            continue

        if DEP_GAP_HEADER in line:
            expect_dep_gap_list = True
            continue

        if "Unable to resolve maven dependency" in line or "Could not find artifact" in line:
            for match in ARTIFACT_RE.finditer(line):
                artifact = match.group(1).rstrip(")")
                if artifact not in pending_resolve_errors:
                    pending_resolve_errors.append(artifact)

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
            github_url = final_match.group("url")
            # Docker mounts every repo at /data/migrated_repo — derive id from URL.
            instance_id = _instance_id_from_workspace_path(path) or _instance_id_from_github_url(
                github_url
            )
            record = {
                "github_url": github_url,
                "success": final_match.group("ok") == "True",
                "amazon_build_success": pending_build[0] if pending_build else None,
                "amazon_num_tests": pending_build[1] if pending_build else None,
                "raw_final_line": line.strip(),
                "log_workspace_path": path,
                "instance_id": instance_id,
                "dep_gaps": list(pending_dep_gaps),
                "resolve_errors": list(pending_resolve_errors),
            }
            # Prefer instance_id keys; shared Docker mount path must not overwrite peers.
            if instance_id:
                by_key[instance_id] = record
            elif path not in by_key:
                by_key[path] = record
            by_key[github_url] = record
            pending_build = None
            pending_dep_gaps = []
            pending_resolve_errors = []
    return by_key


def _lookup_amazon(
    amazon_by_key: dict[str, dict],
    *,
    workspace_resolved: str,
    instance_id: str,
) -> dict:
    amazon = amazon_by_key.get(workspace_resolved) or amazon_by_key.get(instance_id) or {}
    if amazon:
        return amazon
    for path, payload in amazon_by_key.items():
        if "/" not in path and "__" not in path:
            continue
        if path.endswith(f"/{instance_id}/workspace") or path.endswith(
            f"/{instance_id}/src/workspace"
        ):
            return payload
    return {}


def _failure_reasons(
    *,
    amazon_success: bool | None,
    amazon_build: bool | None,
    majors: list[int],
    mvn_exit: int | None,
    pom: dict[str, str | None],
    dep_gaps: list[dict] | None = None,
    resolve_errors: list[str] | None = None,
) -> list[dict]:
    reasons: list[dict] = []
    gaps = list(dep_gaps or [])
    resolve = list(resolve_errors or [])

    if amazon_success is False:
        reasons.append(
            {
                "code": "amazon_success_false",
                "detail": "Amazon MigrationBench Final eval Success = False",
            }
        )
    if amazon_build is False:
        reasons.append(
            {
                "code": "amazon_build_failed",
                "detail": (
                    "Amazon build_success gate failed "
                    "(mvn clean verify and/or compiled majors != {61})"
                ),
            }
        )
    if gaps:
        reasons.append(
            {
                "code": "dep_version_gap",
                "detail": "dependencies didn't achieve the required versions",
                "gaps": gaps,
            }
        )
    snapshot_artifacts = [a for a in resolve if "SNAPSHOT" in a]
    if snapshot_artifacts:
        reasons.append(
            {
                "code": "sibling_snapshot_resolve",
                "detail": "Could not find sibling/reactor SNAPSHOT artifact",
                "artifacts": snapshot_artifacts,
            }
        )
    elif resolve:
        reasons.append(
            {
                "code": "sibling_snapshot_resolve",
                "detail": "Could not find artifact during dependency:resolve",
                "artifacts": resolve,
            }
        )
    if majors and set(majors) != {REQUIRED_MAJOR}:
        reasons.append(
            {
                "code": "mixed_class_majors",
                "detail": (
                    f"compiled class majors {majors} != required {{{REQUIRED_MAJOR}}} (Java 17)"
                ),
            }
        )
    if not majors and amazon_success is False:
        reasons.append(
            {
                "code": "mixed_class_majors",
                "detail": "no compiled classes under target/classes (cannot prove Java 17)",
            }
        )
    java_ver = pom.get("java.version") or pom.get("maven.compiler.source")
    if java_ver and not any(token in java_ver for token in ("17", "21")):
        reasons.append(
            {
                "code": "amazon_build_failed",
                "detail": f"POM still targets Java {java_ver!r} (not 17)",
            }
        )
    if mvn_exit not in (None, 0):
        reasons.append(
            {
                "code": "amazon_build_failed",
                "detail": f"local mvn clean verify exited {mvn_exit}",
            }
        )
    # Drop unknown codes if any slipped in.
    return [r for r in reasons if r.get("code") in STRUCTURED_REASON_CODES]


def _resolve_migration_bench_meta(
    eval_dir: Path,
    *,
    is_maximal_cli: int | None,
    require_major_cli: int | None,
) -> dict:
    """Resolve mode from CLI > eval_config.json > env > Amazon default (maximal)."""
    config_path = eval_dir / "eval_config.json"
    from_config: dict = {}
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded.get("migration_bench"), dict):
                from_config = loaded["migration_bench"]
            elif isinstance(loaded, dict):
                from_config = loaded
        except json.JSONDecodeError:
            from_config = {}

    if is_maximal_cli is not None:
        is_maximal = bool(is_maximal_cli)
    elif "is_maximal_migration" in from_config:
        is_maximal = bool(from_config["is_maximal_migration"])
    elif from_config.get("mode") in {"maximal", "minimal"}:
        is_maximal = from_config["mode"] == "maximal"
    else:
        env_val = os.environ.get("MIGBENCH_EVAL_MAXIMAL", "1")
        is_maximal = env_val != "0"

    if require_major_cli is not None:
        require_major = int(require_major_cli)
    elif from_config.get("require_compiled_java_major_version") is not None:
        require_major = int(from_config["require_compiled_java_major_version"])
    else:
        require_major = int(
            os.environ.get("MIGBENCH_EVAL_REQUIRE_MAJOR", str(REQUIRED_MAJOR))
        )

    mode = "maximal" if is_maximal else "minimal"
    return {
        "mode": mode,
        "is_maximal_migration": is_maximal,
        "require_compiled_java_major_version": require_major,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument(
        "--skip-mvn",
        action="store_true",
        help="Do not re-run mvn clean verify (faster; weaker error detail)",
    )
    parser.add_argument("--mvn-timeout", type=int, default=900)
    parser.add_argument(
        "--is-maximal-migration",
        type=int,
        choices=(0, 1),
        default=None,
        help="1=maximal (default Amazon), 0=minimal; recorded in summary/reports",
    )
    parser.add_argument(
        "--require-compiled-java-major-version",
        type=int,
        default=None,
        help="Amazon require_compiled_java_major_version (default 61)",
    )
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve()
    eval_dir = run_dir / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    log_path = eval_dir / "run_eval.log"
    amazon_by_key = _parse_amazon_log(log_path)
    mb_meta = _resolve_migration_bench_meta(
        eval_dir,
        is_maximal_cli=args.is_maximal_migration,
        require_major_cli=args.require_compiled_java_major_version,
    )

    # Keep eval_config.json in sync when invoked standalone.
    config_path = eval_dir / "eval_config.json"
    if not config_path.is_file() or args.is_maximal_migration is not None:
        config_payload = {
            "migration_bench": mb_meta,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "source": "write-eval-reports.py",
        }
        if config_path.is_file():
            try:
                existing = json.loads(config_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    config_payload = {**existing, "migration_bench": mb_meta}
                    config_payload.setdefault(
                        "recorded_at", datetime.now(timezone.utc).isoformat()
                    )
            except json.JSONDecodeError:
                pass
        config_path.write_text(
            json.dumps(config_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    diagnose_mvn = not args.skip_mvn and os.environ.get("MIGBENCH_EVAL_SKIP_MVN", "0") != "1"
    reports: list[dict] = []
    required_major = int(mb_meta["require_compiled_java_major_version"])

    for child in sorted(run_dir.iterdir()):
        if not child.is_dir() or child.name in {"logs", "artifacts", "eval"}:
            continue
        workspace = child / "src" / "workspace"
        if not workspace.is_dir():
            workspace = child / "workspace"
        if not workspace.is_dir():
            continue
        instance_id = child.name
        workspace_resolved = str(workspace.resolve())
        amazon = _lookup_amazon(
            amazon_by_key,
            workspace_resolved=workspace_resolved,
            instance_id=instance_id,
        )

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
        dep_gaps = list(amazon.get("dep_gaps") or [])
        resolve_errors = list(amazon.get("resolve_errors") or [])
        reasons = _failure_reasons(
            amazon_success=success,
            amazon_build=amazon.get("amazon_build_success"),
            majors=majors,
            mvn_exit=mvn_exit,
            pom=pom,
            dep_gaps=dep_gaps,
            resolve_errors=resolve_errors,
        )

        report = {
            "instance_id": instance_id,
            "github_url": github_url,
            "workspace_path": workspace_resolved,
            "success": success,
            "migration_bench": mb_meta,
            "amazon": {
                "build_success": amazon.get("amazon_build_success"),
                "num_tests": amazon.get("amazon_num_tests"),
                "raw_final_line": amazon.get("raw_final_line"),
                "dep_gaps": dep_gaps,
                "resolve_errors": resolve_errors,
                "log_workspace_path": amazon.get("log_workspace_path"),
            },
            "diagnostics": {
                "pom": pom,
                "compiled_majors": majors,
                "required_major": required_major,
                "majors_match_java17": majors == [required_major],
                "mvn_clean_verify_exit": mvn_exit,
                "mvn_error_tail": mvn_error_tail,
                "failure_reasons": reasons,
            },
            "log_ref": "eval/run_eval.log",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        out = eval_dir / f"{instance_id}.json"
        out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        stage_eval = child / "stages" / "eval" / "result.json"
        stage_eval.parent.mkdir(parents=True, exist_ok=True)
        stage_eval.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        reports.append(report)
        print(f"[eval-report] wrote {out}", flush=True)

    summary = {
        "run_id": run_dir.name,
        "migration_bench": mb_meta,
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
        "config_ref": "eval/eval_config.json",
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    summary_path = eval_dir / "summary.json"
    summary_text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    summary_path.write_text(summary_text, encoding="utf-8")
    (run_dir / "eval_summary.json").write_text(summary_text, encoding="utf-8")
    print(
        f"[eval-report] wrote {summary_path} "
        f"mode={mb_meta['mode']} "
        f"({summary['success_count']}/{summary['total']} success)",
        flush=True,
    )
    try:
        from migbench_pipeline.run_layout import write_dashboard

        write_dashboard(run_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[eval-report] dashboard skip: {exc}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
