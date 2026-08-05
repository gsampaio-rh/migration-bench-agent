"""Workspace hygiene helpers: module detection and target wipe (no Maven)."""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from migbench_pipeline.util.pom_inspect import strip_xml_namespace


def has_maven_modules(root: Path) -> bool:
    """True iff ``root/pom.xml`` lists at least one non-empty ``<module>``."""
    pom = root / "pom.xml" if root.is_dir() else root
    if pom.is_dir():
        pom = pom / "pom.xml"
    if not pom.is_file():
        return False
    try:
        text = pom.read_text(encoding="utf-8", errors="replace")
        tree_root = ET.fromstring(strip_xml_namespace(text))
    except (OSError, ET.ParseError):
        return False
    modules = tree_root.find("modules")
    if modules is None:
        return False
    for module in modules.findall("module"):
        if module.text and module.text.strip():
            return True
    return False


def wipe_workspace_targets(workspace: Path) -> None:
    """Delete every ``**/target`` directory under ``workspace``."""
    if not workspace.is_dir():
        return
    # Deepest-first so nested targets are removed cleanly.
    targets = sorted(
        (p for p in workspace.rglob("target") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for target in targets:
        shutil.rmtree(target, ignore_errors=True)
