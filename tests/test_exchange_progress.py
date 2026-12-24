import pytest

from orbit.headless.batch_progress import HELLO_ID as BATCH_HELLO_ID
from orbit.headless.exchange_progress import (
    CLOSED,
    Failed,
    fail_link,
    pick_answer,
    pick_catalog,
    pick_item,
    pick_refusal,
    word_link_loss,
)
from orbit.headless.habitat_progress import HELLO_ID as HABITAT_HELLO_ID
from orbit.protocol import (
    BUSY,
    INCOMPATIBLE,
    CommandAccepted,
    CommandRefused,
    Connected,
    Event,
    EventEnvelope,
    Reconnecting,
    Stopped,
    TokenRefused,
    Welcome,
)
from tests.overview_fakes import catalog

HELLO_IDS = pytest.mark.parametrize("hello_id", [BATCH_HELLO_ID, HABITAT_HELLO_ID])

ANSWERED = "answered"


def refused(command_id: str, message: str = "No.") -> CommandRefused:
    return CommandRefused(command_id=command_id, code=BUSY, message=message)


def pick_accepted(event: Event) -> str | Failed | None:
    return ANSWERED if isinstance(event, CommandAccepted) else None


@HELLO_IDS
def test_a_catalog_is_what_the_greeting_waits_for(hello_id: str) -> None:
    kept = catalog()
    assert pick_catalog(kept, hello_id) == kept


@HELLO_IDS
def test_the_greeting_refused_fails_with_the_message(hello_id: str) -> None:
    assert pick_catalog(refused(hello_id, "Speak version 3."), hello_id) == Failed(
        "Speak version 3."
    )


@HELLO_IDS
def test_the_greeting_passes_over_answers_to_other_commands(hello_id: str) -> None:
    assert pick_catalog(refused("other"), hello_id) is None
    assert pick_catalog(Welcome(command_id=hello_id, server_version="1.0"), hello_id) is None


def test_the_greeting_passes_over_the_refusal_of_another_commands_greeting() -> None:
    assert pick_catalog(refused(BATCH_HELLO_ID), HABITAT_HELLO_ID) is None
    assert pick_catalog(refused(HABITAT_HELLO_ID), BATCH_HELLO_ID) is None


def test_a_refusal_loses_its_control_characters() -> None:
    event = CommandRefused(command_id="start", code=INCOMPATIBLE, message="A \x1b[1mx exists.")
    assert pick_refusal(event, "start") == Failed("A [1mx exists.")


def test_a_refusal_of_another_command_is_none() -> None:
    assert pick_refusal(refused("other"), "start") is None


def test_a_link_up_or_retried_fails_nothing() -> None:
    assert fail_link(Connected(url="wss://orbit")) is None
    assert fail_link(Reconnecting(url="wss://orbit", since=0.0)) is None


def test_a_link_failing_for_good_fails_with_its_reason() -> None:
    assert fail_link(TokenRefused(message="Turned away.")) == Failed("Turned away.")


def test_the_events_ending_fail_with_closed() -> None:
    assert pick_item(None, pick_accepted) == Failed(CLOSED)


def test_an_event_is_what_the_pick_makes_of_it() -> None:
    envelope = EventEnvelope(seq=1, payload=CommandAccepted(command_id="start"))
    assert pick_item(envelope, pick_accepted) == ANSWERED


def test_a_link_moving_is_what_its_failure_makes_of_it() -> None:
    assert pick_item(TokenRefused(message="Turned away."), pick_accepted) == Failed("Turned away.")
    assert pick_item(Reconnecting(url="wss://orbit", since=0.0), pick_accepted) is None


def test_a_link_lost_for_now_is_worded_with_its_url() -> None:
    assert word_link_loss(Reconnecting(url="wss://orbit", since=0.0)) == (
        "Can't reach orbit at wss://orbit."
    )
    assert word_link_loss(Stopped(url="wss://orbit")) == "Orbit at wss://orbit is shutting down."


@pytest.mark.parametrize(
    ("event", "picked"),
    [
        (CommandAccepted(command_id="start"), ANSWERED),
        (CommandAccepted(command_id="other"), None),
        (refused("start", "Busy."), Failed("Busy.")),
        (Reconnecting(url="wss://orbit", since=0.0), None),
    ],
)
def test_an_answer_is_picked_from_the_acceptance_or_refusal_of_its_command(
    event: Event, picked: str | Failed | None
) -> None:
    assert pick_answer(event, "start", lambda _: ANSWERED) == picked
