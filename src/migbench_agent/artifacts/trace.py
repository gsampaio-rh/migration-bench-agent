"""Rich, human-visible agent tracing (ReAct loop, tokens, tools)."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def approx_tokens_from_chars(n_chars: int) -> int:
    return max(0, (n_chars + 3) // 4)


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
        self.totals = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "llm_calls": 0,
            "tool_calls": 0,
        }

    def emit(self, event: dict[str, Any]) -> None:
        row = {"ts": _now(), **event}
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        if self.verbose:
            self._print_console(row)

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
        req_path = self.llm_dir / f"turn-{turn:03d}-request.json"
        req_path.write_text(
            json.dumps(
                {"model": model, "messages": clean, "tools": tools},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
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
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        total_tokens = usage.get("total_tokens")
        if isinstance(prompt_tokens, int):
            self.totals["prompt_tokens"] += prompt_tokens
        if isinstance(completion_tokens, int):
            self.totals["completion_tokens"] += completion_tokens
        if isinstance(total_tokens, int):
            self.totals["total_tokens"] += total_tokens
        self.totals["llm_calls"] += 1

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
        resp_path = self.llm_dir / f"turn-{turn:03d}-response.json"
        resp_path.write_text(
            json.dumps(
                {
                    "usage": usage,
                    "latency_ms": elapsed_ms,
                    "content": content,
                    "reasoning": reasoning,
                    "tool_calls": tool_calls,
                    "raw_message_keys": list(message.keys()) if message else [],
                    "finish_reason": (
                        (raw.get("choices") or [{}])[0].get("finish_reason")
                        if isinstance(raw, dict)
                        else None
                    ),
                },
                indent=2,
                ensure_ascii=False,
                default=str,
            )
            + "\n",
            encoding="utf-8",
        )
        self.emit(
            {
                "type": "llm_response",
                "turn": turn,
                "model": model,
                "latency_ms": elapsed_ms,
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                },
                "totals": dict(self.totals),
                "content": content,
                "reasoning": reasoning,
                "tool_calls": tool_calls,
                "response_path": str(resp_path),
                "finish_reason": (
                    (raw.get("choices") or [{}])[0].get("finish_reason")
                    if isinstance(raw, dict)
                    else None
                ),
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
        # Persist full observation for the turn
        obs_path = self.llm_dir / f"turn-{turn:03d}-tool-{name}-{call_id}.json"
        obs_path.write_text(
            json.dumps(observation, indent=2, ensure_ascii=False, default=str) + "\n",
            encoding="utf-8",
        )
        preview = observation.copy()
        for key in ("stdout_tail", "stderr_tail", "content"):
            if isinstance(preview.get(key), str) and len(preview[key]) > 800:
                preview[key] = preview[key][:800] + "…[truncated]"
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

    def stop_eval(self, *, turn: int, payload: dict[str, Any]) -> None:
        self.emit({"type": "stop_eval", "turn": turn, **payload})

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

    def _print_console(self, row: dict[str, Any]) -> None:
        kind = row.get("type")
        turn = row.get("turn")
        prefix = f"[agent t={turn}]" if turn is not None else "[agent]"
        if kind == "session_start":
            line = f"{prefix} START model={row.get('model')} max_turns={row.get('max_turns')}"
        elif kind == "llm_request":
            line = (
                f"{prefix} LLM → msgs={row.get('message_count')} "
                f"~in_tokens={row.get('input_tokens_approx')} "
                f"roles={row.get('roles')}"
            )
        elif kind == "llm_response":
            usage = row.get("usage") or {}
            tools = [t.get("name") for t in (row.get("tool_calls") or [])]
            content = (row.get("content") or "").replace("\n", " ")
            if len(content) > 160:
                content = content[:160] + "…"
            reasoning = row.get("reasoning")
            rpreview = ""
            if isinstance(reasoning, str) and reasoning.strip():
                rpreview = " reasoning=" + reasoning.replace("\n", " ")[:120]
            line = (
                f"{prefix} LLM ← {row.get('latency_ms')}ms "
                f"tokens={usage.get('prompt_tokens')}+{usage.get('completion_tokens')}"
                f"={usage.get('total_tokens')} "
                f"tools={tools} finish={row.get('finish_reason')} "
                f"content={content!r}{rpreview}"
            )
        elif kind == "tool_start":
            args = json.dumps(row.get("arguments") or {}, ensure_ascii=False)
            if len(args) > 200:
                args = args[:200] + "…"
            line = f"{prefix} TOOL ▶ {row.get('name')}({args})"
        elif kind == "tool_end":
            line = (
                f"{prefix} TOOL ◀ {row.get('name')} "
                f"ok={row.get('ok')} exit={row.get('exit_code')} "
                f"{row.get('latency_ms')}ms"
            )
        elif kind == "stop_eval":
            line = f"{prefix} STOP-EVAL passed={row.get('passed')} open={row.get('open_error_tasks')}"
        elif kind == "session_end":
            line = (
                f"{prefix} END status={row.get('result_status')} "
                f"totals={row.get('token_totals')}"
            )
        else:
            line = f"{prefix} {kind} {json.dumps({k: v for k, v in row.items() if k not in {'ts', 'type'}}, ensure_ascii=False)[:240]}"
        print(line, file=self.console, flush=True)
