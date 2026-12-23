from orbit.headless.batch_progress import (
    CHANGE_ID,
    HELLO_ID,
    START_ID,
    Changed,
    Started,
    pick_change,
    pick_change_answer,
    pick_start,
    pick_start_answer,
    word_accepted,
)
from orbit.headless.exchange_progress import Failed
from orbit.protocol import (
    BUSY,
    BatchChanged,
    BatchDeleted,
    CommandAccepted,
    CommandRefused,
)
from orbit.protocol.batches import BatchUpdate
from tests.batch_fakes import progress, spec, summary
from tests.overview_fakes import catalog

COUNTS = BatchUpdate(added=1, dropped=2, kept=3)


def refused(command_id: str, message: str = "No.") -> CommandRefused:
    return CommandRefused(command_id=command_id, code=BUSY, message=message)


def test_the_change_accepted_is_changed() -> None:
    assert pick_change_answer(CommandAccepted(command_id=CHANGE_ID)) == Changed()


def test_the_change_refused_fails_with_the_message() -> None:
    assert pick_change_answer(refused(CHANGE_ID, "Busy.")) == Failed("Busy.")


def test_answers_to_other_commands_contradicting_the_change_are_passed_over() -> None:
    assert pick_change_answer(refused("other")) is None
    assert pick_change_answer(CommandAccepted(command_id="other")) is None
    assert pick_change_answer(refused(HELLO_ID)) is None
    assert pick_change_answer(CommandAccepted(command_id=HELLO_ID)) is None


def test_a_start_answer_doesnt_answer_a_change() -> None:
    assert pick_change_answer(CommandAccepted(command_id=START_ID)) is None
    assert pick_change_answer(refused(START_ID)) is None


def test_a_change_is_picked_only_from_the_batch_followed_changing() -> None:
    kept = summary("bug-sweep", progress("/code/one"))
    assert pick_change(BatchChanged(batch=kept), "bug-sweep") == kept
    assert pick_change(BatchChanged(batch=kept), "nope") is None
    assert pick_change(catalog(), "bug-sweep") is None


def test_the_batch_followed_deleted_fails_the_follow() -> None:
    deleted = BatchDeleted(name="bug-sweep")
    assert pick_change(deleted, "bug-sweep") == Failed("No batch named bug-sweep.")


def test_another_batch_deleted_leaves_the_follow_going() -> None:
    assert pick_change(BatchDeleted(name="other"), "bug-sweep") is None


def test_the_start_picks_its_answer_and_the_batch_as_each_change_before_it_lists_it() -> None:
    kept = summary("bug-sweep", progress("/code/one"))
    other = summary("other", progress("/code/two"))
    cases = (
        (CommandAccepted(command_id=START_ID), Started()),
        (CommandAccepted(command_id=START_ID, batch_update=COUNTS), COUNTS),
        (refused(START_ID, "Busy."), Failed("Busy.")),
        (BatchChanged(batch=kept), kept),
        (BatchChanged(batch=other), None),
        (BatchDeleted(name="bug-sweep"), None),
        (CommandAccepted(command_id="other"), None),
        (catalog(), None),
    )
    assert [pick_start(event, "bug-sweep") for event, _ in cases] == [want for _, want in cases]


def test_a_start_accepted_without_counts_is_started_and_said_so() -> None:
    outcome = pick_start_answer(CommandAccepted(command_id=START_ID))
    assert outcome == Started()
    assert word_accepted(spec(), outcome) == "Started batch bug-sweep: 2 repositories."


def test_a_start_accepted_with_counts_is_said_updated_as_the_server_counted() -> None:
    outcome = pick_start_answer(CommandAccepted(command_id=START_ID, batch_update=COUNTS))
    assert outcome == COUNTS
    assert word_accepted(spec(), outcome) == (
        "Updated batch bug-sweep: 1 added, 2 dropped, 3 kept though removed (already started)."
    )


def test_a_start_refused_fails_and_other_answers_are_passed_over() -> None:
    assert pick_start_answer(refused(START_ID, "Busy.")) == Failed("Busy.")
    assert pick_start_answer(CommandAccepted(command_id="other", batch_update=COUNTS)) is None
