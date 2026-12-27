from dataclasses import fields

from orbit.agent.application.set_runs import SetResult
from orbit.agent.domain.verification import CheckSet, StepFailure, VerificationStep

STRESS_STEP = VerificationStep("Stress", ("stress",), "stress")
SOAK_STEP = VerificationStep("Soak", ("soak",), "soak")
NIGHTLY = CheckSet("nightly", (STRESS_STEP, SOAK_STEP), "holds_merges", visibility="hidden")


def test_a_set_result_keeps_its_first_failure_only_as_part_of_its_failures() -> None:
    stored = {field.name for field in fields(SetResult)}

    assert "found" not in stored, (
        f"SetResult stores both {sorted(stored & {'found', 'failures'})}: a failure in `found` "
        "can sit beside empty `failures`"
    )


def test_a_set_result_built_from_its_failures_finds_the_first() -> None:
    stress = StepFailure(STRESS_STEP, "stress broke")
    soak = StepFailure(SOAK_STEP, "soak broke")
    names = {field.name for field in fields(SetResult)}
    arguments = {"found": stress} if "found" in names else {}
    result = SetResult(NIGHTLY, "c4", "nightly", failures=(stress, soak), **arguments)
    empty = SetResult(NIGHTLY, "c4", "nightly", **arguments)

    assert result.found == stress and result.failure == stress
    assert empty.found is None and empty.failures == (), (
        "a SetResult with a failure in `found` holds no failures"
    )
