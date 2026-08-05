"""OpenAI-style tool schemas for the residual agent."""

from __future__ import annotations

from typing import Any

READ_WINDOW = 100

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a windowed slice of a file under the workspace. "
                "Use when you need exact file content. Do not use to dump "
                "entire large files — prefer offset/limit windows."
            ),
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
            "description": (
                "Search filenames or content under the workspace. "
                "Use when locating symbols or paths; prefer over recursive shell find."
            ),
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
            "description": (
                "Replace exact old_string with new_string in a file. "
                "Use for precise edits; old_string must match uniquely. "
                "After edits, probe with mvn_verify or shell before yielding."
            ),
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
            "description": (
                "Run a shell command in the workspace (targeted mvn probes, etc.). "
                "Use for ad-hoc probes. Prefer named mvn_verify for the yield suite. "
                "Do not repeat an identical failing command unchanged."
            ),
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
                "Pass requires exit_code=0 AND num_tests>0 (Surefire discovery). "
                "Use mid-loop before yielding. Do not treat exit 0 with zero "
                "tests as success."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_class_majors",
            "description": (
                "Run the handover class_majors check (exclusive bytecode majors, "
                "usually {61}). Use after compiler/BOM changes; not a substitute "
                "for mvn_verify."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_spring_boot_floor",
            "description": (
                "Run the handover spring_boot_floor check (Boot major >= 3 when "
                "present). Use when Boot version may be below the floor."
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
                "spring_boot_floor). Mid-loop probe of the full yield suite. "
                "Prefer before claiming done."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_pom",
            "description": (
                "Summarize POM java props and Spring Boot version. "
                "Use before editing compiler/Boot coordinates."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
]
