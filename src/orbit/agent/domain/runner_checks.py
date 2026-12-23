from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RunnerAccepted:
    pass


@dataclass(frozen=True)
class RunnerRefused:
    reason: str


RunnerCheck = RunnerAccepted | RunnerRefused


def refuse_first(reasons: Sequence[str]) -> RunnerCheck:
    return RunnerRefused(reasons[0]) if reasons else RunnerAccepted()
