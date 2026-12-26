from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text

NO_FINDING = "Name the finding, such as F2."
NO_REASON = "Say why you couldn't prove it."


@dataclass(frozen=True)
class CannotProve:
    finding: str
    reason: str


def read_cannot_prove(arguments: Mapping[str, Any]) -> CannotProve | ArgumentsRefused:
    finding = read_text(arguments, "finding").strip()
    reason = read_text(arguments, "reason").strip()
    if not finding:
        return ArgumentsRefused(NO_FINDING)
    if not reason:
        return ArgumentsRefused(NO_REASON)
    return CannotProve(finding, reason)
