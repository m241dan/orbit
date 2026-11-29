"""What ``orbit batch`` makes of the control plane's events: the catalog its greeting waits for,
the answer to its ``StartBatch`` and what its update did, refusals of its own commands only, the
changes to a batch it follows, and links failing for good."""

from orbit.agent.domain.batches import update_batch
from orbit.headless.batch_progress import (
    CLOSED,
    HELLO_ID,
    START_ID,
    Failed,
    Started,
    Updated,
    fail_link,
    pick_answer,
    pick_catalog,
    pick_change,
    pick_item,
    pick_refusal,
    pick_start,
    tell_start_outcome,
    word_accepted,
)
from orbit.protocol import (
    BUSY,
    INCOMPATIBLE,
    BatchesChanged,
    CommandAccepted,
    CommandRefused,
    Connected,
    EventEnvelope,
    Reconnecting,
    TokenRefused,
    Welcome,
)
from tests.batch_fakes import progress, spec, summary
from tests.overview_fakes import catalog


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


def test_a_change_is_picked_only_from_the_batches_changing() -> None:
    kept = summary("bug-sweep", progress("/code/one"))
    assert pick_change(BatchesChanged(batches=(kept,)), "bug-sweep") == kept
    assert pick_change(BatchesChanged(batches=(kept,)), "nope") == Failed("No batch named nope.")
    assert pick_change(catalog(), "bug-sweep") is None


def test_the_start_picks_its_answer_and_the_batch_as_each_change_before_it_lists_it() -> None:
    kept = summary("bug-sweep", progress("/code/one"))
    other = summary("other", progress("/code/two"))
    cases = (
        (CommandAccepted(command_id=START_ID), Started()),
        (refused(START_ID, "Busy."), Failed("Busy.")),
        (BatchesChanged(batches=(other, kept)), kept),
        (BatchesChanged(batches=(other,)), None),
        (CommandAccepted(command_id="other"), None),
        (catalog(), None),
    )
    assert [pick_start(event, "bug-sweep") for event, _ in cases] == [want for _, want in cases]


def test_a_start_of_a_batch_not_kept_is_started_and_said_so() -> None:
    outcome = tell_start_outcome(None, summary("bug-sweep", progress("/code/one")), spec())
    assert outcome == Started()
    assert word_accepted(spec(), outcome) == "Started batch bug-sweep: 2 repositories."


def test_an_update_counts_entries_added_dropped_and_kept_though_removed() -> None:
    before = summary(
        "bug-sweep", progress("/code/a", "running"), progress("/code/b"), progress("/code/x")
    )
    after = summary(
        "bug-sweep", progress("/code/a", "running"), progress("/code/b"), progress("/code/c")
    )
    outcome = tell_start_outcome(before, after, spec("bug-sweep", "/code/b", "/code/c"))
    assert outcome == Updated(added=1, dropped=1, kept=1)
    assert word_accepted(spec(), outcome) == (
        "Updated batch bug-sweep: 1 added, 1 dropped, 1 kept though removed (already started)."
    )


def test_an_update_counts_a_queued_repository_holding_a_workspace_as_kept() -> None:
    served = progress("/code/a").model_copy(update={"workspace_id": "w1", "added": True})
    before = summary("bug-sweep", served, progress("/code/b"))
    update = spec("bug-sweep", "/code/b")
    after = update_batch(before, update, (), {}, ())
    outcome = tell_start_outcome(before, after, update)
    assert outcome == Updated(added=0, dropped=0, kept=1)


def test_an_update_told_by_no_change_counts_from_the_batch_before() -> None:
    before = summary("bug-sweep", progress("/code/a", "running"))
    outcome = tell_start_outcome(before, None, spec("bug-sweep", "/code/b"))
    assert outcome == Updated(added=0, dropped=0, kept=1)
