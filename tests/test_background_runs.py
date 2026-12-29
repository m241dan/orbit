import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest

from orbit.agent.application.background_runs import BackgroundRuns
from orbit.agent.application.ports import RoundEnd, TreeFailed
from orbit.agent.domain.background_tests import (
    RESTART_GAP,
    ROUND_LENGTH,
    NotInUse,
    Readiness,
    RecentlyUsed,
    word_round_broken,
)
from orbit.agent.domain.verification import CheckSet
from tests.background_fakes import (
    START,
    FakeClock,
    FakeRounds,
    FakeWorkspace,
    GatedSleep,
    background_set,
)
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

MUTATION = background_set("mutation")
FUZZ = background_set("fuzz")
QUIET = 1


class Runs:
    """Background runs over :attr:`workspaces`, their rounds held in :attr:`rounds`, on
    :attr:`clock`, sleeping through :attr:`sleep`."""

    def __init__(self) -> None:
        self.rounds = FakeRounds()
        self.clock = FakeClock()
        self.sleep = GatedSleep()
        self.workspaces: list[FakeWorkspace] = []
        self.runs = BackgroundRuns(lambda: self.workspaces, self.clock, self.sleep)

    def add(self, workspace_id: str, *sets: CheckSet) -> FakeWorkspace:
        workspace = FakeWorkspace(workspace_id, self.rounds, *sets)
        self.workspaces.append(workspace)
        return workspace

    async def going(self, count: int) -> None:
        await eventually(lambda: len(self.rounds.going) == count)

    async def settle(self) -> None:
        assert await quiet_within(QUIET)

    async def kick(self) -> None:
        self.runs.kick()
        await self.settle()


@asynccontextmanager
async def started(runs: Runs, limit: int = 0) -> AsyncIterator[Runs]:
    runs.runs.cap(limit)
    runs.runs.start()
    try:
        yield runs
    finally:
        await runs.runs.close()


def sets(count: int) -> tuple[CheckSet, ...]:
    return tuple(background_set(f"set{number}") for number in range(count))


async def test_each_workspace_runs_rounds_of_its_own_background_sets_only() -> None:
    runs = Runs()
    runs.add("a", MUTATION)
    runs.add("b", FUZZ, MUTATION)

    async with started(runs):
        await runs.going(3)
        await runs.settle()
        asked = sorted(runs.rounds.asked())
        requests = {
            (each.request.workspace_id, each.set_name): each.request for each in runs.rounds.rounds
        }

    assert asked == [("a", "mutation"), ("b", "fuzz"), ("b", "mutation")]
    assert requests[("b", "fuzz")].steps == FUZZ.steps
    assert requests[("a", "mutation")].steps == MUTATION.steps
    assert {request.length for request in requests.values()} == {ROUND_LENGTH}


@pytest.mark.parametrize(
    ("limit", "due", "running"),
    [(2, 1, 1), (2, 2, 2), (2, 3, 2), (0, 5, 5)],
)
async def test_at_most_the_limit_of_tests_run_at_once(limit: int, due: int, running: int) -> None:
    runs = Runs()
    runs.add("a", *sets(due))

    async with started(runs, limit):
        await runs.going(running)
        await runs.settle()
        asked = len(runs.rounds.rounds)

    assert asked == running


async def test_when_a_round_ends_the_test_that_waited_longest_starts() -> None:
    runs = Runs()
    runs.add("a", *sets(3))

    async with started(runs, 2):
        await runs.going(2)
        first = runs.rounds.find_going("a", "set0")
        first.begin("A", START)
        runs.clock.move_on(timedelta(minutes=10))
        first.end(RoundEnd("more", "A"))
        await runs.going(2)
        await runs.settle()
        going = sorted(each.set_name for each in runs.rounds.going)

    assert going == ["set1", "set2"]


async def test_a_test_alone_starts_again_only_once_the_restart_gap_has_passed() -> None:
    runs = Runs()
    runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.clock.move_on(timedelta(seconds=10))
        runs.rounds.going[0].end(RoundEnd("more", "A"))
        await runs.settle()
        waited = (len(runs.rounds.rounds), runs.sleep.lengths)
        runs.clock.now = START + RESTART_GAP
        runs.sleep.wake()
        await runs.going(1)

    assert waited == (1, [RESTART_GAP - timedelta(seconds=10)])
    assert len(runs.rounds.rounds) == 2


async def test_an_overtime_round_waits_its_turn_again() -> None:
    runs = Runs()
    runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.rounds.going[0].end(RoundEnd("overtime", "A"))
        await runs.settle()
        runs.clock.move_on(RESTART_GAP)
        runs.sleep.wake()
        await runs.going(1)

    assert len(runs.rounds.rounds) == 2


async def test_a_test_finished_at_a_commit_starts_again_only_once_the_branch_moves() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.clock.move_on(RESTART_GAP)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.settle()
        await runs.kick()
        at_a = len(runs.rounds.rounds)
        workspace.commit = "B"
        runs.runs.kick()
        await runs.going(1)

    assert at_a == 1
    assert len(runs.rounds.rounds) == 2


async def test_a_broken_round_says_so_once_and_waits_for_the_branch_to_move() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.clock.move_on(RESTART_GAP)
        runs.rounds.going[0].end(RoundEnd("broken", "A", "mutmut: command not found"))
        await runs.settle()
        await runs.kick()
        at_a = len(runs.rounds.rounds)
        workspace.commit = "B"
        runs.runs.kick()
        await runs.going(1)

    assert at_a == 1
    assert workspace.notes == [word_round_broken("mutation", "mutmut: command not found")]


async def test_a_round_broken_before_it_started_settles_on_the_commit_it_was_due_at() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].end(RoundEnd("broken", None, "not a repository"))
        await runs.settle()
        await runs.kick()

    assert len(runs.rounds.rounds) == 1
    assert len(workspace.notes) == 1


@pytest.mark.parametrize("readiness", ["read_only", "halted", "no_habitat"])
async def test_a_workspace_that_isnt_ready_starts_no_round(readiness: Readiness) -> None:
    runs = Runs()
    runs.add("a", MUTATION).readiness = readiness

    async with started(runs):
        await runs.settle()

    assert runs.rounds.rounds == []


@pytest.mark.parametrize("readiness", ["read_only", "halted"])
async def test_a_halt_or_takeover_stops_a_round_going_and_it_starts_once_ready_again(
    readiness: Readiness,
) -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        stopped = runs.rounds.going[0]
        stopped.begin("A", START)
        workspace.readiness = readiness
        await runs.kick()
        while_stopped = (stopped.cancelled, len(runs.rounds.rounds))
        workspace.readiness = "ready"
        runs.clock.move_on(RESTART_GAP)
        runs.runs.kick()
        await runs.going(1)

    assert while_stopped == (True, 1)
    assert workspace.notes == []
    assert len(runs.rounds.rounds) == 2


async def test_a_round_going_finishes_when_the_habitat_is_lost() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        workspace.readiness = "no_habitat"
        await runs.kick()
        going = len(runs.rounds.going)

    assert going == 1


async def test_a_round_going_finishes_once_the_workspace_isnt_in_use_and_no_more_start() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        workspace.use = NotInUse()
        await runs.kick()
        still_going = not going.cancelled
        runs.clock.move_on(RESTART_GAP)
        going.end(RoundEnd("more", "A"))
        await runs.settle()

    assert still_going
    assert len(runs.rounds.rounds) == 1


async def test_a_round_waiting_for_memory_is_cancelled_once_the_workspace_isnt_in_use() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        waiting = runs.rounds.going[0]
        workspace.use = NotInUse()
        await runs.kick()

    assert waiting.cancelled
    assert len(runs.rounds.rounds) == 1


async def test_a_round_waiting_for_memory_is_cancelled_when_recent_use_runs_out() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.use = RecentlyUsed(START + timedelta(minutes=20))

    async with started(runs):
        await runs.going(1)
        await runs.settle()
        slept = list(runs.sleep.lengths)
        runs.clock.move_on(timedelta(minutes=20))
        workspace.use = NotInUse()
        runs.sleep.wake()
        await runs.going(0)

    assert slept == [timedelta(minutes=20)]
    assert runs.rounds.rounds[0].cancelled


async def test_a_set_switched_off_by_a_reload_finishes_its_round_and_gets_no_more() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        workspace.sets = (background_set("mutation", "off"),)
        await runs.kick()
        still_going = not going.cancelled
        runs.clock.move_on(RESTART_GAP)
        going.end(RoundEnd("more", "A"))
        await runs.settle()

    assert still_going
    assert len(runs.rounds.rounds) == 1


async def test_a_switched_off_set_and_an_ordinary_set_never_start_and_need_no_commit() -> None:
    runs = Runs()
    workspace = runs.add("a", background_set("mutation", "off"), background_set("bench", "none"))

    async with started(runs):
        await runs.settle()

    assert runs.rounds.rounds == []
    assert workspace.commit_reads == 0


async def test_a_branch_whose_commit_cant_be_read_starts_no_round() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.commit_failure = TreeFailed("fatal: no branch")

    async with started(runs):
        await runs.settle()

    assert runs.rounds.rounds == []


async def test_turned_off_no_round_starts_in_any_workspace() -> None:
    runs = Runs()
    runs.add("a", MUTATION)
    runs.add("b", FUZZ)
    runs.runs.turn_off()

    async with started(runs):
        await runs.settle()

    assert runs.rounds.rounds == []
    assert runs.runs.enabled == "off"


async def test_turning_off_drops_rounds_waiting_and_lets_rounds_going_finish() -> None:
    runs = Runs()
    runs.add("a", MUTATION, FUZZ)

    async with started(runs):
        await runs.going(2)
        going = runs.rounds.find_going("a", "mutation")
        waiting = runs.rounds.find_going("a", "fuzz")
        going.begin("A", START)
        runs.runs.turn_off()
        await runs.settle()
        states = (going.cancelled, waiting.cancelled)
        runs.clock.move_on(RESTART_GAP)
        going.end(RoundEnd("more", "A"))
        await runs.settle()

    assert states == (False, True)
    assert len(runs.rounds.rounds) == 2


async def test_dropping_a_workspace_stops_its_rounds_and_forgets_its_tests() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION, FUZZ)
    other = runs.add("b", MUTATION)

    async with started(runs):
        await runs.going(3)
        runs.rounds.find_going("a", "mutation").begin("A", START)
        runs.rounds.find_going("a", "fuzz").end(RoundEnd("finished", "A"))
        await runs.settle()
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        dropped = [each.set_name for each in runs.rounds.rounds if each.cancelled]
        left = runs.rounds.find_going("b", "mutation").cancelled
        runs.workspaces.append(workspace)
        runs.runs.kick()
        await runs.going(3)

    assert dropped == ["mutation"]
    assert not left
    assert other.notes == []
    assert sorted(runs.rounds.asked()[3:]) == [("a", "fuzz"), ("a", "mutation")]


async def test_closing_stops_every_round_and_leaves_no_task_running() -> None:
    runs = Runs()
    runs.add("a", MUTATION, FUZZ)

    async with started(runs):
        await runs.going(2)
        runs.rounds.find_going("a", "mutation").begin("A", START)

    assert [each.cancelled for each in runs.rounds.rounds] == [True, True]
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_closed_runs_start_nothing() -> None:
    runs = Runs()
    runs.add("a", MUTATION)
    await runs.runs.close()

    runs.runs.start()
    await runs.settle()

    assert runs.rounds.rounds == []


async def test_a_round_that_fails_is_reported_and_frees_its_place() -> None:
    runs = Runs()
    runs.add("a", MUTATION)
    heard: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _, context: heard.append(context))

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].fail(RuntimeError("place gone"))
        await runs.going(1)

    assert [str(context["exception"]) for context in heard] == ["place gone"]
    assert len(runs.rounds.rounds) == 2
