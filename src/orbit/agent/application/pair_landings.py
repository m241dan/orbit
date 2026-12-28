import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
from typing import Literal, Protocol

from orbit.agent.application.check_slots import CheckSeat
from orbit.agent.application.integration_pod import IntegrationPod, PodSide
from orbit.agent.application.ports import PairStore, StoreFailed, TreeFailed
from orbit.agent.domain.containers import PAIR_LABEL
from orbit.agent.domain.memory import choose_work_rank, count_pod_memory
from orbit.agent.domain.pair_integration import (
    LANDING_CONFLICT,
    POD_START,
    IntegrationFailed,
    Rebase,
    find_pair_job_retry_delay,
    is_mended_by_fix,
    is_pair_over,
    move_pair,
    reopen_pair,
    start_integrating,
    word_integration_fix,
    word_landing_failed,
    word_landing_fix,
    word_no_pod_side,
    word_pair_job_failed,
    word_pair_job_given_up,
    word_side_gone,
)
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef, choose_landing_order
from orbit.execution import ignore_change
from orbit.execution.cancelling import cancelling
from orbit.execution.keyed_jobs import KeyedJobs
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import Event, Notice, PairState
from orbit.tracing import (
    AttributeKey,
    NoTelemetry,
    SpanName,
    Telemetry,
    current_span,
    no_span,
    span_block,
)


class IntegrationRefused(Exception):
    def __init__(self, workspace_id: str, reason: str) -> None:
        super().__init__(reason)
        self.workspace_id = workspace_id
        self.reason = reason


class PairLane(Protocol):
    def is_parked(self, task_id: str) -> bool: ...

    def find_pod_seat(self) -> CheckSeat | None:
        """The side's check seat, or none when it runs no steps in containers."""
        ...

    def enter_pod_side(
        self, task_id: str, contract: Contract
    ) -> AbstractAsyncContextManager[PodSide]:
        """Task ``task_id``'s place in its pair's integration pod for the block, its work checked
        out until the block ends; the pair's check slot and memory are held before, not here.
        Raises :class:`IntegrationRefused` when it can't have one."""
        ...

    async def rebase(self, task_id: str) -> Rebase: ...

    async def land(self, task_id: str) -> str | None:
        """Land task ``task_id``'s parked work, returning why it didn't, or none once it did."""
        ...

    async def queue_fix(self, task_id: str, prompt: str) -> None:
        """Queue a fix of task ``task_id``'s parked work as ``prompt`` asks, and run its lane if the
        fix starts by itself."""
        ...


FindLane = Callable[[TaskRef], PairLane | None]


@dataclass(frozen=True)
class LandingParts:
    sleep: Sleep = sleep_for
    telemetry: Telemetry = field(default_factory=NoTelemetry)


DEFAULT_LANDING_PARTS = LandingParts()


type Note = Literal["unnoted", "noted"]

type Hold = Literal["unheld", "held"]


@dataclass(frozen=True)
class PairJob:
    note: Note = "unnoted"
    hold: Hold = "unheld"


class PairLandings:
    """Each pair's check and landing runs in the background, one at a time per pair, in a trace of
    its own. The sides that landed are remembered until the pair is over, so a pair sent back to
    working doesn't land a side twice; a pair reopened after a restart takes a side served with
    no work parked as landed while the other side's work is parked."""

    def __init__(
        self,
        store: PairStore,
        find_lane: FindLane,
        tell: Callable[[TaskPair], Awaitable[None]],
        publish: Callable[[TaskPair, Event], Awaitable[None]],
        parts: LandingParts = DEFAULT_LANDING_PARTS,
    ) -> None:
        self._store = store
        self._find_lane = find_lane
        self._tell = tell
        self._publish = publish
        self._sleep = parts.sleep
        self._telemetry = parts.telemetry
        self._jobs: KeyedJobs[str, None] = KeyedJobs(ignore_change)
        self._moving = asyncio.Lock()
        self._landed: dict[str, frozenset[TaskRef]] = {}
        self._reading: dict[str, PairJob] = {}

    @property
    def moving(self) -> asyncio.Lock:
        """The lock held while a pair is loaded and saved changed, which whatever else does so must
        hold too, so neither loses the other's change."""
        return self._moving

    def forget(self, pair_id: str) -> None:
        """Forget what's remembered of the pair ``pair_id``, as it's over. Called with
        :attr:`moving` held."""
        self._landed.pop(pair_id, None)
        self._reading.pop(pair_id, None)

    async def note_parked(self, task: TaskRef) -> None:
        async with self._moving:
            pair = await self._store.find_pair_of_task(task)
            if pair is None:
                return
            job = self._reading.get(pair.id)
            if job is not None:
                self._reading[pair.id] = replace(job, note="noted")
                return
            integrating = await self._integrate(pair)
            if integrating is not None:
                self._start_job(integrating)

    def _start_job(self, pair: TaskPair) -> None:
        """Start ``pair``'s check and landing. Called with :attr:`moving` held."""
        work = partial(self._run_job, pair)
        with no_span():
            if not self._jobs.start(pair.id, work):
                self._jobs.cancel(pair.id)
                self._jobs.start(pair.id, work)
        self._reading[pair.id] = PairJob()

    async def _integrate(self, pair: TaskPair) -> TaskPair | None:
        """The ``pair`` integrating, once both its sides' work is parked or landed. Called with
        :attr:`moving` held."""
        if is_pair_over(pair):
            self.forget(pair.id)
        integrating = start_integrating(pair, self._find_parked_or_landed(pair))
        if integrating is not None:
            await self._save(integrating)
        return integrating

    async def reopen(self, pairs: Iterable[TaskPair]) -> None:
        for pair in pairs:
            reopened = reopen_pair(pair)
            if reopened is not None and not self._jobs.is_running(pair.id):
                await self._reopen(reopened)

    async def _reopen(self, pair: TaskPair) -> None:
        sides = (pair.provider, pair.consumer)
        landed = (
            frozenset(ref for ref in sides if self._is_served_unparked(ref))
            if any(self._is_parked_in_lane(ref) for ref in sides)
            else frozenset()
        )
        async with self._moving:
            if landed:
                self._landed[pair.id] = landed
            await self._save(pair)
        await self.note_parked(pair.provider)

    def _find_parked_lane(self, ref: TaskRef) -> PairLane | None:
        lane = self._find_lane(ref)
        return lane if lane is not None and lane.is_parked(ref.task_id) else None

    def _is_parked_in_lane(self, ref: TaskRef) -> bool:
        return self._find_parked_lane(ref) is not None

    def _is_served_unparked(self, ref: TaskRef) -> bool:
        lane = self._find_lane(ref)
        return lane is not None and not lane.is_parked(ref.task_id)

    async def close(self) -> None:
        """Stop every pair's check and landing, and wait for them to end."""
        await self._jobs.close()

    def _find_parked_or_landed(self, pair: TaskPair) -> tuple[bool, bool]:
        return (
            self._is_parked_or_landed(pair, pair.provider),
            self._is_parked_or_landed(pair, pair.consumer),
        )

    def _is_parked_or_landed(self, pair: TaskPair, ref: TaskRef) -> bool:
        return self._is_landed(pair, ref) or self._is_parked_in_lane(ref)

    def _is_landed(self, pair: TaskPair, ref: TaskRef) -> bool:
        return ref in self._landed.get(pair.id, frozenset())

    async def _run_job(self, pair: TaskPair) -> None:
        span = self._telemetry.start(SpanName.PAIR_INTEGRATION, {AttributeKey.PAIR_ID: pair.id})
        try:
            with span_block(span):
                await self._check_and_land(pair)
        finally:
            self._reading.pop(pair.id, None)

    async def _check_and_land(self, pair: TaskPair, retries: int = 0) -> None:
        async with self._moving:
            self._reading[pair.id] = PairJob()
        try:
            await self._check_then_land(pair)
        except (TreeFailed, StoreFailed) as error:
            if await self._recover_and_rerun(pair, error, retries) == "rerun":
                return
        await self._land_again(pair, retries)

    async def _land_again(self, pair: TaskPair, retries: int) -> None:
        try:
            again = await self._integrate_again(pair)
        except (TreeFailed, StoreFailed) as error:
            if await self._recover_and_rerun(pair, error, retries) == "stopped":
                await self._land_again(pair, retries)
            return
        if again is not None:
            await self._check_and_land(again)

    async def _recover_and_rerun(
        self, pair: TaskPair, error: TreeFailed | StoreFailed, retries: int
    ) -> Literal["rerun", "stopped"]:
        try:
            rearmed = await self._recover(pair, error, retries)
        except (TreeFailed, StoreFailed) as failed:
            return await self._recover_failed(pair, failed, retries)
        if rearmed is None:
            return "stopped"
        await self._check_and_land(rearmed, retries + 1)
        return "rerun"

    async def _recover_failed(
        self, pair: TaskPair, error: TreeFailed | StoreFailed, retries: int
    ) -> Literal["rerun", "stopped"]:
        if find_pair_job_retry_delay(retries) is not None:
            return await self._recover_and_rerun(pair, error, retries + 1)
        current_span().error(word_pair_job_given_up(str(error), retries + 1), error)
        return "stopped"

    async def _integrate_again(self, pair: TaskPair) -> TaskPair | None:
        async with self._moving:
            integrating = await self._integrate_noted(pair)
            if integrating is None:
                self._reading.pop(pair.id, None)
            return integrating

    async def _integrate_noted(self, pair: TaskPair) -> TaskPair | None:
        """The ``pair`` integrating again if its landing was refused for a halt or a hold and a side
        was noted parked. Called with :attr:`moving` held."""
        if self._reading.get(pair.id) != PairJob(note="noted", hold="held"):
            return None
        self._reading[pair.id] = PairJob()
        return await self._integrate(await self._load_kept(pair))

    async def _recover(
        self, pair: TaskPair, error: TreeFailed | StoreFailed, retries: int
    ) -> TaskPair | None:
        delay = find_pair_job_retry_delay(retries)
        message = (
            word_pair_job_failed(str(error))
            if delay is not None
            else word_pair_job_given_up(str(error), retries + 1)
        )
        current_span().error(message, error)
        if await self._send_back(pair) is None:
            return None
        await self._publish(pair, Notice(message=message))
        return None if delay is None else await self._integrate_later(pair, delay)

    async def _integrate_later(self, pair: TaskPair, delay: timedelta) -> TaskPair | None:
        await self._sleep(delay)
        async with self._moving:
            return await self._integrate(await self._load_kept(pair))

    async def _check_then_land(self, pair: TaskPair) -> None:
        failed = await self._check(pair)
        if failed is not None:
            await self._fail(pair, failed)
            return
        await self._land(pair)

    async def _check(self, pair: TaskPair) -> IntegrationFailed | None:
        contract = await self._store.load_latest_contract(pair.contract_id)
        assert contract is not None
        refs = (pair.provider, pair.consumer)
        try:
            lanes = [self._find_served_lane(ref) for ref in refs]
            seats = [_find_pod_seat(ref, lane) for ref, lane in zip(refs, lanes, strict=True)]
            async with self._hold_place(pair.provider, seats), AsyncExitStack() as stack:
                sides = [
                    await stack.enter_async_context(self._enter(ref, contract)) for ref in refs
                ]
                pod = IntegrationPod(sides[0].runtime, {PAIR_LABEL: pair.id}, self._sleep)
                return await pod.run(sides, contract)
        except IntegrationRefused as refused:
            return IntegrationFailed(POD_START, refused.workspace_id, refused.reason)

    @asynccontextmanager
    async def _hold_place(
        self, provider: TaskRef, seats: Sequence[CheckSeat]
    ) -> AsyncIterator[None]:
        """Hold the pair's check place for the block: both sides' memory as one hold, then one
        check slot, through the provider's seat as its task. A wait dropped from the line raises
        :class:`IntegrationRefused` as the provider gone; a cancellation of the task propagates."""
        seat = replace(seats[0], limit=count_pod_memory(each.limit for each in seats))
        async with AsyncExitStack() as stack:
            try:
                await stack.enter_async_context(
                    seat.hold(choose_work_rank("pair_integration"), provider.task_id)
                )
            except asyncio.CancelledError:
                if cancelling():
                    raise
                gone = word_side_gone(provider.workspace_id)
                raise IntegrationRefused(provider.workspace_id, gone) from None
            yield

    def _find_served_lane(self, ref: TaskRef) -> PairLane:
        lane = self._find_lane(ref)
        if lane is None:
            raise IntegrationRefused(ref.workspace_id, word_side_gone(ref.workspace_id))
        return lane

    def _enter(self, ref: TaskRef, contract: Contract) -> AbstractAsyncContextManager[PodSide]:
        return self._find_served_lane(ref).enter_pod_side(ref.task_id, contract)

    async def _fail(self, pair: TaskPair, failed: IntegrationFailed) -> None:
        if await self._move(pair, "working") is None:
            return
        for ref in (pair.provider, pair.consumer):
            lane = self._find_parked_lane(ref)
            if lane is not None:
                await lane.queue_fix(ref.task_id, word_integration_fix(failed, ref.workspace_id))

    async def _land(self, pair: TaskPair) -> None:
        if await self._move_through(pair, ("ready", "landing")) is None:
            return
        provider, consumer = choose_landing_order(pair)
        if await self._land_side(pair, provider):
            await self._land_consumer(pair, consumer)

    async def _land_consumer(self, pair: TaskPair, consumer: TaskRef) -> None:
        lane = self._find_lane(consumer)
        rebase = "unmoved" if lane is None else await lane.rebase(consumer.task_id)
        if rebase == "conflict":
            await self._refuse_landing(pair, consumer, LANDING_CONFLICT)
            return
        if rebase == "rebased" and await self._recheck(pair) is None:
            return
        if await self._land_side(pair, consumer):
            await self._move(pair, "landed")

    async def _recheck(self, pair: TaskPair) -> TaskPair | None:
        if await self._move(pair, "integrating") is None:
            return None
        failed = await self._check(pair)
        if failed is not None:
            await self._fail(pair, failed)
            return None
        return await self._move_through(pair, ("ready", "landing"))

    async def _land_side(self, pair: TaskPair, ref: TaskRef) -> bool:
        if self._is_landed(pair, ref):
            return True
        lane = self._find_lane(ref)
        reason = word_side_gone(ref.workspace_id) if lane is None else await lane.land(ref.task_id)
        if reason is not None:
            await self._refuse_landing(pair, ref, reason)
            return False
        async with self._moving:
            self._landed[pair.id] = self._landed.get(pair.id, frozenset()) | {ref}
        return True

    async def _refuse_landing(self, pair: TaskPair, ref: TaskRef, reason: str) -> None:
        if await self._move(pair, "working") is None:
            return
        if not is_mended_by_fix(reason):
            await self._mark_held(pair)
        await self._publish(pair, Notice(message=word_landing_failed(ref.workspace_id, reason)))
        await self._queue_landing_fix(ref, reason)

    async def _mark_held(self, pair: TaskPair) -> None:
        async with self._moving:
            self._reading[pair.id] = replace(self._reading.get(pair.id, PairJob()), hold="held")

    async def _queue_landing_fix(self, ref: TaskRef, reason: str) -> None:
        lane = self._find_parked_lane(ref)
        if lane is not None and is_mended_by_fix(reason):
            await lane.queue_fix(ref.task_id, word_landing_fix(reason))

    async def _move_through(self, pair: TaskPair, states: tuple[PairState, ...]) -> TaskPair | None:
        if not states:
            return pair
        moved = await self._move(pair, states[0])
        return None if moved is None else await self._move_through(moved, states[1:])

    async def _send_back(self, pair: TaskPair) -> TaskPair | None:
        async with self._moving:
            kept = await self._load_kept(pair)
            return kept if kept.state == "working" else await self._move_kept(kept, "working")

    async def _move(self, pair: TaskPair, state: PairState) -> TaskPair | None:
        async with self._moving:
            return await self._move_kept(await self._load_kept(pair), state)

    async def _load_kept(self, pair: TaskPair) -> TaskPair:
        kept = await self._store.load_pair(pair.id)
        return pair if kept is None else kept

    async def _move_kept(self, kept: TaskPair, state: PairState) -> TaskPair | None:
        """The ``kept`` pair moved to ``state``. Called with :attr:`moving` held."""
        moved = move_pair(kept, state)
        if moved is not None:
            await self._save(moved)
        if is_pair_over(kept if moved is None else moved):
            self.forget(kept.id)
        return moved

    async def _save(self, pair: TaskPair) -> None:
        await self._store.save_pair(pair)
        await self._tell(pair)


def _find_pod_seat(ref: TaskRef, lane: PairLane) -> CheckSeat:
    seat = lane.find_pod_seat()
    if seat is None:
        raise IntegrationRefused(ref.workspace_id, word_no_pod_side(ref.workspace_id))
    return seat
