"""Work sent while a workspace's habitat isn't detected yet: a work command sent as the workspace
opens waits for the first detection and is judged by the habitat stored, a read-only orbit, which
detects none, queues its work, and taking the repository over detects the habitat before that
work runs; the waits end however the detection does, closing stopping it first included, and
work whose wait ends as orbit closes or a storage halt begins is refused."""

import asyncio

from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.ports import StoreFailed
from orbit.agent.domain.refusals import STOPPING
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.protocol import (
    INVALID,
    QUEUED_UNTIL_OWNED,
    STORAGE_FAILED,
    AddTask,
    CommandAccepted,
    CommandRefused,
    Event,
    OwnershipOffered,
    RunTasks,
    TakeOwnership,
    TaskSpec,
)
from tests.agent_fakes import (
    ACCEPTED,
    COMMAND_ID,
    OWNER,
    FakeLock,
    FakeStore,
    FakeTree,
    claims_done,
    events_until,
    greeted,
    habitat_detecting_of,
    halt_of,
    send,
    session_for,
    unheard,
)
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

TASK = AddTask(task=TaskSpec(prompt="Add a flag."))


def offered(event: Event) -> bool:
    """Whether ``event`` offers the repository to this orbit."""
    return isinstance(event, OwnershipOffered)


class HeldTree(FakeTree):
    """A tree whose tracked files are listed only once :attr:`gate` is set, :attr:`listing` set
    as a listing waits, holding the habitat's detection."""

    def __init__(self) -> None:
        super().__init__()
        self.gate, self.listing = asyncio.Event(), asyncio.Event()

    async def tracked_files(self, commit: str) -> list[str]:
        self.listing.set()
        await self.gate.wait()
        return await super().tracked_files(commit)


async def test_a_task_sent_as_the_workspace_opens_waits_for_the_habitat_stored_proven() -> None:
    tree = HeldTree()
    session, _, _ = session_for(tree=tree)
    await greeted(session)
    await asyncio.wait_for(tree.listing.wait(), 5)
    sending = asyncio.ensure_future(send(session, TASK))
    await quiet_within(0.05)
    held = not sending.done()
    tree.gate.set()
    await asyncio.wait_for(sending, 5)
    events = await events_until(session, lambda event: event == ACCEPTED)
    await session.close()

    assert held
    assert [state.task.prompt for state in session._board.tasks] == ["Add a flag."]
    assert ACCEPTED in events


def refused(event: Event) -> bool:
    """Whether ``event`` refuses a command."""
    return isinstance(event, CommandRefused)


async def test_a_run_waiting_on_detection_is_refused_as_the_workspace_closes() -> None:
    tree = HeldTree()
    session, _, launcher = session_for(claims_done, tree=tree)
    await greeted(session)
    await asyncio.wait_for(tree.listing.wait(), 5)
    sending = asyncio.ensure_future(send(session, RunTasks()))
    hearing = asyncio.ensure_future(events_until(session, refused))
    await quiet_within(0.05)
    await session.close()
    await asyncio.wait_for(sending, 5)
    events = await hearing

    assert events[-1] == CommandRefused(command_id=COMMAND_ID, code=INVALID, message=STOPPING)
    assert launcher.launches == []


async def test_a_run_waiting_on_detection_is_refused_as_a_storage_halt_begins() -> None:
    tree = HeldTree()
    session, _, launcher = session_for(claims_done, tree=tree)
    await greeted(session)
    await asyncio.wait_for(tree.listing.wait(), 5)
    sending = asyncio.ensure_future(send(session, RunTasks()))
    await quiet_within(0.05)
    halt_of(session).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))
    tree.gate.set()
    await asyncio.wait_for(sending, 5)
    events = await events_until(session, refused)
    await session.close()

    refusal = events[-1]
    assert isinstance(refusal, CommandRefused) and refusal.code == STORAGE_FAILED
    assert launcher.launches == []


async def test_a_task_waiting_on_detection_is_refused_as_a_storage_halt_begins() -> None:
    tree = HeldTree()
    session, _, _ = session_for(tree=tree)
    await greeted(session)
    await asyncio.wait_for(tree.listing.wait(), 5)
    sending = asyncio.ensure_future(send(session, TASK))
    await quiet_within(0.05)
    halt_of(session).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))
    tree.gate.set()
    await asyncio.wait_for(sending, 5)
    events = await events_until(session, refused)
    await session.close()

    refusal = events[-1]
    assert isinstance(refusal, CommandRefused) and refusal.code == STORAGE_FAILED
    assert not session._board.tasks


async def test_a_run_waiting_on_detection_is_accepted_once_detection_ends() -> None:
    tree = HeldTree()
    session, _, _ = session_for(claims_done, tree=tree)
    await greeted(session)
    await asyncio.wait_for(tree.listing.wait(), 5)
    sending = asyncio.ensure_future(send(session, RunTasks()))
    await quiet_within(0.05)
    held = not sending.done()
    tree.gate.set()
    await asyncio.wait_for(sending, 5)
    events = await events_until(
        session, lambda event: isinstance(event, CommandAccepted | CommandRefused)
    )
    await session.close()

    assert held
    assert isinstance(events[-1], CommandAccepted)


async def test_a_read_only_orbit_takes_work_for_a_habitat_it_has_not_detected() -> None:
    session, _, launcher = session_for(claims_done, owner=OWNER, lock=FakeLock())
    await send(session, TASK)
    added = await events_until(session, lambda event: isinstance(event, CommandAccepted))
    await send(session, RunTasks())
    queued = await events_until(session, lambda event: isinstance(event, CommandAccepted))
    await session.close()

    assert added[-1] == ACCEPTED
    assert queued[-1] == CommandAccepted(command_id=COMMAND_ID, disposition=QUEUED_UNTIL_OWNED)
    assert not habitat_detecting_of(session).running and launcher.launches == []


async def test_taking_the_repository_over_detects_the_habitat_before_its_queued_work() -> None:
    lock = FakeLock()
    tree = HeldTree()
    session, _, launcher = session_for(claims_done, owner=OWNER, lock=lock, tree=tree)
    await send(session, TASK)
    await send(session, RunTasks())
    lock.free = True
    await events_until(session, offered)
    taking = asyncio.ensure_future(send(session, TakeOwnership(take=True)))
    await asyncio.wait_for(tree.listing.wait(), 5)
    await quiet_within(0.05)
    before = list(launcher.launches)
    tree.gate.set()
    await asyncio.wait_for(taking, 5)
    await eventually(lambda: launcher.launches)
    await session.close()

    assert before == []
    assert [launch.agent.role for launch in launcher.launches] == ["coder"]


async def test_taking_over_as_the_session_closes_waits_for_no_detection() -> None:
    lock = FakeLock()
    session, _, _ = session_for(owner=OWNER, lock=lock)
    await greeted(session)
    lock.free = True
    await events_until(session, offered)
    await habitat_detecting_of(session).close()  # As closing stops it before it starts.

    await asyncio.wait_for(send(session, TakeOwnership(take=True)), 5)
    await session.close()

    assert not habitat_detecting_of(session).running


async def test_the_wait_for_the_first_detection_ends_once_it_has_run() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), FakeStore(), unheard))
    waiting = asyncio.ensure_future(detection.wait_detected())
    await asyncio.sleep(0)
    pending = not waiting.done()
    await detection.detect()
    await asyncio.wait_for(waiting, 5)

    assert pending and detection.record is not None


async def test_the_wait_for_the_first_detection_ends_when_told_to_stop_waiting() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), FakeStore(), unheard))
    waiting = asyncio.ensure_future(detection.wait_detected())
    detection.stop_waiting()
    await asyncio.wait_for(waiting, 5)

    assert detection.record is None
