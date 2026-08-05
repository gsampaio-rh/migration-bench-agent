"""Tests for multi-module POM detection."""

from __future__ import annotations

from pathlib import Path

import pytest

from migbench_pipeline.util.workspace_hygiene import has_maven_modules


@pytest.mark.parametrize(
    ("pom_body", "expected"),
    [
        (None, False),  # no pom
        ("<project><oh no", False),  # unparseable
        (
            """
            <project>
              <modelVersion>4.0.0</modelVersion>
              <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
            </project>
            """,
            False,
        ),  # no modules
        (
            """
            <project>
              <modelVersion>4.0.0</modelVersion>
              <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
              <modules></modules>
            </project>
            """,
            False,
        ),  # empty modules
        (
            """
            <project>
              <modelVersion>4.0.0</modelVersion>
              <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
              <modules><module>  </module></modules>
            </project>
            """,
            False,
        ),  # whitespace-only module
        (
            """
            <project>
              <modelVersion>4.0.0</modelVersion>
              <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
              <modules><module>child</module></modules>
            </project>
            """,
            True,
        ),
    ],
)
def test_has_maven_modules_branches(
    tmp_path: Path, pom_body: str | None, expected: bool
) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    if pom_body is not None:
        (root / "pom.xml").write_text(pom_body.strip() + "\n", encoding="utf-8")
    assert has_maven_modules(root) is expected
