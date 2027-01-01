import asyncio
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from functools import reduce
from typing import Literal

from orbit.agent.application.failures import ReportedOnce, outcome
from orbit.agent.application.ports import CoderTree, Publish, SessionStore, StoreFailed, TreeFailed
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.fix_chains import find_root_on_board
from orbit.agent.domain.merge_holds import (
    NONE_LIFTED,
    AnyHold,
    BlockingTask,
    FindingFiling,
    FindingFix,
    FindingHold,
    FixReview,
    Hold,
    HoldDecision,
    Lifted,
    add_lift,
    decide_blocking,
    decide_failure,
    decide_filing,
    decide_fix_review,
    decide_proven_fix,
    decide_reopened_fix,
    decide_unlanded_fix,
    decide_unreviewed,
    filter_finding_holds,
    filter_set_holds,
    filter_unchecked_holds,
    find_fixed_set,
    find_hold,
    find_visibility,
    fold_holds,
    held_step,
    keep_holds,
    lift_hold,
    set_fix_prompt,
    unlifted_sets,
    view_hold,
    word_released,
    word_resumed,
)
from orbit.agent.domain.roles import Role, find_enabled_role, role_task
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.unchecked_work import is_to_run_again
from orbit.agent.domain.verification import (
    CheckSet,
    SetVisibility,
    VerificationStep,
    choose_visibility,
    withhold_output,
    word_fix_report,
)
from orbit.execution import ignore_change
from orbit.protocol import (
    CODER,
    INTERNAL,
    MergeHold,
    Notice,
    TaskState,
)

type _Read = Literal["unread", "read"]


@dataclass(frozen=True)
class HoldParts:
    tasks: Tasks
    roles: Callable[[], Mapping[str, Role]]
    tree: CoderTree
    publish: Publish
    store: SessionStore
    halt: Halting
    kick: Callable[[str], None]
    rerun: Callable[[str, str], None]


class MergeHolds:
    """A failing read of the holds kept is reported, and a failing save halts the session. Nothing
    is saved while it's halted, nor until a read of the holds kept has worked, so holds started
    without them can't replace those kept."""

    write = FailedWrite.MERGE_HOLDS

    def __init__(self, holding: Collection[CheckSet], limit: int, parts: HoldParts) -> None:
        self._sets = tuple(holding)
        self._holding = frozenset(check_set.name for check_set in holding)
        self._limit = limit
        self._parts = parts
        self._board = parts.tasks.board
        self._reads = ReportedOnce(parts.publish, INTERNAL)
        self._holds: tuple[AnyHold, ...] = ()
        self._holds_last_read: tuple[AnyHold, ...] = ()
        self._lifted_since_read: Lifted = NONE_LIFTED
        self._read: _Read = "unread"
        self._commit_passed_by_set: dict[str, str] = {}
        self._saving = asyncio.Lock()
        self._loading = asyncio.Lock()
        self.changed: Callable[[], None] = ignore_change
        self.released: Callable[[], None] = ignore_change

    @property
    def held(self) -> bool:
        return bool(self._holds)

    @property
    def is_known(self) -> bool:
        """Whether :attr:`held` misses no hold: those the store keeps were read since the last
        restore began, or every hold they could add was lifted since."""
        return self._read != "unread" or not unlifted_sets(self._holding, self._lifted_since_read)

    @property
    def holds(self) -> tuple[AnyHold, ...]:
        """The holds on, in the order they started."""
        return self._holds

    @property
    def checking(self) -> tuple[FindingHold, ...]:
        """The blocking findings' holds whose latest fix a review is still to check, in the order
        they started."""
        return tuple(hold for hold in filter_finding_holds(self._holds) if hold.batch is not None)

    @property
    def fixes(self) -> tuple[str, ...] | None:
        """The fixes the blocking findings' holds wait on, checked or not; none while the holds
        the store keeps are still to be read, since one of them may wait on any fix."""
        if self._read == "unread" and self._lifted_since_read != "every":
            return None
        return tuple(hold.task for hold in filter_finding_holds(self._holds))

    @property
    def views(self) -> tuple[MergeHold, ...]:
        return tuple(view_hold(hold) for hold in self._holds)

    async def restore(self) -> None:
        """Take on the holds kept, read afresh, keeping those started and dropping those lifted here
        since they were last read. Nothing is saved until they've been read, and :attr:`released` is
        told once they have if no hold is left."""
        store = self._parts.store
        async with self._loading:
            self._read = "unread"
            loaded = await self._reads.value(store.load_merge_holds())
            if loaded is not None:
                await self._take_on(store, loaded)

    async def _take_on(self, store: SessionStore, loaded: tuple[AnyHold, ...]) -> None:
        started = tuple(hold for hold in self._holds if hold not in self._holds_last_read)
        self._holds = fold_holds(loaded, self._holding, self._lifted_since_read, started)
        self._holds_last_read = loaded
        self._lifted_since_read = NONE_LIFTED
        self._read = "read"
        self.changed()
        if self._holds != loaded:
            await self._save(store)
        if not self._holds:
            self.released()

    async def use_sets(self, holding: Collection[CheckSet]) -> None:
        """Have the sets ``holding`` merges hold them from now on, dropping the holds of sets that
        no longer do and telling :attr:`released` if no hold is left; findings' holds stay."""
        self._sets = tuple(holding)
        self._holding = frozenset(check_set.name for check_set in holding)
        kept = keep_holds(self._holds, self._holding)
        if kept == self._holds:
            return
        await self._replace(kept)
        if not kept:
            self.released()

    async def heard(self, result: SetResult) -> None:
        name = result.check_set.name
        if result.failure is None:
            await self._lift(name, result.commit)
            return
        failure = result.failure
        ran_as = result.check_set.visibility
        output = withhold_output(ran_as, failure.reason)
        failed = Hold(name, result.commit, failure.step.name, output, visibility=ran_as)
        decision = decide_failure(self._holds, failed, self._limit, self._fixing(name))
        fixed = await self._decide(decision, name)
        if fixed is not None:
            visibility = choose_visibility(ran_as, find_visibility(self._sets, name))
            await self._queue_fix(fixed, failure.step, result.trigger, visibility)

    async def hear_unlanded_fix(self, state: TaskState) -> None:
        name = self._fixes(state)
        hold = None if name is None else find_hold(self._holds, name)
        if hold is None:
            return
        step = held_step(self._sets, hold)
        if step is None:
            self._parts.rerun(hold.name, state.origin)
            return
        decision = decide_unlanded_fix(self._holds, hold.name, self._limit, self._fixing(hold.name))
        fixed = await self._decide(decision, hold.name)
        if fixed is not None:
            visibility = choose_visibility(hold.visibility, find_visibility(self._sets, hold.name))
            await self._queue_fix(fixed, step, state.origin, visibility)

    def fix_of(self, state: TaskState) -> str | None:
        name = self._fixes(state)
        return name if name is not None and find_hold(self._holds, name) else None

    def is_fix(self, state: TaskState) -> bool:
        """Whether the task that is ``state`` is, or carries on from, the latest fix for a hold on,
        whose work lands despite the holds."""
        root = find_root_on_board(state, self._board.find).id
        fixing = any(hold.task == root for hold in filter_finding_holds(self._holds))
        return fixing or self.fix_of(state) is not None

    def filing_of(self, filed: BlockingTask) -> FindingFiling:
        return decide_filing(self._holds, filed, self._limit)

    async def hold_finding(self, filed: BlockingTask, fix: FindingFix) -> None:
        await self._settle(decide_blocking(self._holds, filed, fix, self._limit))

    async def hear_fix_review(self, review: FixReview) -> None:
        await self._settle(decide_fix_review(self._holds, review))

    async def hear_proven_fix(self, tasks: Collection[str]) -> None:
        """Lift the holds whose fix is one of ``tasks``, which ended without landing as its
        proofs already passed at the base, as a review showing the fix worked would."""
        await self._settle(decide_proven_fix(self._holds, tasks))

    def is_unchecked_fix(self, tasks: Collection[str]) -> bool:
        """Whether a blocking finding's hold no review is to check has one of ``tasks`` as its
        fix."""
        return bool(filter_unchecked_holds(self._holds, tasks))

    async def hear_reopened_fix(self, tasks: Collection[str], batch: str) -> None:
        """Have the unchecked holds whose fix is one of ``tasks``, which runs again, checked by
        the review of ``batch`` once it lands, as a new fix's are."""
        await self._settle(decide_reopened_fix(self._holds, tasks, batch))

    async def hear_unreviewed(self, unreviewed: Collection[FindingHold]) -> None:
        await self._settle(decide_unreviewed(self._holds, unreviewed))

    def fix_landed(self, name: str, trigger: str) -> None:
        self._parts.rerun(name, trigger)

    async def release(self) -> None:
        holds = self._holds
        if not holds:
            return
        names = tuple(hold.name for hold in filter_set_holds(holds))
        lenses = tuple(hold.lens for hold in filter_finding_holds(holds))
        self._lifted_since_read = "every"
        await self._replace(())
        await self._parts.publish(Notice(message=word_released(names, lenses)))
        self.released()

    async def retry(self) -> StoreFailed | None:
        """Save the holds, though the session is halted, unless those kept haven't been read;
        returns the error when the save fails."""
        async with self._saving:
            return await self._write(self._parts.store)

    async def _lift(self, name: str, commit: str) -> None:
        self._commit_passed_by_set[name] = commit
        if find_hold(self._holds, name) is None:
            self._lift_unread(name)
            return
        self._lifted_since_read = add_lift(self._lifted_since_read, name)
        await self._replace(lift_hold(self._holds, name))
        await self._parts.publish(Notice(message=word_resumed(name)))
        if not self._holds:
            self.released()

    async def _settle(self, decision: HoldDecision) -> None:
        dropped = {hold.key for hold in self._holds} - {hold.key for hold in decision.holds}
        self._lifted_since_read = reduce(add_lift, sorted(dropped), self._lifted_since_read)
        await self._replace(decision.holds)
        for note in decision.notes:
            await self._parts.publish(Notice(message=note))
        if dropped and not self._holds:
            self.released()

    def _lift_unread(self, name: str) -> None:
        if self._read == "read":
            return
        known = self.is_known
        self._lifted_since_read = add_lift(self._lifted_since_read, name)
        if not known and self.is_known and not self._holds:
            self.released()

    async def _decide(self, decision: HoldDecision, name: str) -> Hold | None:
        await self._replace(decision.holds)
        for note in decision.notes:
            await self._parts.publish(Notice(message=note))
        return find_hold(decision.holds, name) if decision.fix else None

    def _fixing(self, name: str) -> bool:
        return any(
            is_to_run_again(state) and self._fixes(state) == name for state in self._board.tasks
        )

    def _fixes(self, state: TaskState) -> str | None:
        return find_fixed_set(find_root_on_board(state, self._board.find).task.prompt)

    async def _queue_fix(
        self, hold: Hold, step: VerificationStep, trigger: str, visibility: SetVisibility
    ) -> None:
        coder = find_enabled_role(self._parts.roles(), CODER)
        if coder is None:
            return
        report = word_fix_report(visibility, step, hold.output)
        task = role_task(CODER, coder, set_fix_prompt(hold, await self._subjects(hold), report))
        await self._parts.tasks.change(lambda board: board.add_first(task, trigger))
        self._parts.kick(CODER)

    async def _subjects(self, hold: Hold) -> list[str] | None:
        passed = self._commit_passed_by_set.get(hold.name)
        if passed is None:
            return None
        try:
            return await self._parts.tree.landed_since(passed, hold.commit)
        except TreeFailed:
            return None

    async def _replace(self, holds: tuple[AnyHold, ...]) -> None:
        changed = holds != self._holds
        self._holds = holds
        self.changed()
        if changed:
            await self._save(self._parts.store)

    async def _save(self, store: SessionStore) -> None:
        async with self._saving:
            await written(self._parts.halt, self.write, lambda: self._write(store))

    async def _write(self, store: SessionStore) -> StoreFailed | None:
        if self._read == "unread":
            return None
        holds, lifted = self._holds, self._lifted_since_read
        error = await outcome(store.save_merge_holds(holds))
        if isinstance(error, StoreFailed):
            return error
        self._holds_last_read = holds
        if self._lifted_since_read == lifted:
            self._lifted_since_read = NONE_LIFTED
        return None
