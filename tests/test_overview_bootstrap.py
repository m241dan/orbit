"""Bootstrapping the docs bundle before writing the overview, as a standalone ``orbit overview``
does in a project without one, against a fake connection: the planner's one turn at the
``autonomous`` depth, its drafts accepted and run, a line per finished task, then the overview;
waiting while a bundle task's work waits on a merge hold; or failing as a bundle task fails, its
work stops waiting unmerged or the planner proposes nothing, and Ctrl+C stopping it."""

import asyncio

from orbit.headless.bundle_progress import BESIDE, CONVERT
from orbit.headless.overview_progress import ExitCode, Interrupted, Landed, exit_code
from orbit.protocol import (
    OVERVIEW,
    PLAN_TASK,
    PLANNER,
    AcceptTask,
    Attach,
    CancelAgent,
    FireTrigger,
    RunningAgent,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
)
from tests.overview_fakes import (
    COMMIT,
    PLANNER_AGENT,
    Answer,
    FakeConnection,
    Ran,
    accept,
    answering,
    bundle_changed,
    bundle_merged,
    bundle_task,
    changed,
    holding,
    in_turn,
    merged,
    proposing,
    snapshot,
)
from tests.waiting import eventually

PROPOSED = proposing(bundle_task("bundle-1"), bundle_task("bundle-2"))
"""The planner's bootstrap turn proposing two bundle tasks."""

BUNDLE_RUN = answering(
    bundle_changed("bundle-1", "running"),
    bundle_merged("bundle-1"),
    bundle_changed("bundle-1", "completed"),
    bundle_changed("bundle-2", "running"),
    bundle_merged("bundle-2"),
    bundle_changed("bundle-2", "completed"),
)
"""The run of the two bundle tasks, each landing."""

WRITER_RUN = answering(changed("running"), merged(), changed("completed"))
"""The run of the overview writer's task, its work landing."""


def bootstrapping(proposed: Answer = PROPOSED, bundle_run: Answer = BUNDLE_RUN) -> FakeConnection:
    """A control plane whose planner answers as ``proposed`` does, whose first run is the bundle's
    as ``bundle_run`` tells, and whose second is the overview writer's, landing."""
    return FakeConnection(
        {
            SendMessage: proposed,
            RunTasks: in_turn(bundle_run, WRITER_RUN),
            FireTrigger: answering(changed("pending")),
        }
    )


async def test_without_a_bundle_it_plans_runs_the_drafts_then_fires_the_overview() -> None:
    connection = bootstrapping()
    outcome = await Ran(connection, bundling="beside").outcome()
    assert outcome == Landed(COMMIT)
    assert exit_code(outcome) == ExitCode.DONE
    assert connection.commands[2:] == [
        SetPlannerDepth(depth="autonomous"),
        SendMessage(agent=PLANNER, text=BESIDE),
        AcceptTask(task_id="bundle-1"),
        AcceptTask(task_id="bundle-2"),
        RunTasks(),
        FireTrigger(trigger=OVERVIEW),
        RunTasks(),
    ]


async def test_bootstrapping_says_planning_the_run_and_each_finished_task() -> None:
    ran = Ran(bootstrapping(), bundling="beside")
    await ran.outcome()
    assert ran.lines == [
        "Planning the docs bundle…",
        "Running 2 bundle tasks…",
        "Done: Write the bundle-1 concept",
        "Done: Write the bundle-2 concept",
        "Writing the overview…",
        "Landing…",
        "Landed docs/overview.html in 0123456.",
    ]


async def test_each_command_it_sends_has_an_id_of_its_own() -> None:
    connection = bootstrapping()
    await Ran(connection, bundling="beside").outcome()
    ids = [envelope.command_id for envelope in connection.sent if envelope.payload != RunTasks()]
    assert len(set(ids)) == len(ids)


async def test_with_convert_docs_it_asks_the_planner_to_convert_the_existing_docs() -> None:
    connection = bootstrapping()
    await Ran(connection, bundling="convert").outcome()
    assert SendMessage(agent=PLANNER, text=CONVERT) in connection.commands


async def test_without_bundling_it_sends_the_planner_nothing_and_fires_straight_away() -> None:
    connection = bootstrapping()
    connection.answers[RunTasks] = WRITER_RUN
    outcome = await Ran(connection).outcome()
    assert outcome == Landed(COMMIT)
    assert connection.commands[1:3] == [
        Attach(workspace="workspace-1", session="session-1"),
        FireTrigger(trigger=OVERVIEW),
    ]
    assert not any(
        isinstance(command, SendMessage | SetPlannerDepth) for command in connection.commands
    )


async def test_a_bundle_task_that_gives_up_says_which_and_why_and_never_fires() -> None:
    gives_up = answering(
        bundle_changed("bundle-1", "running"),
        bundle_merged("bundle-1"),
        bundle_changed("bundle-1", "completed"),
        bundle_changed("bundle-2", "gave_up", "The docs contradict the code."),
    )
    connection = bootstrapping(bundle_run=gives_up)
    ran = Ran(connection, bundling="beside")
    outcome = await ran.outcome()
    assert exit_code(outcome) == ExitCode.FAILED
    assert ran.lines[-2:] == [
        "Done: Write the bundle-1 concept",
        'The bundle task "Write the bundle-2 concept" gave up: The docs contradict the code.',
    ]
    assert FireTrigger(trigger=OVERVIEW) not in connection.commands


async def test_a_bundle_task_whose_work_doesnt_land_says_so_and_exits_1() -> None:
    conflict = answering(
        bundle_merged("bundle-1", "conflict", "The work conflicts with main: docs/index.md."),
        bundle_changed("bundle-1", "completed"),
    )
    ran = Ran(bootstrapping(bundle_run=conflict), bundling="beside")
    outcome = await ran.outcome()
    assert exit_code(outcome) == ExitCode.FAILED
    assert ran.lines[-1] == (
        'The bundle task "Write the bundle-1 concept" didn\'t land: The work conflicts with'
        " main: docs/index.md."
    )


async def test_a_bundle_task_held_by_a_merge_hold_is_done_once_merged_then_fires() -> None:
    held = answering(
        bundle_changed("bundle-1", "running"),
        holding("bundle-1"),
        bundle_changed("bundle-1", "completed"),
        bundle_merged("bundle-1"),
        holding(),
        bundle_changed("bundle-2", "running"),
        bundle_merged("bundle-2"),
        bundle_changed("bundle-2", "completed"),
    )
    connection = bootstrapping(bundle_run=held)
    ran = Ran(connection, bundling="beside")
    assert await ran.outcome() == Landed(COMMIT)
    assert ran.lines[1:4] == [
        "Running 2 bundle tasks…",
        "Done: Write the bundle-1 concept",
        "Done: Write the bundle-2 concept",
    ]
    assert connection.commands.count(FireTrigger(trigger=OVERVIEW)) == 1


async def test_a_bundle_task_whose_merge_hold_lifts_unmerged_exits_1_and_never_fires() -> None:
    lifted = answering(
        bundle_changed("bundle-1", "running"),
        holding("bundle-1"),
        bundle_changed("bundle-1", "completed"),
        holding(),
    )
    connection = bootstrapping(bundle_run=lifted)
    ran = Ran(connection, bundling="beside")
    outcome = await ran.outcome()
    assert exit_code(outcome) == ExitCode.FAILED
    assert ran.lines[-1] == (
        'The bundle task "Write the bundle-1 concept" stopped waiting on the merge hold without'
        " landing."
    )
    assert not any(line.startswith("Done:") for line in ran.lines)
    assert FireTrigger(trigger=OVERVIEW) not in connection.commands


async def test_a_planner_that_proposes_nothing_says_its_last_message_and_exits_1() -> None:
    answered = "This project has no code to document."
    connection = bootstrapping(proposed=proposing(last=answered))
    ran = Ran(connection, bundling="beside")
    outcome = await ran.outcome()
    assert exit_code(outcome) == ExitCode.FAILED
    assert ran.lines == [
        "Planning the docs bundle…",
        f"The planner proposed no bundle tasks: {answered}",
    ]
    assert RunTasks() not in connection.commands


async def test_ctrl_c_while_the_planner_plans_stops_its_agent_and_exits_130() -> None:
    planner = RunningAgent(agent_id=PLANNER_AGENT, role=PLANNER, task_id=PLAN_TASK)
    connection = bootstrapping(proposed=accept)
    connection.answers[Attach] = lambda command_id: (snapshot(agents=(planner,)),)
    ran = Ran(connection, bundling="beside")
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: "Planning the docs bundle…" in ran.lines)
    ran.interrupted.set()
    outcome = await running
    assert outcome == Interrupted(PLANNER_AGENT, "bundle")
    assert exit_code(outcome) == ExitCode.INTERRUPTED
    assert connection.commands[-1] == CancelAgent(agent_id=PLANNER_AGENT)
    assert ran.lines[-1] == (
        "Interrupted while bootstrapping the docs bundle; the overview wasn't written."
    )
