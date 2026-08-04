# Residual agent (`migbench-agent`)

The deterministic pipeline stops at per-repo `handover.json` (schema **v3**).
`migbench-agent` is a separate thin coding loop that consumes that handover.

## Flow

```text
pipeline (… → handover) → migbench-agent → exit
                              ↓
                    (optional, separate process)
                    scripts/run-external-eval.sh
```

External MigrationBench scoring is **never** invoked from inside the agent.

## Batch (sequential) + Podman

The sandbox image already includes `migbench-agent`, JDK 17, and Maven.
Agent runs are a **separate** container invocation (same volumes as the pipeline):

```bash
# After pipeline produced runs/<run_id>/*/handover.json
MIGBENCH_AGENT_BASE_URL=https://… \
MIGBENCH_AGENT_MODEL=RedHatAI/Devstral-Small-2-24B-Instruct-2512 \
  ./scripts/podman-agent-run.sh runs/<run_id>
```

Or on the host / inside an already-running sandbox shell:

```bash
./scripts/run-agent-batch.sh runs/<run_id>
```

Artifacts: `agent_batch.jsonl`, `agent_batch_summary.json`, plus per-repo `agent/`.
If the LLM listens on the host, set `MIGBENCH_PODMAN_HOST_NET=1` or point
`MIGBENCH_AGENT_BASE_URL` at `http://host.containers.internal:<port>`.

## Inner stop

Pass only when **all** hold:

1. Every `goal.verifiers` entry passes
2. Every `tasks[]` item with `severity == "error"` is `done` (harness-reconciled)
3. `goal.stop.require_all_verifiers` and `goal.stop.require_all_error_tasks_done`

Verifiers include `mvn_verify`, `class_majors`, and (when Spring is detected)
`spring_boot_floor` (Boot major ≥ 3).

## Budget

From handover: `max_turns: 80`,
`escalate_after_consecutive_failed_stop_evals: 3`.

## Artifacts

Under `runs/<run>/<instance>/agent/`:

- `trace.jsonl` — full ReAct timeline (llm_request/response, tool_start/end, tokens, stop_eval)
- `llm_turns/turn-NNN-request.json` / `turn-NNN-response.json` — full LLM I/O
- `llm_turns/turn-NNN-tool-*.json` — full tool observations
- `task_state.json`
- `result.json` (includes `token_totals`)
- `tool_logs/` (full command output when truncated in context)

Live console (stderr): `[agent t=N] LLM → …` / `LLM ← tokens=…` / `TOOL ▶/◀ …`.
Use `--verbose` / `--no-verbose`.
