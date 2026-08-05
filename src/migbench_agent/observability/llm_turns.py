"""Write per-turn JSON files under ``agent/llm_turns/``.

Filenames: ``turn-NNN-request.json``, ``turn-NNN-response.json``,
``turn-NNN-tool-<name>-<call_id>.json``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_turn_request_json(
    llm_dir: Path,
    *,
    turn: int,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> Path:
    """Write ``llm_turns/turn-NNN-request.json``; return path."""
    req_path = llm_dir / f"turn-{turn:03d}-request.json"
    req_path.write_text(
        json.dumps(
            {"model": model, "messages": messages, "tools": tools},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return req_path


def write_turn_response_json(
    llm_dir: Path, *, turn: int, payload: dict[str, Any]
) -> Path:
    """Write ``llm_turns/turn-NNN-response.json``; return path."""
    resp_path = llm_dir / f"turn-{turn:03d}-response.json"
    resp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return resp_path


def write_turn_tool_json(
    llm_dir: Path,
    *,
    turn: int,
    name: str,
    call_id: str,
    observation: dict[str, Any],
) -> Path:
    """Write ``llm_turns/turn-NNN-tool-<name>-<call_id>.json``; return path."""
    obs_path = llm_dir / f"turn-{turn:03d}-tool-{name}-{call_id}.json"
    obs_path.write_text(
        json.dumps(observation, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return obs_path


def truncate_observation_preview(
    observation: dict[str, Any], *, limit: int = 800
) -> dict[str, Any]:
    """Copy observation with long string fields truncated for JSONL events."""
    preview = observation.copy()
    for key in ("stdout_tail", "stderr_tail", "content"):
        if isinstance(preview.get(key), str) and len(preview[key]) > limit:
            preview[key] = preview[key][:limit] + "…[truncated]"
    return preview
