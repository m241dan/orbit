"""Paired tasks' landings: each side's verified work parks in its workspace's work lane, holding
only that task; once both sides' work is parked, the pair is ``integrating`` and its integration
check runs in a pod of both sides' containers. A failure gives each side still parked a fix,
worded for it, and the pair works on; a pass makes it ``ready``, then ``landing``: the provider
lands first, then the consumer, its integration check run again first if its work had to move
onto a base that moved, and the pair is ``landed``. A side that doesn't land sends the pair back
to working, with the reason told to both sides, and gives that side a fix if it needs one to
land, as after a conflict or a failed recheck; a halt or a hold on merges needs none, as its
lane tells the pair again that its work is parked once they lift, and a pair told so while its
check and landing still run checks and lands again once that refusal sends it back to working.
A side that landed stays landed. A check or landing that fails, as when git or the store does,
sends the pair back to working too, the failure told to both sides, and its check runs again
after a backoff once both its sides' work is still parked, a few times at most, a failure of
the retry's own steps counting as one more failed try; and a pair a
restart left integrating, ready or landing works again, its check run again once both its sides'
work is parked or landed. A pair escalated while its check runs, as a contract revision can
escalate one integrating, is moved no further: nothing lands, no fix is given and its check
doesn't run again."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
from typing import Literal, Protocol

from orbit.agent.application.integration_pod import IntegrationPod, PodSide
from orbit.agent.application.ports import PairStore, StoreFailed, TreeFailed
from orbit.agent.domain.containers import PAIR_LABEL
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
    word_pair_job_failed,
    word_pair_job_given_up,
    word_side_gone,
)
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef, choose_landing_order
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
    """The side in the workspace ``workspace_id`` can't take its place in its pair's
    integration pod, for ``reason``."""

    def __init__(self, workspace_id: str, reason: str) -> None:
        super().__init__(reason)
        self.workspace_id = workspace_id
        self.reason = reason


class PairLane(Protocol):
    """A workspace's work lane as a side of its pairs sees it: where each paired task's verified
    work parks until its pair's integration check passes, by the task's id."""

    def is_parked(self, task_id: str) -> bool:
        """Whether task ``task_id``'s work is parked."""
        ...

    def enter_pod_side(
        self, task_id: str, contract: Contract
    ) -> AbstractAsyncContextManager[PodSide]:
        """Task ``task_id``'s place in its pair's integration pod, bound by ``contract``, for
        the block: a check slot and its container's memory held, its parked work checked out,
        or the base it landed on once it has.

        Raises :class:`IntegrationRefused` when it can't have one."""
        ...

    async def rebase(self, task_id: str) -> Rebase:
        """Move task ``task_id``'s parked work onto the base if the base moved since it parked,
        as :meth:`WorkLane.rebase_parked` does."""
        ...

    async def land(self, task_id: str) -> str | None:
        """Land task ``task_id``'s parked work; returns why it didn't, none once it did."""
        ...

    async def queue_fix(self, task_id: str, prompt: str) -> None:
        """Queue a fix of task ``task_id``'s parked work as ``prompt`` asks, and run its lane if
        it starts by itself."""
        ...


FindLane = Callable[[TaskRef], PairLane | None]
"""The lane of the workspace a pair's side is in, served with its session open; none if it
isn't."""


type MakeLandings = Callable[
    [
        PairStore,
        FindLane,
        Callable[[TaskPair], Awaitable[None]],
        Callable[[TaskPair, Event], Awaitable[None]],
        LandingParts,
    ],
    PairLandings,
]
"""The landings built of :class:`PairLandings`' constructor arguments."""


def build_landings(
    store: PairStore,
    find_lane: FindLane,
    tell: Callable[[TaskPair], Awaitable[None]],
    publish: Callable[[TaskPair, Event], Awaitable[None]],
    parts: LandingParts,
) -> PairLandings:
    """The landings of the pairs kept in ``store``, as :class:`PairLandings` builds them."""
    return PairLandings(store, find_lane, tell, publish, parts)


@dataclass(frozen=True)
class LandingParts:
    """What pairs' checks and landings wait and trace with: the ``sleep`` a pod's services and
    a retry's backoff wait with, and the ``telemetry`` recording each check and landing; and
    ``make_landings``, how a pairs' facade builds its landings, which a test replaces to see
    them."""

    sleep: Sleep = sleep_for
    telemetry: Telemetry = field(default_factory=NoTelemetry)
    make_landings: MakeLandings = build_landings


DEFAULT_LANDING_PARTS = LandingParts()
"""Landings waiting for real and tracing nothing."""


type Note = Literal["unnoted", "noted"]
"""Whether a side of a pair was noted parked while its check and landing read notes."""

type Hold = Literal["unheld", "held"]
"""Whether a pair's landing was refused for a halt or a hold on merges, which its lane tells
the pair again that its work is parked once they lift, rather than for a reason a fix mends."""


@dataclass(frozen=True)
class PairJob:
    """A pair's check and landing while it reads notes: its ``note``, whether a side was noted
    parked since the check last started, and its ``hold``, whether its landing was refused for
    a halt or a hold since then."""

    note: Note = "unnoted"
    hold: Hold = "unheld"


def _ignore_end(pair_id: str, ended: None) -> None:
    """Hear nothing of a pair's check and landing ending: each tells its own ends."""


class PairLandings:
    """The landings of the pairs kept in ``store``, their sides' lanes found by ``find_lane``,
    each change of a pair told to both its sides by ``tell`` and each notice by ``publish``,
    a pod's services waited on and traced with ``parts``. Each pair's check and landing runs in
    the background, one at a time per pair, in an ``orbit.pair.integration`` span of its own
    that starts its own trace; the sides that landed are remembered while this runs, so a pair
    sent back to working after its provider landed doesn't land it again, and forgotten once
    the pair is landed, given up or escalated; as a restart forgets them, a pair reopened
    (:meth:`reopen`) takes a side whose lane is served with no work parked for it as landed
    while the other side's work is parked."""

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
        self._jobs: KeyedJobs[str, None] = KeyedJobs(_ignore_end)
        self._moving = asyncio.Lock()
        self._landed: dict[str, frozenset[TaskRef]] = {}
        self._reading: dict[str, PairJob] = {}

    @property
    def moving(self) -> asyncio.Lock:
        """The lock held while a pair is loaded here and saved changed, for whatever else does
        so to hold too, so neither loses the other's change."""
        return self._moving

    def forget(self, pair_id: str) -> None:
        """Forget which sides of the pair ``pair_id`` landed and what its check and landing
        read, as it's over. Called with :attr:`moving` held."""
        self._landed.pop(pair_id, None)
        self._reading.pop(pair_id, None)

    async def note_parked(self, task: TaskRef) -> None:
        """Start the integration check of the pair ``task`` is a side of, the pair integrating,
        once both its sides' work is parked, or landed; nothing otherwise."""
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
        """Start ``pair``'s check and landing, reading notes from now on. Called with
        :attr:`moving` held."""
        work = partial(self._run_job, pair)
        with no_span():
            if not self._jobs.start(pair.id, work):
                self._jobs.cancel(pair.id)
                self._jobs.start(pair.id, work)
        self._reading[pair.id] = PairJob()

    async def _integrate(self, pair: TaskPair) -> TaskPair | None:
        """``pair`` integrating, kept and told to both sides, once both its sides' work is
        parked, or landed; none, and nothing kept, otherwise, its landed sides forgotten if
        it's over. Called with :attr:`moving` held."""
        if is_pair_over(pair):
            self.forget(pair.id)
        integrating = start_integrating(pair, self._find_parked_or_landed(pair))
        if integrating is not None:
            await self._save(integrating)
        return integrating

    async def reopen(self, pairs: Iterable[TaskPair]) -> None:
        """Have each of ``pairs`` that a restart left integrating, ready or landing work again,
        as :meth:`_reopen` does; those whose check and landing run here now are left alone."""
        for pair in pairs:
            reopened = reopen_pair(pair)
            if reopened is not None and not self._jobs.is_running(pair.id):
                await self._reopen(reopened)

    async def _reopen(self, pair: TaskPair) -> None:
        """Keep ``pair`` working again and start its check once both its sides' work is parked
        or landed, as :meth:`note_parked` does. As both sides' work was parked or landed before
        the restart, a side served with no work parked while the other's is parked is taken as
        landed."""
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
        """The lane of ``ref``, if it's served with work parked for ``ref``; none otherwise."""
        lane = self._find_lane(ref)
        return lane if lane is not None and lane.is_parked(ref.task_id) else None

    def _is_parked_in_lane(self, ref: TaskRef) -> bool:
        """Whether ``ref``'s lane is served with work parked for it."""
        return self._find_parked_lane(ref) is not None

    def _is_served_unparked(self, ref: TaskRef) -> bool:
        """Whether ``ref``'s lane is served with no work parked for it, as once it landed."""
        lane = self._find_lane(ref)
        return lane is not None and not lane.is_parked(ref.task_id)

    async def close(self) -> None:
        """Stop every pair's check and landing, and wait for them to end."""
        await self._jobs.close()

    def _find_parked_or_landed(self, pair: TaskPair) -> tuple[bool, bool]:
        """Whether each of ``pair``'s sides, provider first, has its work parked or landed."""
        return (
            self._is_parked_or_landed(pair, pair.provider),
            self._is_parked_or_landed(pair, pair.consumer),
        )

    def _is_parked_or_landed(self, pair: TaskPair, ref: TaskRef) -> bool:
        """Whether ``pair``'s side ``ref`` is remembered as landed, or its lane is served with
        work parked for it."""
        return self._is_landed(pair, ref) or self._is_parked_in_lane(ref)

    def _is_landed(self, pair: TaskPair, ref: TaskRef) -> bool:
        """Whether ``pair``'s side ``ref`` is remembered as landed."""
        return ref in self._landed.get(pair.id, frozenset())

    async def _run_job(self, pair: TaskPair) -> None:
        """Check and land ``pair``, as :meth:`_check_and_land` does, in an
        ``orbit.pair.integration`` span carrying its id, started from no span so it starts its
        own trace."""
        span = self._telemetry.start(SpanName.PAIR_INTEGRATION, {AttributeKey.PAIR_ID: pair.id})
        try:
            with span_block(span):
                await self._check_and_land(pair)
        finally:
            self._reading.pop(pair.id, None)

    async def _check_and_land(self, pair: TaskPair, retries: int = 0) -> None:
        """Run ``pair``'s integration check, then land its sides, or give them fixes if it
        failed, as :meth:`_check_then_land` does; a failure of git or the store on the way is
        recorded on the job's span and sends the pair back to working, as :meth:`_recover` does,
        and the check runs again, as :meth:`_integrate_later` says, having run again
        ``retries`` times since the pair last integrated from a park. A landing refused for a
        halt or a hold while a side was noted parked meanwhile, as its lane does once they
        lift, checks and lands again, as :meth:`_land_again` says."""
        async with self._moving:
            self._reading[pair.id] = PairJob()
        try:
            await self._check_then_land(pair)
        except (TreeFailed, StoreFailed) as error:
            if await self._recover_and_rerun(pair, error, retries) == "rerun":
                return
        await self._land_again(pair, retries)

    async def _land_again(self, pair: TaskPair, retries: int) -> None:
        """Check and land ``pair`` again once :meth:`_integrate_again` has it integrating; the
        job reads no more notes otherwise. A failure of git or the store on the way is handled
        as in :meth:`_check_and_land`, having run again ``retries`` times."""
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
        """Recover ``pair`` from ``error``, as :meth:`_recover` does, having run again
        ``retries`` times, and check and land it again once that has it integrating: whether it
        ran again. A failure of git or the store while it recovers counts as one more failed
        try, as :meth:`_recover_failed` says."""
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
        """Recover ``pair`` from ``error``, which failed its recovery after it had run again
        ``retries`` times, as one more failed try, as :meth:`_recover_and_rerun` does; once its
        tries were spent already, ``error`` is only recorded on the job's span, as the notice
        saying it won't run again may not have gone out, and it doesn't run again."""
        if find_pair_job_retry_delay(retries) is not None:
            return await self._recover_and_rerun(pair, error, retries + 1)
        current_span().error(word_pair_job_given_up(str(error), retries + 1), error)
        return "stopped"

    async def _integrate_again(self, pair: TaskPair) -> TaskPair | None:
        """``pair``, as it's kept now, integrating again, as :meth:`_integrate` does, if its
        landing was refused for a halt or a hold and a side was noted parked while its job ran,
        which a lane does once those lift, however late in the job, both notes taken; none
        otherwise, the job reading no more notes from then on, so a later note integrates the
        pair and starts its job itself."""
        async with self._moving:
            integrating = await self._integrate_noted(pair)
            if integrating is None:
                self._reading.pop(pair.id, None)
            return integrating

    async def _integrate_noted(self, pair: TaskPair) -> TaskPair | None:
        """``pair`` integrating again, as :meth:`_integrate_again` says, its notes taken; none
        if it wasn't refused for a halt or a hold and noted parked. Called with :attr:`moving`
        held."""
        if self._reading.get(pair.id) != PairJob(note="noted", hold="held"):
            return None
        self._reading[pair.id] = PairJob()
        return await self._integrate(await self._load_kept(pair))

    async def _recover(
        self, pair: TaskPair, error: TreeFailed | StoreFailed, retries: int
    ) -> TaskPair | None:
        """``pair`` integrating again, as :meth:`_integrate_later` says, after its check or
        landing failed with ``error``, having run again ``retries`` times: ``error`` is recorded
        on the job's span, and the pair sent back to working, or left there if it's working
        already, and told so, the last notice saying it won't run again by itself. None, and the
        pair moved no further, if it may no longer move to working, as once it's escalated, or
        it won't run again."""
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
        """``pair``, as it's kept after ``delay``, integrating again, as :meth:`_integrate`
        does, once both its sides' work is still parked, or landed; none otherwise."""
        await self._sleep(delay)
        async with self._moving:
            return await self._integrate(await self._load_kept(pair))

    async def _check_then_land(self, pair: TaskPair) -> None:
        """Run ``pair``'s integration check, then land its sides, or give them fixes if it
        failed."""
        failed = await self._check(pair)
        if failed is not None:
            await self._fail(pair, failed)
            return
        await self._land(pair)

    async def _check(self, pair: TaskPair) -> IntegrationFailed | None:
        """Where ``pair``'s integration check failed, its contract at its latest version; none if
        it passed."""
        contract = await self._store.load_latest_contract(pair.contract_id)
        assert contract is not None
        refs = (pair.provider, pair.consumer)
        try:
            async with AsyncExitStack() as stack:
                sides = [
                    await stack.enter_async_context(self._enter(ref, contract)) for ref in refs
                ]
                pod = IntegrationPod(sides[0].runtime, {PAIR_LABEL: pair.id}, self._sleep)
                return await pod.run(sides, contract)
        except IntegrationRefused as refused:
            return IntegrationFailed(POD_START, refused.workspace_id, refused.reason)

    def _enter(self, ref: TaskRef, contract: Contract) -> AbstractAsyncContextManager[PodSide]:
        """``ref``'s place in its pair's pod, bound by ``contract``. Raises
        :class:`IntegrationRefused` when its workspace isn't served or it can't have one."""
        lane = self._find_lane(ref)
        if lane is None:
            raise IntegrationRefused(ref.workspace_id, word_side_gone(ref.workspace_id))
        return lane.enter_pod_side(ref.task_id, contract)

    async def _fail(self, pair: TaskPair, failed: IntegrationFailed) -> None:
        """Send ``pair`` back to working after its check ``failed``, and give each side still
        parked a fix, worded for it; nothing if the pair may no longer move there, as once it's
        escalated meanwhile."""
        if await self._move(pair, "working") is None:
            return
        for ref in (pair.provider, pair.consumer):
            lane = self._find_parked_lane(ref)
            if lane is not None:
                await lane.queue_fix(ref.task_id, word_integration_fix(failed, ref.workspace_id))

    async def _land(self, pair: TaskPair) -> None:
        """Land ``pair``, which passed its check, provider first, then the consumer, as
        :meth:`_land_consumer` does; the pair works on if the provider doesn't land, and
        neither lands if the pair may no longer move to landing, as once it's escalated
        meanwhile."""
        if await self._move_through(pair, ("ready", "landing")) is None:
            return
        provider, consumer = choose_landing_order(pair)
        if await self._land_side(pair, provider):
            await self._land_consumer(pair, consumer)

    async def _land_consumer(self, pair: TaskPair, consumer: TaskRef) -> None:
        """Land ``pair``'s ``consumer``, once the provider landed, its check run again first if
        its work moved onto a base that moved; the pair is landed once it has. It doesn't land
        if the pair may no longer move back to landing after that check."""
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
        """``pair`` landing again after its integration check ran again and passed; none if it
        failed, as :meth:`_fail` handles, or the pair may no longer move on."""
        if await self._move(pair, "integrating") is None:
            return None
        failed = await self._check(pair)
        if failed is not None:
            await self._fail(pair, failed)
            return None
        return await self._move_through(pair, ("ready", "landing"))

    async def _land_side(self, pair: TaskPair, ref: TaskRef) -> bool:
        """Land ``pair``'s side ``ref``, unless it landed already; returns whether it has. One
        that doesn't sends the pair back to working, saying why."""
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
        """Send ``pair`` back to working as its side ``ref`` didn't land for ``reason``, which
        both sides are told, and give ``ref`` a fix, as :meth:`_queue_landing_fix` does;
        nothing if the pair may no longer move there."""
        if await self._move(pair, "working") is None:
            return
        if not is_mended_by_fix(reason):
            await self._mark_held(pair)
        await self._publish(pair, Notice(message=word_landing_failed(ref.workspace_id, reason)))
        await self._queue_landing_fix(ref, reason)

    async def _mark_held(self, pair: TaskPair) -> None:
        """Remember that ``pair``'s landing was refused for a halt or a hold, while its check
        and landing still read notes."""
        async with self._moving:
            self._reading[pair.id] = replace(self._reading.get(pair.id, PairJob()), hold="held")

    async def _queue_landing_fix(self, ref: TaskRef, reason: str) -> None:
        """Give the side ``ref`` a fix worded with ``reason``, if its work is still parked and
        the reason needs one, as a conflict or a failed recheck does, so it parks again; a
        halt or a hold on merges needs none, as its lane tells the pair it's parked again once
        they lift."""
        lane = self._find_parked_lane(ref)
        if lane is not None and is_mended_by_fix(reason):
            await lane.queue_fix(ref.task_id, word_landing_fix(reason))

    async def _move_through(self, pair: TaskPair, states: tuple[PairState, ...]) -> TaskPair | None:
        """``pair`` moved through each of ``states`` in turn, as :meth:`_move` does; none once a
        move is refused, the rest not made."""
        if not states:
            return pair
        moved = await self._move(pair, states[0])
        return None if moved is None else await self._move_through(moved, states[1:])

    async def _send_back(self, pair: TaskPair) -> TaskPair | None:
        """``pair``, as it's kept now, working, as it is already if a step failed after it moved
        there or before it moved on, or moved there as :meth:`_move` does; none if it may not
        move there."""
        async with self._moving:
            kept = await self._load_kept(pair)
            return kept if kept.state == "working" else await self._move_kept(kept, "working")

    async def _move(self, pair: TaskPair, state: PairState) -> TaskPair | None:
        """``pair``, as it's kept now, moved to ``state``, kept and told to both sides; none,
        and nothing kept, if its check and landing may not move it there, as :func:`move_pair`
        says, as once it's escalated meanwhile."""
        async with self._moving:
            return await self._move_kept(await self._load_kept(pair), state)

    async def _load_kept(self, pair: TaskPair) -> TaskPair:
        """``pair`` as it's kept now, or as it is if it isn't kept."""
        kept = await self._store.load_pair(pair.id)
        return pair if kept is None else kept

    async def _move_kept(self, kept: TaskPair, state: PairState) -> TaskPair | None:
        """``kept`` moved to ``state``, kept and told to both sides, as :meth:`_move` does, its
        landed sides forgotten once it's over, moved there or refused for being there already.
        Called with :attr:`moving` held."""
        moved = move_pair(kept, state)
        if moved is not None:
            await self._save(moved)
        if is_pair_over(kept if moved is None else moved):
            self.forget(kept.id)
        return moved

    async def _save(self, pair: TaskPair) -> None:
        """Keep ``pair`` and tell both its sides."""
        await self._store.save_pair(pair)
        await self._tell(pair)
