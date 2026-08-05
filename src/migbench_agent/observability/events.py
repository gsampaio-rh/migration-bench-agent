"""Append-only JSONL event log (``agent/trace.jsonl``).

Agent session tracing only — not pipeline residual/ledger observability.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def append_event(events_path: Path, event: dict[str, Any]) -> dict[str, Any]:
    """Write one JSONL row; return the row including ``ts``."""
    row = {"ts": _now(), **event}
    with events_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return row
