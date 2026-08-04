"""Maven-backed OpenRewrite adapter (production path; not used in offline tests).

Pinned coordinates follow OpenRewrite docs / Maven Central latest stables as of
2026-08 (not ``RELEASE`` floating tags):

- plugin: ``org.openrewrite.maven:rewrite-maven-plugin:6.45.0``
- Java migrate: ``org.openrewrite.recipe:rewrite-migrate-java:3.41.0``
  recipes ``UpgradeBuildToJava17`` then ``UpgradeToJava17``
  (docs: https://docs.openrewrite.org/recipes/java/migrate/upgradetojava17)
- Spring Boot: ``org.openrewrite.recipe:rewrite-spring:6.36.0``
  recipe ``org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_3``
  (docs: https://docs.openrewrite.org/running-recipes/popular-recipe-guides/migrate-to-spring-3)

Java recipes run in a first Maven pass; Spring (when detected) runs in a second
pass so a Spring hang/failure cannot block the Java 17 build bump. After
OpenRewrite, a deterministic POM property fallback forces legacy Java versions
to 17 when recipes left the build on 8/11.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from migbench_pipeline.rewrite.core import DEFAULT_RECIPE_ID
from migbench_pipeline.rewrite.runner import RunnerResult
from migbench_pipeline.util.maven_exec import run_maven

REWRITE_MAVEN_PLUGIN = "org.openrewrite.maven:rewrite-maven-plugin:6.45.0"
REWRITE_MIGRATE_JAVA = "org.openrewrite.recipe:rewrite-migrate-java:3.41.0"
REWRITE_SPRING = "org.openrewrite.recipe:rewrite-spring:6.36.0"
JAVA_BUILD_RECIPE = "org.openrewrite.java.migrate.UpgradeBuildToJava17"
SPRING_BOOT_RECIPE = "org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_3"

_LEGACY_JAVA_VALUES = frozenset(
    {
        "1.6",
        "6",
        "1.7",
        "7",
        "1.8",
        "8",
        "9",
        "10",
        "11",
        "1.11",
        "12",
        "13",
        "14",
        "15",
        "16",
    }
)
_JAVA_PROP_TAGS = (
    "java.version",
    "maven.compiler.source",
    "maven.compiler.target",
    "maven.compiler.release",
    "jdk.version",
)
_COMPILER_XML_TAGS = ("source", "target", "release")


def looks_like_spring_pom(workspace_path: Path) -> bool:
    pom = workspace_path / "pom.xml"
    if not pom.is_file():
        return False
    text = pom.read_text(encoding="utf-8", errors="replace").lower()
    return "spring-boot" in text or "springframework" in text


def resolve_active_recipes(workspace_path: Path, recipe_id: str) -> list[str]:
    """Flat recipe list for auto/default (Java build → Java17 → optional Spring)."""
    return [recipe for pass_recipes in resolve_recipe_passes(workspace_path, recipe_id) for recipe in pass_recipes]


def resolve_recipe_passes(workspace_path: Path, recipe_id: str) -> list[list[str]]:
    """Ordered Maven passes: Java first, Spring second (best-effort)."""
    if recipe_id in {DEFAULT_RECIPE_ID, "auto"}:
        java_pass = [JAVA_BUILD_RECIPE, DEFAULT_RECIPE_ID]
        if looks_like_spring_pom(workspace_path):
            return [java_pass, [SPRING_BOOT_RECIPE]]
        return [java_pass]
    recipes = [part.strip() for part in recipe_id.split(",") if part.strip()]
    return [recipes] if recipes else []


def recipe_artifact_coordinates(recipes: list[str]) -> str:
    coords = [REWRITE_MIGRATE_JAVA]
    if any("spring" in recipe.lower() for recipe in recipes):
        coords.append(REWRITE_SPRING)
    return ",".join(coords)


def is_legacy_java_version(value: str) -> bool:
    return value.strip() in _LEGACY_JAVA_VALUES


def bump_java17_in_pom(text: str) -> tuple[str, bool]:
    """Force legacy Java version markers in a POM to 17. Preserves formatting."""
    changed = False
    out = text

    for name in _JAVA_PROP_TAGS:
        pattern = re.compile(
            rf"(<{re.escape(name)}>\s*)([^<]+?)(\s*</{re.escape(name)}>)",
            re.IGNORECASE,
        )

        def _prop_repl(match: re.Match[str]) -> str:
            nonlocal changed
            if is_legacy_java_version(match.group(2)):
                changed = True
                return f"{match.group(1)}17{match.group(3)}"
            return match.group(0)

        out = pattern.sub(_prop_repl, out)

    for tag in _COMPILER_XML_TAGS:
        pattern = re.compile(
            rf"(<{tag}>)(\s*)({'|'.join(re.escape(v) for v in sorted(_LEGACY_JAVA_VALUES, key=len, reverse=True))})(\s*)(</{tag}>)",
            re.IGNORECASE,
        )

        def _tag_repl(match: re.Match[str]) -> str:
            nonlocal changed
            changed = True
            return f"{match.group(1)}{match.group(2)}17{match.group(4)}{match.group(5)}"

        out = pattern.sub(_tag_repl, out)

    return out, changed


def ensure_java17_build_props(workspace_path: Path) -> bool:
    """If pom.xml still pins a pre-17 Java, rewrite props/compiler tags to 17.

    Returns True when the POM file was modified.
    """
    pom = workspace_path / "pom.xml"
    if not pom.is_file():
        return False
    original = pom.read_text(encoding="utf-8", errors="replace")
    updated, changed = bump_java17_in_pom(original)
    if not changed:
        return False
    pom.write_text(updated, encoding="utf-8")
    return True


class MavenOpenRewriteRunner:
    """Invoke pinned ``mvn rewrite:run`` with ordered recipe passes + POM fallback."""

    def __init__(self, *, mvn_bin: str = "mvn", timeout_seconds: int = 1800) -> None:
        self._mvn_bin = mvn_bin
        self._timeout_seconds = timeout_seconds

    def run(self, workspace_path: Path, recipe_id: str) -> RunnerResult:
        if shutil.which(self._mvn_bin) is None:
            return RunnerResult(
                status="failed",
                error=(
                    f"{self._mvn_bin!r} not found on PATH; "
                    "install Maven or inject a stub RewriteRunner for offline use"
                ),
            )

        passes = resolve_recipe_passes(workspace_path, recipe_id)
        if not passes:
            return RunnerResult(status="failed", error="no OpenRewrite recipes resolved")

        for pass_index, recipes in enumerate(passes):
            result = self._run_pass(workspace_path, recipes)
            if result is not None:
                # Java (first) pass is required; later passes (Spring) are best-effort.
                if pass_index == 0:
                    return result
                break

        ensure_java17_build_props(workspace_path)
        # Disk-level before/after comparison in rewrite_run decides changed vs unchanged.
        return RunnerResult(status="unchanged")

    def _run_pass(self, workspace_path: Path, recipes: list[str]) -> RunnerResult | None:
        """Run one ``rewrite:run`` pass. Returns a failed RunnerResult, or None on success."""
        command = [
            self._mvn_bin,
            "-B",
            f"{REWRITE_MAVEN_PLUGIN}:run",
            f"-Drewrite.activeRecipes={','.join(recipes)}",
            f"-Drewrite.recipeArtifactCoordinates={recipe_artifact_coordinates(recipes)}",
        ]
        try:
            completed = run_maven(
                command,
                cwd=workspace_path,
                timeout_seconds=self._timeout_seconds,
                label=f"rewrite/{workspace_path.name}",
            )
        except subprocess.TimeoutExpired as exc:
            return RunnerResult(status="failed", error=f"OpenRewrite timed out: {exc}")
        except OSError as exc:
            return RunnerResult(status="failed", error=f"failed to launch Maven: {exc}")

        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            return RunnerResult(
                status="failed",
                error=(
                    f"OpenRewrite Maven run failed (exit {completed.returncode}): "
                    f"{detail}"
                ),
            )
        return None
