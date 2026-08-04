"""Post-rewrite deterministic observer (analysis/check)."""

from migbench_pipeline.observer.core import observe_run
from migbench_pipeline.observer.errors import ObserveError

__all__ = ["ObserveError", "observe_run"]
