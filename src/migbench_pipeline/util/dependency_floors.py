"""Deterministic POM dependency floor bumps (no Maven / no Amazon judge)."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from migbench_pipeline.util.pom_inspect import strip_xml_namespace

_IGNORED_PATH_PARTS = frozenset(
    {
        "target",
        ".git",
        ".idea",
        ".settings",
        "node_modules",
        "__pycache__",
    }
)
_PROPERTY_REF = re.compile(r"^\$\{([^{}]+)\}$")
_NON_COMPARABLE = frozenset(
    {
        "RELEASE",
        "LATEST",
        "GIT-SNAPSHOT",
        "",
    }
)


@dataclass
class FloorsApplyResult:
    """Outcome of applying dependency floors to a workspace."""

    bumps: list[dict[str, str]] = field(default_factory=list)
    error: str | None = None

    def as_bump_list(self) -> list[dict[str, str]]:
        return list(self.bumps)


def default_floors_path() -> Path:
    return (
        Path(__file__).resolve().parents[1] / "reference" / "dependency_floors.json"
    )


def load_floors(floors_path: Path | None = None) -> dict[str, str]:
    path = floors_path or default_floors_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    floors = data.get("floors") or {}
    return {str(k): str(v) for k, v in floors.items()}


def find_dependency_floor_gaps(
    workspace: Path,
    *,
    floors_path: Path | None = None,
) -> list[dict[str, str]]:
    """Read-only: list GAVs still strictly below floors (no POM writes)."""
    try:
        floors = load_floors(floors_path)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return []
    if not floors or not workspace.is_dir():
        return []
    workspace = workspace.resolve()
    prop_defs = _collect_property_definitions(workspace)
    gaps: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for pom in _iter_pom_files(workspace):
        try:
            text = pom.read_text(encoding="utf-8", errors="replace")
            root = ET.fromstring(strip_xml_namespace(text))
        except (OSError, ET.ParseError):
            continue
        local_props = _read_properties(root)
        for dep in root.findall(".//dependency"):
            group_id = _child_text(dep, "groupId")
            artifact_id = _child_text(dep, "artifactId")
            version_raw = _child_text(dep, "version")
            if not group_id or not artifact_id or not version_raw:
                continue
            gav = f"{group_id}:{artifact_id}"
            floor = floors.get(gav)
            if not floor:
                continue
            resolved, _prop = _resolve_version(
                version_raw, local_props=local_props, prop_defs=prop_defs
            )
            if resolved is None:
                continue
            cmp = compare_maven_versions(resolved, floor)
            if cmp is None or cmp >= 0:
                continue
            key = (gav, resolved, floor)
            if key in seen:
                continue
            seen.add(key)
            gaps.append(
                {
                    "gav": gav,
                    "from_version": resolved,
                    "to_version": floor,
                }
            )
    return gaps


def apply_dependency_floors(
    workspace: Path,
    *,
    floors_path: Path | None = None,
) -> FloorsApplyResult:
    """Bump observed GAVs in workspace POMs up to vendored floors.

    Resolves ``${property}`` versions from the declaring POM **or** another POM
    in the same workspace (parent/sibling modules). Returns structured bumps
    ``{gav, from_version, to_version}`` (and optional ``pom``). Never raises for
    missing/unparseable POMs.
    """
    try:
        floors = load_floors(floors_path)
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        return FloorsApplyResult(bumps=[], error=f"floors load failed: {exc}")

    if not floors:
        return FloorsApplyResult(bumps=[])

    workspace = workspace.resolve()
    if not workspace.is_dir():
        return FloorsApplyResult(bumps=[], error=f"workspace missing: {workspace}")

    pom_texts: dict[Path, str] = {}
    parse_errors: list[str] = []
    for pom in _iter_pom_files(workspace):
        try:
            pom_texts[pom] = pom.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            parse_errors.append(f"{pom}: {exc}")

    prop_defs = _collect_property_definitions_from_texts(pom_texts)
    property_targets: dict[str, str] = {}
    literal_plans: list[tuple[Path, str, str, str]] = []
    # (pom, gav, from_version, floor)
    bump_records: list[dict[str, str]] = []

    for pom, text in pom_texts.items():
        try:
            root = ET.fromstring(strip_xml_namespace(text))
        except ET.ParseError as exc:
            parse_errors.append(f"{pom}: {exc}")
            continue
        local_props = _read_properties(root)
        for dep in root.findall(".//dependency"):
            group_id = _child_text(dep, "groupId")
            artifact_id = _child_text(dep, "artifactId")
            version_raw = _child_text(dep, "version")
            if not group_id or not artifact_id or not version_raw:
                continue
            gav = f"{group_id}:{artifact_id}"
            floor = floors.get(gav)
            if not floor:
                continue
            resolved, prop_name = _resolve_version(
                version_raw, local_props=local_props, prop_defs=prop_defs
            )
            if resolved is None:
                continue
            cmp = compare_maven_versions(resolved, floor)
            if cmp is None or cmp >= 0:
                continue
            rel = str(pom.relative_to(workspace))
            if prop_name is not None:
                current = property_targets.get(prop_name)
                if current is None or (compare_maven_versions(current, floor) or 0) < 0:
                    property_targets[prop_name] = floor
                bump_records.append(
                    {
                        "gav": gav,
                        "from_version": resolved,
                        "to_version": floor,
                        "pom": rel,
                    }
                )
            else:
                literal_plans.append((pom, gav, resolved, floor))
                bump_records.append(
                    {
                        "gav": gav,
                        "from_version": resolved,
                        "to_version": floor,
                        "pom": rel,
                    }
                )

    # Apply property bumps on every POM that defines the property below floor.
    for prop_name, floor in property_targets.items():
        for def_pom, old_value in prop_defs.get(prop_name, []):
            cmp = compare_maven_versions(old_value, floor)
            if cmp is None or cmp >= 0:
                continue
            text = pom_texts[def_pom]
            updated = _replace_property_value(text, prop_name, old_value, floor)
            if updated != text:
                pom_texts[def_pom] = updated

    # Apply literal dependency version bumps.
    for pom, gav, from_version, floor in literal_plans:
        group_id, artifact_id = gav.split(":", 1)
        text = pom_texts[pom]
        updated = _replace_literal_dependency_version(
            text, group_id, artifact_id, from_version, floor
        )
        pom_texts[pom] = updated

    for pom, text in pom_texts.items():
        try:
            original = pom.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if text != original:
            pom.write_text(text, encoding="utf-8")

    error = "; ".join(parse_errors) if parse_errors else None
    return FloorsApplyResult(bumps=bump_records, error=error)


def compare_maven_versions(left: str, right: str) -> int | None:
    """Compare dotted-numeric Maven-like versions.

    Returns -1 if left < right, 0 if equal, 1 if left > right, or None when
    either side is not comparable.
    """
    left_segs = _version_segments(left)
    right_segs = _version_segments(right)
    if left_segs is None or right_segs is None:
        return None
    width = max(len(left_segs), len(right_segs))
    for idx in range(width):
        a = left_segs[idx] if idx < len(left_segs) else 0
        b = right_segs[idx] if idx < len(right_segs) else 0
        if a < b:
            return -1
        if a > b:
            return 1
    return 0


def _version_segments(version: str) -> list[int] | None:
    raw = version.strip()
    if raw in _NON_COMPARABLE or raw.upper() in _NON_COMPARABLE:
        return None
    if re.search(r"[A-Za-z]", raw):
        return None
    parts = re.split(r"[.\-]", raw)
    segments: list[int] = []
    for part in parts:
        if part == "" or not part.isdigit():
            return None
        segments.append(int(part))
    return segments or None


def _iter_pom_files(workspace: Path) -> list[Path]:
    poms: list[Path] = []
    for path in sorted(workspace.rglob("pom.xml")):
        relative = path.relative_to(workspace)
        if any(part in _IGNORED_PATH_PARTS for part in relative.parts):
            continue
        poms.append(path)
    return poms


def _collect_property_definitions(
    workspace: Path,
) -> dict[str, list[tuple[Path, str]]]:
    texts: dict[Path, str] = {}
    for pom in _iter_pom_files(workspace):
        try:
            texts[pom] = pom.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return _collect_property_definitions_from_texts(texts)


def _collect_property_definitions_from_texts(
    pom_texts: dict[Path, str],
) -> dict[str, list[tuple[Path, str]]]:
    prop_defs: dict[str, list[tuple[Path, str]]] = {}
    for pom, text in pom_texts.items():
        try:
            root = ET.fromstring(strip_xml_namespace(text))
        except ET.ParseError:
            continue
        for name, value in _read_properties(root).items():
            prop_defs.setdefault(name, []).append((pom, value))
    return prop_defs


def _resolve_version(
    version_raw: str,
    *,
    local_props: dict[str, str],
    prop_defs: dict[str, list[tuple[Path, str]]],
) -> tuple[str | None, str | None]:
    """Return (resolved_version, property_name_or_None)."""
    prop_name = _property_name(version_raw)
    if prop_name is None:
        return version_raw, None
    if prop_name in local_props:
        return local_props[prop_name], prop_name
    defs = prop_defs.get(prop_name) or []
    if not defs:
        return None, prop_name
    # Prefer first definition in workspace walk order (sorted pom paths).
    return defs[0][1], prop_name


def _read_properties(root: ET.Element) -> dict[str, str]:
    props: dict[str, str] = {}
    for prop in root.findall(".//properties"):
        for child in list(prop):
            tag = child.tag.split("}")[-1]
            if child.text and child.text.strip():
                props[tag] = child.text.strip()
    return props


def _property_name(version_raw: str) -> str | None:
    match = _PROPERTY_REF.match(version_raw.strip())
    return match.group(1) if match else None


def _child_text(parent: ET.Element, tag: str) -> str | None:
    for child in list(parent):
        if child.tag.split("}")[-1] == tag and child.text:
            return child.text.strip()
    return None


def _replace_property_value(
    text: str, prop_name: str, old_value: str, new_value: str
) -> str:
    pattern = re.compile(
        rf"(<{re.escape(prop_name)}>\s*){re.escape(old_value)}(\s*</{re.escape(prop_name)}>)"
    )
    return pattern.sub(rf"\g<1>{new_value}\g<2>", text, count=1)


def _replace_literal_dependency_version(
    text: str,
    group_id: str,
    artifact_id: str,
    old_version: str,
    new_version: str,
) -> str:
    """Replace <version> inside a dependency/DM block matching GAV."""
    block_re = re.compile(
        r"<dependency\b[^>]*>.*?</dependency>",
        re.IGNORECASE | re.DOTALL,
    )
    for match in block_re.finditer(text):
        block = match.group(0)
        if not _block_has_gav(block, group_id, artifact_id):
            continue
        if not re.search(
            rf"<version>\s*{re.escape(old_version)}\s*</version>",
            block,
            re.IGNORECASE,
        ):
            continue
        new_block = re.sub(
            rf"(<version>\s*){re.escape(old_version)}(\s*</version>)",
            rf"\g<1>{new_version}\g<2>",
            block,
            count=1,
            flags=re.IGNORECASE,
        )
        return text[: match.start()] + new_block + text[match.end() :]
    return text


def _block_has_gav(block: str, group_id: str, artifact_id: str) -> bool:
    has_group = re.search(
        rf"<groupId>\s*{re.escape(group_id)}\s*</groupId>",
        block,
        re.IGNORECASE,
    )
    has_artifact = re.search(
        rf"<artifactId>\s*{re.escape(artifact_id)}\s*</artifactId>",
        block,
        re.IGNORECASE,
    )
    return bool(has_group and has_artifact)


def floors_document_schema_ok(path: Path | None = None) -> dict[str, Any]:
    """Helper for tests/AC1: load and return parsed floors document."""
    path = path or default_floors_path()
    return json.loads(path.read_text(encoding="utf-8"))
