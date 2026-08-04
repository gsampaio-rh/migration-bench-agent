"""Shell deny-list rules used by the shell tool."""

from __future__ import annotations

import re

EVAL_DENY = re.compile(
    r"(run_eval\.py|run-external-eval|MigrationBench|migbench.?eval|"
    r"amazon-science/MigrationBench)",
    re.IGNORECASE,
)


def command_denied(command: str) -> str | None:
    """Return a denial error message, or None if the command is allowed."""
    if EVAL_DENY.search(command):
        return "command denied: external eval/scorer access forbidden"
    if ".." in command and "eval" in command.lower():
        return "command denied: suspicious eval path"
    return None
