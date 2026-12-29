import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from orbit.agent.domain.background_tests import (
    ASKED_HOURS,
    BACKGROUND_TESTS_OFF,
    MAX_ASKED_HOURS,
    ORBIT_CLOSING,
    WORKSPACE_REMOVED,
    AskBroken,
    AskCancelled,
    AskDecision,
    AskedRun,
    AskEnd,
    AskFinished,
    AskRefused,
    AskStopped,
    AskTimeUp,
    BackgroundAsk,
    BackgroundEnabled,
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
    check_background_ask,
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


PROJECT = (
    background_set("fuzz", "off"),
    background_set("mutation", "on"),
    background_set("bench", "none"),
)


@pytest.mark.parametrize(
    ("names", "sets", "hours", "enabled", "expected"),
    [
        (("fuzz",), PROJECT, 8.0, "off", BACKGROUND_TESTS_OFF),
        ((), PROJECT, 8.0, "on", "Name at least one background set."),
        (("fuzz",), PROJECT, -1.0, "on", HOURS),
        (("fuzz",), PROJECT, 169.0, "on", HOURS),
        (("fuzz",), PROJECT, math.nan, "on", HOURS),
        (("fuzz",), PROJECT, math.inf, "on", HOURS),
        (("fuzz",), PROJECT, 0.0, "on", None),
        (("fuzz",), PROJECT, 168.0, "on", None),
        (("bench",), PROJECT, 8.0, "on", NOT_BACKGROUND),
        (
            ("bench", "stack"),
            PROJECT,
            8.0,
            "on",
            "bench, stack aren't background sets; the background sets are fuzz, mutation.",
        ),
        (("bench",), (background_set("bench", "none"),), 8.0, "on", NO_BACKGROUND_SETS),
        (("fuzz",), PROJECT, 8.0, "on", None),
        (("fuzz", "mutation"), PROJECT, 8.0, "on", None),
    ],
)
def test_an_ask_is_refused_with_its_reason_or_taken(
    names: tuple[str, ...],
    sets: tuple[CheckSet, ...],
    hours: float,
    enabled: BackgroundEnabled,
    expected: str | None,
) -> None:
    assert check_background_ask(names, sets, hours, enabled, "served") == expected


@pytest.mark.parametrize(
    ("hours", "enabled", "serving", "expected"),
    [
        (8.0, "on", "removed", WORKSPACE_REMOVED),
        (0.0, "on", "removed", WORKSPACE_REMOVED),
        (8.0, "on", "closing", ORBIT_CLOSING),
        (8.0, "off", "removed", BACKGROUND_TESTS_OFF),
    ],
)
def test_an_ask_for_a_workspace_no_longer_served_is_refused(
    hours: float, enabled: BackgroundEnabled, serving: Serving, expected: str
) -> None:
    assert check_background_ask(("fuzz",), PROJECT, hours, enabled, serving) == expected


@pytest.mark.parametrize(
    ("names", "hours", "enabled", "serving", "expected"),
    [
        (("fuzz",), 0.0, "on", "served", StopAsk(("fuzz",))),
        (("fuzz", "mutation"), 0.0, "on", "served", StopAsk(("fuzz", "mutation"))),
        (("fuzz",), 0.5, "on", "served", StartAsk(("fuzz",), 0.5)),
        (("fuzz",), 2.0, "on", "served", StartAsk(("fuzz",), 2.0)),
        (("fuzz",), 168.0, "on", "served", StartAsk(("fuzz",), 168.0)),
        (("fuzz",), 0.0, "off", "served", AskRefused(BACKGROUND_TESTS_OFF)),
        (("fuzz",), 0.0, "on", "removed", AskRefused(WORKSPACE_REMOVED)),
        (("fuzz",), 2.0, "on", "closing", AskRefused(ORBIT_CLOSING)),
        ((), 0.0, "on", "served", AskRefused("Name at least one background set.")),
        (("fuzz",), 169.0, "on", "served", AskRefused(HOURS)),
        (("fuzz",), -0.5, "on", "served", AskRefused(HOURS)),
        (("bench",), 0.0, "on", "served", AskRefused(NOT_BACKGROUND)),
    ],
)
def test_an_ask_of_no_hours_stops_its_sets_and_one_of_some_hours_starts_them(
    names: tuple[str, ...],
    hours: float,
    enabled: BackgroundEnabled,
    serving: Serving,
    expected: AskDecision,
) -> None:
    assert decide_background_ask(names, PROJECT, hours, enabled, serving) == expected


def test_the_default_and_most_hours_are_eight_and_a_week() -> None:
    assert (ASKED_HOURS, MAX_ASKED_HOURS) == (8.0, 168.0)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"sets": ["fuzz"]}, BackgroundAsk(("fuzz",), 8.0)),
        (
            {"sets": ["fuzz", "fuzz", "mutation"], "hours": 2},
            BackgroundAsk(("fuzz", "mutation"), 2.0),
        ),
        ({"sets": "fuzz", "hours": 0.5}, BackgroundAsk((), 0.5)),
        ({"sets": ["fuzz"], "hours": None}, BackgroundAsk(("fuzz",), 8.0)),
        ({"sets": ["fuzz", 3], "hours": 1}, BackgroundAsk((), 1.0)),
    ],
)
def test_an_asks_arguments_read_as_each_set_once_and_its_hours(
    arguments: dict[str, Any], expected: BackgroundAsk
) -> None:
    assert read_background_ask(arguments) == expected


@pytest.mark.parametrize("hours", [True, "8", [8]])
def test_hours_that_arent_a_number_read_as_nan(hours: object) -> None:
    assert math.isnan(read_background_ask({"sets": ["fuzz"], "hours": hours}).hours)


ASKED = ask_run(1.0, NOW)


@pytest.mark.parametrize(
    ("settled", "commit", "at", "expected"),
    [
        (None, "A", NOW, None),
        (None, "A", NOW + timedelta(minutes=59), None),
        (None, "A", NOW + timedelta(hours=1), AskTimeUp(1.0)),
        (None, None, NOW + timedelta(hours=2), AskTimeUp(1.0)),
        (Settled("A", "finished"), "A", NOW, AskFinished("A")),
        (Settled("A", "broken"), "A", NOW, AskBroken()),
        (Settled("A", "cancelled"), "A", NOW, AskCancelled()),
        (Settled("A", "finished"), "B", NOW, None),
        (Settled("A", "finished"), None, NOW, None),
        (Settled("A", "finished"), "B", NOW + timedelta(hours=1), AskTimeUp(1.0)),
    ],
)
def test_an_asked_run_ends_once_settled_at_the_branchs_commit_or_once_its_time_is_up(
    settled: Settled | None, commit: str | None, at: datetime, expected: AskEnd | None
) -> None:
    assert find_ask_end(ASKED, settled, commit, at) == expected


def test_an_asked_run_lasts_its_hours_from_when_it_was_asked() -> None:
    assert ask_run(2.5, NOW) == AskedRun(NOW + timedelta(hours=2.5), 2.5)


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
    assert word_asked_started(["fuzz", "mutation"], 8.0) == (
        "Background tests started: fuzz, mutation, for 8 hours."
    )


@pytest.mark.parametrize(
    ("why", "expected"),
    [
        (AskFinished("abcdef0123"), "Background test fuzz ended: it finished at abcdef0."),
        (AskTimeUp(8.0), "Background test fuzz ended: its 8 hours were up."),
        (AskTimeUp(1.5), "Background test fuzz ended: its 1.5 hours were up."),
        (AskStopped(), "Background test fuzz ended: it was stopped."),
        (AskCancelled(), "Background test fuzz ended: its round was cancelled."),
        (AskBroken(), "Background test fuzz ended: it's broken."),
    ],
)
def test_an_end_says_why(why: AskEnd, expected: str) -> None:
    assert word_asked_ended("fuzz", why) == expected


def test_a_taken_ask_says_how_the_run_goes() -> None:
    assert word_ask_accepted(StartAsk(("fuzz",), 8.0)) == (
        "Running fuzz for 8 hours. Each round lasts 30 minutes; the run ends when a set has"
        " nothing left to test at the branch's latest commit, when the time is up, or when you"
        " stop it with hours = 0. Rounds wait while the workspace is read-only, halted or has no"
        " proven habitat."
    )


def test_a_taken_stop_says_what_stopped() -> None:
    assert word_ask_accepted(StopAsk(("fuzz", "mutation"))) == "Stopped fuzz, mutation."
