"""Deterministic dependency_latest_major heuristic via versions-maven-plugin."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from migbench_pipeline.util.maven_exec import run_maven

_MAJOR_UPDATE = re.compile(
    r"(\S+:\S+)\s+\.+?\s+(\d+)\S*\s+->\s+(\d+)\.",
    re.MULTILINE,
)


def check_dependency_latest_major(
    workspace_path: Path,
    *,
    mvn_bin: str,
    timeout_seconds: int,
) -> tuple[bool, str]:
    """Pass when no direct-dep major upgrades are reported available.

    Uses versions-maven-plugin display-dependency-updates. Fail-closed on
    tool/parse errors as criterion failure (not process crash).
    """
    command = [
        mvn_bin,
        "-B",
        "org.codehaus.mojo:versions-maven-plugin:2.16.2:display-dependency-updates",
        "-DallowMajorUpdates=true",
    ]
    try:
        completed = run_maven(
            command,
            cwd=workspace_path,
            timeout_seconds=timeout_seconds,
            label=f"deps/{workspace_path.name}",
        )
    except subprocess.TimeoutExpired:
        return False, "versions:display-dependency-updates timed out"
    except OSError as exc:
        return False, f"failed to launch Maven for dependency check: {exc}"

    output = (completed.stdout or "") + "\n" + (completed.stderr or "")
    if completed.returncode != 0:
        detail = output.strip()[-500:] or f"exit {completed.returncode}"
        return False, f"versions plugin failed: {detail}"

    major_bumps: list[str] = []
    for match in _MAJOR_UPDATE.finditer(output):
        coord, from_major, to_major = match.group(1), match.group(2), match.group(3)
        if from_major != to_major:
            major_bumps.append(f"{coord} {from_major}-> {to_major}")

    if major_bumps:
        sample = "; ".join(major_bumps[:8])
        return (
            False,
            f"{len(major_bumps)} direct dependency major update(s) available: {sample}",
        )
    return True, "no major dependency updates reported by versions-maven-plugin"
