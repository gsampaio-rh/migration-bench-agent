"""Maven-backed MigrationBench oracle adapter (production path)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from migbench_pipeline.eval.adapters.classfile import all_classes_meet_target
from migbench_pipeline.eval.adapters.deps_heuristic import check_dependency_latest_major
from migbench_pipeline.eval.adapters.test_inventory import (
    collect_test_methods,
    compare_inventories,
)
from migbench_pipeline.eval.core import CRITERION_IDS
from migbench_pipeline.util.maven_exec import run_maven


def _criterion(passed: bool, detail: str | None) -> dict[str, bool | str | None]:
    return {"passed": passed, "detail": detail}


def _progress(message: str) -> None:
    print(f"[migbench] oracle: {message}", file=sys.stderr, flush=True)


class MavenMigrationBenchOracle:
    """Evaluate MigrationBench r1–r5 against a post-rewrite workspace.

    Requires Maven on PATH. Uses ``run_dir/artifacts/baseline/<instance_id>``
    (sibling of ``workspaces/``) for test inventory comparisons.
    """

    def __init__(self, *, mvn_bin: str = "mvn", timeout_seconds: int = 1800) -> None:
        self._mvn_bin = mvn_bin
        self._timeout_seconds = timeout_seconds

    def evaluate(
        self, workspace_path: Path, *, target_java: int
    ) -> dict[str, dict[str, bool | str | None]]:
        workspace_path = workspace_path.resolve()
        if shutil.which(self._mvn_bin) is None:
            raise RuntimeError(
                f"{self._mvn_bin!r} not found on PATH; "
                "install Maven or inject a stub EvalOracle for offline use"
            )

        instance_id = workspace_path.name
        _progress(f"{instance_id}: begin (target_java={target_java})")

        baseline = self._resolve_baseline(workspace_path)
        _progress(f"{instance_id}: r1 build_and_test (mvn test — may download deps)")
        build = self._run_build_and_test(workspace_path)
        _progress(f"{instance_id}: r1 done passed={build[0]}")

        _progress(f"{instance_id}: r2 class_major_version")
        class_ok, class_detail = all_classes_meet_target(
            workspace_path / "target" / "classes",
            target_java=target_java,
        )
        if not class_ok and "no .class files" in class_detail:
            class_ok, class_detail = all_classes_meet_target(
                workspace_path / "target" / "test-classes",
                target_java=target_java,
            )
        _progress(f"{instance_id}: r2 done passed={class_ok}")

        _progress(f"{instance_id}: r3/r4 test inventory vs baseline")
        baseline_methods = collect_test_methods(baseline)
        workspace_methods = collect_test_methods(workspace_path)
        inv_ok, count_ok, inv_detail, count_detail = compare_inventories(
            baseline_methods, workspace_methods
        )
        _progress(
            f"{instance_id}: r3/r4 done invariant={inv_ok} count_ok={count_ok} "
            f"baseline={len(baseline_methods)} workspace={len(workspace_methods)}"
        )

        _progress(f"{instance_id}: r5 dependency_latest_major (versions plugin)")
        deps_ok, deps_detail = check_dependency_latest_major(
            workspace_path,
            mvn_bin=self._mvn_bin,
            timeout_seconds=self._timeout_seconds,
        )
        _progress(f"{instance_id}: r5 done passed={deps_ok}")

        result = {
            "build_and_test": _criterion(build[0], build[1]),
            "class_major_version": _criterion(class_ok, class_detail),
            "test_methods_invariant": _criterion(inv_ok, inv_detail),
            "test_count_non_decreasing": _criterion(count_ok, count_detail),
            "dependency_latest_major": _criterion(deps_ok, deps_detail),
        }
        missing = [cid for cid in CRITERION_IDS if cid not in result]
        if missing:
            raise RuntimeError(f"internal oracle missing criteria: {missing}")
        _progress(f"{instance_id}: complete")
        return result

    def _resolve_baseline(self, workspace_path: Path) -> Path:
        instance_id = workspace_path.name
        run_dir = workspace_path.parent.parent
        baseline = run_dir / "artifacts" / "baseline" / instance_id
        if not baseline.is_dir():
            raise RuntimeError(
                f"missing baseline for {instance_id!r} at {baseline} "
                "(ingest must write artifacts/baseline/<instance_id>)"
            )
        return baseline

    def _run_build_and_test(self, workspace_path: Path) -> tuple[bool, str]:
        command = [self._mvn_bin, "-B", "test"]
        try:
            completed = run_maven(
                command,
                cwd=workspace_path,
                timeout_seconds=self._timeout_seconds,
                label=f"test/{workspace_path.name}",
            )
        except subprocess.TimeoutExpired as exc:
            return False, f"mvn test timed out: {exc}"
        except OSError as exc:
            raise RuntimeError(f"failed to launch Maven: {exc}") from exc

        log_tail = ((completed.stdout or "") + (completed.stderr or "")).strip()[-800:]
        if completed.returncode == 0:
            return True, "mvn -B test exited 0"
        return False, f"mvn -B test failed (exit {completed.returncode}): {log_tail}"
