"""Scripted FakeProvider for offline harness tests."""

from __future__ import annotations

from typing import Any

from migbench_agent.llm.port import ProviderResult, ToolCall


class FakeProvider:
    """Scripted provider for offline harness tests.

    Scripts:
    - ``repair``: edit Boot→3.x, shell probe, yield (pass with mocks)
    - ``escalate``: edit keeping Boot 2.x, yield, repeat until escalate
    - ``noop_yield``: immediately yield without tools
    - ``never_yield``: always emit tool_calls (edit_file); never content-only yield
    - ``tools_then_yield``: N tool-only turns then one yield (for counter-reset tests)
    """

    def __init__(
        self, script: str = "noop_yield", *, tools_before_yield: int = 2
    ) -> None:
        self.script = script
        self.tools_before_yield = tools_before_yield
        self._step = 0

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ProviderResult:
        self._step += 1
        if self.script == "noop_yield":
            return ProviderResult(
                content="done",
                model="fake",
                raw={"usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
            )
        if self.script == "repair":
            return self._repair_step()
        if self.script == "escalate":
            return self._escalate_step()
        if self.script == "never_yield":
            return self._never_yield_step()
        if self.script == "tools_then_yield":
            return self._tools_then_yield_step()
        return ProviderResult(content="unknown script", model="fake")

    def _repair_step(self) -> ProviderResult:
        fake_usage = {
            "usage": {
                "prompt_tokens": 10 * self._step,
                "completion_tokens": 5,
                "total_tokens": 10 * self._step + 5,
            }
        }
        if self._step == 1:
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="edit_file",
                        arguments={
                            "path": "pom.xml",
                            "old_string": "2.1.3.RELEASE",
                            "new_string": "3.2.0",
                        },
                    )
                ],
                model="fake",
                raw=fake_usage,
            )
        if self._step == 2:
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="shell",
                        arguments={"command": "mvn -q -DskipTests compile"},
                    )
                ],
                model="fake",
                raw=fake_usage,
            )
        if self._step == 3:
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="run_verifier",
                        arguments={"id": "all"},
                    )
                ],
                model="fake",
                raw=fake_usage,
            )
        return ProviderResult(
            content="repair complete", model="fake", raw=fake_usage
        )

    def _escalate_step(self) -> ProviderResult:
        # Odd steps: mutate a comment marker while leaving Boot 2.x
        # Even steps: yield for stop-eval
        cycle = (self._step - 1) % 2
        round_i = (self._step - 1) // 2
        if cycle == 0:
            old = (
                "<modelVersion>4.0.0</modelVersion>"
                if round_i == 0
                else f"<!--migbench-agent-{round_i - 1}-->"
            )
            new = f"<!--migbench-agent-{round_i}-->"
            if round_i == 0:
                new = (
                    "<modelVersion>4.0.0</modelVersion>"
                    f"<!--migbench-agent-{round_i}-->"
                )
            else:
                old = f"<!--migbench-agent-{round_i - 1}-->"
                new = f"<!--migbench-agent-{round_i}-->"
            return ProviderResult(
                tool_calls=[
                    ToolCall(
                        id=f"e{self._step}",
                        name="edit_file",
                        arguments={
                            "path": "pom.xml",
                            "old_string": old,
                            "new_string": new,
                        },
                    )
                ],
                model="fake",
                raw={
                    "usage": {
                        "prompt_tokens": 20,
                        "completion_tokens": 5,
                        "total_tokens": 25,
                    }
                },
            )
        return ProviderResult(
            content=f"yield round {round_i}",
            model="fake",
            raw={
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                }
            },
        )

    def _never_yield_step(self) -> ProviderResult:
        """Always tool_calls; never take the harness yield branch."""
        round_i = self._step - 1
        if round_i == 0:
            old = "<modelVersion>4.0.0</modelVersion>"
            new = (
                "<modelVersion>4.0.0</modelVersion>"
                f"<!--migbench-agent-ny-{round_i}-->"
            )
        else:
            old = f"<!--migbench-agent-ny-{round_i - 1}-->"
            new = f"<!--migbench-agent-ny-{round_i}-->"
        return ProviderResult(
            tool_calls=[
                ToolCall(
                    id=f"ny{self._step}",
                    name="edit_file",
                    arguments={
                        "path": "pom.xml",
                        "old_string": old,
                        "new_string": new,
                    },
                )
            ],
            model="fake",
            raw={
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                }
            },
        )

    def _tools_then_yield_step(self) -> ProviderResult:
        """Cycle: N tool-only turns, then one yield (for counter-reset tests)."""
        cycle_len = self.tools_before_yield + 1
        pos = (self._step - 1) % cycle_len
        if pos < self.tools_before_yield:
            return self._never_yield_step()
        return ProviderResult(
            content="yield after tools",
            model="fake",
            raw={
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                }
            },
        )

