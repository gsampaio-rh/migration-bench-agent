"""Static checks: ingest surface must not depend on LLM clients."""

from __future__ import annotations

import ast
from pathlib import Path

BANNED_MODULES = {
    "openai",
    "anthropic",
    "langchain",
    "langchain_core",
    "langchain_community",
    "litellm",
    "ollama",
    "transformers",
}

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "migbench_pipeline"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_no_llm_client_imports_in_package() -> None:
    py_files = list(SRC_ROOT.rglob("*.py"))
    assert py_files, "expected package source files"
    offenders: list[str] = []
    for path in py_files:
        banned = _imported_modules(path) & BANNED_MODULES
        for module in sorted(banned):
            offenders.append(f"{path.relative_to(SRC_ROOT.parent)}:{module}")
    assert offenders == []


def test_pyproject_has_no_llm_dependencies() -> None:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8").lower()
    for module in BANNED_MODULES:
        assert module not in text, f"banned dependency mentioned in pyproject: {module}"
