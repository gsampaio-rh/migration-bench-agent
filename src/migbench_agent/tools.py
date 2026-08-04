"""Agent-computer interface tools (no OpenRewrite, no external eval)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable

from migbench_agent.errors import AgentError
from migbench_agent.paths import AgentPaths, ensure_under_workspace
from migbench_agent.verifiers import (
    ShellRunner,
    mvn_timeout_sec,
    run_all_verifiers,
    run_one_verifier,
)
from migbench_pipeline.util.pom_inspect import (
    read_pom_java_props,
    read_spring_boot_version,
    spring_boot_major,
)

SHELL_TAIL_LINES = 80
READ_WINDOW = 100
SEARCH_MAX_HITS = 30

_EVAL_DENY = re.compile(
    r"(run_eval\.py|run-external-eval|MigrationBench|migbench.?eval|"
    r"amazon-science/MigrationBench)",
    re.IGNORECASE,
)


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a windowed slice of a file under the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "offset": {"type": "integer", "default": 1},
                    "limit": {"type": "integer", "default": READ_WINDOW},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "Search filenames or content under the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["filename", "content"],
                        "default": "content",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace exact old_string with new_string in a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell",
            "description": "Run a shell command in the workspace (mvn probes, etc.).",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_verifier",
            "description": "Run one or all goal.verifiers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "Verifier id, or omit/all for all",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_pom",
            "description": "Summarize POM java props and Spring Boot version.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


class ToolExecutor:
    def __init__(
        self,
        *,
        paths: AgentPaths,
        handover: dict[str, Any],
        shell_runner: ShellRunner | None = None,
        majors_override: list[int] | None = None,
        mvn_exit_override: int | None = None,
        turn: int = 0,
    ) -> None:
        self.paths = paths
        self.handover = handover
        self.shell_runner = shell_runner
        self.majors_override = majors_override
        self.mvn_exit_override = mvn_exit_override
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
            if name == "run_verifier":
                return self._run_verifier(arguments)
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
        if _EVAL_DENY.search(command):
            return {
                "ok": False,
                "error": "command denied: external eval/scorer access forbidden",
                "exit_code": 126,
            }
        if ".." in command and "eval" in command.lower():
            return {
                "ok": False,
                "error": "command denied: suspicious eval path",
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
        return {
            "ok": code == 0,
            "exit_code": code,
            "stdout_tail": stdout_tail,
            "stderr_tail": stderr_tail,
            "truncated": stdout_trunc or stderr_trunc,
            "log_path": stdout_log or stderr_log,
        }

    def _run_verifier(self, args: dict[str, Any]) -> dict[str, Any]:
        vid = args.get("id")
        if not vid or vid == "all":
            results = run_all_verifiers(
                self.handover,
                workspace=self.paths.workspace,
                shell_runner=self.shell_runner,
                majors_override=self.majors_override,
                mvn_exit_override=self.mvn_exit_override,
            )
            return {"ok": all(r.get("ok") for r in results), "results": results}
        verifiers = (self.handover.get("goal") or {}).get("verifiers") or []
        match = next((v for v in verifiers if v.get("id") == vid), None)
        if match is None:
            return {"ok": False, "error": f"unknown verifier {vid!r}"}
        result = run_one_verifier(
            match,
            workspace=self.paths.workspace,
            shell_runner=self.shell_runner,
            majors_override=self.majors_override,
            mvn_exit_override=self.mvn_exit_override,
        )
        return {"ok": bool(result.get("ok")), "result": result}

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
