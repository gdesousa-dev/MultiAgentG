"""Why a call to a brain can fail."""

from enum import StrEnum, auto


class FailureKind(StrEnum):
    """The causes the router and the ladder tell apart.

    The values are stored and sent, so they never change. A rate limit recovers in
    seconds; an exhausted quota only at a known date.
    """

    INVALID_REQUEST = auto()
    CONTEXT_WINDOW_EXCEEDED = auto()
    AUTHENTICATION = auto()
    PERMISSION = auto()
    RATE_LIMIT = auto()
    QUOTA_EXHAUSTED = auto()
    OVERLOADED = auto()
    TIMEOUT = auto()
    UPSTREAM = auto()
    UNAVAILABLE = auto()
