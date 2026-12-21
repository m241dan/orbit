"""Whether the runner accepts a request: the answer every one of its checks gives."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RunnerAccepted:
    """The runner may do what the request asks."""


@dataclass(frozen=True)
class RunnerRefused:
    """The runner won't do what the request asks, for ``reason``."""

    reason: str


RunnerCheck = RunnerAccepted | RunnerRefused
"""Whether the runner accepts a request."""


def refuse_first(reasons: Sequence[str]) -> RunnerCheck:
    """The answer to a request with ``reasons`` to refuse it: refused for the first, or accepted
    if there are none."""
    return RunnerRefused(reasons[0]) if reasons else RunnerAccepted()
