"""What ``orbit batch`` makes of the control plane's events: the catalog its greeting waits for,
the answer to its ``StartBatch`` and the update the server counted, refusals of its own commands
only, the changes to a batch it follows, and links failing for good."""

from orbit.headless.batch_progress import (
    CLOSED,
    HELLO_ID,
    START_ID,
    Failed,
    Started,
    fail_link,
    pick_answer,
    pick_catalog,
    pick_change,
    pick_item,
    pick_refusal,
    pick_start,
    pick_start_answer,
    word_accepted,
)
from orbit.protocol import (
    BUSY,
    INCOMPATIBLE,
    BatchChanged,
    BatchDeleted,
    CommandAccepted,
    CommandRefused,
    Connected,
    EventEnvelope,
    Reconnecting,
    TokenRefused,
    Welcome,
)
from orbit.protocol.batches import BatchUpdate
from tests.batch_fakes import progress, spec, summary
from tests.overview_fakes import catalog

COUNTS = BatchUpdate(added=1, dropped=2, kept=3)


def refused(command_id: str, message: str = "No.") -> CommandRefused:
    """A refusal, coded busy, of the command sent as ``command_id``, saying ``message``."""
    return CommandRefused(command_id=command_id, code=BUSY, message=message)


def test_a_catalog_is_what_the_greeting_waits_for() -> None:
    kept = catalog()
    assert pick_catalog(kept) == kept


def test_the_greeting_refused_fails_with_the_message() -> None:
    assert pick_catalog(refused(HELLO_ID, "Speak version 3.")) == Failed("Speak version 3.")


def test_the_greeting_passes_over_answers_to_other_commands() -> None:
    assert pick_catalog(refused("other")) is None
    assert pick_catalog(Welcome(command_id=HELLO_ID, server_version="1.0")) is None


def test_the_batch_accepted_is_started() -> None:
    assert pick_answer(CommandAccepted(command_id=START_ID)) == Started()


def test_the_batch_refused_fails_with_the_message() -> None:
    assert pick_answer(refused(START_ID, "Busy.")) == Failed("Busy.")


def test_answers_to_other_commands_contradicting_the_real_one_are_passed_over() -> None:
    assert pick_answer(refused("other")) is None
    assert pick_answer(CommandAccepted(command_id="other")) is None
    assert pick_answer(refused(HELLO_ID)) is None
    assert pick_answer(CommandAccepted(command_id=HELLO_ID)) is None


def test_a_refusal_loses_its_control_characters() -> None:
    event = CommandRefused(command_id=START_ID, code=INCOMPATIBLE, message="A \x1b[1mx exists.")
    assert pick_refusal(event, START_ID) == Failed("A [1mx exists.")


def test_a_refusal_of_another_command_is_none() -> None:
    assert pick_refusal(refused("other"), START_ID) is None


def test_a_link_up_or_retried_fails_nothing() -> None:
    assert fail_link(Connected(url="wss://orbit")) is None
    assert fail_link(Reconnecting(url="wss://orbit", since=0.0)) is None


def test_a_link_failing_for_good_fails_with_its_reason() -> None:
    assert fail_link(TokenRefused(message="Turned away.")) == Failed("Turned away.")


def test_the_events_ending_fail_with_closed() -> None:
    assert pick_item(None, pick_answer) == Failed(CLOSED)


def test_an_event_is_what_the_pick_makes_of_it() -> None:
    envelope = EventEnvelope(seq=1, payload=CommandAccepted(command_id=START_ID))
    assert pick_item(envelope, pick_answer) == Started()


def test_a_link_moving_is_what_its_failure_makes_of_it() -> None:
    assert pick_item(TokenRefused(message="Turned away."), pick_answer) == Failed("Turned away.")
    assert pick_item(Reconnecting(url="wss://orbit", since=0.0), pick_answer) is None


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
