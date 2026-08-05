"""Live stderr pretty-print for agent session events."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO


def print_console(row: dict[str, Any], console: TextIO | None = None) -> None:
    """Print one human-readable line for an event row."""
    out = console if console is not None else sys.stderr
    print(format_console_line(row), file=out, flush=True)


def format_console_line(row: dict[str, Any]) -> str:
    kind = row.get("type")
    turn = row.get("turn")
    prefix = f"[agent t={turn}]" if turn is not None else "[agent]"
    if kind == "session_start":
        return (
            f"{prefix} START model={row.get('model')} "
            f"max_turns={row.get('max_turns')}"
        )
    if kind == "llm_request":
        return (
            f"{prefix} LLM → msgs={row.get('message_count')} "
            f"~in_tokens={row.get('input_tokens_approx')} "
            f"roles={row.get('roles')}"
        )
    if kind == "llm_response":
        return _format_llm_response(prefix, row)
    if kind == "tool_start":
        args = json.dumps(row.get("arguments") or {}, ensure_ascii=False)
        if len(args) > 200:
            args = args[:200] + "…"
        return f"{prefix} TOOL ▶ {row.get('name')}({args})"
    if kind == "tool_end":
        return (
            f"{prefix} TOOL ◀ {row.get('name')} "
            f"ok={row.get('ok')} exit={row.get('exit_code')} "
            f"{row.get('latency_ms')}ms"
        )
    if kind == "quality_gate":
        return (
            f"{prefix} QUALITY-GATE passed={row.get('passed')} "
            f"open={row.get('open_error_tasks')}"
        )
    if kind == "session_end":
        return (
            f"{prefix} END status={row.get('result_status')} "
            f"totals={row.get('token_totals')}"
        )
    rest = {
        k: v for k, v in row.items() if k not in {"ts", "type"}
    }
    return f"{prefix} {kind} {json.dumps(rest, ensure_ascii=False)[:240]}"


def _format_llm_response(prefix: str, row: dict[str, Any]) -> str:
    usage = row.get("usage") or {}
    tools = [t.get("name") for t in (row.get("tool_calls") or [])]
    content = (row.get("content") or "").replace("\n", " ")
    if len(content) > 160:
        content = content[:160] + "…"
    reasoning = row.get("reasoning")
    rpreview = ""
    if isinstance(reasoning, str) and reasoning.strip():
        rpreview = " reasoning=" + reasoning.replace("\n", " ")[:120]
    return (
        f"{prefix} LLM ← {row.get('latency_ms')}ms "
        f"tokens={usage.get('prompt_tokens')}+{usage.get('completion_tokens')}"
        f"={usage.get('total_tokens')} "
        f"tools={tools} finish={row.get('finish_reason')} "
        f"content={content!r}{rpreview}"
    )
