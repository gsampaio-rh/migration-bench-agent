"""Read/write ``agent/task_state.json`` and ``agent/result.json``.

``task_state.json`` is the agent's slim projection of ``handover.tasks[]``
(open/done, ``must_clear``, ``depends_on``, sticky HS fields). It is **not**
the pipeline residual graph (``stages/residual/result.json`` /
``residual_graph``).

Also owns read-only queries over in-memory ``task_state`` dicts.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_error_tasks(task_state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        t
        for t in task_state.get("tasks") or []
        if t.get("must_clear") and t.get("status") != "done"
    ]


def error_tasks_all_done(task_state: dict[str, Any]) -> bool:
    for task in task_state.get("tasks") or []:
        if task.get("must_clear") and task.get("status") != "done":
            return False
    return True


def has_process_failure(task_state: dict[str, Any]) -> bool:
    for task in task_state.get("tasks") or []:
        if not task.get("must_clear") or task.get("status") == "done":
            continue
        if task.get("kind") == "process_failure":
            return True
        if ":process_failure" in str(task.get("id") or ""):
            return True
    return False


def init_task_state(handover: dict[str, Any]) -> dict[str, Any]:
    """Project handover tasks into ``task_state.json`` shape."""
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
