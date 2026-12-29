import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from orbit.agent.domain.background_tests import (
    ASKED_LENGTH,
    BACKGROUND_TESTS_OFF,
    MAX_ASKED_LENGTH,
    ORBIT_CLOSING,
    WORKSPACE_REMOVED,
    AskBroken,
    AskCancelled,
    AskDecision,
    AskedLength,
    AskedRun,
    AskEnd,
    AskFinished,
    AskRefused,
    AskStopped,
    AskTimeUp,
    BackgroundAsk,
    BackgroundEnabled,
    HoursOutOfRange,
    RoundCancelled,
    RoundEnded,
    RoundEnding,
    RoundOutcome,
    RoundRaised,
    Serving,
    Settled,
    StartAsk,
    StopAsk,
    ask_run,
    decide_background_ask,
    end_ask_on,
    find_ask_end,
    read_background_ask,
    word_ask_accepted,
    word_asked_ended,
    word_asked_started,
)
from orbit.agent.domain.verification import CheckSet
from tests.background_fakes import background_set

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
NOT_BACKGROUND = "bench isn't a background set; the background sets are fuzz, mutation."
NO_BACKGROUND_SETS = (
    "This project has no background sets; a set becomes one with background = true or false in"
    " its [verification.sets.<name>] table."
)
HOURS = "Give between 0 and 168 hours."
NO_SETS = "Name at least one background set."


BACKGROUND = (background_set("fuzz", "off"), background_set("mutation", "on"))


@pytest.mark.parametrize(
    ("names", "sets", "length", "enabled", "expected"),
    [
        (("fuzz",), BACKGROUND, timedelta(hours=8), "off", AskRefused(BACKGROUND_TESTS_OFF)),
        ((), BACKGROUND, timedelta(hours=8), "on", AskRefused(NO_SETS)),
        (("fuzz",), BACKGROUND, HoursOutOfRange(), "on", AskRefused(HOURS)),
        ((), BACKGROUND, HoursOutOfRange(), "on", AskRefused(NO_SETS)),
        (("fuzz",), BACKGROUND, HoursOutOfRange(), "off", AskRefused(BACKGROUND_TESTS_OFF)),
        (("bench",), BACKGROUND, HoursOutOfRange(), "on", AskRefused(HOURS)),
        (("fuzz",), BACKGROUND, timedelta(hours=0), "on", StopAsk(("fuzz",))),
        (
            ("fuzz",),
            BACKGROUND,
            timedelta(hours=168),
            "on",
            StartAsk(("fuzz",), timedelta(hours=168)),
        ),
        (("bench",), BACKGROUND, timedelta(hours=8), "on", AskRefused(NOT_BACKGROUND)),
        (
            ("bench", "stack"),
            BACKGROUND,
            timedelta(hours=8),
            "on",
            AskRefused(
                "bench, stack aren't background sets; the background sets are fuzz, mutation."
            ),
        ),
        (("bench",), (), timedelta(hours=8), "on", AskRefused(NO_BACKGROUND_SETS)),
        (
            ("fuzz",),
            BACKGROUND,
            timedelta(hours=8),
            "on",
            StartAsk(("fuzz",), timedelta(hours=8)),
        ),
        (
            ("fuzz", "mutation"),
            BACKGROUND,
            timedelta(hours=8),
            "on",
            StartAsk(("fuzz", "mutation"), timedelta(hours=8)),
        ),
    ],
)
def test_an_ask_is_refused_with_its_reason_or_taken(
    names: tuple[str, ...],
    sets: tuple[CheckSet, ...],
    length: AskedLength,
    enabled: BackgroundEnabled,
    expected: AskDecision,
) -> None:
    assert decide_background_ask(names, sets, length, enabled, "served") == expected


@pytest.mark.parametrize(
    ("length", "enabled", "serving", "expected"),
    [
        (timedelta(hours=8), "on", "removed", WORKSPACE_REMOVED),
        (timedelta(hours=0), "on", "removed", WORKSPACE_REMOVED),
        (timedelta(hours=8), "on", "closing", ORBIT_CLOSING),
        (timedelta(hours=8), "off", "removed", BACKGROUND_TESTS_OFF),
        (HoursOutOfRange(), "on", "removed", WORKSPACE_REMOVED),
        (HoursOutOfRange(), "on", "closing", ORBIT_CLOSING),
    ],
)
def test_an_ask_for_a_workspace_no_longer_served_is_refused(
    length: AskedLength, enabled: BackgroundEnabled, serving: Serving, expected: str
) -> None:
    assert decide_background_ask(("fuzz",), BACKGROUND, length, enabled, serving) == AskRefused(
        expected
    )


@pytest.mark.parametrize(
    ("names", "length", "enabled", "serving", "expected"),
    [
        (("fuzz",), timedelta(hours=0), "on", "served", StopAsk(("fuzz",))),
        (("fuzz", "mutation"), timedelta(hours=0), "on", "served", StopAsk(("fuzz", "mutation"))),
        (
            ("fuzz",),
            timedelta(hours=0.5),
            "on",
            "served",
            StartAsk(("fuzz",), timedelta(hours=0.5)),
        ),
        (("fuzz",), timedelta(hours=2), "on", "served", StartAsk(("fuzz",), timedelta(hours=2))),
        (
            ("fuzz",),
            timedelta(hours=168),
            "on",
            "served",
            StartAsk(("fuzz",), timedelta(hours=168)),
        ),
        (("fuzz",), timedelta(hours=0), "off", "served", AskRefused(BACKGROUND_TESTS_OFF)),
        (("fuzz",), timedelta(hours=0), "on", "removed", AskRefused(WORKSPACE_REMOVED)),
        (("fuzz",), timedelta(hours=2), "on", "closing", AskRefused(ORBIT_CLOSING)),
        ((), timedelta(hours=0), "on", "served", AskRefused(NO_SETS)),
        ((), timedelta(hours=0), "off", "served", AskRefused(BACKGROUND_TESTS_OFF)),
        ((), timedelta(hours=0), "on", "removed", AskRefused(WORKSPACE_REMOVED)),
        (("fuzz",), HoursOutOfRange(), "on", "served", AskRefused(HOURS)),
        (("fuzz",), HoursOutOfRange(), "off", "served", AskRefused(BACKGROUND_TESTS_OFF)),
        (("fuzz",), HoursOutOfRange(), "on", "removed", AskRefused(WORKSPACE_REMOVED)),
        ((), HoursOutOfRange(), "on", "served", AskRefused(NO_SETS)),
        (("bench",), HoursOutOfRange(), "on", "served", AskRefused(HOURS)),
        (("bench",), timedelta(hours=0), "on", "served", AskRefused(NOT_BACKGROUND)),
    ],
)
def test_an_ask_of_no_hours_stops_its_sets_and_one_of_some_hours_starts_them(
    names: tuple[str, ...],
    length: AskedLength,
    enabled: BackgroundEnabled,
    serving: Serving,
    expected: AskDecision,
) -> None:
    assert decide_background_ask(names, BACKGROUND, length, enabled, serving) == expected


def test_the_default_and_longest_asks_are_eight_hours_and_a_week() -> None:
    assert (timedelta(hours=8), timedelta(hours=168)) == (ASKED_LENGTH, MAX_ASKED_LENGTH)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"sets": ["fuzz"]}, BackgroundAsk(("fuzz",), timedelta(hours=8))),
        (
            {"sets": ["fuzz", "fuzz", "mutation"], "hours": 2},
            BackgroundAsk(("fuzz", "mutation"), timedelta(hours=2)),
        ),
        ({"sets": "fuzz", "hours": 0.5}, BackgroundAsk((), timedelta(minutes=30))),
        ({"sets": ["fuzz"], "hours": None}, BackgroundAsk(("fuzz",), timedelta(hours=8))),
        ({"sets": ["fuzz", 3], "hours": 1}, BackgroundAsk((), timedelta(hours=1))),
        ({"sets": ["fuzz"], "hours": 2.5}, BackgroundAsk(("fuzz",), timedelta(minutes=150))),
        ({"sets": ["fuzz"], "hours": 0}, BackgroundAsk(("fuzz",), timedelta(0))),
        ({"sets": ["fuzz"], "hours": 168}, BackgroundAsk(("fuzz",), timedelta(weeks=1))),
    ],
)
def test_an_asks_arguments_read_as_each_set_once_and_its_hours_as_a_length(
    arguments: dict[str, Any], expected: BackgroundAsk
) -> None:
    assert read_background_ask(arguments) == expected


@pytest.mark.parametrize(
    "hours", [True, "8", [8], math.nan, math.inf, -math.inf, -0.5, 168.01, 1e300]
)
def test_hours_that_arent_a_number_between_none_and_a_week_read_as_out_of_range(
    hours: object,
) -> None:
    ask = read_background_ask({"sets": ["fuzz"], "hours": hours})
    assert ask.length == HoursOutOfRange()


@pytest.mark.parametrize("hours", [math.nan, math.inf, -math.inf, -1, -0.5, 168.5, 169])
def test_an_ask_for_hours_out_of_range_is_refused_with_the_hours_wording(hours: float) -> None:
    ask = read_background_ask({"sets": ["fuzz"], "hours": hours})
    decision = decide_background_ask(ask.names, BACKGROUND, ask.length, "on", "served")
    assert decision == AskRefused("Give between 0 and 168 hours.")


@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (0, StopAsk(("fuzz",))),
        (168, StartAsk(("fuzz",), timedelta(weeks=1))),
    ],
)
def test_an_ask_for_none_or_a_weeks_hours_is_taken(hours: float, expected: AskDecision) -> None:
    ask = read_background_ask({"sets": ["fuzz"], "hours": hours})
    assert decide_background_ask(ask.names, BACKGROUND, ask.length, "on", "served") == expected


ASKED = ask_run(timedelta(hours=1), NOW)


@pytest.mark.parametrize(
    ("settled", "commit", "at", "expected"),
    [
        (None, "A", NOW, None),
        (None, "A", NOW + timedelta(minutes=59), None),
        (None, "A", NOW + timedelta(hours=1), AskTimeUp(timedelta(hours=1))),
        (None, None, NOW + timedelta(hours=2), AskTimeUp(timedelta(hours=1))),
        (Settled("A", "finished"), "A", NOW, AskFinished("A")),
        (Settled("A", "broken"), "A", NOW, AskBroken()),
        (Settled("A", "cancelled"), "A", NOW, AskCancelled()),
        (Settled("A", "finished"), "B", NOW, None),
        (Settled("A", "finished"), None, NOW, None),
        (Settled("A", "finished"), "B", NOW + timedelta(hours=1), AskTimeUp(timedelta(hours=1))),
    ],
)
def test_an_asked_run_ends_once_settled_at_the_branchs_commit_or_once_its_time_is_up(
    settled: Settled | None, commit: str | None, at: datetime, expected: AskEnd | None
) -> None:
    assert find_ask_end(ASKED, settled, commit, at) == expected


def test_an_asked_run_lasts_its_length_from_when_it_was_asked() -> None:
    length = timedelta(hours=2.5)
    assert ask_run(length, NOW) == AskedRun(NOW + length, length)


@pytest.mark.parametrize(
    ("outcome", "started_on", "expected"),
    [
        (RoundEnded("broken", "A", "no tool"), "A", AskBroken()),
        (RoundEnded("broken", "A", "no tool"), None, AskBroken()),
        (RoundCancelled("user"), "A", AskCancelled()),
        (RoundCancelled("user"), None, None),
        (RoundCancelled("orbit"), "A", None),
        (RoundRaised(), "A", None),
        *((RoundEnded(ending, "A", ""), "A", None) for ending in ("finished", "more", "overtime")),
    ],
)
def test_a_broken_round_or_one_the_person_cancelled_ends_its_asked_run(
    outcome: RoundOutcome, started_on: str | None, expected: AskEnd | None
) -> None:
    assert end_ask_on(outcome, started_on) == expected


def test_a_stopped_round_ending_leaves_the_asked_run_to_its_owner() -> None:
    stopped: RoundEnding = "stopped"
    assert end_ask_on(RoundEnded(stopped, "A", ""), "A") is None


def test_a_start_names_the_sets_and_the_hours() -> None:
    assert word_asked_started(["fuzz", "mutation"], timedelta(hours=8)) == (
        "Background tests started: fuzz, mutation, for 8 hours."
    )


@pytest.mark.parametrize(
    ("why", "expected"),
    [
        (AskFinished("abcdef0123"), "Background test fuzz ended: it finished at abcdef0."),
        (AskTimeUp(timedelta(hours=8)), "Background test fuzz ended: its 8 hours were up."),
        (AskTimeUp(timedelta(hours=1.5)), "Background test fuzz ended: its 1.5 hours were up."),
        (AskTimeUp(timedelta(hours=2.5)), "Background test fuzz ended: its 2.5 hours were up."),
        (AskStopped(), "Background test fuzz ended: it was stopped."),
        (AskCancelled(), "Background test fuzz ended: its round was cancelled."),
        (AskBroken(), "Background test fuzz ended: it's broken."),
    ],
)
def test_an_end_says_why(why: AskEnd, expected: str) -> None:
    assert word_asked_ended("fuzz", why) == expected


def test_a_taken_ask_says_how_the_run_goes() -> None:
    assert word_ask_accepted(StartAsk(("fuzz",), timedelta(hours=8))) == (
        "Running fuzz for 8 hours. Each round lasts 30 minutes; the run ends when a set has"
        " nothing left to test at the branch's latest commit, when the time is up, or when you"
        " stop it with hours = 0. Rounds wait while the workspace is read-only, halted or has no"
        " proven habitat."
    )


def test_a_taken_stop_says_what_stopped() -> None:
    assert word_ask_accepted(StopAsk(("fuzz", "mutation"))) == "Stopped fuzz, mutation."


def test_a_taken_ask_of_two_and_a_half_hours_says_so() -> None:
    assert word_ask_accepted(StartAsk(("fuzz",), timedelta(hours=2.5))).startswith(
        "Running fuzz for 2.5 hours."
    )


def test_a_start_of_two_and_a_half_hours_says_so() -> None:
    assert word_asked_started(["fuzz"], timedelta(hours=2.5)) == (
        "Background tests started: fuzz, for 2.5 hours."
    )


def test_the_refusal_when_turned_off_names_the_config_setting() -> None:
    assert BACKGROUND_TESTS_OFF == (
        "Background tests are turned off for this Orbit: "
        "background_tests = false in its config.toml."
    )
