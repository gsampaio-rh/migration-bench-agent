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

### Providers

| `--provider` / `MIGBENCH_AGENT_PROVIDER` | Notes |
|---|---|
| `fake` / `fake:*` | Offline scripts for tests |
| `openai_compatible` | OpenAI-style HTTP; needs `MIGBENCH_AGENT_BASE_URL` (+ optional `MIGBENCH_AGENT_API_KEY`, `MIGBENCH_AGENT_MODEL`) |
| `vertex_claude` | Claude on Vertex AI Agent Platform (alias: `vertex`) |

#### Vertex Claude (`vertex_claude`)

| Env | Required | Description |
|---|---|---|
| `MIGBENCH_VERTEX_PROJECT` | yes | GCP project ID |
| `MIGBENCH_VERTEX_REGION` | yes | Region (`global`, `us-east5`, …) |
| `MIGBENCH_VERTEX_MODEL` | yes | Claude model ID on Vertex (e.g. `claude-sonnet-4-5@20250929`) |
| `MIGBENCH_VERTEX_AUTH` | yes | `adc` or `api_key` |
| `MIGBENCH_VERTEX_API_KEY` | when `auth=api_key` | Google API key for Vertex |
| `MIGBENCH_VERTEX_MAX_TOKENS` | no | Default `8192` |
| `MIGBENCH_VERTEX_TEMPERATURE` | no | Falls back to `MIGBENCH_AGENT_TEMPERATURE` / `0.0` |

`auth=adc` uses Application Default Credentials at request time (`gcloud auth application-default login`); no API key at construction.

### Prepare a Claude condition run (reuse proof pipeline)

Do **not** point the Claude batch at the Devstral proof workspaces — those were mutated by the agent. Clone pipeline/handover and restore each workspace from `baseline` + `artifacts/rewrite.diff`:

```bash
python3 scripts/prepare-agent-condition-run.py \
  --source-run runs/20260804T160044Z-v1.0.0-devstral-pipeline15 \
  --dest-run runs/<new_claude_run_id>
```

IDs come from `bench/selected.json` only. Then run the agent (live credentials required):

```bash
MIGBENCH_AGENT_PROVIDER=vertex_claude \
MIGBENCH_VERTEX_PROJECT=… \
MIGBENCH_VERTEX_REGION=us-east5 \
MIGBENCH_VERTEX_MODEL=claude-sonnet-4-5@20250929 \
MIGBENCH_VERTEX_AUTH=adc \
  ./scripts/run-agent-batch.sh runs/<new_claude_run_id>
```

Artifacts: `agent_batch.jsonl`, `agent_batch_summary.json`, plus per-repo `agent/`.
If the LLM listens on the host, set `MIGBENCH_PODMAN_HOST_NET=1` or point
`MIGBENCH_AGENT_BASE_URL` at `http://host.containers.internal:<port>`.

## Inner stop

The agent's stop-eval / quality gate (`mvn_verify`, exclusive `class_majors`,
optional `spring_boot_floor`, residual error tasks) is an **internal** harness
gate. It is **not** the published Amazon / MigrationBench Class C maximal judge;
`agent_status=passed` must not be treated as Amazon success.

Pass only when **all** hold:

1. Every `goal.verifiers` entry passes
2. Every `tasks[]` item with `severity == "error"` is `done` (harness-reconciled)
3. `goal.stop.require_all_verifiers` and `goal.stop.require_all_error_tasks_done`

Verifiers include `mvn_verify`, `class_majors`, and (when Spring is detected)
`spring_boot_floor` (Boot major ≥ 3).

## Budget

From handover: `max_turns: 80`,
`escalate_after_consecutive_failed_stop_evals: 3`,
`yield_starvation_warn_after: 8`,
`yield_starvation_force_after: 12`.

**F1 yield-starvation ladder:** after N consecutive tool-only turns the harness
injects a warn (does not stop), then forces a stop-eval; repeated failed
post-edit stop-evals still escalate. Env overrides:
`MIGBENCH_AGENT_YIELD_WARN_AFTER`, `MIGBENCH_AGENT_YIELD_FORCE_AFTER`.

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
