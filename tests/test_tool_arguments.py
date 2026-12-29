import math
from collections.abc import Callable, Mapping
from typing import Any

import pytest

from orbit.agent.domain.agent_task import read_give_up_reason, read_progress_note
from orbit.agent.domain.autopilot import read_goal_summary
from orbit.agent.domain.board import read_draft_move, read_task_id
from orbit.agent.domain.consultations import read_consultation
from orbit.agent.domain.skills import read_skill_file_request
from orbit.agent.domain.tool_arguments import (
    read_integer,
    read_number,
    read_optional_text,
    read_string,
    read_text,
    read_words,
)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [({"note": " reading "}, " reading "), ({}, ""), ({"note": 3}, "3"), ({"note": None}, "None")],
)
def test_a_named_value_is_read_as_its_text_and_empty_when_missing(
    arguments: dict[str, Any], expected: str
) -> None:
    assert read_text(arguments, "note") == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"title": "  Fix\n the   bug "}, "Fix the bug"),
        ({}, ""),
        ({"title": 3}, "3"),
        ({"title": " \n "}, ""),
    ],
    ids=["present", "missing", "non-string", "blank"],
)
def test_words_are_read_as_text_on_one_line_and_empty_when_missing(
    arguments: dict[str, Any], expected: str
) -> None:
    assert read_words(arguments, "title") == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [({"before": " 1 "}, " 1 "), ({}, None), ({"before": None}, None), ({"before": 1}, "1")],
    ids=["present", "missing", "null", "non-string"],
)
def test_optional_text_is_read_as_its_text_and_none_when_missing_or_null(
    arguments: dict[str, Any], expected: str | None
) -> None:
    assert read_optional_text(arguments, "before") == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [({"summary": " Done "}, " Done "), ({}, None), ({"summary": 3}, None), ({"summary": ""}, "")],
    ids=["present", "missing", "non-string", "empty"],
)
def test_a_string_is_read_as_given_and_none_when_missing_or_not_a_string(
    arguments: dict[str, Any], expected: str | None
) -> None:
    assert read_string(arguments, "summary") == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [({"id": 3}, 3), ({}, None), ({"id": "3"}, None), ({"id": True}, None), ({"id": 2.0}, None)],
    ids=["present", "missing", "string", "bool", "float"],
)
def test_an_integer_is_read_as_given_and_none_when_missing_or_not_a_whole_number(
    arguments: dict[str, Any], expected: int | None
) -> None:
    assert read_integer(arguments, "id") == expected


@pytest.mark.parametrize(
    ("read", "name"),
    [
        (read_task_id, "task_id"),
        (read_goal_summary, "summary"),
        (read_give_up_reason, "reason"),
        (read_progress_note, "note"),
    ],
)
@pytest.mark.parametrize(
    ("given", "expected"),
    [("T-3", "T-3"), (None, ""), (3, "3")],
    ids=["present", "missing", "wrong type"],
)
def test_a_text_argument_is_read_as_given_and_empty_when_missing(
    read: Callable[[Mapping[str, Any]], str], name: str, given: object, expected: str
) -> None:
    arguments = {} if given is None else {name: given}
    assert read(arguments) == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"task_id": "2", "before": "1"}, ("2", "1")),
        ({"task_id": "2"}, ("2", None)),
        ({"before": None}, ("", None)),
        ({"task_id": 2, "before": 1}, ("2", "1")),
    ],
)
def test_a_draft_move_names_the_draft_and_the_one_it_goes_before_if_any(
    arguments: dict[str, Any], expected: tuple[str, str | None]
) -> None:
    assert read_draft_move(arguments) == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"role": "planner", "message": "Why?"}, ("planner", "Why?")),
        ({}, ("", "")),
        ({"role": 1, "message": ["Why?"]}, ("1", "['Why?']")),
    ],
)
def test_a_consultation_names_its_role_and_message(
    arguments: dict[str, Any], expected: tuple[str, str]
) -> None:
    assert read_consultation(arguments) == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"skill": "python", "file": "tests.md"}, ("python", "tests.md")),
        ({}, ("", "")),
        ({"skill": 1, "file": 2}, ("1", "2")),
    ],
)
def test_a_skill_file_request_names_the_skill_and_its_file(
    arguments: dict[str, Any], expected: tuple[str, str]
) -> None:
    assert read_skill_file_request(arguments) == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [({"hours": 2}, 2.0), ({"hours": 0.5}, 0.5), ({}, 8.0), ({"hours": None}, 8.0)],
)
def test_a_number_is_read_as_a_float_and_as_its_default_when_left_out(
    arguments: dict[str, Any], expected: float
) -> None:
    assert read_number(arguments, "hours", 8.0) == expected


@pytest.mark.parametrize("value", [True, "2", [2]])
def test_a_value_that_isnt_a_number_reads_as_nan(value: object) -> None:
    assert math.isnan(read_number({"hours": value}, "hours", 8.0))
