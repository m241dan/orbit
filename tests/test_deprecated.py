from collections.abc import Mapping
from typing import Any, get_args

import pytest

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
    is_due_for_removal,
)
from tests.protocol_docs import find_section, read_concept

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


def list_due_for_removal(deprecated: Mapping[type, int], version: int) -> list[str]:
    present = members(Command) | members(Event)
    return [
        message.__name__
        for message, deprecated_in in deprecated.items()
        if message in present and is_due_for_removal(deprecated_in, version)
    ]


def test_version_7_deprecated_the_whole_task_list_event() -> None:
    assert {TasksChanged: 7} == dict(DEPRECATED_MESSAGES)


def test_the_deprecated_messages_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        DEPRECATED_MESSAGES[TasksChanged] = 8  # type: ignore[index]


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


def test_no_deprecated_message_is_due_for_removal_at_this_version() -> None:
    due = list_due_for_removal(DEPRECATED_MESSAGES, PROTOCOL_VERSION)
    assert due == [], f"Protocol version {PROTOCOL_VERSION} still has deprecated {', '.join(due)}"


def test_a_message_deprecated_in_a_version_stays_through_the_next_and_is_due_two_on() -> None:
    assert list_due_for_removal({TasksChanged: 7}, 7) == []
    assert list_due_for_removal({TasksChanged: 7}, 8) == []
    assert list_due_for_removal({TasksChanged: 7}, 9) == ["TasksChanged"]


def test_the_protocol_doc_names_every_deprecated_message_for_removal() -> None:
    section = find_section(read_concept("compatibility.md"), "Deprecated")
    for message in DEPRECATED_MESSAGES:
        assert f"`{message.__name__}`" in section
