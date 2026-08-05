"""Deterministic POM / classfile inspection helpers (no Maven)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path


def strip_xml_namespace(text: str) -> str:
    return re.sub(r'\sxmlns="[^"]+"', "", text, count=1)


_PROJECT_SINGLETON_TAGS = frozenset(
    {
        "modelVersion",
        "groupId",
        "artifactId",
        "version",
        "packaging",
        "parent",
    }
)


def validate_pom_text(text: str) -> str | None:
    """Return an error message if POM text is unsafe to write, else None.

    Checks well-formed XML, ``<project>`` root, and no duplicate direct
    children for Maven identity tags (still well-formed XML can break Maven).
    """
    try:
        root = ET.fromstring(strip_xml_namespace(text))
    except ET.ParseError as exc:
        return f"edit rejected: POM not well-formed XML ({exc})"
    tag = root.tag.split("}")[-1]
    if tag != "project":
        return "edit rejected: POM root must be <project>"
    counts: dict[str, int] = {}
    for child in list(root):
        child_tag = child.tag.split("}")[-1]
        if child_tag not in _PROJECT_SINGLETON_TAGS:
            continue
        counts[child_tag] = counts.get(child_tag, 0) + 1
        if counts[child_tag] > 1:
            return f"edit rejected: duplicate <{child_tag}> under <project>"
    return None


def read_pom_java_props(pom: Path) -> dict[str, str | None]:
    props: dict[str, str | None] = {
        "java.version": None,
        "maven.compiler.source": None,
        "maven.compiler.target": None,
        "maven.compiler.release": None,
    }
    if not pom.is_file():
        return props
    text = pom.read_text(encoding="utf-8", errors="replace")
    try:
        root = ET.fromstring(strip_xml_namespace(text))
    except ET.ParseError:
        return props
    for prop in root.findall(".//properties"):
        for child in list(prop):
            tag = child.tag.split("}")[-1]
            if tag in props and child.text:
                props[tag] = child.text.strip()
    return props


def read_spring_boot_version(pom: Path) -> str | None:
    """Best-effort Spring Boot version from parent or properties."""
    if not pom.is_file():
        return None
    text = pom.read_text(encoding="utf-8", errors="replace")
    try:
        root = ET.fromstring(strip_xml_namespace(text))
    except ET.ParseError:
        return _spring_boot_version_regex(text)

    for parent in root.findall("parent"):
        artifact = _child_text(parent, "artifactId")
        if artifact in {"spring-boot-starter-parent", "spring-boot-dependencies"}:
            version = _child_text(parent, "version")
            if version:
                return version

    for prop in root.findall(".//properties"):
        for child in list(prop):
            tag = child.tag.split("}")[-1]
            if tag in {"spring-boot.version", "spring.boot.version"} and child.text:
                return child.text.strip()
    return _spring_boot_version_regex(text)


def spring_boot_major(version: str | None) -> int | None:
    if not version:
        return None
    match = re.match(r"(\d+)", version.strip())
    return int(match.group(1)) if match else None


def looks_like_spring_pom_text(text: str) -> bool:
    lowered = text.lower()
    return "spring-boot" in lowered or "springframework" in lowered


def class_majors(workspace: Path) -> list[int]:
    majors: set[int] = set()
    for path in workspace.glob("**/target/classes/**/*.class"):
        if path.name == "module-info.class":
            continue
        data = path.read_bytes()
        if len(data) >= 8 and data[:4] == b"\xca\xfe\xba\xbe":
            majors.add(int.from_bytes(data[6:8], "big"))
    return sorted(majors)


def _child_text(parent: ET.Element, tag: str) -> str | None:
    for child in list(parent):
        if child.tag.split("}")[-1] == tag and child.text:
            return child.text.strip()
    return None


def _spring_boot_version_regex(text: str) -> str | None:
    match = re.search(
        r"<artifactId>\s*spring-boot-starter-parent\s*</artifactId>\s*"
        r"<version>\s*([^<]+)\s*</version>",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        return match.group(1).strip()
    match = re.search(
        r"<spring-boot\.version>\s*([^<]+)\s*</spring-boot\.version>",
        text,
        re.IGNORECASE,
    )
    return match.group(1).strip() if match else None
