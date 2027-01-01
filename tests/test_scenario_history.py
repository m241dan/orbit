from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.scenario_history import (
    MAX_SCENARIO_STEPS,
    MAX_STEP_WORDS,
    ChangedScenario,
    ScenarioStep,
    add_steps,
    answer_owner_step,
    build_proposed_step,
    build_step,
    build_unrecorded_step,
    count_run_step,
    count_unsent_step,
    edit_scenario_step,
    keep_state,
    list_taken_steps,
    mark_stopped_step,
    record_run_step,
    retire_scenario_step,
    take_approved_step,
    take_judged_steps,
    take_step,
    take_step_if_changed,
)
from orbit.agent.domain.scenario_runs import ScenarioVersion
from orbit.agent.domain.scenarios import (
    ScenarioRefused,
    ScenarioStatus,
    ScenarioStop,
    ScenarioVerdict,
    StoredScenario,
    answer_owner,
    approve_as,
    retire_scenario,
)
from orbit.protocol import ScenarioApprover
from orbit.wording import ELLIPSIS
from tests.scenario_helpers import SCENARIO

AT = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
LATER = AT + timedelta(minutes=5)
HELD = StoredScenario(1, SCENARIO)
WRITTEN = StoredScenario(1, replace(SCENARIO, writing="written", write_attempts=1))
VERSION = ScenarioVersion(1, SCENARIO.title, SCENARIO.sentence, ("pytest",), 7)
PASSED = build_step(AT, "ran", result="passed")
FAILED = build_step(AT, "ran", result="failed")
STOP = ScenarioStop("No coder is enabled to fix it.", "live")


def steps_of(stored: StoredScenario | ScenarioRefused) -> tuple[ScenarioStep, ...]:
    assert isinstance(stored, StoredScenario)
    return list_taken_steps(stored)


def test_a_step_keeps_words_up_to_the_limit_and_cuts_longer_ones_with_an_ellipsis() -> None:
    kept = build_step(AT, "answered", words="a" * MAX_STEP_WORDS)
    cut = build_step(AT, "answered", words="a" * (MAX_STEP_WORDS + 1))

    assert kept.words == "a" * MAX_STEP_WORDS
    assert cut.words is not None
    assert (len(cut.words), cut.words[-1]) == (MAX_STEP_WORDS, ELLIPSIS)


def test_a_step_without_words_has_none_and_counts_one() -> None:
    assert build_step(AT, "retired") == ScenarioStep(AT, "retired", None, None, 1, None)


def test_a_proposal_is_stepped_at_its_time_with_its_author() -> None:
    assert build_proposed_step(SCENARIO) == ScenarioStep(
        SCENARIO.at, "proposed", None, SCENARIO.author
    )


def test_taking_a_step_keeps_the_state_and_adds_the_step_after_those_taken() -> None:
    first = take_step(HELD, PASSED)
    second = take_step(first, FAILED)

    assert keep_state(second) == HELD
    assert list_taken_steps(second) == (PASSED, FAILED)
    assert list_taken_steps(HELD) == ()


def test_a_refusal_takes_no_step() -> None:
    refused = ScenarioRefused("no")

    assert take_step(refused, PASSED) is refused
    assert take_step_if_changed(HELD, refused, PASSED) is refused


def test_a_step_taken_only_if_changed_is_left_off_an_unchanged_state() -> None:
    changed = retire_scenario(HELD)

    assert take_step_if_changed(HELD, HELD, PASSED) == HELD
    assert steps_of(take_step_if_changed(HELD, changed, PASSED)) == (PASSED,)


def test_a_pass_of_the_fired_version_takes_a_ran_passed_step() -> None:
    recorded = record_run_step(WRITTEN, VERSION, "passed", AT)

    assert recorded.scenario.status == "passing"
    assert list_taken_steps(recorded) == (PASSED,)


def test_a_pass_of_an_already_passing_scenario_still_takes_its_step() -> None:
    passing = StoredScenario(1, replace(WRITTEN.scenario, status="passing"))

    recorded = record_run_step(passing, VERSION, "passed", AT)

    assert keep_state(recorded) == passing
    assert list_taken_steps(recorded) == (PASSED,)


@pytest.mark.parametrize("status", ["disputed", "retired"])
def test_a_run_of_a_settled_scenario_takes_no_step(status: ScenarioStatus) -> None:
    settled = StoredScenario(1, replace(WRITTEN.scenario, status=status))

    assert list_taken_steps(record_run_step(settled, VERSION, "failed", AT)) == ()


def test_a_run_of_another_version_takes_an_unrecorded_step_for_the_change() -> None:
    rewritten = StoredScenario(1, replace(WRITTEN.scenario, write_attempts=2))

    recorded = record_run_step(rewritten, VERSION, "passed", AT)

    assert list_taken_steps(recorded) == (
        ScenarioStep(AT, "ran", None, "changed", result="unrecorded"),
    )


def test_a_run_without_a_result_takes_an_unrecorded_step_with_its_reason() -> None:
    counted = count_run_step(WRITTEN, "killed", AT)

    assert counted.scenario.unrecorded is not None
    assert list_taken_steps(counted) == (build_unrecorded_step(AT, "killed"),)


def test_a_retired_scenarios_run_without_a_result_takes_no_step() -> None:
    retired = retire_scenario(WRITTEN)

    assert list_taken_steps(count_run_step(retired, "killed", AT)) == ()


def test_an_unsent_run_takes_its_step_unless_no_step_may_run_it() -> None:
    assert list_taken_steps(count_unsent_step(WRITTEN, AT)) == (
        build_unrecorded_step(AT, "unsent"),
    )
    assert list_taken_steps(count_unsent_step(HELD, AT)) == ()


def test_a_verdict_takes_a_judged_step_with_its_kind_and_words() -> None:
    verdict = ScenarioVerdict("code", "The login lets an expired token in.")

    assert steps_of(take_judged_steps(HELD, verdict, AT)) == (
        build_step(AT, "judged", words="code: The login lets an expired token in."),
    )


def test_an_unclear_verdict_takes_a_judged_step_then_an_asked_step_with_the_question() -> None:
    verdict = ScenarioVerdict("unclear", "Should a token expire at midnight or after a day?")

    assert steps_of(take_judged_steps(HELD, verdict, AT)) == (
        build_step(AT, "judged", words=f"unclear: {verdict.words}"),
        build_step(AT, "asked", words=verdict.words),
    )


def test_a_new_stop_takes_a_stopped_step_with_its_reason() -> None:
    assert list_taken_steps(mark_stopped_step(HELD, STOP, AT)) == (
        build_step(AT, "stopped", words=STOP.reason),
    )


def test_the_same_stop_again_or_a_stop_cleared_takes_no_step() -> None:
    stopped = StoredScenario(1, replace(SCENARIO, stopped=STOP.reason))

    assert list_taken_steps(mark_stopped_step(stopped, STOP, AT)) == ()
    assert list_taken_steps(mark_stopped_step(stopped, None, AT)) == ()


def test_a_stop_out_of_its_scope_takes_no_step() -> None:
    failing_only = ScenarioStop(STOP.reason, "failing")

    assert list_taken_steps(mark_stopped_step(HELD, failing_only, AT)) == ()


def test_an_edit_takes_an_edited_step_and_a_refused_one_none() -> None:
    edited = edit_scenario_step(HELD, "A fresh login is let in", SCENARIO.sentence, AT)
    refused = edit_scenario_step(retire_scenario(HELD), "New", SCENARIO.sentence, AT)

    assert steps_of(edited) == (build_step(AT, "edited"),)
    assert isinstance(refused, ScenarioRefused)


@pytest.mark.parametrize("approved_by", ["owner", "standing"])
def test_an_approval_takes_an_approved_step_with_its_approver(
    approved_by: ScenarioApprover,
) -> None:
    approved = approve_as(HELD, approved_by)

    assert steps_of(take_approved_step(HELD, approved, approved_by, AT)) == (
        build_step(AT, "approved", words=approved_by),
    )


def test_an_approval_leaving_the_state_as_it_was_takes_no_step() -> None:
    assert take_approved_step(HELD, HELD, "owner", AT) == HELD


def test_a_refused_approval_is_passed_through_as_it_is() -> None:
    refused = ScenarioRefused("Scenario S1 is retired.")

    assert take_approved_step(HELD, refused, "owner", AT) is refused


def test_a_retirement_takes_a_retired_step() -> None:
    retired = retire_scenario_step(HELD, AT)

    assert retired.scenario.status == "retired"
    assert list_taken_steps(retired) == (build_step(AT, "retired"),)


def test_retiring_a_retired_scenario_takes_no_step() -> None:
    retired = retire_scenario(HELD)

    assert retire_scenario_step(retired, AT) == retired


def test_an_answer_takes_an_answered_step_with_the_answer() -> None:
    asked = StoredScenario(1, replace(SCENARIO, status="disputed", question="Midnight or a day?"))

    answered = answer_owner_step(asked, "After a day.", AT)

    assert isinstance(answered, StoredScenario)
    assert answered.scenario.question is None
    assert steps_of(answered) == (build_step(AT, "answered", words="After a day."),)


@pytest.mark.parametrize("stored", [HELD, retire_scenario(HELD)])
def test_an_answer_refused_is_passed_through_as_answer_owner_refuses_it(
    stored: StoredScenario,
) -> None:
    assert answer_owner_step(stored, "After a day.", AT) == answer_owner(stored)


def test_three_passes_in_a_row_fold_into_one_step_counting_three_at_the_last_time() -> None:
    passes = [replace(PASSED, at=AT + timedelta(minutes=minutes)) for minutes in (0, 1, 2)]

    assert add_steps((), passes) == (replace(PASSED, at=AT + timedelta(minutes=2), count=3),)


def test_a_failure_between_passes_starts_a_new_step() -> None:
    assert add_steps((), [PASSED, FAILED, PASSED]) == (PASSED, FAILED, PASSED)


def test_runs_without_a_result_fold_only_while_their_reason_is_the_same() -> None:
    killed = build_unrecorded_step(AT, "killed")
    again = build_unrecorded_step(LATER, "killed")
    unprepared = build_unrecorded_step(LATER, "unprepared")

    assert add_steps((killed,), [again, unprepared]) == (
        replace(killed, at=LATER, count=2),
        unprepared,
    )


def test_a_step_other_than_a_run_never_folds() -> None:
    answered = build_step(AT, "answered", words="Midnight.")

    assert add_steps((answered,), [answered]) == (answered, answered)


def test_the_step_past_the_limit_drops_the_oldest() -> None:
    history = tuple(build_step(AT + timedelta(seconds=n), "retired") for n in range(100))
    newest = build_step(LATER, "edited")

    kept = add_steps(history, [newest])

    assert len(kept) == MAX_SCENARIO_STEPS
    assert kept == (*history[1:], newest)


def test_a_changed_scenario_is_a_stored_scenario_whose_state_alone_is_kept() -> None:
    changed = ChangedScenario(1, SCENARIO, (PASSED,))

    assert isinstance(changed, StoredScenario)
    assert keep_state(changed) == HELD
    assert changed != HELD
