from typing import Any

import pytest

from orbit.agent.domain.proving import CannotProve, read_cannot_prove
from orbit.agent.domain.refusals import ArgumentsRefused


def test_cannot_prove_reads_the_finding_and_the_reason_stripped() -> None:
    arguments = {"finding": " F2 ", "reason": "  The case can't happen.\n"}
    assert read_cannot_prove(arguments) == CannotProve("F2", "The case can't happen.")


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        ({"finding": "  ", "reason": "No case fails."}, "Name the finding, such as F2."),
        ({"reason": "No case fails."}, "Name the finding, such as F2."),
        ({"finding": "F2", "reason": " \n"}, "Say why you couldn't prove it."),
        ({"finding": "F2"}, "Say why you couldn't prove it."),
        ({}, "Name the finding, such as F2."),
    ],
)
def test_cannot_prove_refuses_an_empty_finding_or_reason(
    arguments: dict[str, Any], refusal: str
) -> None:
    assert read_cannot_prove(arguments) == ArgumentsRefused(refusal)
