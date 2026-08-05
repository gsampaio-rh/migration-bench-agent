"""OpenAI-style tool schemas for the residual agent."""

from __future__ import annotations

from typing import Any

READ_WINDOW = 100

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a windowed slice of a file under the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "offset": {"type": "integer", "default": 1},
                    "limit": {"type": "integer", "default": READ_WINDOW},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "Search filenames or content under the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["filename", "content"],
                        "default": "content",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace exact old_string with new_string in a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell",
            "description": "Run a shell command in the workspace (mvn probes, etc.).",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mvn_verify",
            "description": (
                "Run the handover mvn_verify check (usually mvn clean verify). "
                "Use mid-loop to probe before yielding."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_class_majors",
            "description": (
                "Run the handover class_majors check (exclusive bytecode majors)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_spring_boot_floor",
            "description": (
                "Run the handover spring_boot_floor check (Boot major >= 3)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_goal_verifiers",
            "description": (
                "Run every goal.verifiers check (mvn_verify, class_majors, "
                "spring_boot_floor). Mid-loop probe of the full yield suite."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_pom",
            "description": "Summarize POM java props and Spring Boot version.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]
