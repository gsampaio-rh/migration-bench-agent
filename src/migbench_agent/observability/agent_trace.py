"""Thin facade: agent session tracing API used by the harness.

Composes JSONL events, console print, llm_turns JSON files, and token_totals.
This is agent session tracing — not pipeline residual/ledger observability.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, TextIO

from migbench_agent.observability.console import print_console
from migbench_agent.observability.events import append_event
from migbench_agent.observability.token_totals import (
    accumulate_usage,
    approx_tokens_from_chars,
    empty_totals,
)
from migbench_agent.observability.llm_turns import (
    truncate_observation_preview,
    write_turn_request_json,
    write_turn_response_json,
    write_turn_tool_json,
)


class AgentTrace:
    """Writes JSONL + live console + per-turn LLM payload dumps."""

    def __init__(
        self,
        agent_dir: Path,
        *,
        console: TextIO | None = None,
        verbose: bool = True,
    ) -> None:
        self.agent_dir = agent_dir
        self.console = console if console is not None else sys.stderr
        self.verbose = verbose
        self.events_path = agent_dir / "trace.jsonl"
        self.llm_dir = agent_dir / "llm_turns"
        self.llm_dir.mkdir(parents=True, exist_ok=True)
        (agent_dir / "tool_logs").mkdir(parents=True, exist_ok=True)
        self._turn_started_at: float | None = None
        self.totals = empty_totals()

    def emit(self, event: dict[str, Any]) -> None:
        row = append_event(self.events_path, event)
        if self.verbose:
            print_console(row, self.console)

    def session_start(self, *, model: str, max_turns: int, workspace: str) -> None:
        self.emit(
            {
                "type": "session_start",
                "model": model,
                "max_turns": max_turns,
                "workspace": workspace,
            }
        )

    def llm_request(
        self,
        *,
        turn: int,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> None:
        self._turn_started_at = time.perf_counter()
        clean = [
            {k: v for k, v in m.items() if not str(k).startswith("_")}
            for m in messages
        ]
        payload = {
            "model": model,
            "messages": clean,
            "tools": [{"function": t.get("function", {}).get("name")} for t in tools],
            "tool_count": len(tools),
        }
        req_path = write_turn_request_json(
            self.llm_dir,
            turn=turn,
            model=model,
            messages=clean,
            tools=tools,
        )
        chars = len(json.dumps(clean, ensure_ascii=False))
        self.emit(
            {
                "type": "llm_request",
                "turn": turn,
                "model": model,
                "message_count": len(clean),
                "input_chars": chars,
                "input_tokens_approx": approx_tokens_from_chars(chars),
                "roles": [m.get("role") for m in clean],
                "request_path": str(req_path),
                "tool_names": [p.get("function") for p in payload["tools"]],
            }
        )

    def llm_response(
        self,
        *,
        turn: int,
        result: Any,
        model: str,
    ) -> None:
        elapsed_ms = None
        if self._turn_started_at is not None:
            elapsed_ms = int((time.perf_counter() - self._turn_started_at) * 1000)
        raw = getattr(result, "raw", None) or {}
        usage = raw.get("usage") if isinstance(raw, dict) else None
        if not isinstance(usage, dict):
            usage = {}
        accumulate_usage(self.totals, usage)

        message = {}
        if isinstance(raw, dict):
            choices = raw.get("choices") or []
            if choices:
                message = choices[0].get("message") or {}
        reasoning = (
            message.get("reasoning")
            or message.get("reasoning_content")
            or getattr(result, "reasoning", None)
        )
        content = getattr(result, "content", None)
        tool_calls = [
            {
                "id": tc.id,
                "name": tc.name,
                "arguments": tc.arguments,
            }
            for tc in (getattr(result, "tool_calls", None) or [])
        ]
        finish_reason = (
            (raw.get("choices") or [{}])[0].get("finish_reason")
            if isinstance(raw, dict)
            else None
        )
        resp_path = write_turn_response_json(
            self.llm_dir,
            turn=turn,
            payload={
                "usage": usage,
                "latency_ms": elapsed_ms,
                "content": content,
                "reasoning": reasoning,
                "tool_calls": tool_calls,
                "raw_message_keys": list(message.keys()) if message else [],
                "finish_reason": finish_reason,
            },
        )
        self.emit(
            {
                "type": "llm_response",
                "turn": turn,
                "model": model,
                "latency_ms": elapsed_ms,
                "usage": {
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                },
                "totals": dict(self.totals),
                "content": content,
                "reasoning": reasoning,
                "tool_calls": tool_calls,
                "response_path": str(resp_path),
                "finish_reason": finish_reason,
            }
        )

    def tool_start(self, *, turn: int, call_id: str, name: str, arguments: dict) -> float:
        self.totals["tool_calls"] += 1
        self.emit(
            {
                "type": "tool_start",
                "turn": turn,
                "call_id": call_id,
                "name": name,
                "arguments": arguments,
            }
        )
        return time.perf_counter()

    def tool_end(
        self,
        *,
        turn: int,
        call_id: str,
        name: str,
        started: float,
        observation: dict[str, Any],
    ) -> None:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        obs_path = write_turn_tool_json(
            self.llm_dir,
            turn=turn,
            name=name,
            call_id=call_id,
            observation=observation,
        )
        preview = truncate_observation_preview(observation)
        self.emit(
            {
                "type": "tool_end",
                "turn": turn,
                "call_id": call_id,
                "name": name,
                "latency_ms": elapsed_ms,
                "ok": preview.get("ok"),
                "exit_code": preview.get("exit_code"),
                "observation_preview": preview,
                "observation_path": str(obs_path),
            }
        )

    def quality_gate(self, *, turn: int, payload: dict[str, Any]) -> None:
        self.emit({"type": "quality_gate", "turn": turn, **payload})

    def yield_starvation_warn(
        self, *, turn: int, message: str, detail: dict[str, Any] | None = None
    ) -> None:
        payload: dict[str, Any] = {
            "type": "yield_starvation_warn",
            "turn": turn,
            "message": message,
        }
        if detail is not None:
            payload["detail"] = detail
        self.emit(payload)

    def session_end(self, result: dict[str, Any]) -> None:
        self.emit(
            {
                "type": "session_end",
                "result_status": result.get("status"),
                "turns": result.get("turns"),
                "token_totals": dict(self.totals),
                "result": result,
            }
        )
