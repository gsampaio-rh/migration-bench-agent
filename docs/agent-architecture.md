# Residual agent architecture (`migbench_agent`)

Durable map of the package after the hygiene reshape. Companion ops docs:
[`residual-agent.md`](residual-agent.md) (how to run), [`run-layout.md`](run-layout.md)
(on-disk layout), [`tech-debt.md`](tech-debt.md) (product debt).

Architecture audit: `.harness/audits/audit-architecture-20260805T115053Z.json`
(score **B** at audit time for a `tools ↔ policy` cycle; cycle resolved by
keeping suite I/O in `tools.goal_checks`, policy → tools only).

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
| `policy` | Yield-completion rules only (`yield_completion`) | `tools.goal_checks` (suite I/O); no reverse import |
| `tools` | ACI + named checks: schemas, executor, `goal_checks` (check + suite I/O), `maven_parse`, shell policy | config, workspace; does not own pass/fail predicates |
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

1. Every `goal.verifiers` entry passes (`tools.run_goal_verifiers` → `run_goal_check`)
2. Every `tasks[]` item with `severity == "error"` is `done` (reconciled in task_state)
3. Handover stop flags (`require_all_verifiers`, `require_all_error_tasks_done`)

`mvn_verify` requires **exit_code=0 and num_tests>0**. Surefire discovery
counts testcases in every module (`**/target/surefire-reports/TEST-*.xml`),
not only the reactor root. Exit 0 with zero discovered tests is
`ZERO_TESTS_DISCOVERED`, not a pass. `dependency_floors` blocks yield while
any GAV is below vendored floors (Amazon dep alignment). Fail-continue copy
uses Goal / Unmet / Evidence / Next / Do NOT.

Context compact (`aggressive_compact`) keeps a role-safe recent window so a
sticky `user` message is never followed by an orphan `tool` role. `edit_file`
on `pom.xml` rejects non-well-formed XML and duplicate project-level Maven
identity tags before writing. LLM transport retries timeouts and
`RemoteDisconnected` (→ `provider_timeout` after attempts).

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

**Dependency direction (checks):** suite + single-check I/O live in
`tools.goal_checks`. `policy` imports that leaf for yield evaluation;
`tools.executor` calls the same leaf for the named suite tool. No
`tools → policy` import.

## Invariants

1. No Amazon / MigrationBench / `final_eval` inside the agent loop.
2. Amazon maximal `Success` is the only bench pass; `agent_status=passed` is
   harness stop telemetry only.
3. Hooks enforce lifecycle; prompts do not soft-replace gates. Stop rules must
   align with Amazon sensors (fix discovery/alignment, do not drop necessary gates).
4. Knobs live in `config` / handover budget; wording in `messages`.
