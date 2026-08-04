# Project checklist — migbench-agent-compare

## Design
- [x] EXPERIMENT.md hypotheses + metrics
- [x] experiment.yaml
- [x] Layout v2 paths documented

## Implement
- [x] collect_run_metrics.py
- [x] scripts/generate_experiment_report.py → runs/<run_id>/report.html

## Validate
- [x] Smoke metrics + HTML on proof RUN_ID (migrated)
- [ ] pipeline_only baseline run (future)
- [x] Second model condition (`agent_claude_vertex` on
      `20260804T184908Z-v1.1.0-claude-vertex15`) + multi-condition compare report
