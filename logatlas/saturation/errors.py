"""Errors whose message is meant for the user (endpoints turn them into ApiError)."""


class SaturationError(ValueError):
    """An expected problem with the inputs of a saturation-height calculation."""
