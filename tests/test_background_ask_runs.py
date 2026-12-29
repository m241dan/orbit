from datetime import timedelta

from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_tests import (
    BACKGROUND_TESTS_OFF,
    RESTART_GAP,
    AskAnswer,
    AskBroken,
    AskCancelled,
    AskFinished,
    AskStopped,
    AskTimeUp,
    NotInUse,
    word_ask_accepted,
    word_asked_ended,
    word_asked_started,
    word_round_broken,
    word_round_cancelled,
)
from orbit.protocol import AgentExited
from tests.background_fakes import START, FakeWorkspace, Runs, background_set, started

FUZZ_OFF = background_set("fuzz", "off")
MUTATION = background_set("mutation")
FUZZ_STARTED = word_asked_started(["fuzz"], 8.0)
ROUND = timedelta(minutes=10)


def idle_fuzz(runs: Runs) -> FakeWorkspace:
    """A workspace not in use whose background set fuzz is switched off."""
    workspace = runs.add("a", FUZZ_OFF)
    workspace.use = NotInUse()
    return workspace


async def test_a_switched_off_set_asked_for_runs_until_its_hours_are_up() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        await runs.settle()
        before = len(runs.rounds.rounds)
        answer = runs.runs.ask(workspace, ["fuzz"], 1.0)
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        runs.clock.move_on(timedelta(hours=1))
        runs.sleep.wake()
        await runs.settle()
        still_going = not going.cancelled
        going.end(RoundEnd("more", "A"))
        runs.clock.move_on(RESTART_GAP)
        await runs.kick()

    assert before == 0
    assert answer == AskAnswer(word_ask_accepted(["fuzz"], 1.0), "accepted")
    assert still_going
    assert len(runs.rounds.rounds) == 1
    assert workspace.notes == [
        word_asked_started(["fuzz"], 1.0),
        "Background test fuzz ended: its 1 hours were up.",
    ]


async def test_the_timer_wakes_when_an_asked_run_ends() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 2.0)
        await runs.going(1)
        await runs.settle()

    assert runs.sleep.lengths == [timedelta(hours=2)]


async def test_an_asked_run_ends_once_its_set_finishes_at_the_branchs_commit() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.settle()
        runs.clock.move_on(RESTART_GAP)
        await runs.kick()

    assert len(runs.rounds.rounds) == 1
    assert workspace.notes == [FUZZ_STARTED, word_asked_ended("fuzz", AskFinished("A"))]


async def test_an_asked_run_carries_on_when_its_set_finished_at_a_commit_the_branch_left() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.clock.move_on(RESTART_GAP)
        workspace.commit = "B"
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.going(1)

    assert len(runs.rounds.rounds) == 2
    assert workspace.notes == [FUZZ_STARTED]


async def test_an_asked_set_with_more_to_do_takes_turns_with_a_switched_on_one() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION, FUZZ_OFF)

    async with started(runs, 1):
        await runs.going(1)
        first = runs.rounds.find_going("a", "mutation")
        first.begin("A", START)
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.settle()
        while_waiting = len(runs.rounds.rounds)
        runs.clock.move_on(ROUND)
        first.end(RoundEnd("more", "A"))
        await runs.going(1)
        second = runs.rounds.find_going("a", "fuzz")
        second.begin("A", runs.clock.now)
        runs.clock.move_on(ROUND)
        second.end(RoundEnd("more", "A"))
        await runs.going(1)
        await runs.settle()

    assert while_waiting == 1
    assert [name for _, name in runs.rounds.asked()] == ["mutation", "fuzz", "mutation"]
    assert workspace.notes == [FUZZ_STARTED]


async def test_zero_hours_stops_the_round_going_without_settling_it() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        answer = runs.runs.ask(workspace, ["fuzz"], 0.0)
        await runs.settle()
        stopped = (going.cancelled, list(workspace.notes), workspace.events[-1])
        runs.clock.move_on(RESTART_GAP)
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)

    assert answer == AskAnswer("Stopped fuzz.", "accepted")
    assert stopped == (
        True,
        [FUZZ_STARTED, word_asked_ended("fuzz", AskStopped())],
        AgentExited(agent_id="background-fuzz", reason="killed"),
    )
    assert workspace.sets == (FUZZ_OFF,)
    assert len(runs.rounds.rounds) == 2


async def test_zero_hours_for_a_set_not_asked_for_says_nothing_in_the_conversation() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        answer = runs.runs.ask(workspace, ["fuzz"], 0.0)
        await runs.settle()

    assert answer.outcome == "accepted"
    assert workspace.notes == []
    assert runs.rounds.rounds == []


async def test_an_asked_round_waits_its_turn_within_the_limit() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION, FUZZ_OFF)

    async with started(runs, 1):
        await runs.going(1)
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.settle()

    assert runs.rounds.asked() == [("a", "mutation")]


async def test_a_turned_off_orbit_refuses_every_ask() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)
    runs.runs.turn_off()

    async with started(runs):
        answer = runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.settle()

    assert answer == AskAnswer(BACKGROUND_TESTS_OFF, "refused")
    assert workspace.notes == []
    assert runs.rounds.rounds == []


async def test_an_ask_for_a_set_that_isnt_a_background_one_is_refused() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ_OFF, background_set("bench", "none"))

    async with started(runs):
        answer = runs.runs.ask(workspace, ["bench"], 8.0)
        await runs.settle()

    assert answer == AskAnswer(
        "bench isn't a background set; the background sets are fuzz.", "refused"
    )
    assert workspace.notes == []
    assert runs.rounds.rounds == []


async def test_dropping_the_workspace_ends_its_asks_saying_nothing() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        await runs.runs.drop("a")
        runs.clock.move_on(RESTART_GAP)
        await runs.kick()

    assert runs.rounds.rounds[0].cancelled
    assert len(runs.rounds.rounds) == 1
    assert workspace.notes == [FUZZ_STARTED]


async def test_closing_ends_the_asks_saying_nothing() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)

    assert runs.rounds.rounds[0].cancelled
    assert workspace.notes == [FUZZ_STARTED]


async def test_cancelling_an_asked_round_ends_its_run() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        workspace.commit = "B"
        runs.runs.cancel("a", "background-fuzz")
        runs.clock.move_on(RESTART_GAP)
        await runs.settle()

    assert workspace.notes == [
        FUZZ_STARTED,
        word_round_cancelled("fuzz"),
        word_asked_ended("fuzz", AskCancelled()),
    ]
    assert len(runs.rounds.rounds) == 1


async def test_a_broken_asked_round_ends_its_run() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        workspace.commit = "B"
        runs.rounds.going[0].end(RoundEnd("broken", "A", "no fuzzer"))
        runs.clock.move_on(RESTART_GAP)
        await runs.settle()

    assert workspace.notes == [
        FUZZ_STARTED,
        word_round_broken("fuzz", "no fuzzer"),
        word_asked_ended("fuzz", AskBroken()),
    ]
    assert len(runs.rounds.rounds) == 1


async def test_asking_again_replaces_the_time_left_and_says_so_once_more() -> None:
    runs = Runs()
    workspace = idle_fuzz(runs)

    async with started(runs):
        runs.runs.ask(workspace, ["fuzz"], 1.0)
        await runs.going(1)
        runs.runs.ask(workspace, ["fuzz"], 3.0)
        await runs.settle()
        runs.clock.move_on(timedelta(hours=1))
        runs.sleep.wake()
        await runs.settle()
        after_one = list(workspace.notes)
        runs.clock.move_on(timedelta(hours=2))
        runs.sleep.wake()
        await runs.settle()

    started_notes = [word_asked_started(["fuzz"], 1.0), word_asked_started(["fuzz"], 3.0)]
    assert after_one == started_notes
    assert workspace.notes == [*started_notes, word_asked_ended("fuzz", AskTimeUp(3.0))]


async def test_an_ask_for_a_set_finished_at_the_branchs_commit_ends_at_once() -> None:
    runs = Runs()
    workspace = runs.add("a", background_set("fuzz"))

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.settle()
        runs.runs.ask(workspace, ["fuzz"], 8.0)
        await runs.settle()

    assert len(runs.rounds.rounds) == 1
    assert workspace.notes == [FUZZ_STARTED, word_asked_ended("fuzz", AskFinished("A"))]
