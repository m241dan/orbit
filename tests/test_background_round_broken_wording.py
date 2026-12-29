import pytest

from orbit.agent.domain.background_tests import word_round_broken
from orbit.agent.domain.verification import VerificationStep, word_kill


@pytest.mark.parametrize(
    "reason",
    ["fuzz exited 2", "fuzz exited 2. \n", "fuzz exited 2\n"],
)
def test_a_broken_round_ends_its_reason_with_one_full_stop(reason: str) -> None:
    assert word_round_broken("fuzz", reason) == (
        "Background test fuzz is broken: fuzz exited 2. It waits until the branch moves."
    )


def test_a_round_broken_by_a_killed_step_ends_the_kill_with_a_full_stop() -> None:
    step = VerificationStep(name="fuzz", command=("fuzz",), set="fuzz")

    assert word_round_broken("fuzz", word_kill(step)) == (
        "Background test fuzz is broken: fuzz was killed, likely out of memory."
        " It waits until the branch moves."
    )
