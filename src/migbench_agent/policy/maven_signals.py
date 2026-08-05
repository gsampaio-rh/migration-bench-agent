"""Parse Maven/Surefire failure signals from tool output (no external eval)."""

from __future__ import annotations

import re
from typing import Any

# [INFO] -------------------< com.acme:my-module >-------------------
_MODULE_RE = re.compile(
    r"\[INFO\]\s*-+<\s*(?P<coords>[^>]+)\s*>-+",
    re.MULTILINE,
)
# [INFO] --- maven-compiler-plugin:3.11.0:compile (default-compile) @ my-module ---
_GOAL_RE = re.compile(
    r"\[INFO\]\s*---\s*(?P<plugin>[^\s:]+(?::[^\s:]+)*)"
    r"(?::(?P<goal>[^\s(]+))?\s*\([^)]*\)\s*@\s*(?P<module>\S+)\s*---",
    re.MULTILINE,
)
# Fallback simpler goal line
_GOAL_SIMPLE_RE = re.compile(
    r"\[INFO\]\s*---\s+(?P<body>.+?)\s+@\s+(?P<module>\S+)\s+---",
    re.MULTILINE,
)
_ERROR_LINE_RE = re.compile(r"^\[ERROR\]\s*(?P<body>.+)$", re.MULTILINE)
_COMPILATION_RE = re.compile(r"COMPILATION ERROR", re.IGNORECASE)
# /path/Foo.java:[12,34] cannot find symbol
_PATH_RE = re.compile(
    r"(?P<path>(?:[A-Za-z]:)?(?:/|\\)?[\w./\\-]+\.java)"
    r"(?::\[(?P<line>\d+),(?P<col>\d+)\])?"
)
# Tests run: … <<< FAILURE! — Surefire summary lines often look like:
# com.acme.AlphaTest.testOne:12 expected … <<< FAILURE!
# or AlphaTest.testOne  Time elapsed: 0.1 s  <<< FAILURE!
_SUREFIRE_FAILURE_RE = re.compile(
    r"(?P<label>(?:[a-zA-Z_]\w*\.)+[a-zA-Z_]\w*(?:#[a-zA-Z_]\w*|"
    r"\.[a-zA-Z_]\w*)?)"
    r".*?<<<\s*FAILURE!",
    re.MULTILINE,
)
# Explicit class#method form preferred when present
_CLASS_HASH_METHOD_RE = re.compile(
    r"(?P<cm>(?:[a-zA-Z_]\w*\.)+[a-zA-Z_]\w*#[a-zA-Z_]\w*)"
)


def parse_maven_error_signature(
    stdout: str = "",
    stderr: str = "",
    *,
    exit_code: int | None = None,
) -> dict[str, Any]:
    """Build a structured error_signature from Maven (or plain) failure output."""
    combined = "\n".join(part for part in (stdout or "", stderr or "") if part)
    if not combined.strip():
        return {
            "message": "empty or unparseable failure output",
            "exit_code": exit_code,
        }

    module = _extract_module(combined)
    goal = _extract_goal(combined)
    message, path = _extract_error_message_and_path(combined)

    if not message:
        # Plain non-Maven failure: first non-empty line
        for line in combined.splitlines():
            stripped = line.strip()
            if stripped:
                message = stripped
                break
        if not message:
            message = "empty or unparseable failure output"

    sig: dict[str, Any] = {"message": message}
    if module:
        sig["module"] = module
    if goal:
        sig["goal"] = goal
    if path:
        sig["path"] = path
    if exit_code is not None:
        sig["exit_code"] = exit_code
    return sig


def parse_surefire_failures(text: str, *, limit: int = 20) -> list[str]:
    """Return ordered class#method labels for Surefire <<< FAILURE! lines."""
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in _SUREFIRE_FAILURE_RE.finditer(text):
        label = _normalize_failure_label(match.group("label"))
        if not label or label in seen:
            continue
        seen.add(label)
        found.append(label)
        if len(found) >= limit:
            break
    # Prefer explicit class#method tokens appearing near FAILURE markers
    if not found:
        for match in _CLASS_HASH_METHOD_RE.finditer(text):
            label = match.group("cm")
            if label in seen:
                continue
            # Only keep if FAILURE nearby
            start = max(0, match.start() - 80)
            end = min(len(text), match.end() + 80)
            window = text[start:end]
            if "FAILURE!" not in window and "<<< FAILURE" not in window:
                continue
            seen.add(label)
            found.append(label)
            if len(found) >= limit:
                break
    return found


def enrich_failure_observation(
    observation: dict[str, Any],
    *,
    stdout: str = "",
    stderr: str = "",
    exit_code: int | None = None,
) -> dict[str, Any]:
    """Attach error_signature and surefire_failures; promote failures in tails."""
    out = dict(observation)
    combined = "\n".join(part for part in (stdout or "", stderr or "") if part)
    sig = parse_maven_error_signature(
        stdout, stderr, exit_code=exit_code
    )
    out["error_signature"] = sig
    failures = parse_surefire_failures(combined)
    if failures:
        out["surefire_failures"] = failures
        out["stdout_tail"] = _promote_surefire_in_tail(
            out.get("stdout_tail") or "",
            combined,
            failures,
        )
    return out


def summarize_failure_for_sticky(sig: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(sig, dict) or not sig:
        return None
    keep = ("module", "goal", "message", "path", "exit_code")
    return {k: sig[k] for k in keep if k in sig and sig[k] is not None}


def _extract_module(text: str) -> str | None:
    # Prefer last @ module from a goal line (nearest failure)
    goal_matches = list(_GOAL_SIMPLE_RE.finditer(text))
    if goal_matches:
        return goal_matches[-1].group("module").strip()
    mod_matches = list(_MODULE_RE.finditer(text))
    if mod_matches:
        coords = mod_matches[-1].group("coords").strip()
        if ":" in coords:
            return coords.rsplit(":", 1)[-1].strip()
        return coords
    return None


def _extract_goal(text: str) -> str | None:
    simple = list(_GOAL_SIMPLE_RE.finditer(text))
    if simple:
        body = simple[-1].group("body").strip()
        # body like: maven-compiler-plugin:3.11.0:compile (default-compile)
        token = body.split()[0] if body.split() else body
        # Prefer plugin:goal (drop version middle when 3+ colon segments)
        parts = token.split(":")
        if len(parts) >= 3:
            return f"{parts[0]}:{parts[-1]}"
        return token
    return None


def _extract_error_message_and_path(text: str) -> tuple[str, str | None]:
    # Prefer COMPILATION ERROR block
    comp_match = _COMPILATION_RE.search(text)
    if comp_match:
        message = "COMPILATION ERROR"
        path = None
        after = text[comp_match.start() :]
        for err in _ERROR_LINE_RE.finditer(after):
            body = err.group("body").strip()
            if not body:
                continue
            if body.upper().startswith("COMPILATION ERROR"):
                path_m = _PATH_RE.search(body)
                if path_m:
                    path = path_m.group("path")
                continue
            if _PATH_RE.search(body) or "cannot find symbol" in body.lower():
                message = f"COMPILATION ERROR: {body}"
                path_m = _PATH_RE.search(body)
                if path_m:
                    path = path_m.group("path")
                break
        return message, path

    # First useful [ERROR] line
    for err in _ERROR_LINE_RE.finditer(text):
        body = err.group("body").strip()
        if not body:
            continue
        if body.startswith("To see the full stack") or body.startswith("Re-run Maven"):
            continue
        if body.startswith("-> ["):
            continue
        path_m = _PATH_RE.search(body)
        if "ERROR" not in body.upper():
            body = f"ERROR: {body}"
        return body, (path_m.group("path") if path_m else None)
    return "", None


def _normalize_failure_label(raw: str) -> str:
    label = raw.strip().rstrip(":")
    # Already class#method
    if "#" in label:
        return label
    # FQN.method → FQN#method (last segment is method)
    parts = label.split(".")
    if len(parts) >= 2 and parts[-1][:1].islower():
        return ".".join(parts[:-1]) + "#" + parts[-1]
    return label


def _promote_surefire_in_tail(
    current_tail: str, full_text: str, failures: list[str]
) -> str:
    """Ensure class#method failure labels appear before download noise in tail."""
    digest_lines = ["Surefire failures:"] + [f"  - {f}" for f in failures]
    digest = "\n".join(digest_lines)
    source = current_tail or full_text
    kept: list[str] = []
    download_noise: list[str] = []
    for line in source.splitlines():
        if line.startswith("Downloading from") or line.startswith("Downloaded from"):
            if len(download_noise) < 3:
                download_noise.append(line)
            continue
        kept.append(line)
    body = "\n".join(kept[-60:]) if kept else ""
    parts = [digest]
    if body:
        parts.append(body)
    # Keep a short noise suffix so ordering vs download lines is testable,
    # but always after the failure digest.
    if download_noise:
        parts.append("\n".join(download_noise))
    return "\n".join(parts)
