"""Observer failure types."""


class ObserveError(Exception):
    """Raised on integrity preflight failures before an observer report can be written."""
