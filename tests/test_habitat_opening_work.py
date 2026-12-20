"""Work sent while a workspace's habitat isn't detected yet: a work command sent as the workspace
opens waits for the first detection and is judged by the habitat stored, a read-only orbit, which
detects none, queues its work, and taking the repository over detects the habitat before that
work runs; the waits end however the detection does, closing stopping it first included, and
work whose wait ends as orbit closes or a storage halt begins is refused."""

import asyncio
from collections.abc import Callable, Collection
from typing import Any, Literal

from orbit.agent.application.gateway_link import GatewayLink, GatewayRoute
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.ports import StoreFailed, TreeFailed
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE, WorkspaceHost
from orbit.agent.domain.habitats import HabitatRecord, detect_habitat
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.refusals import STOPPING
from orbit.agent.domain.reviews import SuperReviewCount
from orbit.agent.domain.run_images import DetectionPhase
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.protocol import (
    INVALID,
    QUEUED_UNTIL_OWNED,
    STORAGE_FAILED,
    AddTask,
    CommandAccepted,
    CommandRefused,
    ErrorOccurred,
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
    WORKSPACE,
    FakeLock,
    FakeStore,
    FakeTree,
    ScriptedLauncher,
    claims_done,
    events_until,
    greeted,
    habitat_detecting_of,
    halt_of,
    send,
    session_for,
    track_dockerfile,
    unheard,
)
from tests.local_runtime import LocalRuntime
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


async def take_over_held() -> tuple[
    WorkspaceHost, ScriptedLauncher, HeldTree, asyncio.Future[None]
]:
    """A read-only session with a ``RunTasks`` queued, its launcher and its tree, and the
    ``TakeOwnership`` sent, held in the habitat's detection."""
    lock = FakeLock()
    tree = HeldTree()
    session, _, launcher = session_for(claims_done, owner=OWNER, lock=lock, tree=tree)
    await send(session, RunTasks())
    lock.free = True
    await events_until(session, offered)
    taking = asyncio.ensure_future(send(session, TakeOwnership(take=True)))
    await asyncio.wait_for(tree.listing.wait(), 5)
    return session, launcher, tree, taking


async def test_taking_over_as_the_session_closes_runs_none_of_the_queued_work() -> None:
    session, launcher, tree, taking = await take_over_held()
    await session.close()
    tree.gate.set()
    await asyncio.wait_for(taking, 5)
    await quiet_within(0.05)

    assert launcher.launches == []
    assert session._commands.queued == (RunTasks(),)


async def test_taking_over_as_a_storage_halt_begins_leaves_the_queued_work_queued() -> None:
    session, launcher, tree, taking = await take_over_held()
    halt_of(session).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))
    tree.gate.set()
    await asyncio.wait_for(taking, 5)
    await quiet_within(0.05)
    queued = session._commands.queued
    await session.close()

    assert launcher.launches == []
    assert queued == (RunTasks(),)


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


def test_a_detection_not_started_is_in_no_phase_yet() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), FakeStore(), unheard))

    assert detection.phase is DetectionPhase.NOT_STARTED


async def test_the_detection_moves_from_not_started_to_detecting_to_detected() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), FakeStore(), unheard))
    started = detection.start()
    during = detection.phase
    await detection.detect()

    assert started and during is DetectionPhase.DETECTING
    assert detection.phase is DetectionPhase.DETECTED


def test_a_detection_starts_only_once() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), FakeStore(), unheard))
    first = detection.start()
    again = detection.start()

    assert first and not again and detection.phase is DetectionPhase.DETECTING


def test_a_detection_told_to_stop_waiting_is_detected() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), FakeStore(), unheard))
    detection.start()
    detection.stop_waiting()

    assert detection.phase is DetectionPhase.DETECTED


async def test_a_detection_that_fails_is_detected_and_starts_no_more() -> None:
    detection = HabitatDetection(
        DetectionParts("w1", None, unlistable_tree(), FakeStore(), unheard)
    )
    detection.start()
    await detection.detect()

    assert detection.phase is DetectionPhase.DETECTED and not detection.start()


def unlistable_tree() -> FakeTree:
    """A tree whose tracked files git fails to list."""
    tree = FakeTree()
    tree.failures["tracked_files"] = TreeFailed("git ls-tree failed: bad revision")
    return tree


class UnloadableStore(FakeStore):
    """A store whose saved habitat fails to be loaded."""

    async def load_habitat(self) -> HabitatRecord | None:
        raise StoreFailed("disk full")


async def wait_through_detection(detection: HabitatDetection) -> None:
    """Wait for ``detection``'s first detection, started before it runs, until it ends."""
    waiting = asyncio.ensure_future(detection.wait_detected())
    await asyncio.sleep(0)
    await detection.detect()
    await asyncio.wait_for(waiting, 5)


async def test_the_wait_for_the_first_detection_ends_when_the_tree_fails() -> None:
    detection = HabitatDetection(
        DetectionParts("w1", None, unlistable_tree(), FakeStore(), unheard)
    )

    await wait_through_detection(detection)

    assert detection.record is None


async def test_the_wait_for_the_first_detection_ends_when_the_store_fails() -> None:
    detection = HabitatDetection(DetectionParts("w1", None, FakeTree(), UnloadableStore(), unheard))

    await wait_through_detection(detection)

    assert detection.record is None


class HeldGateway(GatewayLink):
    """A gateway whose route is found only once :attr:`gate` is set, holding the habitat's
    opening past its detection."""

    def __init__(self) -> None:
        super().__init__(LocalRuntime(), "orbit", WORKSPACE)
        self.gate = asyncio.Event()

    async def find_route(
        self, host_url: str, record: HabitatRecord | None = None, runtimes: Collection[str] = ()
    ) -> GatewayRoute:
        await self.gate.wait()
        return await super().find_route(host_url, record, runtimes)


async def test_a_task_sent_as_the_workspace_opens_is_answered_when_detection_fails() -> None:
    gateway = HeldGateway()
    session, _, _ = session_for(tree=unlistable_tree(), gateway=gateway)
    await greeted(session)
    await asyncio.wait_for(send(session, TASK), 5)
    events = await events_until(session, lambda event: event == ACCEPTED)
    held = habitat_detecting_of(session).running
    gateway.gate.set()
    await session.close()

    assert held and ACCEPTED in events


class BreakingStore(FakeStore):
    """A store whose super review count fails to be read with :attr:`count_breaking`, and whose
    merge holds fail to be read with :attr:`holds_breaking`, while set, unexpectedly, as no
    store failure does."""

    def __init__(self) -> None:
        super().__init__(workspace_id=UNREGISTERED_WORKSPACE)
        self.count_breaking: Exception | None = None
        self.holds_breaking: Exception | None = None

    async def review_count(self) -> SuperReviewCount:
        if self.count_breaking is not None:
            raise self.count_breaking
        return await super().review_count()

    async def merge_holds(self) -> tuple[AnyHold, ...]:
        if self.holds_breaking is not None:
            raise self.holds_breaking
        return await super().merge_holds()


def failed_with(message: str) -> Callable[[Event], bool]:
    """Whether an event reports an internal error saying ``message``."""
    return lambda event: isinstance(event, ErrorOccurred) and event.message == message


async def take_over_breaking(
    breaking: Callable[[BreakingStore], str],
    habitat: Literal["unproven", "proven"] = "unproven",
    **options: Any,
) -> bool:
    """Whether the coder's task started once a read-only orbit, keeping its habitat
    ``habitat``, takes the repository over with a run queued and its store broken by
    ``breaking``, which returns the error the announcement reports."""
    lock, tree, store = FakeLock(), FakeTree(), BreakingStore()
    if habitat == "unproven":
        store.habitat_kept = detect_habitat(
            UNREGISTERED_WORKSPACE, None, track_dockerfile(tree), None
        )
    session, _, launcher = session_for(
        claims_done, owner=OWNER, lock=lock, tree=tree, store=store, **options
    )
    await send(session, TASK)
    await send(session, RunTasks())
    lock.free = True
    await events_until(session, offered)
    message = breaking(store)
    await asyncio.wait_for(send(session, TakeOwnership(take=True)), 5)
    await events_until(session, failed_with(message))
    await quiet_within(0.05)
    started = any(launch.agent.role == "coder" for launch in launcher.launches)
    await session.close()
    return started


def break_catalog(store: BreakingStore) -> str:
    """Make ``store`` fail listing the sessions the catalog summarises."""
    store.list_failure = RuntimeError("summaries gone")
    return "summaries gone"


def break_count(store: BreakingStore) -> str:
    """Make ``store`` fail reading the super review count."""
    store.count_breaking = RuntimeError("count gone")
    return "count gone"


def break_holds(store: BreakingStore) -> str:
    """Make ``store`` fail reading the merge holds."""
    store.holds_breaking = RuntimeError("holds gone")
    return "holds gone"


async def test_a_catalog_that_fails_on_taking_over_still_holds_work_for_the_habitat() -> None:
    assert not await take_over_breaking(break_catalog)


async def test_a_recount_that_fails_on_taking_over_still_holds_work_for_the_habitat() -> None:
    assert not await take_over_breaking(break_count, review=True)


async def test_holds_that_fail_on_taking_over_still_hold_work_for_the_habitat() -> None:
    assert not await take_over_breaking(break_holds)


async def test_a_failed_announcement_runs_the_queued_work_once_the_habitat_is_proven() -> None:
    assert await take_over_breaking(break_catalog, habitat="proven")
