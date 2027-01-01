import asyncio
from datetime import timedelta
from typing import Any

import pytest

from orbit.agent.application.ports import RoundEnd, TreeFailed
from orbit.agent.domain.background_tests import (
    RESTART_GAP,
    ROUND_LENGTH,
    NotInUse,
    Readiness,
    RecentlyUsed,
    RoundEnding,
    UseState,
    Working,
    word_round_broken,
    word_round_cancelled,
)
from orbit.agent.domain.verification import CheckSet
from orbit.execution import ignore_change
from orbit.protocol import (
    STARTUP_TASK,
    AgentExited,
    AgentExitReason,
    AgentStarted,
    Event,
    MessageSent,
    Notice,
    RunningAgent,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskSpec,
    TaskState,
    Usage,
)
from tests.background_fakes import (
    START,
    Runs,
    background_set,
    started,
)
from tests.waiting import eventually

MUTATION = background_set("mutation")
FUZZ = background_set("fuzz")
FUZZ_STARTED = AgentStarted(agent_id="background-fuzz", role="checker", task_id=STARTUP_TASK)
FUZZ_AGENT = RunningAgent(
    agent_id="background-fuzz", role="checker", task_id=STARTUP_TASK, started_at=START
)


def fuzz_exited(reason: AgentExitReason) -> AgentExited:
    return AgentExited(agent_id="background-fuzz", reason=reason)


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


@pytest.mark.parametrize("ending", ["finished", "broken"])
async def test_a_test_settled_on_a_moved_branch_lets_the_test_waiting_since_with_it_start_next(
    ending: RoundEnding,
) -> None:
    runs = Runs()
    workspace = runs.add("a", *sets(2))

    async with started(runs, 1):
        await runs.going(1)
        first = runs.rounds.find_going("a", "set0")
        first.begin("A", START)
        runs.clock.move_on(ROUND_LENGTH - timedelta(minutes=1))
        workspace.commit = "B"
        first.end(RoundEnd(ending, "A", "broke"))
        await eventually(lambda: len(runs.rounds.rounds) == 2)
        asked = [each.set_name for each in runs.rounds.rounds]

    assert asked == ["set0", "set1"]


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
        runs.runs.kick_for("a")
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
        runs.runs.kick_for("a")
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


async def test_a_workspace_unlisted_while_its_commit_is_read_starts_no_round() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.commit_gate = asyncio.Event()

    async with started(runs):
        await eventually(lambda: workspace.commit_reads == 1)
        runs.workspaces.remove(workspace)
        workspace.commit_gate.set()
        await runs.settle()
        await runs.runs.drop("a")

    assert runs.rounds.rounds == []


@pytest.mark.parametrize("readiness", ["read_only", "halted"])
async def test_a_workspace_stopped_while_its_commit_is_read_starts_no_round(
    readiness: Readiness,
) -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.commit_gate = asyncio.Event()

    async with started(runs):
        await eventually(lambda: workspace.commit_reads == 1)
        workspace.readiness = readiness
        workspace.commit_gate.set()
        await runs.settle()

    assert runs.rounds.rounds == []


async def test_a_round_finished_at_the_commit_it_ran_on_waits_for_the_branch_to_move_again() -> (
    None
):
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        workspace.commit = "B"
        runs.rounds.going[0].begin("B", START)
        runs.clock.move_on(RESTART_GAP)
        runs.rounds.going[0].end(RoundEnd("finished", "B"))
        await runs.settle()
        await runs.kick()

    assert len(runs.rounds.rounds) == 1


async def test_a_round_finished_at_a_commit_the_branch_has_left_starts_again() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        workspace.commit = "B"
        runs.clock.move_on(RESTART_GAP)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.going(1)

    assert len(runs.rounds.rounds) == 2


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


async def test_a_round_that_starts_shows_as_a_checker_agent_to_its_workspace_only() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    other = runs.add("b", MUTATION)

    async with started(runs):
        await runs.going(2)
        unstarted = list(workspace.events)
        runs.rounds.find_going("a", "fuzz").begin("A", START)
        agents = (runs.runs.find_agents("a"), runs.runs.find_agents("b"))

    assert unstarted == []
    assert workspace.events[0] == FUZZ_STARTED
    assert other.events == []
    assert agents == ((FUZZ_AGENT,), ())


@pytest.mark.parametrize(
    ("end", "reason"),
    [(RoundEnd("more", "A"), "finished"), (RoundEnd("broken", "A", "boom"), "crashed")],
)
async def test_a_round_that_ends_exits_its_agent_as_its_ending_says(
    end: RoundEnd, reason: AgentExitReason
) -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        going.end(end)
        await runs.settle()
        agents = runs.runs.find_agents("a")

    assert workspace.events == [FUZZ_STARTED, fuzz_exited(reason)]
    assert agents == ()


async def test_a_round_stopped_by_a_halt_exits_its_agent_killed() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        workspace.readiness = "halted"
        await runs.kick()

    assert workspace.events == [FUZZ_STARTED, fuzz_exited("killed")]
    assert workspace.notes == []


async def test_a_round_that_fails_exits_its_agent_crashed() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    asyncio.get_running_loop().set_exception_handler(ignore_change)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.rounds.going[0].fail(RuntimeError("place gone"))
        await runs.settle()

    assert workspace.events[:2] == [FUZZ_STARTED, fuzz_exited("crashed")]


async def test_a_round_cancelled_while_waiting_for_memory_publishes_nothing() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        waiting = runs.rounds.going[0]
        workspace.readiness = "halted"
        await runs.kick()

    assert waiting.cancelled
    assert workspace.events == []


async def test_a_round_ending_unstarted_publishes_nothing() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].end(RoundEnd("broken", None, "not a repository"))
        await runs.settle()

    assert workspace.events == []


async def test_cancelling_a_rounds_agent_stops_it_until_the_branch_moves() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        cancelled = runs.runs.cancel("a", "background-fuzz")
        await runs.settle()
        runs.clock.move_on(RESTART_GAP)
        await runs.kick()
        at_a = (len(runs.rounds.rounds), runs.runs.find_agents("a"))
        workspace.commit = "B"
        runs.runs.kick_for("a")
        await runs.going(1)

    assert cancelled
    assert going.cancelled
    assert workspace.events[:2] == [FUZZ_STARTED, fuzz_exited("killed")]
    assert workspace.notes == [word_round_cancelled("fuzz")]
    assert at_a == (1, ())
    assert len(runs.rounds.rounds) == 2


async def test_a_cancelled_round_stays_off_at_the_commit_it_started_on() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        workspace.commit = "B"
        runs.rounds.going[0].begin("B", START)
        runs.runs.cancel("a", "background-fuzz")
        await runs.settle()
        runs.clock.move_on(RESTART_GAP)
        runs.runs.kick_for("a")
        await runs.settle()
        at_b = len(runs.rounds.rounds)
        workspace.commit = "C"
        runs.runs.kick_for("a")
        await runs.going(1)

    assert at_b == 1
    assert len(runs.rounds.rounds) == 2


async def test_a_cancelled_round_lets_the_next_waiting_test_start_in_its_place() -> None:
    runs = Runs()
    runs.add("a", FUZZ, MUTATION)

    async with started(runs, 1):
        await runs.going(1)
        runs.rounds.find_going("a", "fuzz").begin("A", START)
        runs.runs.cancel("a", "background-fuzz")
        await runs.going(1)
        going = [each.set_name for each in runs.rounds.going]

    assert going == ["mutation"]


@pytest.mark.parametrize(
    ("workspace_id", "agent_id"),
    [("a", "background-mutation"), ("b", "background-fuzz"), ("a", "set-fuzz")],
)
async def test_cancelling_an_agent_no_started_round_shows_as_cancels_nothing(
    workspace_id: str, agent_id: str
) -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ, MUTATION)
    runs.add("b", FUZZ)

    async with started(runs):
        await runs.going(3)
        runs.rounds.find_going("a", "fuzz").begin("A", START)
        cancelled = runs.runs.cancel(workspace_id, agent_id)
        await runs.settle()
        going = len(runs.rounds.going)

    assert not cancelled
    assert going == 3
    assert workspace.notes == []


async def test_dropping_a_workspace_exits_its_started_rounds_agents_killed() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        agents = runs.runs.find_agents("a")

    assert workspace.events == [FUZZ_STARTED, fuzz_exited("killed")]
    assert workspace.notes == []
    assert agents == ()


async def test_a_kick_naming_a_workspace_reads_only_that_workspaces_commit_again() -> None:
    runs = Runs()
    named = runs.add("a", MUTATION)
    other = runs.add("b", FUZZ)

    async with started(runs):
        await runs.going(2)
        await runs.settle()
        first = (named.commit_reads, other.commit_reads)
        runs.runs.kick_for("a")
        await runs.settle()

    assert first == (1, 1)
    assert (named.commit_reads, other.commit_reads) == (2, 1)


RUNNING_TASK = TaskState(id="t1", task=TaskSpec(prompt="Do it."), status="running")


@pytest.mark.parametrize(
    "event",
    [
        TaskChanged(task=RUNNING_TASK.model_copy(update={"usage": Usage(input_tokens=5)})),
        MessageSent(command_id="c1", agent="planner", text="Go on."),
    ],
)
async def test_a_turns_usage_or_a_message_reads_no_known_commit_again(event: Event) -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        await runs.settle()
        runs.runs.hear("a", event)
        await runs.settle()

    assert workspace.commit_reads == 1


async def test_a_message_looks_again_without_reading_the_commit() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.use = NotInUse()

    async with started(runs):
        await runs.settle()
        workspace.use = Working()
        runs.runs.hear("a", MessageSent(command_id="c1", agent="planner", text="Go on."))
        await runs.going(1)


MESSAGE = MessageSent(command_id="c1", agent="planner", text="Go on.")


async def test_a_due_change_heard_for_one_workspace_doesnt_look_at_another() -> None:
    runs = Runs()
    heard = runs.add("a", MUTATION)
    other = runs.add("b", FUZZ)

    async with started(runs):
        await runs.going(2)
        await runs.settle()
        looks = (heard.use_looks, other.use_looks)
        runs.runs.hear("a", MESSAGE)
        await runs.settle()

    assert (heard.use_looks, other.use_looks) == (looks[0] + 2, looks[1])


async def test_a_kick_naming_no_workspace_looks_at_every_workspace() -> None:
    runs = Runs()
    first = runs.add("a", MUTATION)
    second = runs.add("b", FUZZ)

    async with started(runs):
        await runs.going(2)
        await runs.settle()
        looks = (first.use_looks, second.use_looks)
        await runs.kick()

    assert (first.use_looks, second.use_looks) == (looks[0] + 2, looks[1] + 2)


async def test_a_turns_usage_looks_at_nothing_while_a_change_of_status_looks_again() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        await runs.settle()
        before = workspace.use_looks
        runs.runs.hear(
            "a", TaskChanged(task=RUNNING_TASK.model_copy(update={"usage": Usage(input_tokens=5)}))
        )
        await runs.settle()
        after_usage = workspace.use_looks
        runs.runs.hear(
            "a", TaskChanged(task=RUNNING_TASK.model_copy(update={"status": "verifying"}))
        )
        await runs.settle()

    assert (after_usage, workspace.use_looks) == (before, before + 2)


async def test_a_task_changed_back_after_the_list_changed_it_looks_again() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    stopped = RUNNING_TASK.model_copy(update={"status": "pending"})

    async with started(runs):
        await runs.going(1)
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        runs.runs.hear("a", TaskListChanged(changed=(stopped,), order=("t1",)))
        await runs.settle()
        before = workspace.use_looks
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        await runs.settle()

    assert workspace.use_looks == before + 2


async def test_a_task_removed_from_the_list_looks_again_when_heard_of_anew() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        runs.runs.hear("a", TaskListChanged(removed=("t1",), order=()))
        await runs.settle()
        before = workspace.use_looks
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        await runs.settle()

    assert workspace.use_looks == before + 2


async def test_a_workspaces_recent_use_running_out_looks_at_it_again_without_an_event() -> None:
    runs = Runs()
    ending = runs.add("a", background_set("mutation", "off"))
    other = runs.add("b", FUZZ)
    ending.use = RecentlyUsed(START + timedelta(minutes=20))

    async with started(runs):
        await runs.going(1)
        await runs.settle()
        looks = (ending.use_looks, other.use_looks)
        runs.clock.move_on(timedelta(minutes=20))
        ending.use = NotInUse()
        runs.sleep.wake()
        await runs.settle()

    assert (ending.use_looks, other.use_looks) == (looks[0] + 2, looks[1])


async def test_a_workspace_whose_test_may_start_again_is_looked_at_again_without_an_event() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.rounds.going[0].end(RoundEnd("more", "A"))
        await runs.settle()
        before = workspace.use_looks
        runs.clock.move_on(RESTART_GAP)
        runs.sleep.wake()
        await runs.going(1)

    assert workspace.use_looks == before + 2


async def test_a_dropped_workspace_forgets_the_tasks_it_heard_of() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        await runs.settle()
        await runs.runs.drop("a")
        await runs.settle()
        before = workspace.use_looks
        runs.runs.hear("a", TaskChanged(task=RUNNING_TASK))
        await runs.settle()

    assert workspace.use_looks == before + 2


async def test_a_landing_reads_its_workspaces_commit_again() -> None:
    runs = Runs()
    named = runs.add("a", MUTATION)
    other = runs.add("b", FUZZ)

    async with started(runs):
        await runs.going(2)
        await runs.settle()
        runs.runs.hear("a", TaskMerged(task_id="t1", result="merged", commit="B"))
        await runs.settle()

    assert (named.commit_reads, other.commit_reads) == (2, 1)


async def test_an_event_that_cant_change_which_tests_are_due_doesnt_look_again() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.use = NotInUse()

    async with started(runs):
        await runs.settle()
        workspace.use = Working()
        runs.runs.hear("a", Notice(message="Hello."))
        await runs.settle()

    assert runs.rounds.asked() == []


async def test_a_kick_naming_no_workspace_reads_no_known_commit_again() -> None:
    runs = Runs()
    known = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        await runs.settle()
        late = runs.add("b", FUZZ)
        await runs.kick()

    assert (known.commit_reads, late.commit_reads) == (1, 1)


async def test_a_dropped_workspace_served_again_has_its_commit_read_afresh() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].end(RoundEnd("finished", None))
        await runs.settle()
        before = workspace.commit_reads
        await runs.runs.drop("a")
        await runs.going(1)

    assert workspace.commit_reads == before + 1


async def test_a_commit_that_couldnt_be_read_is_read_again_on_the_next_look() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.commit_failure = TreeFailed("fatal: no branch")

    async with started(runs):
        await runs.settle()
        workspace.commit_failure = None
        runs.runs.kick()
        await runs.going(1)

    assert workspace.commit_reads == 2


async def test_a_settled_test_is_due_again_once_a_kick_names_its_moved_workspace() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.clock.move_on(RESTART_GAP)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.settle()
        workspace.commit = "B"
        await runs.kick()
        unnamed = len(runs.rounds.rounds)
        runs.runs.kick_for("a")
        await runs.going(1)

    assert unnamed == 1
    assert len(runs.rounds.rounds) == 2


@pytest.mark.parametrize(
    ("readiness", "use"),
    [("read_only", Working()), ("halted", Working()), ("ready", NotInUse())],
)
async def test_a_workspace_that_couldnt_be_due_has_its_commit_read_again_once_it_can(
    readiness: Readiness, use: UseState
) -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        runs.rounds.going[0].end(RoundEnd("finished", "A"))
        await runs.settle()
        before = workspace.commit_reads
        workspace.readiness = readiness
        workspace.use = use
        await runs.kick()
        workspace.commit = "B"
        workspace.readiness = "ready"
        workspace.use = Working()
        runs.clock.move_on(RESTART_GAP)
        await runs.kick()
        await runs.going(1)

    assert workspace.commit_reads == before + 1
    assert len(runs.rounds.rounds) == 2


async def test_the_commits_of_two_workspaces_are_read_at_once() -> None:
    runs = Runs()
    first = runs.add("a", MUTATION)
    second = runs.add("b", FUZZ)
    first.commit_gate = asyncio.Event()
    second.commit_gate = asyncio.Event()

    async with started(runs):
        await eventually(lambda: (first.commit_reads, second.commit_reads) == (1, 1))
        first.commit_gate.set()
        second.commit_gate.set()
        await runs.going(2)


async def test_a_workspace_dropped_mid_read_has_its_commit_read_afresh_when_served_again() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.commit_gate = asyncio.Event()

    async with started(runs):
        await eventually(lambda: workspace.commit_reads == 1)
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        workspace.commit_gate.set()
        await runs.settle()
        runs.workspaces.append(workspace)
        await runs.kick()
        await runs.going(1)

    assert workspace.commit_reads == 2


async def test_a_kick_naming_a_workspace_while_its_commit_is_read_reads_it_again() -> None:
    runs = Runs()
    workspace = runs.add("a", MUTATION)
    workspace.commit_gate = asyncio.Event()

    async with started(runs):
        await eventually(lambda: workspace.commit_reads == 1)
        runs.runs.kick_for("a")
        workspace.commit_gate.set()
        await runs.going(1)
        await runs.settle()

    assert workspace.commit_reads == 2
