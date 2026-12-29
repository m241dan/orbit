from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.background_tests import (
    RESTART_GAP,
    Asked,
    AskedRun,
    DueInputs,
    NotInUse,
    Readiness,
    RecentlyUsed,
    SetStateInputs,
    Settled,
    Working,
    find_set_state,
    is_due,
    show_background_set,
)
from orbit.protocol import (
    BACKGROUND_BROKEN,
    BACKGROUND_CANCELLED,
    BACKGROUND_FINISHED,
    BACKGROUND_NOT_IN_USE,
    BACKGROUND_NOT_READY,
    BACKGROUND_OFF,
    BACKGROUND_RESTING,
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    BackgroundSetEntry,
    BackgroundSetState,
)
from tests.background_fakes import background_set

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)

DUE = DueInputs(
    switch="on",
    asked="not_asked",
    readiness="ready",
    use=Working(),
    settled=None,
    commit="new",
    enabled="on",
)

WAITING = SetStateInputs(DUE, "none", None, NOW)


def waiting_with(due: DueInputs) -> SetStateInputs:
    return replace(WAITING, due=due)


@pytest.mark.parametrize(
    ("inputs", "expected"),
    [
        (replace(WAITING, round="started"), BACKGROUND_RUNNING),
        (WAITING, BACKGROUND_WAITING),
        (replace(WAITING, round="waiting"), BACKGROUND_WAITING),
        (
            waiting_with(replace(DUE, use=RecentlyUsed(NOW + timedelta(minutes=5)))),
            BACKGROUND_WAITING,
        ),
        (waiting_with(replace(DUE, use=NotInUse())), BACKGROUND_NOT_IN_USE),
        (waiting_with(replace(DUE, switch="off")), BACKGROUND_OFF),
        (waiting_with(replace(DUE, switch="off", use=NotInUse())), BACKGROUND_OFF),
        (
            waiting_with(replace(DUE, switch="off", asked="asked", use=NotInUse())),
            BACKGROUND_WAITING,
        ),
        (
            replace(waiting_with(replace(DUE, switch="off", asked="asked")), round="started"),
            BACKGROUND_RUNNING,
        ),
        (waiting_with(replace(DUE, settled=Settled("new", "finished"))), BACKGROUND_FINISHED),
        (waiting_with(replace(DUE, settled=Settled("new", "broken"))), BACKGROUND_BROKEN),
        (waiting_with(replace(DUE, settled=Settled("new", "cancelled"))), BACKGROUND_CANCELLED),
        (waiting_with(replace(DUE, settled=Settled("old", "finished"))), BACKGROUND_WAITING),
        (waiting_with(replace(DUE, settled=Settled("old", "broken"))), BACKGROUND_WAITING),
        (waiting_with(replace(DUE, commit=None)), BACKGROUND_WAITING),
        (replace(WAITING, restart_at=NOW + RESTART_GAP), BACKGROUND_RESTING),
        (replace(WAITING, restart_at=NOW), BACKGROUND_WAITING),
        (
            replace(waiting_with(replace(DUE, use=NotInUse())), round="started"),
            BACKGROUND_RUNNING,
        ),
        (
            waiting_with(replace(DUE, use=NotInUse(), settled=Settled("new", "finished"))),
            BACKGROUND_NOT_IN_USE,
        ),
        (
            replace(
                waiting_with(replace(DUE, settled=Settled("new", "broken"))),
                restart_at=NOW + RESTART_GAP,
            ),
            BACKGROUND_BROKEN,
        ),
        (waiting_with(replace(DUE, enabled="off")), BACKGROUND_OFF),
        (replace(waiting_with(replace(DUE, enabled="off")), round="started"), BACKGROUND_OFF),
        (waiting_with(replace(DUE, enabled="off", asked="asked")), BACKGROUND_OFF),
    ],
)
def test_a_background_sets_state_follows_its_switch_ask_use_settlement_and_round(
    inputs: SetStateInputs, expected: BackgroundSetState
) -> None:
    assert find_set_state(inputs) == expected


@pytest.mark.parametrize("readiness", ["read_only", "halted", "no_habitat"])
@pytest.mark.parametrize("asked", ["asked", "not_asked"])
def test_a_wanted_set_of_a_workspace_that_is_not_ready_is_not_ready(
    readiness: Readiness, asked: Asked
) -> None:
    inputs = waiting_with(replace(DUE, readiness=readiness, asked=asked))

    assert find_set_state(inputs) == BACKGROUND_NOT_READY


def test_a_set_neither_switched_on_nor_asked_is_off_even_when_not_ready() -> None:
    inputs = waiting_with(replace(DUE, switch="off", readiness="halted"))

    assert find_set_state(inputs) == BACKGROUND_OFF


@pytest.mark.parametrize(
    "due",
    [
        DUE,
        replace(DUE, use=NotInUse()),
        replace(DUE, switch="off"),
        replace(DUE, switch="off", asked="asked", use=NotInUse()),
        replace(DUE, readiness="no_habitat"),
        replace(DUE, settled=Settled("new", "finished")),
        replace(DUE, settled=Settled("old", "finished")),
        replace(DUE, enabled="off"),
    ],
)
def test_a_set_waits_or_rests_exactly_when_it_is_due(due: DueInputs) -> None:
    state = find_set_state(SetStateInputs(due, "none", NOW + RESTART_GAP, NOW))

    assert (state == BACKGROUND_RESTING) is is_due(due)


def test_a_test_whose_branch_commit_is_unknown_is_not_due() -> None:
    assert not is_due(replace(DUE, commit=None))


def test_a_shown_set_carries_its_switch_state_and_the_end_of_its_asked_run() -> None:
    asked = AskedRun(NOW + timedelta(hours=2), timedelta(hours=2))
    inputs = waiting_with(replace(DUE, switch="off", asked="asked"))

    shown = show_background_set(background_set("fuzz", "off"), inputs, asked)

    assert shown == BackgroundSetEntry(
        name="fuzz", switch="off", state=BACKGROUND_WAITING, asked_until=NOW + timedelta(hours=2)
    )


def test_a_shown_set_not_asked_for_has_no_end() -> None:
    shown = show_background_set(background_set("mutation"), replace(WAITING, round="started"), None)

    assert shown == BackgroundSetEntry(name="mutation", switch="on", state=BACKGROUND_RUNNING)
