"""Persist task_state.json and result.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_agent_dir(agent_dir: Path) -> None:
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "tool_logs").mkdir(parents=True, exist_ok=True)


def init_task_state(handover: dict[str, Any]) -> dict[str, Any]:
    tasks = []
    for task in handover.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        severity = task.get("severity") or "error"
        tasks.append(
            {
                "id": task.get("id"),
                "kind": task.get("kind"),
                "check_id": task.get("check_id"),
                "severity": severity,
                "must_clear": severity == "error",
                "status": "open",
                "depends_on": list(task.get("depends_on") or []),
                "priority": task.get("priority", 99),
                "title": task.get("title") or "",
            }
        )
    return {
        "tasks": tasks,
        "last_failure_signature": None,
        "observed_class_majors": None,
        "updated_at": _now(),
    }


def write_task_state(agent_dir: Path, state: dict[str, Any]) -> None:
    state = {**state, "updated_at": _now()}
    path = agent_dir / "task_state.json"
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_task_state(agent_dir: Path) -> dict[str, Any]:
    path = agent_dir / "task_state.json"
    return json.loads(path.read_text(encoding="utf-8"))


def write_result(agent_dir: Path, result: dict[str, Any]) -> None:
    payload = {**result, "completed_at": _now()}
    path = agent_dir / "result.json"
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
