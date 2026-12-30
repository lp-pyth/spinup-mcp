class SpinupError(Exception):
    """A problem worth telling the agent about. The message must never contain credentials."""


class OutcomeUnknown(SpinupError):
    """The connection broke during a change, so it may or may not have happened."""
