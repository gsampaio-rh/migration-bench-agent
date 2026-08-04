"""Run Maven with progress logging (streaming + optional run-dir log files)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path


def maven_verbose_enabled() -> bool:
    """Default on; set MIGBENCH_VERBOSE=0 to silence console Maven streaming."""
    return os.environ.get("MIGBENCH_VERBOSE", "1") != "0"


def run_log_dir() -> Path | None:
    """Directory for durable Maven logs (``MIGBENCH_LOG_DIR``), if set."""
    raw = os.environ.get("MIGBENCH_LOG_DIR", "").strip()
    if not raw:
        return None
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_maven(
    command: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    label: str,
) -> subprocess.CompletedProcess[str]:
    """Execute a Maven command, streaming to console and/or run logs."""
    started = time.monotonic()
    cmd_display = " ".join(command)
    log_path = _maven_log_path(label)
    _log(f"{label}: start cwd={cwd}")
    _log(f"{label}: cmd={cmd_display}")
    if log_path is not None:
        _log(f"{label}: log_file={log_path}")
    _log(
        f"{label}: note=first Maven resolve can take several minutes "
        "(plugin/deps download); later runs reuse the m2 volume"
    )
    _append_log_file(
        log_path,
        f"=== start {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} ===\n"
        f"cwd={cwd}\ncmd={cmd_display}\n\n",
    )

    try:
        if maven_verbose_enabled():
            completed = _run_streaming(
                command,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
                label=label,
                log_path=log_path,
            )
        else:
            completed = _run_captured(
                command,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
                label=label,
                log_path=log_path,
            )
    except subprocess.TimeoutExpired:
        _append_log_file(log_path, f"\n=== TIMEOUT after {timeout_seconds}s ===\n")
        _log(f"{label}: TIMEOUT after {timeout_seconds}s")
        raise
    except OSError:
        _append_log_file(log_path, "\n=== failed to launch ===\n")
        _log(f"{label}: failed to launch")
        raise

    _log_finish(label, started, completed.returncode)
    _append_log_file(
        log_path,
        f"\n=== done exit={completed.returncode} "
        f"elapsed={time.monotonic() - started:.1f}s ===\n",
    )
    return completed


def _run_captured(
    command: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    label: str,
    log_path: Path | None,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    combined = (completed.stdout or "") + (completed.stderr or "")
    _append_log_file(log_path, combined)
    return completed


def _run_streaming(
    command: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    label: str,
    log_path: Path | None,
) -> subprocess.CompletedProcess[str]:
    started = time.monotonic()
    chunks: list[str] = []
    with subprocess.Popen(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    ) as proc:
        assert proc.stdout is not None
        deadline = started + timeout_seconds
        while True:
            if time.monotonic() > deadline:
                proc.kill()
                raise subprocess.TimeoutExpired(command, timeout_seconds)
            line = proc.stdout.readline()
            if line:
                chunks.append(line)
                sys.stderr.write(f"  [mvn] {line}")
                sys.stderr.flush()
                _append_log_file(log_path, line)
                continue
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        rest = proc.stdout.read()
        if rest:
            chunks.append(rest)
            for part in rest.splitlines(keepends=True):
                sys.stderr.write(f"  [mvn] {part}")
                _append_log_file(log_path, part)
            sys.stderr.flush()
        returncode = proc.wait(timeout=5)

    return subprocess.CompletedProcess(
        args=command,
        returncode=returncode,
        stdout="".join(chunks),
        stderr="",
    )


def _maven_log_path(label: str) -> Path | None:
    root = run_log_dir()
    if root is None:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_") or "maven"
    path = root / "maven" / f"{safe}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _append_log_file(path: Path | None, text: str) -> None:
    if path is None or not text:
        return
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)


def _log_finish(label: str, started: float, returncode: int) -> None:
    elapsed = time.monotonic() - started
    _log(f"{label}: done exit={returncode} elapsed={elapsed:.1f}s")


def _log(message: str) -> None:
    print(f"[migbench] {message}", file=sys.stderr, flush=True)
