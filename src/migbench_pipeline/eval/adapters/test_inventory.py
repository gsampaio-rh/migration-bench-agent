"""Deterministic test-method inventory from Java sources (baseline vs workspace)."""

from __future__ import annotations

import re
from pathlib import Path

_TEST_ANNOTATION = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest)\b")
# JUnit 5 methods are often package-private (no modifier).
_METHOD_DECL = re.compile(
    r"(?:(?:public|protected|private)\s+)?(?:static\s+)?(?:final\s+)?"
    r"(?:void|[\w.<>,\[\]\s]+)\s+(\w+)\s*\("
)


def collect_test_methods(tree: Path) -> set[str]:
    """Return qualified test method ids: relative/path/File.java#methodName."""
    if not tree.is_dir():
        return set()
    methods: set[str] = set()
    for java_file in sorted(tree.rglob("*.java")):
        # Prefer test trees; still scan all .java (unit tests may live oddly).
        rel = java_file.relative_to(tree).as_posix()
        if "/test/" not in f"/{rel}" and not rel.startswith("src/test/"):
            # Keep production sources out unless they look like *Test.java
            if not java_file.name.endswith("Test.java") and not java_file.name.endswith(
                "Tests.java"
            ):
                continue
        methods.update(_methods_in_file(java_file, rel))
    return methods


def _methods_in_file(path: Path, rel: str) -> set[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    found: set[str] = set()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not _TEST_ANNOTATION.search(line):
            continue
        # Method declaration is typically on the next non-empty/non-annotation lines.
        for look_ahead in lines[index + 1 : index + 8]:
            stripped = look_ahead.strip()
            if not stripped or stripped.startswith("@") or stripped.startswith("//"):
                continue
            match = _METHOD_DECL.search(stripped)
            if match:
                found.add(f"{rel}#{match.group(1)}")
            break
    return found


def compare_inventories(
    baseline_methods: set[str], workspace_methods: set[str]
) -> tuple[bool, bool, str, str]:
    """Return (methods_invariant_ok, count_non_decreasing_ok, inv_detail, count_detail)."""
    missing = sorted(baseline_methods - workspace_methods)
    invariant_ok = not missing
    if invariant_ok:
        inv_detail = (
            f"baseline_methods={len(baseline_methods)} "
            f"workspace_methods={len(workspace_methods)} (subset ok)"
        )
    else:
        sample = ", ".join(missing[:5])
        inv_detail = f"missing {len(missing)} baseline test method(s): {sample}"

    count_ok = len(workspace_methods) >= len(baseline_methods)
    count_detail = (
        f"baseline_count={len(baseline_methods)} "
        f"workspace_count={len(workspace_methods)}"
    )
    return invariant_ok, count_ok, inv_detail, count_detail
