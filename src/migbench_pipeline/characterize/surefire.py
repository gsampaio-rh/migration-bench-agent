"""Parse Maven Surefire XML reports into structured test rows."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_REPORT_GLOB = "target/surefire-reports/TEST-*.xml"


def surefire_report_xmls(project_dir: Path) -> list[Path]:
    """All Surefire TEST-*.xml under any module ``target/surefire-reports``."""
    return sorted(project_dir.rglob(_REPORT_GLOB))


def parse_surefire_reports(project_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in surefire_report_xmls(project_dir):
        rows.extend(_parse_one(path))
    return rows


def summarize_tests(tests: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for row in tests:
        status = row.get("status")
        if status in counts:
            counts[status] += 1
    return counts


def _parse_one(path: Path) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(path.read_text(encoding="utf-8", errors="replace"))
    except ET.ParseError:
        return []
    rows: list[dict[str, Any]] = []
    for case in root.findall(".//testcase"):
        classname = case.attrib.get("classname") or ""
        name = case.attrib.get("name") or ""
        status = "passed"
        message = ""
        failure = case.find("failure")
        error = case.find("error")
        skipped = case.find("skipped")
        if failure is not None:
            status = "failed"
            message = (failure.attrib.get("message") or (failure.text or "")).strip()
        elif error is not None:
            status = "error"
            message = (error.attrib.get("message") or (error.text or "")).strip()
        elif skipped is not None:
            status = "skipped"
            message = (skipped.attrib.get("message") or (skipped.text or "")).strip()
        rows.append(
            {
                "class": classname,
                "name": name,
                "status": status,
                "message": message[:500],
            }
        )
    return rows
