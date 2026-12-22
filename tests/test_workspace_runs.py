"""Each task runs in its role's workspace, made from checkouts of the workspace's mirror
(docs/habitats/mounts.md): a role working in none in an empty workroom dropped once its task
ends, however it does; one in the checkout in a read-only checkout of the base of its own; one on
a snapshot in a fresh one, dropped after; the coder in its own checkout, kept. The planner keeps
one such place for its whole conversation, dropped once it ends."""

import asyncio
from typing import Any

import pytest

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import Publish, ResumeFailed
from orbit.agent.application.run_mounts import RunMounts
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.containers import WORKSPACE_LABEL
from orbit.agent.domain.roles import Role, Workspace
from orbit.protocol import (
    AGENT_FAILED,
    GIT_FAILED,
    PLANNER,
    PLANNER_LANE,
    REVIEWER,
    AddTask,
    AgentExited,
    BuildHabitat,
    CancelTurn,
    ConversationReset,
    ErrorOccurred,
    Event,
    ResetConversation,
    RunTasks,
    SendMessage,
    Settings,
    TaskSpec,
    TurnEndReason,
    TurnFinished,
)
from tests.agent_fakes import (
    ROLES,
    WORKSPACE,
    Call,
    FakeHost,
    FakeTree,
    Script,
    ScriptedLauncher,
    board,
    board_of,
    build_desk,
    chats,
    checking,
    claims_done,
    events_until,
    habitat_building,
    hangs,
    idle,
    of_type,
    plan,
    send,
    session_for,
    sole,
    until_idle,
)
from tests.habitat_fakes import (
    CHECKOUTS,
    SLICE_ID,
    FakeBuildRuntime,
    FakeCheckouts,
    FakeIdentityStates,
    PlacedSteps,
)
from tests.habitat_hosts import (
    LINT,
    MIRROR,
    ON,
    TRACKED,
    built,
    detection_of,
    proven_store,
    tree_tracking,
)
from tests.habitat_path import LOCAL_MIRROR
from tests.waiting import eventually


def sketcher(workspace: Workspace, lane: str = "sketch") -> dict[str, Role]:
    """The built-in roles, with ``sketch`` working in ``workspace`` in ``lane``."""
    sketch = Role(instructions="Sketch it.", verify=False, lane=lane, workspace=workspace)
    return {**ROLES, "sketch": sketch}


def sketch(prompt: str = "Sketch it.") -> TaskSpec:
    """A task for the ``sketch`` role."""
    return TaskSpec(prompt=prompt, role="sketch")


def checking_out(**failures: str) -> tuple[FakeCheckouts, HabitatCheckouts]:
    """Checkouts that are only names, failing as ``failures`` say, and the habitat checkouts a
    session or desk makes its runs' places from."""
    checkouts = FakeCheckouts(**failures)
    return checkouts, HabitatCheckouts(checkouts, LOCAL_MIRROR)


def placed(name: str) -> str:
    """Where the checkouts put the checkout or workroom ``name`` of the tests' workspace."""
    return f"{CHECKOUTS}/{WORKSPACE}/{name}"


async def test_a_role_working_in_none_runs_in_a_workroom_dropped_after_its_task() -> None:
    (checkouts, made), tree = checking_out(), FakeTree()
    session, _, launcher = session_for(
        claims_done, roles=sketcher("none"), tree=tree, habitat_checkouts=made
    )
    await send(session, AddTask(task=sketch()))
    events = await events_until(session, idle("sketch"))
    assert [launch.cwd for launch in launcher.launches] == [placed("workroom-1")]
    assert (checkouts.workrooms, checkouts.dropped) == ([placed("workroom-1")],) * 2
    assert (tree.prepared, tree.snapshots, checkouts.made) == ([], [], [])
    assert [task.status for task in board(events)] == ["completed"]
    await session.close()


async def test_a_role_working_in_none_leaves_no_workroom_when_cancelled() -> None:
    started = asyncio.Event()

    async def endless(call: Call) -> TurnEndReason:
        await call("get_task")
        started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    checkouts, made = checking_out()
    session, _, _ = session_for(endless, roles=sketcher("none"), habitat_checkouts=made)
    await send(session, AddTask(task=sketch()))
    await asyncio.wait_for(started.wait(), 5)
    assert (checkouts.workrooms, checkouts.dropped) == ([placed("workroom-1")], [])

    await send(session, CancelTurn(lane="sketch"))
    await events_until(session, idle("sketch"))
    assert checkouts.dropped == [placed("workroom-1")]
    assert board_of(session).get("1").status == "cancelled"
    await session.close()


async def no_uploads() -> str | None:
    """No uploads folder."""
    return None


async def test_with_habitats_a_task_whose_workroom_cant_be_made_ends_in_error() -> None:
    checkouts, runtime = FakeCheckouts(make_failure="disk full"), FakeBuildRuntime()
    slices = BootstrapSlices(runtime, "localhost/orbit-tools:latest", {})
    session, _, launcher = session_for(
        roles=sketcher("none"),
        tree=tree_tracking(*TRACKED),
        mounts=RunMounts("ws1", checkouts, "/state/mirrors/ws1.git", no_uploads),
        containers=TurnContainers(FakeIdentityStates(), slices, "localhost/orbit-bootstrap:latest"),
        habitats=ON,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(checkouts, MIRROR),
        workspace_id="w1",
        store=proven_store(),
    )
    await built(session)
    await send(session, AddTask(task=sketch()))
    events = await events_until(session, idle("sketch"))
    assert (launcher.launches, runtime.started) == ([], [])
    assert (checkouts.workrooms, checkouts.dropped) == ([], [])
    assert ErrorOccurred(code=GIT_FAILED, message="disk full") in events
    [task] = board(events)
    assert (task.status, task.reason_detail) == ("error", "disk full")
    await session.close()


async def test_a_role_working_in_the_checkout_reads_a_checkout_of_the_base_of_its_own() -> None:
    (checkouts, made), tree = checking_out(), FakeTree()
    session, _, launcher = session_for(
        claims_done, roles=sketcher("checkout"), tree=tree, root="/src/app", habitat_checkouts=made
    )
    await send(session, AddTask(task=sketch()))
    await events_until(session, idle("sketch"))
    assert [launch.cwd for launch in launcher.launches] == [placed("checkout-1")]
    assert checkouts.made == [(placed("checkout-1"), "base")]
    assert (tree.prepared, tree.snapshots, checkouts.workrooms) == ([], [], [])
    await session.close()


async def test_a_role_on_a_snapshot_gets_a_fresh_one_of_the_base_dropped_after_its_run() -> None:
    (checkouts, made), tree = checking_out(), FakeTree()
    session, _, launcher = session_for(
        claims_done, claims_done, roles=sketcher("snapshot"), tree=tree, habitat_checkouts=made
    )
    for prompt in ("First.", "Second."):
        await send(session, AddTask(task=sketch(prompt)))
        await events_until(session, idle("sketch"))
    snapshots = [placed("snapshot-1"), placed("snapshot-2")]
    assert [launch.cwd for launch in launcher.launches] == snapshots
    assert checkouts.made == [(snapshot, "base") for snapshot in snapshots]
    assert checkouts.dropped == snapshots
    assert tree.prepared == []
    await session.close()


async def test_a_role_working_in_none_in_the_work_lane_runs_there_and_lands_nothing() -> None:
    (checkouts, made), tree = checking_out(), FakeTree()
    session, _, launcher = session_for(
        claims_done,
        claims_done,
        roles=sketcher("none", "work"),
        tree=tree,
        habitat_checkouts=made,
    )
    await send(session, AddTask(task=sketch()))
    await send(session, AddTask(task=TaskSpec(prompt="Code it.")))
    await send(session, RunTasks())
    events = await events_until(session, idle())
    assert [(la.agent.role, la.cwd) for la in launcher.launches] == [
        ("sketch", placed("workroom-1")),
        ("coder", "/work/coder"),
    ]
    assert checkouts.dropped == [placed("workroom-1")]
    assert tree.prepared == [False]  # Only for the coder's task, whose work alone lands.
    assert [task.status for task in board(events)] == ["completed", "completed"]
    assert len(tree.commits) == 1
    await session.close()


async def test_coder_tasks_run_in_the_coders_tree_and_the_planner_in_a_checkout_of_its_own() -> (
    None
):
    (checkouts, made), tree = checking_out(), FakeTree()
    session, _, launcher = session_for(
        claims_done, tree=tree, root="/src/app", habitat_checkouts=made
    )
    launcher.planner_turns = [chats]
    await plan(session, "Plan it.")
    await send(session, AddTask(task=TaskSpec(prompt="Code it.")))
    await send(session, RunTasks())
    await events_until(session, idle())
    assert [(la.agent.role, la.cwd) for la in launcher.launches] == [
        (PLANNER, placed("checkout-1")),
        ("coder", "/work/coder"),
    ]
    assert (tree.snapshots, checkouts.workrooms) == ([], [])
    await session.close()


def planning_in(workspace: Workspace) -> dict[str, Role]:
    """The built-in roles, with the planner working in ``workspace``."""
    return {**ROLES, PLANNER: ROLES[PLANNER].model_copy(update={"workspace": workspace})}


def cwds(launcher: ScriptedLauncher) -> list[str]:
    """Where ``launcher``'s agents ran, a launch at a time."""
    return [launch.cwd for launch in launcher.launches]


async def reset(session: WorkspaceHost) -> None:
    """Reset the planner's conversation, waiting until it's reset."""
    await send(session, ResetConversation(agent=PLANNER))
    await events_until(session, of_type(ConversationReset))


async def fails(call: Call) -> TurnEndReason:
    raise RuntimeError("Could not start 'claude'.")


async def resume_lost(call: Call) -> TurnEndReason:
    raise ResumeFailed("No conversation found with session ID: saved-1")


async def unheard(event: Event) -> None:
    """Publish nothing."""


def chat_in_none(
    made: HabitatCheckouts, *turns: Script, publish: Publish = unheard
) -> tuple[PlannerChat, ScriptedLauncher]:
    """A chat with a planner working in none, and so in a workroom among ``made``'s checkouts,
    playing ``turns`` and publishing with ``publish``, and the launcher that plays them."""
    desk, launcher = build_desk(publish, roles=planning_in("none"), habitat_checkouts=made)
    launcher.planner_turns = list(turns)
    return PlannerChat(desk, Tasks(TaskBoard(), publish), lambda: ()), launcher


def planning_in_none(*turns: Script) -> tuple[WorkspaceHost, ScriptedLauncher, FakeCheckouts]:
    """A session whose planner works in none, playing ``turns``, the launcher that plays them
    and the checkouts its workrooms are made among."""
    checkouts, made = checking_out()
    session, _, launcher = session_for(roles=planning_in("none"), habitat_checkouts=made)
    launcher.planner_turns = list(turns)
    return session, launcher, checkouts


async def test_a_planner_working_in_none_keeps_one_workroom_until_closed() -> None:
    session, launcher, checkouts = planning_in_none(chats, chats)
    await plan(session, "Plan it.")
    await plan(session, "And then?")
    assert cwds(launcher) == [placed("workroom-1")] * 2
    assert (checkouts.workrooms, checkouts.dropped) == ([placed("workroom-1")], [])
    await session.close()
    assert checkouts.dropped == [placed("workroom-1")]


async def test_a_reset_drops_the_planners_workroom_and_the_next_has_its_own() -> None:
    session, launcher, checkouts = planning_in_none(chats, chats)
    await plan(session, "Plan it.")
    await reset(session)
    assert checkouts.dropped == [placed("workroom-1")]
    await plan(session, "Plan again.")
    assert cwds(launcher) == [placed("workroom-1"), placed("workroom-2")]
    await session.close()
    assert checkouts.dropped == [placed("workroom-1"), placed("workroom-2")]


async def test_a_reset_reads_the_planners_workspace_again() -> None:
    checkouts, made = checking_out()
    in_none = planning_in("none")[PLANNER]
    session, _, launcher = session_for(planner_role=lambda: in_none, habitat_checkouts=made)
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan it.")
    await reset(session)
    await plan(session, "Plan again.")
    assert cwds(launcher) == [placed("checkout-1"), placed("workroom-2")]
    await session.close()
    assert checkouts.dropped == [placed("checkout-1"), placed("workroom-2")]


async def test_a_planner_on_a_snapshot_keeps_one_snapshot_until_closed() -> None:
    checkouts, made = checking_out()
    session, _, launcher = session_for(roles=planning_in("snapshot"), habitat_checkouts=made)
    launcher.planner_turns = [chats, chats]
    await plan(session, "Plan it.")
    await plan(session, "And then?")
    assert cwds(launcher) == [placed("snapshot-1")] * 2
    assert (checkouts.made, checkouts.dropped) == ([(placed("snapshot-1"), "base")], [])
    await session.close()
    assert checkouts.dropped == [placed("snapshot-1")]


async def test_a_planners_snapshot_left_over_at_close_is_reported_not_raised() -> None:
    _, made = checking_out(drop_failure="checkout locked")
    session, _, launcher = session_for(roles=planning_in("snapshot"), habitat_checkouts=made)
    launcher.planner_turns = [chats]
    await plan(session, "Plan it.")
    await session.close()
    events = await events_until(session, of_type(ErrorOccurred))
    left = f"The checkout at {placed('snapshot-1')} couldn't be dropped and is left over"
    assert events[-1] == ErrorOccurred(code=GIT_FAILED, message=f"{left}: checkout locked")


async def test_a_cancelled_planner_turn_leaves_its_workroom_to_the_next_until_closed() -> None:
    session, launcher, checkouts = planning_in_none(hangs, chats)
    await send(session, SendMessage(agent=PLANNER, text="Plan it."))
    await eventually(lambda: launcher.launches)
    await send(session, CancelTurn(lane=PLANNER_LANE))
    await until_idle(session, PLANNER_LANE)
    assert checkouts.dropped == []
    await plan(session, "Again.")
    assert cwds(launcher) == [placed("workroom-1")] * 2
    await session.close()
    assert checkouts.dropped == [placed("workroom-1")]


async def test_a_failed_planner_turn_leaves_its_workroom_to_the_next_until_closed() -> None:
    session, launcher, checkouts = planning_in_none(fails, chats)
    assert sole(await plan(session, "Plan it."), TurnFinished).reason == "error"
    assert checkouts.dropped == []
    await plan(session, "Again.")
    assert cwds(launcher) == [placed("workroom-1")] * 2
    await session.close()
    assert checkouts.dropped == [placed("workroom-1")]


async def test_a_planner_turn_whose_workroom_cant_be_made_ends_in_error() -> None:
    session, launcher, checkouts = planning_in_none(chats)
    checkouts.make_failure = "disk full"
    events = await plan(session, "Plan it.")
    assert launcher.launches == []
    assert [(e.code, e.message) for e in events if isinstance(e, ErrorOccurred)] == [
        (AGENT_FAILED, "disk full")
    ]
    assert sole(events, TurnFinished).reason == "error"
    checkouts.make_failure = None
    await plan(session, "Again.")  # The next turn makes one.
    assert cwds(launcher) == [placed("workroom-2")]
    await session.close()
    assert checkouts.dropped == [placed("workroom-2")]


async def test_a_fresh_conversation_after_a_failed_resume_keeps_the_planners_workroom() -> None:
    checkouts, made = checking_out()
    chat, launcher = chat_in_none(made, resume_lost, chats)
    chat.restore("saved-1")
    assert await chat.answer("Carry on.", Settings()) == "completed"
    assert cwds(launcher) == [placed("workroom-1")] * 2
    assert (checkouts.workrooms, checkouts.dropped) == ([placed("workroom-1")], [])
    await chat.close()
    assert checkouts.dropped == [placed("workroom-1")]


async def test_closing_the_planner_drops_its_workroom_even_if_its_exit_cant_be_told() -> None:
    checkouts, made = checking_out()

    async def publish(event: Event) -> None:
        if isinstance(event, AgentExited):
            raise RuntimeError("The session's events are closed.")

    chat, _ = chat_in_none(made, chats, publish=publish)
    await chat.answer("Plan it.", Settings())
    with pytest.raises(RuntimeError, match="events are closed"):
        await chat.close()
    assert checkouts.dropped == [placed("workroom-1")]


async def reviewed(
    task: TaskSpec, *scripts: Script, reviewers: tuple[Script, ...] = (), **options: Any
) -> tuple[list[str], FakeCheckouts]:
    """Where a reviewing session's agents, playing ``scripts`` or, as reviewers, ``reviewers``,
    ran ``task``, which the user added, with ``options`` for :func:`session_for`, and the
    checkouts their places were made among."""
    checkouts, made = checking_out()
    session, _, launcher = session_for(
        *scripts, reviewers=reviewers, review=True, habitat_checkouts=made, **options
    )
    await send(session, AddTask(task=task))
    await events_until(session, idle("review"))
    await session.close()
    return [launch.cwd for launch in launcher.launches], checkouts


async def test_a_review_the_user_queues_runs_in_a_fresh_snapshot_of_the_base() -> None:
    task = TaskSpec(prompt="Review it.", role=REVIEWER)
    cwds, checkouts = await reviewed(task, reviewers=(claims_done,))
    assert cwds == [placed("snapshot-1")]
    assert (checkouts.made, checkouts.dropped) == ([(placed("snapshot-1"), "base")], cwds)


async def test_a_role_working_in_none_in_the_review_lane_runs_in_a_workroom() -> None:
    cwds, checkouts = await reviewed(sketch(), claims_done, roles=sketcher("none", "review"))
    assert cwds == [placed("workroom-1")]
    assert checkouts.dropped == [placed("workroom-1")]


BOOTSTRAP_SLICE = "sha256:bootstrap-slice"
REBUILT_HABITAT = "sha256:habitat-2"
REBUILT_SLICE = "sha256:slice-2"


def contained_with_habitats(runtime: FakeBuildRuntime) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """The workspace ``w1`` with habitats on, building with ``runtime`` and running its turns
    in containers of the same ``runtime``, its bootstrap slices labelled as the workspace's,
    and the launcher playing its agents."""
    slices = BootstrapSlices(runtime, ON.tools_image, {WORKSPACE_LABEL: "w1"})
    session, _, launcher = session_for(
        tree=tree_tracking(*TRACKED),
        workspace_id="w1",
        habitats=ON,
        habitat_runtime=runtime,
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), MIRROR),
        verification=checking((LINT,), PlacedSteps()),
        host=FakeHost(),
        mounts=RunMounts("w1", FakeCheckouts(), MIRROR, no_uploads),
        gateway=GatewayLink(runtime, "orbit", "w1"),
        containers=TurnContainers(FakeIdentityStates(), slices, "localhost/orbit-bootstrap:latest"),
    )
    return session, launcher


async def build_asked(session: WorkspaceHost, slice_digest: str) -> None:
    """Have ``session`` build its habitat, as the owner asks, and wait for it to be proven on
    ``slice_digest``, and the build to end."""
    await send(session, BuildHabitat(workspace_id="w1"))
    detection = detection_of(session)
    await eventually(
        lambda: detection.record is not None and detection.record.slice_digest == slice_digest,
        poll=0,
    )
    await eventually(lambda: not habitat_building(session), poll=0)


async def test_a_habitat_build_through_the_host_keeps_the_bootstrap_slice_its_turns_built() -> None:
    runtime = FakeBuildRuntime(build_failure="no network")
    session, launcher = contained_with_habitats(runtime)
    await built(session)  # Its build as it opens breaks, so the planner starts from bootstrap.
    runtime.build_failure, runtime.slice_id = None, BOOTSTRAP_SLICE
    launcher.planner_turns = [chats]
    await plan(session, "Plan it.")
    assert {spec.image for _, spec in runtime.started} == {BOOTSTRAP_SLICE}
    runtime.slice_id = SLICE_ID
    await build_asked(session, SLICE_ID)
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE

    await build_asked(session, REBUILT_SLICE)

    assert set(runtime.images) == {BOOTSTRAP_SLICE, REBUILT_HABITAT, REBUILT_SLICE}
    await session.close()


async def test_a_rebuild_through_the_host_keeps_the_slice_a_turn_holds_until_released() -> None:
    runtime = FakeBuildRuntime()
    session, _ = contained_with_habitats(runtime)
    await built(session)
    assert session._desk is not None and session._desk.run_site is not None
    held = session._desk.run_site.held
    runtime.habitat_id, runtime.slice_id = REBUILT_HABITAT, REBUILT_SLICE

    with held.hold(SLICE_ID):  # A turn holds its image from its choice, before it starts.
        await build_asked(session, REBUILT_SLICE)
        assert SLICE_ID in runtime.images
    runtime.habitat_id, runtime.slice_id = "sha256:habitat-3", "sha256:slice-3"
    await build_asked(session, "sha256:slice-3")

    assert SLICE_ID not in runtime.images
    await session.close()
