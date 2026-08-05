"""LLM-facing prompt and user-message copy (sole home for model-visible wording)."""

from migbench_agent.messages.prompts import (
    cleared_tool_result_placeholder,
    compact_sticky_suffix,
    fail_continue_user_message,
    initial_user_framing_content,
    sticky_user_payload,
    system_instructions,
    yield_starvation_warn_message,
)

__all__ = [
    "cleared_tool_result_placeholder",
    "compact_sticky_suffix",
    "fail_continue_user_message",
    "initial_user_framing_content",
    "sticky_user_payload",
    "system_instructions",
    "yield_starvation_warn_message",
]
