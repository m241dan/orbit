import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import replace

import pytest
from opentelemetry.trace import StatusCode

from orbit.agent.application.background_runs import BackgroundRuns
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import FindingsUnread, StoreFailed
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.background_tests import RESTART_GAP, NotInUse, Working, word_round_cancelled
from orbit.agent.domain.memory import Memory, MemoryRank, convert_megabytes
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.protocol import (
    BACKGROUND_FINISHED,
    BACKGROUND_NOT_IN_USE,
    BACKGROUND_OFF,
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    STARTUP_TASK,
    AddTask,
    AgentExited,
    AgentStarted,
    BackgroundSettings,
    BatchDeleted,
    CancelAgent,
    Catalog,
    DeleteBatch,
    HabitatChanged,
    Notice,
    RemoveWorkspace,
    RenameSession,
    ResumeStorage,
    RunningAgent,
    RunTasks,
    SessionSummary,
    Snapshot,
    TaskChanged,
    TaskMerged,
    TaskSpec,
    TaskState,
    Usage,
    VerificationChanged,
    WorkspaceEntry,
)
from orbit.protocol.events import Event
from orbit.tracing import SpanName
from tests.agent_fakes import (
    ROOMY_HABITAT,
    STEP,
    board_of,
    claims_done,
    halt_of,
    of_type,
    session_for,
)
from tests.background_fakes import FakeClock, GatedSleep, HeldBackground, background_set
from tests.batch_fakes import FakeBatchStore, summary
from tests.connection_helpers import joined, say, taken, until
from tests.loop_quiet import quiet_within
from tests.memory_fakes import as_pod
from tests.plane_fakes import FakeSource, idle, welcomed
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

MUTATION = background_set("mutation")
FUZZ = background_set("fuzz")
HELD = ("Mutation", "Fuzz")
LIMIT = convert_megabytes(4096)
RUNNING = TaskState(id="t1", task=TaskSpec(prompt="Do it."), status="running")
RUNNING_SET = {"mutation": BACKGROUND_RUNNING}


def background_host(
    steps: HeldBackground, monkeypatch: pytest.MonkeyPatch, name: str = "a"
) -> WorkspaceHost:
    """A workspace ``name`` in use, with the background sets mutation and fuzz switched on, its
    steps run by ``steps``, its tasks finishing at once."""
    host, _, _ = session_for(
        claims_done,
        verification=Verification(steps),
        sets=(MUTATION, FUZZ),
        task_checks=(STEP,),
        workspace=f"/src/{name}",
        workspace_id=name,
    )
    monkeypatch.setattr(host, "find_use_state", Working)
    return host


async def one_limit() -> Memory:
    return LIMIT


def plane_of(
    *hosts: WorkspaceHost, parts: PlaneParts | None = None, source: FakeSource | None = None
) -> ControlPlane:
    return ControlPlane(hosts, workspaces=source, parts=parts or PlaneParts(habitat=ROOMY_HABITAT))


def test_a_served_host_reaches_the_planes_background_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = background_host(HeldBackground(*HELD), monkeypatch)

    plane_of(host)

    assert isinstance(host.background_tests, BackgroundRuns)


async def test_a_tasks_checks_run_while_two_background_rounds_hold_no_check_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    host = background_host(steps, monkeypatch)
    plane = plane_of(host)
    plane.cap_checks(1)
    await plane.start()
    await eventually(lambda: sorted(steps.started) == sorted(HELD))
    connection = await joined(plane, host=host)

    await say(connection, "add", AddTask(task=TaskSpec(prompt="Add a flag.")))
    await say(connection, "run", RunTasks())
    await asyncio.wait_for(idle(connection), 5)
    status = board_of(host).tasks[0].status
    await plane.close()

    assert status == "completed"
    assert steps.passed == [STEP.name]
    assert sorted(steps.cancelled) == sorted(HELD)


async def enter(held: AbstractAsyncContextManager[None], order: list[str], name: str) -> None:
    async with held:
        order.append(name)


async def test_memory_passes_a_coder_then_a_scenario_run_then_a_background_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground()
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    habitat = replace(ROOMY_HABITAT, container_capacity=one_limit)
    plane = plane_of(host, parts=PlaneParts(habitat=habitat))
    memory = host.container_memory
    order = steps.passed
    full = memory.hold("other", "full", None, LIMIT, as_pod("ahead"))
    await full.__aenter__()
    await plane.start()
    await eventually(lambda: memory.find_waits("a", "background-mutation") != ())

    asking: list[tuple[str, str, MemoryRank]] = [
        ("a", "coder", "ahead"),
        ("a", "scenario", "behind"),
    ]
    entering = [
        asyncio.create_task(
            enter(memory.hold(group, member, None, LIMIT, as_pod(rank)), order, member)
        )
        for group, member, rank in asking
    ]
    await eventually(lambda: memory.find_waits("a", "scenario") != ())
    await full.__aexit__(None, None, None)
    await asyncio.wait_for(asyncio.gather(*entering), 5)
    await eventually(lambda: len(order) == 3)
    await plane.close()

    assert order == ["coder", "scenario", "Mutation"]


async def test_removing_a_workspace_stops_its_background_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps, others = HeldBackground(*HELD), HeldBackground(*HELD)
    host, other = background_host(steps, monkeypatch), background_host(others, monkeypatch, "b")
    plane = plane_of(host, other, source=FakeSource())
    await plane.start()
    await eventually(lambda: len(steps.started) == 2 and len(others.started) == 2)
    connection = await welcomed(plane)

    await say(connection, "remove", RemoveWorkspace(workspace="a"))
    await eventually(lambda: len(steps.cancelled) == 2)
    left = list(others.cancelled)
    await plane.close()

    assert left == []
    assert sorted(others.cancelled) == sorted(HELD)


async def test_closing_the_plane_stops_every_background_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    plane = plane_of(background_host(steps, monkeypatch))
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)

    await plane.close()

    assert sorted(steps.cancelled) == sorted(HELD)


async def test_a_storage_halt_stops_the_rounds_and_they_start_again_once_resumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    host = background_host(steps, monkeypatch)
    clock, sleep = FakeClock(), GatedSleep()
    plane = plane_of(host, parts=PlaneParts(habitat=ROOMY_HABITAT, clock=clock, sleep=sleep))
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)
    connection = await joined(plane, host=host)

    halt_of(host).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))
    await eventually(lambda: len(steps.cancelled) == 2)
    clock.move_on(RESTART_GAP)
    await say(connection, "resume", ResumeStorage())
    await eventually(lambda: len(steps.started) == 4)
    await plane.close()

    assert sorted(steps.started) == sorted(HELD * 2)


async def test_a_plane_turned_off_starts_no_background_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    plane = plane_of(background_host(steps, monkeypatch))
    plane.turn_off_background_tests()
    await plane.start()
    await joined(plane, host=plane.hosts[0])

    await quiet_within(1)
    await plane.close()

    assert steps.started == []


def is_round_agent(agent: RunningAgent, set_name: str) -> bool:
    shown = RunningAgent(
        agent_id=f"background-{set_name}",
        role="checker",
        task_id=STARTUP_TASK,
        started_at=agent.started_at,
    )
    return agent.started_at is not None and agent == shown


async def joined_agents(plane: ControlPlane, host: WorkspaceHost, name: str) -> list[RunningAgent]:
    events = await until(await joined(plane, name, host=host), of_type(Snapshot))
    [snapshot] = [event for event in events if isinstance(event, Snapshot)]
    return sorted(snapshot.agents, key=lambda agent: agent.agent_id)


async def test_cancelling_a_rounds_agent_stops_the_round_and_drops_it_from_the_agents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    host = background_host(steps, monkeypatch)
    plane = plane_of(host)
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)
    running = await joined_agents(plane, host, "first")
    connection = await joined(plane, host=host, read=True)

    await say(connection, "cancel", CancelAgent(agent_id="background-fuzz"))
    events = await until(connection, of_type(Notice))
    left = await joined_agents(plane, host, "second")
    cancelled = list(steps.cancelled)
    await plane.close()

    [fuzz, mutation] = running
    assert is_round_agent(fuzz, "fuzz") and is_round_agent(mutation, "mutation")
    assert AgentExited(agent_id="background-fuzz", reason="killed") in events
    assert events[-1] == Notice(message=word_round_cancelled("fuzz"))
    assert not any(isinstance(event, VerificationChanged) for event in events)
    assert cancelled == ["Fuzz"]
    assert left == [mutation]


async def test_a_round_shows_as_an_agent_from_start_to_end_and_never_in_the_steps_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Mutation")
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    monkeypatch.setattr(host, "find_use_state", NotInUse)
    plane = plane_of(host)
    await plane.start()
    connection = await joined(plane, host=host, read=True)

    monkeypatch.setattr(host, "find_use_state", Working)
    host.background_tests.kick_for(host.workspace_id)
    await eventually(lambda: steps.started == ["Mutation"])
    steps.released.set()
    events = await until(connection, of_type(AgentExited))
    await plane.close()

    shown = [event for event in events if not isinstance(event, Catalog)]
    started = AgentStarted(agent_id="background-mutation", role="checker", task_id=STARTUP_TASK)
    assert shown[0] == started
    assert events[-1] == AgentExited(agent_id="background-mutation", reason="finished")
    assert not any(isinstance(event, VerificationChanged) for event in events)


async def test_a_rounds_unlistable_findings_are_an_error_on_the_planes_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    traced = Traced()
    steps = HeldBackground("Mutation")
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    reads: list[str] = []

    async def read_unlistable(set_name: str) -> None:
        reads.append(set_name)
        raise FindingsUnread("Permission denied")

    monkeypatch.setattr(host, "read_findings", read_unlistable)
    plane = plane_of(host, parts=PlaneParts(habitat=ROOMY_HABITAT, telemetry=traced.telemetry))
    await plane.start()
    await eventually(lambda: steps.started == ["Mutation"])
    steps.released.set()
    await eventually(lambda: reads == ["mutation"])
    await plane.close()

    [span] = traced.spans(SpanName.BACKGROUND_FINDINGS)
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == "Couldn't read the findings of mutation: Permission denied"


def count_commit_reads(host: WorkspaceHost, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    reads: list[str] = []

    async def read() -> str:
        reads.append(host.workspace_id)
        return "A"

    monkeypatch.setattr(host, "find_branch_commit", read)
    return reads


async def test_a_turns_usage_reads_no_branch_commit_but_a_landing_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    host = background_host(steps, monkeypatch)
    reads = count_commit_reads(host, monkeypatch)
    plane = plane_of(host)
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)
    connection = await joined(plane, host=host)
    assert await quiet_within(1)
    before = len(reads)

    host.publish(TaskChanged(task=RUNNING.model_copy(update={"usage": Usage(input_tokens=5)})))
    await until(connection, of_type(TaskChanged))
    assert await quiet_within(1)
    after_usage = len(reads)
    host.publish(TaskMerged(task_id="t1", result="merged", commit="B"))
    await eventually(lambda: len(reads) > after_usage)
    await plane.close()

    assert after_usage == before


async def test_a_habitat_change_reads_the_branch_commit_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    host = background_host(steps, monkeypatch)
    reads = count_commit_reads(host, monkeypatch)
    plane = plane_of(host)
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)
    connection = await joined(plane, host=host)
    assert await quiet_within(1)
    before = len(reads)

    host.publish(
        HabitatChanged(workspace_id="a", state="proven", source="builder", digest="sha256:b")
    )
    await until(connection, of_type(HabitatChanged))
    assert await quiet_within(1)
    after = len(reads)
    await plane.close()

    assert after > before


async def test_an_event_of_one_workspace_reads_only_its_branch_commit_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps, others = HeldBackground(*HELD), HeldBackground(*HELD)
    host, other = background_host(steps, monkeypatch), background_host(others, monkeypatch, "b")
    reads, other_reads = (
        count_commit_reads(host, monkeypatch),
        count_commit_reads(other, monkeypatch),
    )
    plane = plane_of(host, other)
    await plane.start()
    await eventually(lambda: len(steps.started) == 2 and len(others.started) == 2)
    connection = await joined(plane, host=host)
    before = (len(reads), len(other_reads))

    await say(connection, "add", AddTask(task=TaskSpec(prompt="Add a flag.")))
    await eventually(lambda: len(reads) > before[0])
    assert await quiet_within(1)
    await plane.close()

    assert len(other_reads) == before[1]


def find_catalogs(events: list[Event]) -> list[Catalog]:
    return [event for event in events if isinstance(event, Catalog)]


def find_states(listed: Catalog, workspace_id: str = "a") -> dict[str, str]:
    [entry] = [each for each in listed.workspaces if each.id == workspace_id]
    return {each.name: each.state for each in entry.background_sets}


async def test_the_catalog_carries_the_background_sets_and_settings_until_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground(*HELD)
    plane = plane_of(background_host(steps, monkeypatch))
    plane.cap_background_tests(2)
    await plane.start()
    await eventually(lambda: len(steps.started) == 2)
    greeting = await until(await joined(plane, host=plane.hosts[0]), of_type(Snapshot))
    connection = await joined(plane, "after", host=plane.hosts[0], read=True)

    plane.turn_off_background_tests()
    events = await until(connection, of_type(Catalog))
    await plane.close()

    [listed] = find_catalogs(greeting)
    [turned_off] = find_catalogs(events)
    assert listed.background == BackgroundSettings(enabled=True, max_at_once=2)
    assert find_states(listed) == {"mutation": BACKGROUND_RUNNING, "fuzz": BACKGROUND_RUNNING}
    assert [each.switch for each in listed.workspaces[0].background_sets] == ["on", "on"]
    assert turned_off.background == BackgroundSettings(enabled=False, max_at_once=2)
    assert find_states(turned_off) == {"mutation": BACKGROUND_OFF, "fuzz": BACKGROUND_OFF}


async def test_a_round_starting_resends_the_catalog_and_an_event_changing_no_set_sends_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Mutation")
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    monkeypatch.setattr(host, "find_use_state", NotInUse)
    plane = plane_of(host)
    await plane.start()
    assert await quiet_within(1)
    connection = await joined(plane, host=host, read=True)

    monkeypatch.setattr(host, "find_use_state", Working)
    host.background_tests.kick_for(host.workspace_id)
    events = await until(
        connection, lambda event: isinstance(event, Catalog) and find_states(event) == RUNNING_SET
    )
    assert await quiet_within(1)
    taken(connection)
    host.publish(TaskChanged(task=RUNNING.model_copy(update={"usage": Usage(input_tokens=5)})))
    await until(connection, of_type(TaskChanged))
    assert await quiet_within(1)
    later = [envelope.payload for envelope in taken(connection)]
    await plane.close()

    shown = [find_states(each) for each in find_catalogs(events)]
    assert shown[0] == {"mutation": BACKGROUND_WAITING}
    assert shown[-1] == RUNNING_SET
    assert find_catalogs(later) == []


def count_looks(host: WorkspaceHost, monkeypatch: pytest.MonkeyPatch) -> list[None]:
    looks: list[None] = []

    def look() -> Working:
        looks.append(None)
        return Working()

    monkeypatch.setattr(host, "find_use_state", look)
    return looks


async def look_again(host: WorkspaceHost, looks: list[None]) -> None:
    before = len(looks)
    host.background_tests.kick_for(host.workspace_id)
    await eventually(lambda: len(looks) > before)
    assert await quiet_within(1)


async def test_a_look_after_a_round_starts_that_changes_no_set_sends_no_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Mutation")
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    plane = plane_of(host)
    await plane.start()
    await eventually(lambda: steps.started == ["Mutation"])
    connection = await joined(plane, host=host)
    await until(connection, lambda event: isinstance(event, Catalog))
    assert await quiet_within(1)
    taken(connection)

    await look_again(host, count_looks(host, monkeypatch))
    later = [envelope.payload for envelope in taken(connection)]
    await plane.close()

    assert find_catalogs(later) == []


def until_shown(state: str) -> Callable[[Event], bool]:
    return lambda event: isinstance(event, Catalog) and find_states(event) == {"mutation": state}


async def test_a_look_after_a_set_changed_and_was_shown_sends_no_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Mutation")
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    parts = PlaneParts(habitat=ROOMY_HABITAT, clock=FakeClock(), sleep=GatedSleep())
    plane = plane_of(host, parts=parts)
    await plane.start()
    await eventually(lambda: steps.started == ["Mutation"])
    connection = await joined(plane, host=host, read=True)

    steps.released.set()
    await until(connection, until_shown(BACKGROUND_FINISHED))
    assert await quiet_within(1)
    taken(connection)
    await look_again(host, count_looks(host, monkeypatch))
    later = [envelope.payload for envelope in taken(connection)]
    await plane.close()

    assert find_catalogs(later) == []


async def test_joining_while_a_look_is_held_after_a_change_still_tells_those_listening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = HeldBackground("Mutation")
    host = background_host(steps, monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    plane = plane_of(host)
    await plane.start()
    await eventually(lambda: steps.started == ["Mutation"])
    connection = await joined(plane, host=host, read=True)
    steps.released.set()
    await until(connection, until_shown(BACKGROUND_FINISHED))
    gate, held, read = asyncio.Event(), list[None](), host.find_branch_commit

    async def read_held() -> str:
        held.append(None)
        await gate.wait()
        return await read()

    monkeypatch.setattr(host, "find_branch_commit", read_held)
    host.publish(TaskMerged(task_id="t1", result="merged", commit="B"))
    await until(connection, of_type(TaskMerged))
    await eventually(lambda: held != [])
    plane.cap_background_tests(3)
    await joined(plane, "late", host=host, read=True)
    gate.set()
    events = await until(connection, of_type(Catalog))
    await plane.close()

    [listed] = find_catalogs(events)
    assert listed.background == BackgroundSettings(enabled=True, max_at_once=3)
    assert find_states(listed) == {"mutation": BACKGROUND_FINISHED}


def count_entries(host: WorkspaceHost, monkeypatch: pytest.MonkeyPatch) -> list[None]:
    entries: list[None] = []
    entry = host.entry

    async def counted() -> WorkspaceEntry:
        entries.append(None)
        return await entry()

    monkeypatch.setattr(host, "entry", counted)
    return entries


def drop_background(listed: Catalog) -> Catalog:
    workspaces = tuple(
        each.model_copy(update={"background_sets": ()}) for each in listed.workspaces
    )
    return listed.model_copy(update={"workspaces": workspaces, "background": None})


async def started_unused(
    monkeypatch: pytest.MonkeyPatch, batches: FakeBatchStore | None = None
) -> tuple[ControlPlane, WorkspaceHost, SessionConnection, Catalog]:
    """A started plane serving a workspace not in use, with only the set mutation, keeping the
    ``batches`` if given, a connection attached to it, and the Catalog that connection was last
    sent."""
    host = background_host(HeldBackground("Mutation"), monkeypatch)
    monkeypatch.setattr(host, "find_background_sets", lambda: (MUTATION,))
    monkeypatch.setattr(host, "find_use_state", NotInUse)
    parts = PlaneParts(habitat=ROOMY_HABITAT, batches=batches)
    plane = plane_of(host, parts=parts, source=None if batches is None else FakeSource())
    await plane.start()
    assert await quiet_within(1)
    connection = await joined(plane, host=host)
    events = await until(connection, of_type(Snapshot))
    assert await quiet_within(1)
    taken(connection)
    [listed] = find_catalogs(events)
    assert find_states(listed) == {"mutation": BACKGROUND_NOT_IN_USE}
    return plane, host, connection, listed


async def test_a_background_change_sends_the_last_catalog_with_new_sets_listing_no_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plane, host, connection, before = await started_unused(monkeypatch)
    entries = count_entries(host, monkeypatch)

    monkeypatch.setattr(host, "find_use_state", Working)
    host.background_tests.kick_for(host.workspace_id)
    events = await until(connection, until_shown(BACKGROUND_RUNNING))
    await plane.close()

    shown = find_catalogs(events)
    assert entries == []
    assert [find_states(each) for each in shown] == [{"mutation": BACKGROUND_WAITING}, RUNNING_SET]
    assert all(drop_background(each) == drop_background(before) for each in shown)
    assert shown[-1].background == before.background


async def test_a_session_change_after_a_background_change_sends_a_rebuilt_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plane, host, connection, before = await started_unused(monkeypatch)
    monkeypatch.setattr(host, "find_use_state", Working)
    host.background_tests.kick_for(host.workspace_id)
    await until(connection, until_shown(BACKGROUND_RUNNING))

    session_id = host.saved_session.id
    await say(connection, "rename", RenameSession(session_id=session_id, name="Renamed"))
    events = await until(connection, of_type(Catalog))
    await plane.close()

    [rebuilt] = find_catalogs(events)
    assert [each.name for each in sessions_of(before)] != ["Renamed"]
    assert [each.name for each in sessions_of(rebuilt)] == ["Renamed"]
    assert find_states(rebuilt) == RUNNING_SET


def sessions_of(listed: Catalog) -> tuple[SessionSummary, ...]:
    return listed.workspaces[0].sessions


async def test_a_background_change_after_a_batch_change_sends_the_batches_kept_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished = summary().model_copy(update={"state": "finished"})
    plane, host, connection, before = await started_unused(monkeypatch, FakeBatchStore(finished))
    await say(connection, "delete", DeleteBatch(name=finished.name))
    await until(connection, of_type(BatchDeleted))

    monkeypatch.setattr(host, "find_use_state", Working)
    host.background_tests.kick_for(host.workspace_id)
    events = await until(connection, until_shown(BACKGROUND_RUNNING))
    await plane.close()

    assert before.batches == (finished,)
    assert [each.batches for each in find_catalogs(events)] == [(), ()]
