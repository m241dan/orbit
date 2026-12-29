from datetime import timedelta

from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_tests import RESTART_GAP, NotInUse
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.protocol import (
    BACKGROUND_FINISHED,
    BACKGROUND_NOT_IN_USE,
    BACKGROUND_OFF,
    BACKGROUND_RESTING,
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    BackgroundSetEntry,
    BackgroundSettings,
)
from tests.background_fakes import START, Runs, background_set, started
from tests.waiting import eventually

MUTATION = background_set("mutation")
FUZZ = background_set("fuzz")
FUZZ_OFF = background_set("fuzz", "off")
BENCH = CheckSet("bench", (VerificationStep("Bench", ("bench",)),))


async def test_at_a_limit_of_one_one_set_runs_and_the_other_waits() -> None:
    runs = Runs()
    runs.add("a", FUZZ, MUTATION, BENCH)

    async with started(runs, 1):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        await runs.settle()
        running = runs.rounds.going[0].set_name
        entries = runs.runs.find_set_entries("a")

    states = {entry.name: entry.state for entry in entries}
    assert [entry.name for entry in entries] == ["fuzz", "mutation"]
    assert states[running] == BACKGROUND_RUNNING
    assert sorted(states.values()) == [BACKGROUND_RUNNING, BACKGROUND_WAITING]


async def test_an_asked_set_carries_when_its_run_ends() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ_OFF, MUTATION)
    workspace.use = NotInUse()

    async with started(runs):
        await runs.settle()
        before = runs.runs.find_set_entries("a")
        runs.runs.ask(workspace, ["fuzz"], timedelta(hours=2))
        await runs.going(1)
        await runs.settle()
        after = runs.runs.find_set_entries("a")

    assert before == (
        BackgroundSetEntry(name="fuzz", switch="off", state=BACKGROUND_OFF),
        BackgroundSetEntry(name="mutation", switch="on", state=BACKGROUND_NOT_IN_USE),
    )
    assert after == (
        BackgroundSetEntry(
            name="fuzz",
            switch="off",
            state=BACKGROUND_WAITING,
            asked_until=START + timedelta(hours=2),
        ),
        BackgroundSetEntry(name="mutation", switch="on", state=BACKGROUND_NOT_IN_USE),
    )


async def test_a_set_finished_at_the_branchs_commit_shows_finished_and_rests_after_more() -> None:
    runs = Runs()
    runs.add("a", FUZZ, MUTATION)

    async with started(runs):
        await runs.going(2)
        fuzz = runs.rounds.find_going("a", "fuzz")
        mutation = runs.rounds.find_going("a", "mutation")
        fuzz.begin("A", START)
        mutation.begin("A", START)
        fuzz.end(RoundEnd("finished", "A"))
        mutation.end(RoundEnd("more", "A"))
        await runs.settle()
        entries = runs.runs.find_set_entries("a")
        runs.clock.move_on(RESTART_GAP)
        runs.sleep.wake()
        await runs.going(1)

    assert {entry.name: entry.state for entry in entries} == {
        "fuzz": BACKGROUND_FINISHED,
        "mutation": BACKGROUND_RESTING,
    }


async def test_a_workspace_not_looked_at_yet_lists_no_sets() -> None:
    runs = Runs()
    runs.add("a", FUZZ)

    assert runs.runs.find_set_entries("a") == ()


async def test_turned_off_every_set_is_off_and_the_settings_say_so() -> None:
    runs = Runs()
    runs.add("a", FUZZ, background_set("other", "off"))

    async with started(runs, 3):
        before = runs.runs.find_settings()
        runs.runs.turn_off()
        await runs.settle()
        entries = runs.runs.find_set_entries("a")
        after = runs.runs.find_settings()

    assert before == BackgroundSettings(enabled=True, max_at_once=3)
    assert after == BackgroundSettings(enabled=False, max_at_once=3)
    assert [entry.state for entry in entries] == [BACKGROUND_OFF, BACKGROUND_OFF]


async def test_every_look_and_every_round_start_tells_that_the_entries_may_have_changed() -> None:
    told: list[str] = []

    async def note() -> None:
        told.extend(entry.state for entry in runs.runs.find_set_entries("a"))

    runs = Runs(changed=note)
    runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        await runs.settle()
        waiting = list(told)
        runs.rounds.going[0].begin("A", START)
        await eventually(lambda: told[-1] == BACKGROUND_RUNNING)

    assert waiting[-1] == BACKGROUND_WAITING
