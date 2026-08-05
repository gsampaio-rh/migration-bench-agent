# Residual agent architecture (`migbench_agent`)

Durable map of the package after the hygiene reshape. Companion ops docs:
[`residual-agent.md`](residual-agent.md) (how to run), [`run-layout.md`](run-layout.md)
(on-disk layout), [`tech-debt.md`](tech-debt.md) (product debt).

Architecture audit: `.harness/audits/audit-architecture-20260805T115053Z.json`
(score **B** — clear layers; one `tools ↔ policy` import cycle).

## Purpose

Thin ReAct coding loop that consumes pipeline `handover.json` (schema v3), edits
the workspace via ACI tools, and stops when **internal** completion rules pass.
External MigrationBench / Amazon scoring is never invoked from this package.

```text
cli → harness.run_agent
        ├─ llm.Provider          (think)
        ├─ tools.ToolExecutor    (act)
        ├─ hooks.*               (lifecycle, by fire moment)
        ├─ policy.yield_completion  (yield → quality gate)
        ├─ context.*             (message prepare/clear/sticky/compact)
        ├─ artifacts.task_state  (persist + task queries)
        └─ observability.AgentTrace
```

## Package responsibilities

| Package / module | Role | Depends on (intended) |
|---|---|---|
| `cli` / `__main__` | Composition root: parse args, resolve workspace, build provider, exit codes | harness, llm, workspace |
| `harness` | ReAct loop: LLM turn → tools → hooks; budget; result.json | hooks, tools, context, artifacts, budget, llm |
| `hooks` | Deterministic lifecycle: `post_tool`, `on_tool_streak`, `on_yield` | policy, artifacts, messages, observability, tools |
| `policy` | Yield-completion rules only (`yield_completion`) | goal-check **ports** (today: `tools.goal_checks` — see debt) |
| `tools` | ACI + named checks: schemas, executor, `goal_checks`, `maven_parse`, shell policy | config, workspace; should not own pass/fail predicates |
| `context` | Assemble hygiene (prepare / clear / sticky / compact) — not a hook | config, messages |
| `messages` | LLM-facing copy (system/user prompts, gate feedback) | artifacts (task queries for prompts) |
| `artifacts` | On-disk agent dirs + `task_state` load/save + open-error queries | observability (re-export / facade only where needed) |
| `observability` | Session trace: events, console, llm_turns, token_totals, `AgentTrace` | (filesystem) |
| `llm` | `Provider` Protocol + adapters (`fake`, OpenAI-compatible, Vertex Claude) | — |
| `config` / `budget` | Knobs and turn/gate budget | config ← budget |
| `workspace` / `errors` | Path resolution; typed agent errors | — |

## ReAct moments

| Moment | Meaning | Where |
|---|---|---|
| Think | One LLM completion | `harness` + `llm` |
| Act | Tool call(s) | `tools.ToolExecutor` |
| Post-tool | After each tool observation | `hooks.post_tool` |
| Tool streak | Consecutive tool-only turns (F1 ladder) | `hooks.on_tool_streak` |
| Yield | Content-only assistant turn → claim done | `hooks.on_yield` → `policy.evaluate_yield_completion` |

Yield is **not** every think. Quality gate runs on yield (and forced yield from
the streak ladder), not on every LLM turn.

## Quality gate (internal)

Pass when all hold (see `policy.yield_completion`):

1. Every `goal.verifiers` entry passes (`run_goal_verifiers` → `tools.run_goal_check`)
2. Every `tasks[]` item with `severity == "error"` is `done` (reconciled in task_state)
3. Handover stop flags (`require_all_verifiers`, `require_all_error_tasks_done`)

Named tools expose the same checks to the model (`mvn_verify`,
`check_class_majors`, `check_spring_boot_floor`, `run_goal_verifiers`) without
making the gate itself a “tool-only” concern — the authoritative predicate lives
in `policy`.

## Contexts (do not conflate)

| Concept | Owner | Role |
|---|---|---|
| `residual_graph` | pipeline | Migration DAG / remaining work units |
| `handover.json` `tasks[]` | pipeline → agent input | Prioritized residual tasks + goal/verifiers |
| `agent/task_state.json` | agent | Slim open/done projection + sticky HS fields |

The agent loop never loads `residual_graph`.

## Dependency notes

Intended direction (outer → inner):

```text
cli → harness → hooks → policy
                ↘ tools (ACI)
                ↘ context / messages / artifacts / observability
```

**Known debt:** `tools ↔ policy` cycle —

- `tools.executor` imports `policy.run_goal_verifiers` for the named suite tool
- `policy.yield_completion` imports `tools.goal_checks` for I/O

Preferred fix (not blocking docs): ports next to policy; harness wires
`run_goal_check` / suite into `ToolExecutor` so neither package imports the other.

## Invariants

1. No Amazon / MigrationBench / `final_eval` inside the agent loop.
2. `agent_status=passed` ≠ Amazon success.
3. Hooks enforce lifecycle; prompts do not soft-replace gates.
4. Knobs live in `config` / handover budget; wording in `messages`.
