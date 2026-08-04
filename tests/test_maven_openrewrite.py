"""Offline tests for OpenRewrite recipe resolution and Java 17 POM fallback."""

from __future__ import annotations

from pathlib import Path

from migbench_pipeline.rewrite.adapters.maven_openrewrite import (
    JAVA_BUILD_RECIPE,
    REWRITE_MAVEN_PLUGIN,
    SPRING_BOOT_2_7,
    SPRING_BOOT_3_0,
    SPRING_BOOT_3_3,
    bump_java17_in_pom,
    ensure_java17_build_props,
    looks_like_spring_pom,
    recipe_artifact_coordinates,
    resolve_active_recipes,
    resolve_recipe_passes,
    spring_recipes_for_pom,
)
from migbench_pipeline.rewrite.core import DEFAULT_RECIPE_ID


def test_pinned_plugin_has_no_release_tag() -> None:
    assert "RELEASE" not in REWRITE_MAVEN_PLUGIN
    assert ":6.45.0" in REWRITE_MAVEN_PLUGIN


def test_resolve_stacks_build_java_then_spring_chain(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text(
        """
        <project>
          <parent>
            <artifactId>spring-boot-starter-parent</artifactId>
            <version>2.1.3.RELEASE</version>
          </parent>
        </project>
        """,
        encoding="utf-8",
    )
    assert looks_like_spring_pom(tmp_path) is True
    recipes = resolve_active_recipes(tmp_path, DEFAULT_RECIPE_ID)
    assert recipes[:2] == [JAVA_BUILD_RECIPE, DEFAULT_RECIPE_ID]
    assert recipes[2:] == [SPRING_BOOT_2_7, SPRING_BOOT_3_0, SPRING_BOOT_3_3]
    passes = resolve_recipe_passes(tmp_path, DEFAULT_RECIPE_ID)
    assert passes[0] == [JAVA_BUILD_RECIPE, DEFAULT_RECIPE_ID]
    assert passes[1] == [SPRING_BOOT_2_7, SPRING_BOOT_3_0, SPRING_BOOT_3_3]
    coords = recipe_artifact_coordinates(recipes)
    assert "rewrite-migrate-java:3.41.0" in coords
    assert "rewrite-spring:6.36.0" in coords


def test_spring_recipes_boot3_only_nudges_to_3_3(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text(
        """
        <project>
          <parent>
            <artifactId>spring-boot-starter-parent</artifactId>
            <version>3.1.0</version>
          </parent>
        </project>
        """,
        encoding="utf-8",
    )
    assert spring_recipes_for_pom(tmp_path) == [SPRING_BOOT_3_3]


def test_resolve_java_only_when_not_spring(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text(
        "<project><artifactId>plain-lib</artifactId></project>\n",
        encoding="utf-8",
    )
    recipes = resolve_active_recipes(tmp_path, "auto")
    assert recipes == [JAVA_BUILD_RECIPE, DEFAULT_RECIPE_ID]
    assert resolve_recipe_passes(tmp_path, "auto") == [
        [JAVA_BUILD_RECIPE, DEFAULT_RECIPE_ID]
    ]
    assert "rewrite-spring" not in recipe_artifact_coordinates(recipes)


def test_explicit_recipe_not_auto_stacked(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text(
        "<project>spring-boot</project>\n", encoding="utf-8"
    )
    custom = "org.openrewrite.java.migrate.UpgradeToJava11"
    assert resolve_active_recipes(tmp_path, custom) == [custom]
    assert resolve_recipe_passes(tmp_path, custom) == [[custom]]


def test_bump_java17_updates_legacy_props() -> None:
    pom = """
    <project>
      <properties>
        <java.version>1.8</java.version>
        <maven.compiler.source>1.8</maven.compiler.source>
        <maven.compiler.target>8</maven.compiler.target>
      </properties>
      <plugin>
        <source>1.8</source>
        <target>1.8</target>
      </plugin>
    </project>
    """
    updated, changed = bump_java17_in_pom(pom)
    assert changed is True
    assert "<java.version>17</java.version>" in updated
    assert "<maven.compiler.source>17</maven.compiler.source>" in updated
    assert "<maven.compiler.target>17</maven.compiler.target>" in updated
    assert "<source>17</source>" in updated
    assert "<target>17</target>" in updated


def test_bump_java17_noop_when_already_17() -> None:
    pom = "<properties><java.version>17</java.version></properties>\n"
    updated, changed = bump_java17_in_pom(pom)
    assert changed is False
    assert updated == pom


def test_ensure_java17_writes_pom(tmp_path: Path) -> None:
    pom = tmp_path / "pom.xml"
    pom.write_text(
        "<project><properties><java.version>1.8</java.version></properties></project>\n",
        encoding="utf-8",
    )
    assert ensure_java17_build_props(tmp_path) is True
    assert "<java.version>17</java.version>" in pom.read_text(encoding="utf-8")
    assert ensure_java17_build_props(tmp_path) is False
