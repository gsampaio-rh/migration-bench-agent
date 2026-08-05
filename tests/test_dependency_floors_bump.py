"""Unit tests for deterministic dependency floor bumps (no Maven)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from migbench_pipeline.util.dependency_floors import (
    apply_dependency_floors,
    compare_maven_versions,
    default_floors_path,
    find_dependency_floor_gaps,
    load_floors,
)


def _write_pom(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.strip() + "\n", encoding="utf-8")


def test_floors_document_schema_and_required_gavs() -> None:
    path = default_floors_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert {"provenance", "floors"} <= set(data)
    assert {"source", "subset_note"} <= set(data["provenance"])
    required = {
        "com.h2database:h2",
        "org.apache.poi:poi",
        "org.mockito:mockito-core",
        "org.sonarsource.sonarqube:sonar-plugin-api",
        "org.slf4j:slf4j-api",
        "org.slf4j:slf4j-simple",
        "org.jetbrains:annotations",
    }
    assert required <= set(data["floors"])
    assert data["floors"]["org.slf4j:slf4j-simple"] == data["floors"]["org.slf4j:slf4j-api"]


def test_literal_version_below_floor_is_raised(tmp_path: Path) -> None:
    floors = {"com.h2database:h2": "2.3.232"}
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps({"provenance": {"source": "t", "subset_note": "t"}, "floors": floors}),
        encoding="utf-8",
    )
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(
        pom,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <dependencies>
            <dependency>
              <groupId>com.h2database</groupId>
              <artifactId>h2</artifactId>
              <version>1.4.200</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    result = apply_dependency_floors(pom.parent, floors_path=floors_path)
    assert result.error is None
    assert result.bumps
    assert result.bumps[0]["gav"] == "com.h2database:h2"
    assert result.bumps[0]["from_version"] == "1.4.200"
    assert result.bumps[0]["to_version"] == "2.3.232"
    text = pom.read_text(encoding="utf-8")
    assert "<version>2.3.232</version>" in text
    assert "1.4.200" not in text


def test_cross_pom_property_floor_bump(tmp_path: Path) -> None:
    """Parent defines ${slf4j.version}; child depends on slf4j-api — bump parent."""
    floors = {
        "org.slf4j:slf4j-api": "2.0.16",
        "org.slf4j:slf4j-simple": "2.0.16",
    }
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps(
            {"provenance": {"source": "t", "subset_note": "t"}, "floors": floors}
        ),
        encoding="utf-8",
    )
    ws = tmp_path / "workspace"
    parent = ws / "pom.xml"
    child = ws / "server" / "pom.xml"
    _write_pom(
        parent,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>parent</artifactId><version>1</version>
          <packaging>pom</packaging>
          <properties>
            <slf4j.version>1.7.36</slf4j.version>
          </properties>
          <modules><module>server</module></modules>
        </project>
        """,
    )
    _write_pom(
        child,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <parent>
            <groupId>ex</groupId><artifactId>parent</artifactId><version>1</version>
          </parent>
          <artifactId>server</artifactId>
          <dependencies>
            <dependency>
              <groupId>org.slf4j</groupId>
              <artifactId>slf4j-api</artifactId>
              <version>${slf4j.version}</version>
            </dependency>
            <dependency>
              <groupId>org.slf4j</groupId>
              <artifactId>slf4j-simple</artifactId>
              <version>${slf4j.version}</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    gaps_before = find_dependency_floor_gaps(ws, floors_path=floors_path)
    assert {g["gav"] for g in gaps_before} >= {
        "org.slf4j:slf4j-api",
        "org.slf4j:slf4j-simple",
    }
    result = apply_dependency_floors(ws, floors_path=floors_path)
    assert result.error is None
    assert result.bumps
    parent_text = parent.read_text(encoding="utf-8")
    assert "<slf4j.version>2.0.16</slf4j.version>" in parent_text
    assert "1.7.36" not in parent_text
    assert find_dependency_floor_gaps(ws, floors_path=floors_path) == []


def test_property_backed_version_updates_property(tmp_path: Path) -> None:
    floors = {"org.apache.poi:poi": "5.3.0"}
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps({"provenance": {"source": "t", "subset_note": "t"}, "floors": floors}),
        encoding="utf-8",
    )
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(
        pom,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <properties>
            <poi.version>3.14</poi.version>
          </properties>
          <dependencies>
            <dependency>
              <groupId>org.apache.poi</groupId>
              <artifactId>poi</artifactId>
              <version>${poi.version}</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    result = apply_dependency_floors(pom.parent, floors_path=floors_path)
    assert result.bumps
    text = pom.read_text(encoding="utf-8")
    assert "<poi.version>5.3.0</poi.version>" in text
    assert "${poi.version}" in text


def test_at_or_above_floor_is_noop(tmp_path: Path) -> None:
    floors = load_floors()
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps(
            {
                "provenance": {"source": "t", "subset_note": "t"},
                "floors": {"com.h2database:h2": floors["com.h2database:h2"]},
            }
        ),
        encoding="utf-8",
    )
    floor = floors["com.h2database:h2"]
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(
        pom,
        f"""
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <dependencies>
            <dependency>
              <groupId>com.h2database</groupId>
              <artifactId>h2</artifactId>
              <version>{floor}</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    before = pom.read_text(encoding="utf-8")
    result = apply_dependency_floors(pom.parent, floors_path=floors_path)
    assert result.bumps == []
    assert pom.read_text(encoding="utf-8") == before


def test_unknown_gav_untouched(tmp_path: Path) -> None:
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps(
            {
                "provenance": {"source": "t", "subset_note": "t"},
                "floors": {"com.h2database:h2": "2.3.232"},
            }
        ),
        encoding="utf-8",
    )
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(
        pom,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <dependencies>
            <dependency>
              <groupId>com.example</groupId>
              <artifactId>not-in-floors</artifactId>
              <version>1.0.0</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    before = pom.read_text(encoding="utf-8")
    result = apply_dependency_floors(pom.parent, floors_path=floors_path)
    assert result.bumps == []
    assert pom.read_text(encoding="utf-8") == before


def test_non_comparable_version_left_unchanged(tmp_path: Path) -> None:
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps(
            {
                "provenance": {"source": "t", "subset_note": "t"},
                "floors": {"com.h2database:h2": "2.3.232"},
            }
        ),
        encoding="utf-8",
    )
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(
        pom,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <dependencies>
            <dependency>
              <groupId>com.h2database</groupId>
              <artifactId>h2</artifactId>
              <version>RELEASE</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    before = pom.read_text(encoding="utf-8")
    result = apply_dependency_floors(pom.parent, floors_path=floors_path)
    assert result.bumps == []
    assert pom.read_text(encoding="utf-8") == before
    assert compare_maven_versions("RELEASE", "2.3.232") is None


def test_unparseable_pom_returns_empty_without_raise(tmp_path: Path) -> None:
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(pom, "<project><oh no")
    result = apply_dependency_floors(pom.parent)
    assert result.bumps == []
    assert result.error


def test_multi_module_module_pom_bumped(tmp_path: Path) -> None:
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps(
            {
                "provenance": {"source": "t", "subset_note": "t"},
                "floors": {"com.h2database:h2": "2.3.232"},
            }
        ),
        encoding="utf-8",
    )
    root = tmp_path / "workspace"
    _write_pom(
        root / "pom.xml",
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>root</artifactId><version>1</version>
          <packaging>pom</packaging>
          <modules><module>mod</module></modules>
        </project>
        """,
    )
    mod_pom = root / "mod" / "pom.xml"
    _write_pom(
        mod_pom,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>mod</artifactId><version>1</version>
          <dependencies>
            <dependency>
              <groupId>com.h2database</groupId>
              <artifactId>h2</artifactId>
              <version>1.4.200</version>
            </dependency>
          </dependencies>
        </project>
        """,
    )
    result = apply_dependency_floors(root, floors_path=floors_path)
    assert any(b["gav"] == "com.h2database:h2" for b in result.bumps)
    assert "2.3.232" in mod_pom.read_text(encoding="utf-8")


def test_dependency_management_literal_bumped(tmp_path: Path) -> None:
    floors_path = tmp_path / "floors.json"
    floors_path.write_text(
        json.dumps(
            {
                "provenance": {"source": "t", "subset_note": "t"},
                "floors": {"org.mockito:mockito-core": "5.13.0"},
            }
        ),
        encoding="utf-8",
    )
    pom = tmp_path / "workspace" / "pom.xml"
    _write_pom(
        pom,
        """
        <project>
          <modelVersion>4.0.0</modelVersion>
          <groupId>ex</groupId><artifactId>app</artifactId><version>1</version>
          <dependencyManagement>
            <dependencies>
              <dependency>
                <groupId>org.mockito</groupId>
                <artifactId>mockito-core</artifactId>
                <version>3.8.0</version>
              </dependency>
            </dependencies>
          </dependencyManagement>
        </project>
        """,
    )
    result = apply_dependency_floors(pom.parent, floors_path=floors_path)
    assert result.bumps
    assert "5.13.0" in pom.read_text(encoding="utf-8")

