"""Context management: assemble / clear / sticky / compact (not a harness hook).

Knobs: ``migbench_agent.config``. LLM wording: ``migbench_agent.messages``.
"""

from migbench_agent.context.prepare import (
    build_initial_messages,
    estimate_chars,
    prepare_messages_for_model,
)

__all__ = [
    "build_initial_messages",
    "estimate_chars",
    "prepare_messages_for_model",
]
