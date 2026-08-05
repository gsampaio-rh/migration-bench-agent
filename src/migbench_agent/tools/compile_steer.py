"""Steer repair next_actions from Maven error_signature (Java compile first)."""

from __future__ import annotations

from typing import Any

_JAVA_COMPILE_HINTS = (
    "cannot find symbol",
    "compilation error",
    "package does not exist",
    "incompatible types",
    "cannot access ",
    "error: ",
)


def _short_compile_hint(message: str) -> str:
    """Prefer the symbol/type clause over a long absolute path prefix."""
    text = (message or "").strip()
    if not text:
        return "compile error"
    lower = text.lower()
    for hint in (
        "cannot find symbol",
        "package does not exist",
        "incompatible types",
        "cannot access ",
    ):
        idx = lower.find(hint)
        if idx >= 0:
            snippet = text[idx:].strip()
            return snippet[:120] + ("..." if len(snippet) > 120 else "")
    if text.upper().startswith("COMPILATION ERROR"):
        return "COMPILATION ERROR"
    return text[:120] + ("..." if len(text) > 120 else "")


def workspace_relative_java_path(path: str) -> str:
    """Strip absolute run prefixes so read_file can use a workspace-relative path."""
    norm = (path or "").replace("\\", "/").strip()
    if not norm:
        return norm
    for marker in ("/src/workspace/", "src/workspace/"):
        idx = norm.find(marker)
        if idx >= 0:
            return norm[idx + len(marker) :].lstrip("/")
    if "/workspace/" in norm:
        return norm.split("/workspace/", 1)[1]
    if norm.startswith("workspace/"):
        return norm[len("workspace/") :]
    return norm.lstrip("/")


def is_java_compile_signature(error_signature: dict[str, Any] | None) -> bool:
    """True when Maven already pointed at a .java compile/symbol failure."""
    if not isinstance(error_signature, dict):
        return False
    path = str(error_signature.get("path") or "")
    if not path.replace("\\", "/").endswith(".java"):
        return False
    blob = " ".join(
        str(error_signature.get(k) or "")
        for k in ("message", "goal", "module")
    ).lower()
    if any(hint in blob for hint in _JAVA_COMPILE_HINTS):
        return True
    goal = str(error_signature.get("goal") or "").lower()
    return "compile" in goal


def maven_failure_next_actions(
    error_signature: dict[str, Any] | None = None,
    *,
    surefire_failures: list[str] | None = None,
) -> list[str]:
    """Next-action copy for mvn_verify / fail-continue (compile path first)."""
    if is_java_compile_signature(error_signature) and isinstance(
        error_signature, dict
    ):
        rel = workspace_relative_java_path(str(error_signature.get("path") or ""))
        hint = _short_compile_hint(str(error_signature.get("message") or ""))
        return [
            f"read_file `{rel}` at the failing line; fix the Java compile error"
            + (f" ({hint})" if hint else ""),
            "re-run mvn_verify after the source fix; only edit POM if compile "
            "still fails for a missing dependency",
            "do not yield until exit_code=0 and num_tests>0",
        ]
    if surefire_failures:
        shown = ", ".join(surefire_failures[:3])
        return [
            f"read Surefire failures ({shown}); fix tests then re-run mvn_verify",
            "do not yield until exit_code=0 and num_tests>0",
        ]
    return [
        "read error_signature / Surefire failures; fix then re-run mvn_verify",
        "do not yield until exit_code=0 and num_tests>0",
    ]
