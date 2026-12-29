from orbit.agent.domain.background_tests import word_round_broken
from orbit.agent.domain.verification import VerificationStep, word_kill


def test_a_round_broken_by_a_killed_step_ends_its_reason_before_the_next_sentence() -> None:
    step = VerificationStep(name="fuzz", command=("fuzz",), set="fuzz")

    message = word_round_broken("fuzz", word_kill(step))

    assert message == (
        "Background test fuzz is broken: fuzz was killed, likely out of memory."
        " It waits until the branch moves."
    )
