"""Eval failure types."""


class EvalError(Exception):
    """Raised on integrity preflight failures before an eval report can be written."""
