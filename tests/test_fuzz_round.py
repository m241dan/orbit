from datetime import timedelta
from pathlib import Path
from xml.etree import ElementTree

import pytest

from orbit.agent.domain.background_findings import MAX_FINDING_BYTES, parse_finding_key
from tests.fuzz_fakes import (
    PASSING_CASE,
    PLANTED_CASE,
    PLANTED_MESSAGE,
    PLANTED_TEST,
    Case,
    word_results,
)
from tools.background_round import Broken, Finished, Ran, TimedOut
from tools.fuzz_profile import STORAGE_VARIABLE
from tools.fuzz_round import (
    MAX_LAST_RUN,
    NO_FAILING_INPUT,
    TESTS_TOO_SLOW,
    Failure,
    Fuzzed,
    build_environ,
    choose_findings,
    choose_kept_keys,
    find_exit_code,
    find_failing_call,
    find_last_run_reserve,
    is_property_test,
    judge_fuzz,
    judge_tests,
    list_fixed_findings,
    make_failure_key,
    name_error,
    name_test,
    parse_current_keys,
    parse_failures,
    word_example,
    word_finding,
    word_outcome,
)

PLANTED_FAILURE = Failure(PLANTED_TEST, "ValueError", PLANTED_MESSAGE, "E   ValueError: planted")


def make_case(attributes: dict[str, str]) -> ElementTree.Element:
    return ElementTree.Element("testcase", attributes)


@pytest.mark.parametrize(
    ("attributes", "test"),
    [
        (
            {"file": "tests/test_a.py", "classname": "tests.test_a", "name": "test_b"},
            "tests/test_a.py::test_b",
        ),
        (
            {"file": "tests/test_a.py", "classname": "tests.test_a.TestC", "name": "test_b"},
            "tests/test_a.py::TestC::test_b",
        ),
        (
            {"file": "tests/test_a.py", "classname": "tests.test_a", "name": "test_b[1-x]"},
            "tests/test_a.py::test_b[1-x]",
        ),
        ({"file": "tests/test_a.py", "name": "test_b"}, "tests/test_a.py::test_b"),
        ({"classname": "tests.test_a", "name": "test_b"}, None),
        ({"file": "tests/test_a.py", "classname": "tests.test_a"}, None),
    ],
)
def test_a_test_is_named_by_its_full_pytest_name(
    attributes: dict[str, str], test: str | None
) -> None:
    assert name_test(make_case(attributes)) == test


@pytest.mark.parametrize(
    ("message", "error"),
    [
        ("ValueError: planted\nFailing test case: f(\n)", "ValueError"),
        ("pydantic.ValidationError: 1 error", "pydantic.ValidationError"),
        ("KeyError", "KeyError"),
        ("assert 5 < 5\nFailing test case: f(\n)", "AssertionError"),
        ("", "AssertionError"),
    ],
)
def test_the_error_is_named_by_its_exception_type(message: str, error: str) -> None:
    assert name_error(message) == error


def test_a_failing_test_in_the_results_is_read_as_a_failure() -> None:
    results = word_results([PLANTED_CASE, Case("tests/test_b.py", "test_c", "tests.test_b")])
    assert parse_failures(results) == (PLANTED_FAILURE,)


def test_passing_tests_and_cases_with_no_file_give_no_failures() -> None:
    results = word_results([PASSING_CASE, Case("", "tests.test_b", message="collection")])
    assert parse_failures(results) == ()


@pytest.mark.parametrize(
    ("message", "call"),
    [
        (PLANTED_MESSAGE, "test_halve_never_raises(\n    value=3,\n)"),
        ("AssertionError\nFailing test case: test_a()", "test_a()"),
        ("AssertionError\nFailing test case: test_a(\n    value=3,", None),
        ("AssertionError: no input", None),
    ],
)
def test_the_failing_call_is_the_one_hypothesis_printed(message: str, call: str | None) -> None:
    assert find_failing_call(message) == call


@pytest.mark.parametrize(
    ("call", "example"),
    [
        ("test_a(\n    value=3,\n)", "@example(value=3)"),
        ("test_a(\n    value=3,\n    text='a, b',\n)", "@example(value=3, text='a, b')"),
        (
            "test_a(\n    self=<tests.test_a.TestA object at 0x7f>,\n    value=3,\n)",
            "@example(value=3)",
        ),
        (
            "test_a(\n    data={'a': 1,\n     'b': 2},\n)",
            "@example(\n    data={'a': 1,\n     'b': 2},\n)",
        ),
        ("test_a()", "@example()"),
        ("test_a(value=3)", "@example(value=3)"),
    ],
)
def test_the_example_line_gives_the_failing_arguments_to_paste_onto_the_test(
    call: str, example: str
) -> None:
    assert word_example(call) == example


def test_a_finding_is_titled_by_its_test_and_holds_the_error_the_input_and_its_example() -> None:
    text = word_finding(PLANTED_FAILURE)
    assert text.splitlines()[0] == f"Failing input: {PLANTED_TEST}"
    assert "```text\nValueError: planted\n```" in text
    assert "test_halve_never_raises(\n    value=3,\n)" in text
    assert "```python\n@example(value=3)\n```" in text
    assert text.endswith("E   ValueError: planted\n```\n")


def test_a_finding_with_no_failing_input_says_so_and_has_no_example_line() -> None:
    text = word_finding(Failure(PLANTED_TEST, "AssertionError", "assert 1 < 0", "E   assert"))
    assert NO_FAILING_INPUT in text
    assert "@example" not in text
    assert "```text\nassert 1 < 0\n```" in text


def test_a_finding_with_an_empty_message_still_shows_an_error() -> None:
    assert "```text\n(no message)\n```" in word_finding(Failure(PLANTED_TEST, "E", "", ""))


def test_a_finding_keeps_the_traceback_s_end_within_a_finding_s_size() -> None:
    details = "\n".join(f"line {number}" for number in range(10_000))
    text = word_finding(Failure(PLANTED_TEST, "ValueError", PLANTED_MESSAGE, details))
    assert "line 9999" in text
    assert "line 9959\n" not in text
    long = word_finding(Failure(PLANTED_TEST, "ValueError", "x" * 20_000, ""))
    assert len(long.encode()) <= MAX_FINDING_BYTES


@pytest.mark.parametrize(
    "test",
    [
        PLANTED_TEST,
        "tests/test_config_properties.py::test_any_document_loads_or_is_refused",
        "tests/" + "deep/" * 30 + "test_a.py::TestA::test_b[x-1]",
        "::",
    ],
)
def test_a_finding_s_key_fits_the_contract(test: str) -> None:
    key = make_failure_key(Failure(test, "ValueError", "", ""))
    assert parse_finding_key(f"{key}.md") == key


def test_a_finding_s_key_stays_the_same_whatever_the_input_or_the_message() -> None:
    other = Failure(PLANTED_TEST, "ValueError", "ValueError: other", "elsewhere")
    assert make_failure_key(other) == make_failure_key(PLANTED_FAILURE)
    assert (
        make_failure_key(PLANTED_FAILURE)
        == "tests-test-planted-py-test-halve-never-raises-78a6927ddd"
    )


def test_another_exception_from_the_same_test_is_another_finding() -> None:
    other = Failure(PLANTED_TEST, "KeyError", "KeyError: 3", "")
    assert make_failure_key(other) != make_failure_key(PLANTED_FAILURE)


def test_each_failing_test_gives_one_finding_the_first_of_its_key() -> None:
    later = Failure(PLANTED_TEST, "ValueError", "ValueError: later", "")
    other = Failure("tests/test_b.py::test_c", "KeyError", "KeyError: 1", "")
    findings = choose_findings([PLANTED_FAILURE, later, other])
    assert findings == {
        make_failure_key(PLANTED_FAILURE): word_finding(PLANTED_FAILURE),
        make_failure_key(other): word_finding(other),
    }


@pytest.mark.parametrize(
    ("existing", "current", "fixed"),
    [
        (("a", "b"), {"a": "A"}, ("b",)),
        (("b", "a"), {}, ("a", "b")),
        (("a",), {"a": "A", "c": "C"}, ()),
        ((), {"a": "A"}, ()),
    ],
)
def test_a_finding_whose_test_no_longer_fails_is_fixed(
    existing: tuple[str, ...], current: dict[str, str], fixed: tuple[str, ...]
) -> None:
    assert list_fixed_findings(existing, current) == fixed


@pytest.mark.parametrize(
    ("outcome", "code"),
    [(Fuzzed(0), 75), (Fuzzed(3), 75), (Broken("pytest exited 4."), 1)],
)
def test_a_round_always_has_more_to_do_unless_its_tools_fail(
    outcome: Fuzzed | Broken, code: int
) -> None:
    assert find_exit_code(outcome) == code


@pytest.mark.parametrize(
    ("outcome", "words"),
    [
        (
            Fuzzed(0),
            "Fuzzed the property-based tests: no failing inputs; the next round carries on.",
        ),
        (Fuzzed(2), "Fuzzed the property-based tests: 2 failing; the next round carries on."),
        (Broken("pytest exited 4.", "usage\nerror"), "pytest exited 4.\nusage\nerror"),
    ],
)
def test_a_round_says_how_it_went(outcome: Fuzzed | Broken, words: str) -> None:
    assert word_outcome(outcome) == words


@pytest.mark.parametrize(
    ("result", "outcome"),
    [
        (Finished(0, "passed"), Ran("passed")),
        (Finished(1, "failed"), Ran("failed")),
        (Finished(4, "usage"), Broken("pytest exited 4.", "usage")),
        (Finished(5, "none"), Broken("pytest exited 5.", "none")),
        (TimedOut(), Broken(TESTS_TOO_SLOW)),
    ],
)
def test_pytest_ran_when_its_tests_passed_or_failed(
    result: Finished | TimedOut, outcome: Ran | Broken
) -> None:
    assert judge_tests(result) == outcome


@pytest.mark.parametrize(
    ("result", "outcome"),
    [
        (TimedOut(), None),
        (Finished(1, "Found a failing input for every test!\n"), None),
        (
            Finished(2, "No property-based tests were collected."),
            Broken("hypothesis fuzz exited 2.", "No property-based tests were collected."),
        ),
        (Finished(0, ""), Broken("hypothesis fuzz exited 0.", "")),
    ],
)
def test_fuzzing_is_stopped_or_ends_with_every_test_failing_unless_it_breaks(
    result: Finished | TimedOut, outcome: Broken | None
) -> None:
    assert judge_fuzz(result) == outcome


@pytest.mark.parametrize(
    ("budget", "reserve"),
    [
        (timedelta(seconds=15), timedelta(seconds=3)),
        (timedelta(minutes=30), MAX_LAST_RUN),
        (timedelta(seconds=1), timedelta(seconds=0.2)),
    ],
)
def test_the_last_run_keeps_a_fifth_of_the_round_up_to_five_minutes(
    budget: timedelta, reserve: timedelta
) -> None:
    assert find_last_run_reserve(budget) == reserve


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("from hypothesis import given\n", True),
        ("import json\nimport hypothesis\n", True),
        ("from hypothesis.strategies import text\n", True),
        ("import hypothesisless\n", False),
        ("# from hypothesis import given\n", False),
        ("import json\n", False),
    ],
)
def test_a_property_test_file_imports_hypothesis(text: str, expected: bool) -> None:
    assert is_property_test(text) is expected


@pytest.mark.parametrize(
    ("environ", "pythonpath"),
    [
        ({"HOME": "/home/a"}, "/orbit"),
        ({"PYTHONPATH": "/lib"}, "/orbit:/lib"),
        ({"PYTHONPATH": ""}, "/orbit"),
    ],
)
def test_the_tools_run_with_the_storage_folder_and_the_plugin_importable(
    environ: dict[str, str], pythonpath: str
) -> None:
    built = build_environ(environ, Path("/kept/fuzz"), Path("/orbit"))
    assert built == environ | {STORAGE_VARIABLE: "/kept/fuzz", "PYTHONPATH": pythonpath}


CURRENT = b"c" * 48
OTHER = b"o" * 48


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        (f"{CURRENT.hex()}\n{OTHER.hex()}\n", {CURRENT, OTHER}),
        (f"{CURRENT.hex()}\n{CURRENT.hex()}", {CURRENT}),
        ("", set()),
        (f"{CURRENT.hex()[:-2]}\nnot a key\n{OTHER.hex().upper()}\n", set()),
        (f"{CURRENT.hex()}00\n", set()),
    ],
)
def test_the_recorded_keys_read_as_whole_digests_only(text: str, keys: set[bytes]) -> None:
    assert parse_current_keys(text) == keys


@pytest.mark.parametrize(
    ("saved", "kept"),
    [
        (
            [CURRENT, CURRENT + b".secondary", CURRENT + b".hypofuzz.corpus"],
            [CURRENT, CURRENT + b".hypofuzz.corpus", CURRENT + b".secondary"],
        ),
        ([OTHER, OTHER + b".pareto"], []),
        ([b".hypothesis-keys", b"hypofuzz.test_keys", CURRENT[:-1]], []),
        (
            [CURRENT + b".pareto", OTHER, CURRENT],
            [CURRENT, CURRENT + b".pareto"],
        ),
    ],
)
def test_only_the_keys_of_current_tests_are_kept(saved: list[bytes], kept: list[bytes]) -> None:
    assert choose_kept_keys(saved, frozenset({CURRENT})) == tuple(kept)
