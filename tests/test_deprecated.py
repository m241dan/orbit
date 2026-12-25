from typing import Any, get_args

import orbit.protocol
from orbit.protocol import (
    DEPRECATED_MESSAGES,
    PROTOCOL_VERSION,
    Command,
    Event,
    EventEnvelope,
    TasksChanged,
    TaskSpec,
    TaskState,
    decode_event,
)
from tests.protocol_docs import find_section, read_concept

DEPRECATED_IN_VERSION = 7

LOGGED_TASK_LIST = (
    '{"workspace":"w1","traceparent":null,"tracestate":null,"seq":7,"session":"s1","payload":'
    '{"type":"tasks_changed","tasks":[{"id":"1","task":{"prompt":"Go"}}]}}'
)

LOGGED_STARTUP_CHECK = (
    '{"workspace":"w1","traceparent":null,"tracestate":null,"seq":7,"session":"s1","payload":'
    '{"type":"startup_checked","passed":false,"step":"Lint","output":"E501"}}'
)


def members(union: Any) -> set[type]:
    return set(get_args(get_args(union)[0]))


def test_version_7_deprecated_the_whole_task_list_event() -> None:
    assert (TasksChanged,) == DEPRECATED_MESSAGES


def test_a_deprecated_event_a_log_holds_still_reads() -> None:
    envelope = decode_event(LOGGED_TASK_LIST)
    assert isinstance(envelope, EventEnvelope)
    assert envelope.payload == TasksChanged(tasks=(TaskState(id="1", task=TaskSpec(prompt="Go")),))


def test_version_7_removed_the_startup_checks_event_so_a_log_holding_one_skips_it() -> None:
    present = {message.__name__ for message in members(Event)}
    assert "StartupChecked" not in present and not hasattr(orbit.protocol, "StartupChecked")
    assert decode_event(LOGGED_STARTUP_CHECK) is None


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
