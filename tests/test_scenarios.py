from dataclasses import fields, replace
from datetime import timedelta
from typing import get_args

import pytest

from orbit.agent.domain.scenarios import (
    MAX_WRITE_ATTEMPTS,
    ArbiterVerdict,
    Scenario,
    ScenarioApproval,
    ScenarioFiles,
    ScenarioRefused,
    ScenarioRunResult,
    ScenarioStatus,
    ScenarioStop,
    ScenarioVerdict,
    StopScope,
    StoredScenario,
    UnrecordedRunReason,
    UnrecordedRuns,
    answer_owner,
    approve_as,
    approve_draft,
    approve_scenario,
    ask_owner,
    check_approval,
    check_retirement,
    count_scenario_fix,
    count_unrecorded_run,
    describe_scenario,
    dispute_scenario,
    edit_scenario,
    is_retired,
    keep_verdict,
    mark_listed,
    mark_stopped,
    name_approver,
    read_question,
    record_scenario_run,
    refuse_scenario_save,
    retire_scenario,
    save_scenario_files,
    wait_scenario,
    word_unknown_scenario,
)
from orbit.agent.domain.verification import MAX_FALLBACK_FIXES
from orbit.protocol import (
    APPROVED_SCENARIO,
    CHANGED_RUN,
    CODE_VERDICT,
    DISPUTED_SCENARIO,
    DRAFT_SCENARIO,
    FAILING_SCENARIO,
    KILLED_RUN,
    OWNER_APPROVAL,
    PASSING_SCENARIO,
    RETIRED_SCENARIO,
    SCENARIO_VERDICT,
    STANDING_APPROVAL,
    UNCLEAR_VERDICT,
    UNCONFIRMED_RUN,
    UNPREPARED_RUN,
    UNSAVED_RUN,
    UNSENT_RUN,
    UNSTARTED_RUN,
    WAITING_SCENARIO,
    WRITER_SCENARIO_AUTHOR,
    ScenarioChanged,
    ScenarioVerdictState,
    UnrecordedRunsState,
)
from orbit.protocol.scenarios import name_scenario
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.task_clocks import NOW

SCENARIO = replace(LATE_LOGIN, needs=("3",))
FILES = {".orbit-hidden/test_login.py": "def test_login(): ...\n"}
COMMAND = ("pytest", ".orbit-hidden/test_login.py")
WRITTEN = ScenarioFiles(FILES, COMMAND)
STATUSES: tuple[ScenarioStatus, ...] = get_args(ScenarioStatus)
APPROVALS: tuple[ScenarioApproval, ...] = get_args(ScenarioApproval)
LIVE: tuple[ScenarioStatus, ...] = ("waiting", "failing", "passing", "disputed")
RETIRED_S8 = ScenarioRefused("Scenario S8 is retired.")
RETIRED = ScenarioRefused("Scenario S7 is retired.")


def stored(
    status: ScenarioStatus = "waiting", approval: ScenarioApproval = "draft"
) -> StoredScenario:
    return StoredScenario(7, replace(SCENARIO, status=status, approval=approval))


def changed(before: StoredScenario, **changes: object) -> StoredScenario:
    return StoredScenario(before.id, replace(before.scenario, **changes))  # type: ignore[arg-type]


def test_the_domain_statuses_are_the_protocols_scenario_statuses() -> None:
    assert set(STATUSES) == {
        WAITING_SCENARIO,
        FAILING_SCENARIO,
        PASSING_SCENARIO,
        DISPUTED_SCENARIO,
        RETIRED_SCENARIO,
    }


def test_the_domain_approvals_are_the_protocols_scenario_approvals() -> None:
    assert set(APPROVALS) == {DRAFT_SCENARIO, APPROVED_SCENARIO}


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize(
    ("status", "retired"),
    [
        ("waiting", False),
        ("failing", False),
        ("passing", False),
        ("disputed", False),
        ("retired", True),
    ],
)
def test_a_scenario_is_retired_only_with_the_retired_status(
    status: ScenarioStatus, retired: bool, approval: ScenarioApproval
) -> None:
    assert is_retired(stored(status, approval)) is retired


def test_a_scenario_is_named_by_its_id() -> None:
    assert name_scenario(12) == "S12"


def test_a_new_scenario_is_an_unwritten_waiting_draft_with_no_attempts() -> None:
    assert (SCENARIO.approval, SCENARIO.status, SCENARIO.writing) == (
        "draft",
        "waiting",
        "unwritten",
    )
    assert (SCENARIO.fix_attempts, SCENARIO.write_attempts) == (0, 0)
    assert SCENARIO.listing == "unlisted"


def test_a_scenarios_state_holds_no_files_or_command() -> None:
    assert not {"files", "command"} & {field.name for field in fields(Scenario)}


def test_a_scenarios_files_repr_carries_none_of_its_files_text_or_command() -> None:
    shown = repr(WRITTEN)
    assert "def test_login" not in shown
    assert "test_login.py" not in shown


@pytest.mark.parametrize("status", LIVE)
def test_approving_a_draft_approves_it_keeping_its_status(status: ScenarioStatus) -> None:
    before = stored(status)

    assert approve_scenario(before) == changed(
        before, approval="approved", approved_by=OWNER_APPROVAL
    )


@pytest.mark.parametrize(
    ("standing", "approved_by"), [(True, STANDING_APPROVAL), (False, OWNER_APPROVAL)]
)
def test_an_approval_keeps_who_approved_it(standing: bool, approved_by: str) -> None:
    approved = approve_as(stored(), name_approver(standing))

    assert isinstance(approved, StoredScenario)
    assert approved.scenario.approved_by == approved_by


def test_a_new_scenario_has_no_approver() -> None:
    assert SCENARIO.approved_by is None


@pytest.mark.parametrize("status", LIVE)
def test_approving_an_approved_scenario_is_refused(status: ScenarioStatus) -> None:
    assert approve_scenario(stored(status, "approved")) == ScenarioRefused(
        "Scenario S7 is already approved."
    )


@pytest.mark.parametrize("approval", APPROVALS)
def test_approving_a_retired_scenario_is_refused(approval: ScenarioApproval) -> None:
    assert approve_scenario(stored("retired", approval)) == RETIRED


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", LIVE)
def test_saving_files_marks_the_scenario_written_and_waiting_counting_the_write(
    status: ScenarioStatus, approval: ScenarioApproval
) -> None:
    before = stored(status, approval)

    after = save_scenario_files(before, WRITTEN)

    assert after == changed(before, writing="written", status="waiting", write_attempts=1)


def test_saving_files_on_a_failing_scenario_makes_it_waiting_with_one_write() -> None:
    after = save_scenario_files(stored("failing"), WRITTEN)

    assert isinstance(after, StoredScenario)
    assert (after.scenario.status, after.scenario.write_attempts) == ("waiting", 1)


def test_saving_files_again_counts_each_write() -> None:
    before = StoredScenario(7, replace(SCENARIO, write_attempts=2))

    after = save_scenario_files(before, WRITTEN)

    assert isinstance(after, StoredScenario)
    assert after.scenario.write_attempts == 3


@pytest.mark.parametrize(
    ("status", "files", "command", "refusal"),
    [
        ("retired", FILES, COMMAND, RETIRED),
        ("retired", {}, (), RETIRED),
        ("waiting", {}, COMMAND, ScenarioRefused("Give the scenario at least one file.")),
        ("failing", FILES, (), ScenarioRefused("Give the command that runs the scenario.")),
        (
            "passing",
            FILES,
            ("", "test_login.py"),
            ScenarioRefused("Give the command that runs the scenario."),
        ),
        (
            "waiting",
            FILES,
            ("  ",),
            ScenarioRefused("Give the command that runs the scenario."),
        ),
    ],
)
def test_saving_files_is_refused_for_a_retired_scenario_no_files_or_no_command(
    status: ScenarioStatus,
    files: dict[str, str],
    command: tuple[str, ...],
    refusal: ScenarioRefused,
) -> None:
    assert save_scenario_files(stored(status), ScenarioFiles(files, command)) == refusal


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", ["waiting", "failing", "passing"])
@pytest.mark.parametrize(("result", "after"), [("passed", "passing"), ("failed", "failing")])
def test_a_run_result_sets_the_status_of_a_scenario_in_play_whatever_its_approval(
    status: ScenarioStatus,
    approval: ScenarioApproval,
    result: ScenarioRunResult,
    after: ScenarioStatus,
) -> None:
    before = stored(status, approval)

    assert record_scenario_run(before, result) == changed(before, status=after)


def test_a_failed_run_of_a_draft_scenario_makes_it_failing_and_still_draft() -> None:
    after = record_scenario_run(stored("waiting", "draft"), "failed")

    assert (after.scenario.approval, after.scenario.status) == ("draft", "failing")


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", ["disputed", "retired"])
@pytest.mark.parametrize("result", get_args(ScenarioRunResult))
def test_a_run_result_leaves_a_disputed_or_retired_scenario_as_it_was(
    status: ScenarioStatus, approval: ScenarioApproval, result: ScenarioRunResult
) -> None:
    before = stored(status, approval)

    assert record_scenario_run(before, result) == before


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", LIVE)
def test_disputing_a_scenario_makes_it_disputed(
    status: ScenarioStatus, approval: ScenarioApproval
) -> None:
    before = stored(status, approval)

    assert dispute_scenario(before) == changed(before, status="disputed")


@pytest.mark.parametrize("approval", APPROVALS)
def test_disputing_a_retired_scenario_is_refused(approval: ScenarioApproval) -> None:
    assert dispute_scenario(stored("retired", approval)) == RETIRED


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", STATUSES)
def test_retiring_a_scenario_retires_it_from_any_state(
    status: ScenarioStatus, approval: ScenarioApproval
) -> None:
    before = stored(status, approval)

    assert retire_scenario(before) == changed(before, status="retired")


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", LIVE)
def test_editing_a_scenario_makes_it_a_waiting_draft_with_its_new_words(
    status: ScenarioStatus, approval: ScenarioApproval
) -> None:
    before = stored(status, approval)

    after = edit_scenario(before, "A stale login is refused", "Given a stale token, ...")

    assert after == changed(
        before,
        title="A stale login is refused",
        sentence="Given a stale token, ...",
        approval="draft",
        status="waiting",
    )


def test_editing_an_approved_scenario_makes_it_draft_and_waiting() -> None:
    after = edit_scenario(stored("passing", "approved"), "New title", "New sentence")

    assert isinstance(after, StoredScenario)
    assert (after.scenario.approval, after.scenario.status) == ("draft", "waiting")


def test_editing_an_approved_scenario_forgets_who_approved_it() -> None:
    approved = changed(stored("passing", "approved"), approved_by=STANDING_APPROVAL)

    after = edit_scenario(approved, "New title", "New sentence")

    assert isinstance(after, StoredScenario)
    assert after.scenario.approved_by is None


@pytest.mark.parametrize("approval", APPROVALS)
def test_editing_a_retired_scenario_is_refused(approval: ScenarioApproval) -> None:
    assert edit_scenario(stored("retired", approval), "New title", "New sentence") == RETIRED


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", LIVE)
def test_waiting_a_scenario_makes_it_waiting(
    status: ScenarioStatus, approval: ScenarioApproval
) -> None:
    before = stored(status, approval)

    assert wait_scenario(before) == changed(before, status="waiting")


@pytest.mark.parametrize("approval", APPROVALS)
def test_waiting_a_retired_scenario_leaves_it_retired(approval: ScenarioApproval) -> None:
    before = stored("retired", approval)

    assert wait_scenario(before) == before


@pytest.mark.parametrize("approval", APPROVALS)
@pytest.mark.parametrize("status", STATUSES)
def test_counting_a_fix_adds_one_fix_attempt_and_nothing_else(
    status: ScenarioStatus, approval: ScenarioApproval
) -> None:
    before = StoredScenario(7, replace(SCENARIO, status=status, approval=approval, fix_attempts=2))

    assert count_scenario_fix(before) == changed(before, fix_attempts=3)


@pytest.mark.parametrize("status", STATUSES)
def test_marking_a_scenario_listed_changes_nothing_else(status: ScenarioStatus) -> None:
    before = stored(status, "approved")

    assert mark_listed(before) == changed(before, listing="listed")


QUESTION = "Is a token expired at its expiry second, or only after it?"


def asked(status: ScenarioStatus = "failing") -> StoredScenario:
    return changed(stored(status, "approved"), status="disputed", question=QUESTION)


@pytest.mark.parametrize("status", LIVE)
def test_asking_the_owner_disputes_the_scenario_with_the_question(status: ScenarioStatus) -> None:
    before = stored(status, "approved")

    assert ask_owner(before, QUESTION) == changed(before, status="disputed", question=QUESTION)


def test_asking_the_owner_on_a_retired_scenario_is_refused() -> None:
    assert ask_owner(stored("retired"), QUESTION) == RETIRED


def test_the_owners_answer_leaves_the_scenario_failing_with_no_question() -> None:
    assert answer_owner(asked()) == changed(asked(), status="failing", question=None)


def test_the_owners_answer_clears_why_orbit_stopped_and_keeps_the_verdict() -> None:
    held = changed(asked(), verdict=VERDICT, stopped=STOPPED)

    assert answer_owner(held) == changed(held, status="failing", question=None, stopped=None)


def test_an_answer_with_no_question_waiting_is_refused() -> None:
    refused = ScenarioRefused("Scenario S7 has no question waiting.")

    assert answer_owner(stored("disputed", "approved")) == refused
    assert read_question(stored("failing")) == refused


def test_an_answer_on_a_retired_scenario_is_refused_even_with_a_question() -> None:
    retired = changed(asked(), status="retired")

    assert answer_owner(retired) == RETIRED
    assert read_question(asked()) == QUESTION


def test_run_results_and_counted_fixes_keep_the_question() -> None:
    assert record_scenario_run(asked(), "passed") == asked()
    assert count_scenario_fix(asked()).scenario.question == QUESTION


def test_retiring_editing_or_saving_files_drops_the_question() -> None:
    edited = edit_scenario(asked(), "T", "S")
    saved = save_scenario_files(asked(), WRITTEN)

    assert retire_scenario(asked()).scenario.question is None
    assert isinstance(edited, StoredScenario) and edited.scenario.question is None
    assert isinstance(saved, StoredScenario) and saved.scenario.question is None


def test_a_scenarios_description_carries_its_question() -> None:
    assert describe_scenario(asked(), None, MAX_FALLBACK_FIXES).question == QUESTION
    assert describe_scenario(stored(), None, MAX_FALLBACK_FIXES).question is None


def test_a_scenario_is_described_by_its_id_wording_author_state_and_needs() -> None:
    approved = changed(stored(status="failing"), approval="approved")
    assert describe_scenario(approved, None, MAX_FALLBACK_FIXES) == ScenarioChanged(
        scenario_id=7,
        title=SCENARIO.title,
        sentence=SCENARIO.sentence,
        author=WRITER_SCENARIO_AUTHOR,
        approval="approved",
        status="failing",
        needs=("3",),
        written=False,
        fix_attempts=0,
        fix_limit=MAX_FALLBACK_FIXES,
        write_attempts=0,
        write_limit=3,
    )


def test_a_scenarios_description_says_who_approved_it() -> None:
    approved = changed(stored(), approval="approved", approved_by=STANDING_APPROVAL)
    assert describe_scenario(approved, None, MAX_FALLBACK_FIXES).approved_by == STANDING_APPROVAL
    assert describe_scenario(stored(), None, MAX_FALLBACK_FIXES).approved_by is None


def test_a_scenarios_description_says_whether_its_test_is_saved_and_what_blocks_it() -> None:
    described = describe_scenario(changed(stored(), writing="written"), "3", MAX_FALLBACK_FIXES)
    assert (described.written, described.blocked_by) == (True, "3")


def test_a_scenarios_description_carries_its_runs_without_a_result() -> None:
    counted = changed(stored(), unrecorded=UnrecordedRuns(2, NOW, "killed"))
    assert describe_scenario(counted, None, MAX_FALLBACK_FIXES).unrecorded == UnrecordedRunsState(
        count=2, since=NOW, reason="killed"
    )
    assert describe_scenario(stored(), None, MAX_FALLBACK_FIXES).unrecorded is None


def test_a_scenarios_description_carries_why_it_matters_and_what_it_adds() -> None:
    explained = changed(stored(), without="one test runs for a year", adds="a week's limit")
    described = describe_scenario(explained, None, MAX_FALLBACK_FIXES)
    assert (described.without, described.adds) == ("one test runs for a year", "a week's limit")
    unexplained = describe_scenario(stored(), None, MAX_FALLBACK_FIXES)
    assert (unexplained.without, unexplained.adds) == (None, None)


def test_an_edit_keeps_why_a_scenario_matters_and_what_it_adds() -> None:
    explained = changed(stored(), without="one test runs for a year", adds="a week's limit")
    edited = edit_scenario(explained, "T", "S")
    assert isinstance(edited, StoredScenario)
    assert (edited.scenario.without, edited.scenario.adds) == (
        "one test runs for a year",
        "a week's limit",
    )


def test_a_scenarios_description_holds_none_of_its_files_or_command() -> None:
    described = describe_scenario(changed(stored(), writing="written"), None, MAX_FALLBACK_FIXES)
    assert "test_login" not in described.model_dump_json()
    assert not {"files", "command", "writing"} & set(ScenarioChanged.model_fields)


def test_the_domain_verdicts_are_the_protocols() -> None:
    assert set(get_args(ArbiterVerdict)) == {CODE_VERDICT, SCENARIO_VERDICT, UNCLEAR_VERDICT}


VERDICT = ScenarioVerdict("code", "An expired token's login is let in.")
STOPPED = "Orbit stopped fixing it after 3 fixes."


def judged(status: ScenarioStatus = "failing") -> StoredScenario:
    return changed(stored(status, "approved"), verdict=VERDICT, stopped=STOPPED)


def test_a_scenarios_description_carries_its_verdict_why_orbit_stopped_and_its_attempts() -> None:
    counted = changed(judged(), fix_attempts=2, write_attempts=1)

    described = describe_scenario(counted, None, 5)

    assert described.verdict == ScenarioVerdictState(kind="code", words=VERDICT.words)
    assert (described.stopped, described.fix_attempts, described.fix_limit) == (STOPPED, 2, 5)
    assert (described.write_attempts, described.write_limit) == (1, MAX_WRITE_ATTEMPTS)
    assert (describe_scenario(stored(), None, 5).verdict, MAX_WRITE_ATTEMPTS) == (None, 3)


def test_a_new_scenario_has_no_verdict_and_nothing_stopped() -> None:
    assert (SCENARIO.verdict, SCENARIO.stopped) == (None, None)


def test_keeping_a_verdict_replaces_the_last_and_changes_nothing_else() -> None:
    newer = ScenarioVerdict("unclear", "Is a token expired at its expiry second?")
    assert keep_verdict(judged(), newer) == changed(judged(), verdict=newer)


def test_marking_why_orbit_stopped_sets_or_clears_it_keeping_the_verdict() -> None:
    failing = changed(judged(), stopped=None)
    assert mark_stopped(failing, ScenarioStop(STOPPED, "failing")) == judged()
    assert mark_stopped(judged(), None) == changed(judged(), stopped=None)


@pytest.mark.parametrize(
    ("status", "approval", "scope", "is_set"),
    [
        ("failing", "approved", "failing", True),
        ("passing", "approved", "failing", False),
        ("waiting", "approved", "failing", False),
        ("disputed", "approved", "failing", False),
        ("failing", "draft", "failing", False),
        ("failing", "approved", "live", True),
        ("passing", "approved", "live", True),
        ("waiting", "approved", "live", True),
        ("disputed", "approved", "live", True),
        ("retired", "approved", "live", False),
        ("retired", "approved", "failing", False),
    ],
)
def test_a_stop_is_set_only_on_a_scenario_in_its_scope(
    status: ScenarioStatus, approval: ScenarioApproval, scope: StopScope, is_set: bool
) -> None:
    before = stored(status, approval)
    marked = mark_stopped(before, ScenarioStop(STOPPED, scope))
    assert marked == (changed(before, stopped=STOPPED) if is_set else before)


@pytest.mark.parametrize("status", ["waiting", "failing", "passing", "disputed"])
def test_clearing_why_orbit_stopped_needs_no_scope(status: ScenarioStatus) -> None:
    held = changed(stored(status), stopped=STOPPED)
    assert mark_stopped(held, None) == changed(held, stopped=None)


def test_marking_a_retired_scenario_stopped_leaves_it_as_it_was() -> None:
    retired = changed(stored("retired"), stopped="before")
    assert mark_stopped(retired, ScenarioStop(STOPPED, "live")) == retired
    assert mark_stopped(retired, None) == retired


def test_a_pass_clears_the_verdict_and_why_orbit_stopped() -> None:
    passed = record_scenario_run(judged(), "passed")
    assert (passed.scenario.verdict, passed.scenario.stopped) == (None, None)


def test_a_failure_keeps_the_verdict_and_why_orbit_stopped() -> None:
    failed = record_scenario_run(judged("waiting"), "failed")
    assert (failed.scenario.verdict, failed.scenario.stopped) == (VERDICT, STOPPED)


def test_an_edit_clears_the_verdict_and_why_orbit_stopped() -> None:
    edited = edit_scenario(judged(), "T", "S")
    assert isinstance(edited, StoredScenario)
    assert (edited.scenario.verdict, edited.scenario.stopped) == (None, None)


def test_the_domain_reasons_for_no_result_are_the_protocols() -> None:
    assert set(get_args(UnrecordedRunReason)) == {
        UNCONFIRMED_RUN,
        CHANGED_RUN,
        UNSAVED_RUN,
        KILLED_RUN,
        UNPREPARED_RUN,
        UNSTARTED_RUN,
        UNSENT_RUN,
    }


def test_a_first_run_without_a_result_counts_one_since_it_was_heard() -> None:
    after = count_unrecorded_run(stored(), "unconfirmed", NOW)
    assert after == changed(stored(), unrecorded=UnrecordedRuns(1, NOW, "unconfirmed"))


def test_a_later_run_without_a_result_counts_on_keeping_the_first_time_and_its_reason() -> None:
    first = count_unrecorded_run(stored(), "unconfirmed", NOW)
    later = count_unrecorded_run(first, "killed", NOW + timedelta(hours=1))
    assert later.scenario.unrecorded == UnrecordedRuns(2, NOW, "killed")


def test_a_retired_scenarios_run_is_not_counted() -> None:
    assert count_unrecorded_run(stored("retired"), "killed", NOW) == stored("retired")


def counted_once(status: ScenarioStatus = "waiting") -> StoredScenario:
    return count_unrecorded_run(stored(status), "killed", NOW)


@pytest.mark.parametrize("result", get_args(ScenarioRunResult))
def test_a_result_recorded_clears_the_count(result: ScenarioRunResult) -> None:
    assert record_scenario_run(counted_once(), result).scenario.unrecorded is None


def test_a_rewrite_or_an_edit_clears_the_count() -> None:
    saved = save_scenario_files(counted_once(), WRITTEN)
    edited = edit_scenario(counted_once(), "T", "S")
    assert isinstance(saved, StoredScenario) and saved.scenario.unrecorded is None
    assert isinstance(edited, StoredScenario) and edited.scenario.unrecorded is None


def test_a_result_of_a_disputed_scenario_keeps_its_count() -> None:
    disputed = counted_once("disputed")
    assert record_scenario_run(disputed, "passed") == disputed


def test_an_unknown_scenario_is_worded_by_its_name() -> None:
    assert word_unknown_scenario(4) == "No scenario S4."


def test_approving_a_draft_title_approves_it_by_whoever_approved_it() -> None:
    before = stored("failing")
    assert approve_draft(before, STANDING_APPROVAL) == changed(
        before, approval="approved", approved_by=STANDING_APPROVAL
    )


def test_approving_an_approved_title_leaves_it_as_it_is_with_its_approver() -> None:
    before = changed(stored("passing", "approved"), approved_by=OWNER_APPROVAL)
    assert approve_draft(before, STANDING_APPROVAL) is before


@pytest.mark.parametrize("approval", APPROVALS)
def test_approving_a_retired_title_is_refused(approval: ScenarioApproval) -> None:
    assert approve_draft(stored("retired", approval), OWNER_APPROVAL) == RETIRED


def test_titles_of_held_drafts_and_approved_scenarios_may_be_approved() -> None:
    held = (stored(), StoredScenario(8, replace(SCENARIO, approval="approved")))
    assert check_approval(held, (7, 8)) is None


def test_approving_a_title_the_session_hasnt_is_refused_by_its_name() -> None:
    assert check_approval((stored(),), (7, 9)) == ScenarioRefused("No scenario S9.")


def test_approving_a_retired_scenarios_title_is_refused() -> None:
    assert check_approval((stored("retired"),), (7,)) == RETIRED


def test_the_first_id_refused_names_the_refusal() -> None:
    assert check_approval((stored("retired"),), (9, 7)) == ScenarioRefused("No scenario S9.")


@pytest.mark.parametrize(
    ("held", "ids", "refusal"),
    [
        ((stored(), StoredScenario(8, replace(SCENARIO, status="disputed"))), (7, 8), None),
        ((stored(), StoredScenario(8, replace(SCENARIO, approval="approved"))), (8,), None),
        ((stored(),), (7, 9), ScenarioRefused("No scenario S9.")),
        ((stored("retired"),), (7,), RETIRED),
        ((stored(), StoredScenario(8, replace(SCENARIO, status="retired"))), (7, 8), RETIRED_S8),
    ],
    ids=["known", "approved", "unknown among known", "already retired", "retired among live"],
)
def test_retiring_needs_every_id_held_and_none_retired_yet(
    held: tuple[StoredScenario, ...], ids: tuple[int, ...], refusal: ScenarioRefused | None
) -> None:
    assert check_retirement(held, ids) == refusal


@pytest.mark.parametrize(
    ("files", "command", "refusal"),
    [
        ((), ("pytest",), "Give the scenario at least one file."),
        ((), (), "Give the scenario at least one file."),
        (("a.py",), (), "Give the command that runs the scenario."),
        (("a.py",), (" ", "pytest"), "Give the command that runs the scenario."),
        (("a.py",), ("pytest", " "), None),
    ],
)
def test_a_save_needs_a_file_and_a_command_whose_first_word_isnt_blank(
    files: tuple[str, ...], command: tuple[str, ...], refusal: str | None
) -> None:
    assert refuse_scenario_save(files, command) == refusal
