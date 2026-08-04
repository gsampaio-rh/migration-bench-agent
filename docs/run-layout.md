# Run layout v2

Per-repo packages are stage-paired. Run root holds thin index files only.

```text
runs/<run_id>/
  corpus.json
  summary.json           # pipeline rollup
  agent_summary.json     # agent batch rollup
  agent_batch.jsonl
  agent_batch.log
  eval_summary.json      # Amazon rollup (also eval/summary.json)
  dashboard.json         # live ops snapshot (atomic rewrite)
  metrics.json           # experiment rollup (optional; includes per_repo[])
  report.html            # experiment HTML report (optional)
  logs/{fetch,pipeline}.log
  eval/                  # Amazon scorer artifacts
  <instance_id>/
    src/{baseline,workspace}/
    artifacts/rewrite.diff
    stages/<stage>/{result.json|handover.json,stage.log,maven.log?}
    agent/
```

Handover entrypoint: `<id>/stages/handover/handover.json`  
Workspace: `<id>/src/workspace`

Proof `20260804T160044Z-v1.0.0-devstral-pipeline15` was **reorganized in place** (not re-executed) via:

```bash
python3 scripts/migrate_run_layout.py runs/<run_id>
```
