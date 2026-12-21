"""The deprecated messages: listed, documented, still read from a log, and gone by the next major
protocol version."""

from typing import Any, get_args

import orbit.protocol
from orbit.protocol import (
    DEPRECATED_MESSAGES,
    PROTOCOL_VERSION,
    Command,
    Event,
    EventEnvelope,
    StartupChecked,
    decode_event,
    encode,
)
from tests.protocol_docs import find_section, read_concept

DEPRECATED_IN_VERSION = 6
"""The protocol version the messages in ``DEPRECATED_MESSAGES`` were deprecated in."""

LOGGED_STARTUP_CHECK = (
    '{"workspace":"w1","traceparent":null,"tracestate":null,"seq":7,"session":"s1","payload":'
    '{"type":"startup_checked","passed":false,"step":"Lint","output":"E501"}}'
)
"""A failed startup check's event, as a session's log holds one written before the habitat's
proof replaced the startup check."""


def members(union: Any) -> set[type]:
    """The message classes in the discriminated ``union``."""
    return set(get_args(get_args(union)[0]))


def test_version_6_deprecated_the_startup_checks_event() -> None:
    assert (StartupChecked,) == DEPRECATED_MESSAGES


def test_a_deprecated_event_a_log_holds_still_reads_and_is_written_as_it_was() -> None:
    envelope = decode_event(LOGGED_STARTUP_CHECK)
    assert isinstance(envelope, EventEnvelope)
    assert envelope.payload == StartupChecked(passed=False, step="Lint", output="E501")
    assert encode(envelope) == LOGGED_STARTUP_CHECK


def test_version_2_removed_the_old_session_commands_and_listing() -> None:
    present = {message.__name__ for message in members(Command) | members(Event)}
    for name in ("OpenSession", "ListSessions", "SessionsListed", "DEFAULT_WORKSPACE"):
        assert name not in present and not hasattr(orbit.protocol, name)


def test_deprecated_messages_are_removed_past_the_version_they_were_deprecated_in() -> None:
    present = members(Command) | members(Event)
    lingering = [message.__name__ for message in DEPRECATED_MESSAGES if message in present]
    assert PROTOCOL_VERSION <= DEPRECATED_IN_VERSION or lingering == [], (
        f"Protocol version {PROTOCOL_VERSION} still has deprecated {', '.join(lingering)}"
    )


def test_the_protocol_doc_names_every_deprecated_message_for_removal() -> None:
    section = find_section(read_concept("compatibility.md"), "Deprecated")
    for message in DEPRECATED_MESSAGES:
        assert f"`{message.__name__}`" in section
