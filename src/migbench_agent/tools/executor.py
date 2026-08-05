"""Agent-computer interface tool executor (no OpenRewrite, no external eval)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from migbench_agent.errors import AgentError
from migbench_agent.config import mvn_timeout_sec
from migbench_agent.tools.goal_checks import (
    ShellRunner,
    run_goal_check,
    run_goal_verifiers,
)
from migbench_agent.tools.maven_parse import enrich_failure_observation
from migbench_agent.tools.schemas import READ_WINDOW
from migbench_agent.tools.shell_policy import command_denied
from migbench_agent.workspace.paths import AgentPaths, ensure_under_workspace
from migbench_pipeline.util.pom_inspect import (
    read_pom_java_props,
    read_spring_boot_version,
    spring_boot_major,
    validate_pom_text,
)

SHELL_TAIL_LINES = 80
SEARCH_MAX_HITS = 30


class ToolExecutor:
    def __init__(
        self,
        *,
        paths: AgentPaths,
        handover: dict[str, Any],
        shell_runner: ShellRunner | None = None,
        majors_override: list[int] | None = None,
        mvn_exit_override: int | None = None,
        num_tests_override: int | None = None,
        turn: int = 0,
    ) -> None:
        self.paths = paths
        self.handover = handover
        self.shell_runner = shell_runner
        self.majors_override = majors_override
        self.mvn_exit_override = mvn_exit_override
        self.num_tests_override = num_tests_override
        self.turn = turn
        self._tool_seq = 0

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "read_file":
                return self._read_file(arguments)
            if name == "search":
                return self._search(arguments)
            if name == "edit_file":
                return self._edit_file(arguments)
            if name == "shell":
                return self._shell(arguments)
            if name == "mvn_verify":
                return self._run_named_verifier("mvn_verify")
            if name == "check_class_majors":
                return self._run_named_verifier("class_majors")
            if name == "check_spring_boot_floor":
                return self._run_named_verifier("spring_boot_floor")
            if name == "run_goal_verifiers":
                return self._run_goal_verifiers()
            if name == "inspect_pom":
                return self._inspect_pom()
            return {"ok": False, "error": f"unknown tool {name!r}"}
        except AgentError as exc:
            return {"ok": False, "error": str(exc)}

    def _resolve(self, path_str: str) -> Path:
        path = Path(path_str)
        if not path.is_absolute():
            path = self.paths.workspace / path
        return ensure_under_workspace(
            path, self.paths.workspace, self.paths.baseline
        )

    def _read_file(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve(str(args.get("path") or ""))
        offset = max(1, int(args.get("offset") or 1))
        limit = max(1, int(args.get("limit") or READ_WINDOW))
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return {
                "ok": False,
                "error": f"cannot read {path}: {exc.strerror or exc}",
                "path": str(path),
            }
        lines = text.splitlines()
        slice_lines = lines[offset - 1 : offset - 1 + limit]
        numbered = [
            f"{offset + i}|{line}" for i, line in enumerate(slice_lines)
        ]
        return {
            "ok": True,
            "path": str(path),
            "offset": offset,
            "limit": limit,
            "total_lines": len(lines),
            "content": "\n".join(numbered),
        }

    def _search(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "")
        mode = str(args.get("mode") or "content")
        hits: list[str] = []
        root = self.paths.workspace
        if mode == "filename":
            for path in root.rglob("*"):
                if path.is_file() and query in path.name:
                    hits.append(str(path))
                    if len(hits) >= SEARCH_MAX_HITS:
                        break
        else:
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                if any(part in {".git", "target", "node_modules"} for part in path.parts):
                    continue
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if query in text:
                    hits.append(str(path))
                    if len(hits) >= SEARCH_MAX_HITS:
                        break
        return {"ok": True, "hits": hits, "count": len(hits)}

    def _edit_file(self, args: dict[str, Any]) -> dict[str, Any]:
        path = self._resolve(str(args.get("path") or ""))
        old = str(args.get("old_string") or "")
        new = str(args.get("new_string") or "")
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return {
                "ok": False,
                "error": f"cannot edit {path}: {exc.strerror or exc}",
                "path": str(path),
            }
        if old not in text:
            return {"ok": False, "error": "old_string not found"}
        if text.count(old) > 1:
            return {"ok": False, "error": "old_string not unique"}
        updated = text.replace(old, new, 1)
        if path.suffix == ".java" and updated.count("{") != updated.count("}"):
            return {"ok": False, "error": "edit rejected: unbalanced braces"}
        if path.name == "pom.xml":
            pom_err = validate_pom_text(updated)
            if pom_err is not None:
                return {"ok": False, "error": pom_err, "path": str(path)}
        try:
            path.write_text(updated, encoding="utf-8")
        except OSError as exc:
            return {
                "ok": False,
                "error": f"cannot write {path}: {exc.strerror or exc}",
                "path": str(path),
            }
        return {
            "ok": True,
            "path": str(path),
            "changed": True,
            "summary": f"replaced {len(old)} chars with {len(new)} chars",
        }

    def _shell(self, args: dict[str, Any]) -> dict[str, Any]:
        command = str(args.get("command") or "")
        if not command.strip():
            return {
                "ok": True,
                "exit_code": 0,
                "stdout_tail": (
                    "Your command ran successfully and did not produce any output."
                ),
                "stderr_tail": "",
                "truncated": False,
            }
        denied = command_denied(command)
        if denied is not None:
            return {
                "ok": False,
                "error": denied,
                "exit_code": 126,
            }
        timeout = mvn_timeout_sec()
        if self.shell_runner is not None:
            code, stdout, stderr = self.shell_runner(
                command, self.paths.workspace, timeout
            )
        else:
            try:
                proc = subprocess.run(
                    command,
                    shell=True,
                    cwd=str(self.paths.workspace),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                code, stdout, stderr = (
                    proc.returncode,
                    proc.stdout or "",
                    proc.stderr or "",
                )
            except subprocess.TimeoutExpired:
                return {
                    "ok": False,
                    "exit_code": 124,
                    "error": f"timed out after {timeout}s",
                }

        stdout_tail, stdout_trunc, stdout_log = self._tail_and_maybe_log(
            stdout, "stdout"
        )
        stderr_tail, stderr_trunc, stderr_log = self._tail_and_maybe_log(
            stderr, "stderr"
        )
        result: dict[str, Any] = {
            "ok": code == 0,
            "exit_code": code,
            "stdout_tail": stdout_tail,
            "stderr_tail": stderr_tail,
            "truncated": stdout_trunc or stderr_trunc,
            "log_path": stdout_log or stderr_log,
        }
        if code != 0:
            result = enrich_failure_observation(
                result, stdout=stdout, stderr=stderr, exit_code=code
            )
        return result

    def _run_named_verifier(self, verifier_id: str) -> dict[str, Any]:
        verifiers = (self.handover.get("goal") or {}).get("verifiers") or []
        match = next(
            (
                v
                for v in verifiers
                if isinstance(v, dict) and v.get("id") == verifier_id
            ),
            None,
        )
        if match is None:
            return {
                "ok": False,
                "error": f"handover has no {verifier_id!r} verifier",
            }
        result = run_goal_check(
            match,
            workspace=self.paths.workspace,
            shell_runner=self.shell_runner,
            majors_override=self.majors_override,
            mvn_exit_override=self.mvn_exit_override,
            num_tests_override=self.num_tests_override,
        )
        return {"ok": bool(result.get("ok")), "result": result}

    def _run_goal_verifiers(self) -> dict[str, Any]:
        results = run_goal_verifiers(
            self.handover,
            workspace=self.paths.workspace,
            shell_runner=self.shell_runner,
            majors_override=self.majors_override,
            mvn_exit_override=self.mvn_exit_override,
            num_tests_override=self.num_tests_override,
        )
        return {
            "ok": all(r.get("ok") for r in results) if results else False,
            "results": results,
        }

    def _inspect_pom(self) -> dict[str, Any]:
        pom = self.paths.workspace / "pom.xml"
        props = read_pom_java_props(pom)
        version = read_spring_boot_version(pom)
        return {
            "ok": True,
            "path": str(pom),
            "java_props": props,
            "spring_boot_version": version,
            "spring_boot_major": spring_boot_major(version),
        }

    def _tail_and_maybe_log(
        self, text: str, stream: str
    ) -> tuple[str, bool, str | None]:
        lines = text.splitlines()
        if len(lines) <= SHELL_TAIL_LINES:
            if not text.strip():
                return (
                    "Your command ran successfully and did not produce any output."
                    if stream == "stdout"
                    else "",
                    False,
                    None,
                )
            return text, False, None
        self._tool_seq += 1
        log_name = f"{self.turn}-{self._tool_seq}-{stream}.txt"
        log_path = self.paths.tool_logs_dir / log_name
        self.paths.tool_logs_dir.mkdir(parents=True, exist_ok=True)
        log_path.write_text(text, encoding="utf-8")
        return "\n".join(lines[-SHELL_TAIL_LINES:]), True, str(log_path)
