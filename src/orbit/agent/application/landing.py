from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.application.ports import (
    CheckoutFailed,
    CoderTree,
    Merge,
    SetAside,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.spec_change import ComparedWork, read_spec_change
from orbit.agent.application.verifier import (
    Claim,
    StepContext,
    Verifier,
    convert_missing,
)
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.coder_tree import (
    word_conflict_set_aside,
    word_recheck_unmade,
    word_recheck_unread,
)
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.habitats import (
    DetectionView,
    LandingChange,
    list_dockerfile_candidates,
    read_configured_dockerfile,
)
from orbit.agent.domain.merge_holds import (
    Beneath,
    HeldPiece,
    find_own_start,
    find_stacked_commits,
)
from orbit.agent.domain.proofs import StoredProof
from orbit.agent.domain.spec_folder import SpecChange
from orbit.agent.domain.step_images import add_step_binds
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.verification import Killed, StepFailure
from orbit.execution.cancelling import waited_out
from orbit.protocol import MergeResult, TaskMerged
from orbit.tracing import AttributeKey, SpanEventName, current_span

MAX_REBASES = 3

PublishMerge = Callable[[TaskMerged], Awaitable[None]]


@dataclass(frozen=True)
class LandingRead:
    """The ``spec`` change a landing made, which holds the files it changed, with the Dockerfiles
    found at its ``start`` and ``head``, and the commit of its head, ``head_commit``, when the
    habitat is guarded."""

    spec: SpecChange
    start: DetectionView = field(default_factory=DetectionView)
    head: DetectionView = field(default_factory=DetectionView)
    head_commit: str | None = None

    @property
    def habitat(self) -> LandingChange:
        return LandingChange(self.spec.files, self.start, self.head)


RefuseChanges = Callable[[LandingRead], Awaitable[str | None]]
"""Why a landing that made the change given, to the habitat's inputs and to the spec folder and
its setting, is refused; none if it may merge."""


HabitatGuard = Literal["guarded", "unguarded"]


@dataclass(frozen=True)
class LandingRefusals:
    """Why a landing is refused, ``refuse``, told of the change it made: with the Dockerfiles it
    finds only when the ``habitat`` is guarded, and with the spec folder's files whenever it
    changes a path under a folder the configured ``spec_folder`` allows."""

    refuse: RefuseChanges
    spec_folder: str | None
    habitat: HabitatGuard


@dataclass(frozen=True)
class RecheckHold:
    """The ``binds`` a recheck adds to its steps, and the ``proofs`` it runs before them."""

    binds: tuple[BindMount, ...]
    proofs: tuple[StoredProof, ...]


EnterCheckBinds = Callable[[str, Beneath], AbstractAsyncContextManager[RecheckHold]]
"""What a recheck of the work in the checkout given holds while it runs, carrying the proofs of
the work beneath only while it's kept. Raises :class:`TreeFailed` when its binds can't be made,
and :class:`StoreFailed` when its proofs can't be read."""


MoveStart = Callable[[str, str], None]
"""Record the commit task ``task_id``'s own work, given its id first, starts on now that its
landing has moved the work, given second."""


@dataclass(frozen=True)
class Rechecks:
    """How a landing rechecks the work it moved: with ``verifier``, none for a role landing
    unverified, holding what ``enter_binds`` gives, after telling ``move_start`` where the
    task's own work starts now."""

    verifier: Verifier | None
    enter_binds: EnterCheckBinds
    move_start: MoveStart


@dataclass(frozen=True)
class Refusal:
    reason: str


@dataclass(frozen=True)
class RecheckUnmade:
    """What the recheck after a rebase would hold couldn't be made, so it didn't run; the work
    stays on the tree's branch."""

    reason: str


@dataclass(frozen=True)
class Landing:
    """Only a ``merged`` commit is on the base. ``stacked`` holds, for each piece of work stacked
    beneath it, in order, the last commit it landed with: none if the stack's commits, as many as
    its pieces counted, aren't found in order, as when a rebase dropped some, or it was set aside
    as refused, and the landing's last commit if its subjects aren't known."""

    commit: str | None = None
    result: MergeResult | None = None
    failure: StepFailure | Killed | Refusal | RecheckUnmade | None = None
    stacked: tuple[str | None, ...] = ()
    detail: str = ""

    @property
    def merged(self) -> str | None:
        return self.commit if self.result == "merged" else None


Stacked = tuple[str, HeldPiece]
"""A piece of work waiting in the tree: its task's id and its commits' count and subjects."""


@dataclass(frozen=True)
class _Stack:
    base: str
    pieces: tuple[HeldPiece, ...]


class Lander:
    """:attr:`merged` is set even when the landing is cancelled after the merge, and each piece of
    work that merges is published as merged, those stacked first, in order. Work whose changes
    ``refusals`` refuses doesn't merge, and is set aside. A recheck after a rebase runs the proofs
    the ``rechecks``' binds give it, told whether the work beneath was set aside, then its steps,
    with the binds it makes for it added to the image the habitat stands at. Before rechecking a
    task's work it rebased or replayed, it tells the ``rechecks`` the commit the task's own work
    starts on now."""

    def __init__(
        self,
        tree: CoderTree,
        rechecks: Rechecks,
        publish: PublishMerge,
        refusals: LandingRefusals | None,
    ) -> None:
        self._tree = tree
        self._rechecks = rechecks
        self._publish = publish
        self._refusals = refusals
        self.merged: str | None = None
        self.stacked: tuple[str | None, ...] = ()

    async def land(
        self, task_id: str, message: str, root: str, start: str, beneath: Sequence[Stacked] = ()
    ) -> Landing:
        """``start`` is the tree's head before the task, so commits the agent made itself count too.
        When what would reach the base is refused, the task's own commits are set aside if they
        refuse it, or else everything beneath them, told of as blocked, while its own lands alone.
        """
        await self._tree.commit(message)
        refusal = await self._refuse_landing(await self._tree.base_commit())
        if refusal is None:
            return await self._merge(task_id, root, start, beneath, "kept")
        if await self._refuse_landing(start) is not None:
            await self._tree.set_aside(start, await self._tree.head())
            return Landing(failure=refusal)
        return await self._land_alone(task_id, root, start, (beneath, refusal))

    async def _merge(
        self, task_id: str, root: str, start: str, beneath: Sequence[Stacked], kept_beneath: Beneath
    ) -> Landing:
        own = await self._tree.list_commits(start, await self._tree.head())
        stack = await self._stack(own, beneath)
        merge = await self._integrate(task_id, root, kept_beneath, len(own))
        if not isinstance(merge, Merge):
            return Landing(failure=merge)
        _record_merge(merge)
        return await waited_out(self._report(task_id, merge, start, (beneath, stack)))

    async def _land_alone(
        self,
        task_id: str,
        root: str,
        start: str,
        refused: tuple[Sequence[Stacked], Refusal],
    ) -> Landing:
        base = await self._tree.base_commit()
        aside = await waited_out(self._set_beneath_aside(base, start, refused))
        if aside.replay == "replayed":
            self._rechecks.move_start(task_id, base)
            failure = await self._recheck(task_id, root, "set_aside")
            if failure is not None:
                return Landing(failure=failure)
            return await self._merge(task_id, root, base, (), "set_aside")
        detail = word_conflict_set_aside(aside.ref)
        await self._publish(TaskMerged(task_id=task_id, result="conflict", detail=detail))
        return Landing(result="conflict", detail=detail)

    async def _set_beneath_aside(
        self, base: str, start: str, refused: tuple[Sequence[Stacked], Refusal]
    ) -> SetAside:
        beneath, refusal = refused
        aside = await self._tree.set_aside(base, start)
        self.stacked = tuple(None for _ in beneath)
        for each, _ in beneath:
            await self._publish(TaskMerged(task_id=each, result="blocked", detail=refusal.reason))
        return aside

    async def land_stacked(self, root: str, stacked: Sequence[Stacked]) -> Landing:
        """Nothing is committed, and nothing merges if its changes are refused, which sets all of it
        aside."""
        stack = _Stack(await self._tree.base_commit(), tuple(piece for _, piece in stacked))
        refusal = await self._refuse_landing(stack.base)
        if refusal is not None:
            await self._tree.set_aside(stack.base, await self._tree.head())
            return Landing(failure=refusal)
        merge = await self._integrate(stacked[-1][0], root, "kept", None)
        if not isinstance(merge, Merge):
            return Landing(failure=merge)
        _record_merge(merge)
        return await waited_out(self._landed(merge, stacked, stack))

    async def _refuse_landing(self, start: str) -> Refusal | None:
        refusals = self._refusals
        if refusals is None:
            return None
        head = await self._tree.head()
        changed = tuple(await self._tree.changed_files(start, head))
        spec = await read_spec_change(
            self._tree, refusals.spec_folder, start, ComparedWork(start, head), changed
        )
        change = await self._read_change(spec, (start, head), refusals)
        reason = await refusals.refuse(change)
        return None if reason is None else Refusal(reason)

    async def _read_change(
        self, spec: SpecChange, trees: tuple[str, str], refusals: LandingRefusals
    ) -> LandingRead:
        if refusals.habitat == "unguarded":
            return LandingRead(spec)
        start, head = trees
        before, after = await self._read_configs(spec, head)
        configured = (read_configured_dockerfile(before), read_configured_dockerfile(after))
        paths = list_dockerfile_candidates(configured) | frozenset(spec.files.changed)
        at_start = DetectionView(await self._tree.find_tracked(start, paths), configured[0])
        at_head = DetectionView(await self._tree.find_tracked(head, paths), configured[1])
        return LandingRead(spec, at_start, at_head, head)

    async def _read_configs(self, spec: SpecChange, head: str) -> tuple[str | None, str | None]:
        files = spec.files
        if CONFIG_PATH in files.changed:
            return files.config_before, files.config_after
        after = (await self._tree.read_blobs(head, [CONFIG_PATH])).get(CONFIG_PATH)
        return after, after

    async def _stack(self, own: Sequence[Commit], beneath: Sequence[Stacked]) -> _Stack | None:
        if not beneath:
            return None
        own_piece = HeldPiece(len(own), tuple(commit.subject for commit in own))
        pieces = (*(piece for _, piece in beneath), own_piece)
        return _Stack(await self._tree.base_commit(), pieces)

    async def _report(
        self,
        task_id: str,
        merge: Merge,
        start: str,
        beneath: tuple[Sequence[Stacked], _Stack | None],
    ) -> Landing:
        head = await self._tree.head()
        pieces, stack = beneath
        stacked = () if stack is None else await self._stacked(merge, head, stack)
        landing = Landing(
            commit=head if head != start else None, result=merge.result, stacked=stacked[:-1]
        )
        self.merged = landing.merged
        if stack is not None:
            self.stacked = landing.stacked
        await self._publish_stacked(pieces, landing.stacked)
        await self._publish(
            TaskMerged(
                task_id=task_id,
                result=merge.result,
                detail=merge.detail,
                commit=landing.commit or "",
            )
        )
        return landing

    async def _landed(self, merge: Merge, pieces: Sequence[Stacked], stack: _Stack) -> Landing:
        head = await self._tree.head()
        stacked = await self._stacked(merge, head, stack)
        landing = Landing(head, merge.result, stacked=stacked, detail=merge.detail)
        self.merged = landing.merged
        self.stacked = landing.stacked
        await self._publish_stacked(pieces, stacked)
        return landing

    async def _publish_stacked(
        self, pieces: Sequence[Stacked], commits: Sequence[str | None]
    ) -> None:
        for (task_id, _), commit in zip(pieces, commits, strict=False):
            if commit is not None:
                await self._publish(TaskMerged(task_id=task_id, result="merged", commit=commit))

    async def _stacked(self, merge: Merge, head: str, stack: _Stack) -> tuple[str | None, ...]:
        if merge.result != "merged":
            return ()
        return find_stacked_commits(await self._tree.list_commits(stack.base, head), stack.pieces)

    async def _integrate(
        self, task_id: str, root: str, beneath: Beneath, own: int | None
    ) -> Merge | StepFailure | Killed | RecheckUnmade:
        """``own`` counts the task's own commits on top, none when it has no run to tell where
        they start."""
        merge = await self._tree.integrate()
        for _ in range(MAX_REBASES):
            if merge.result != "rebased":
                return merge
            await self._move_start(task_id, own)
            failure = await self._recheck(task_id, root, beneath)
            if failure is not None:
                return failure
            merge = await self._tree.integrate()
        if merge.result == "rebased":
            return Merge(
                "rebased", f"The base branch kept moving; the work is on {self._tree.branch}."
            )
        return merge

    async def _move_start(self, task_id: str, own: int | None) -> None:
        if own is None or self._rechecks.verifier is None:
            return
        base = await self._tree.find_work_base()
        commits = await self._tree.list_commits(base, await self._tree.head())
        self._rechecks.move_start(task_id, find_own_start(commits, base, own))

    async def _recheck(
        self, task_id: str, root: str, beneath: Beneath
    ) -> StepFailure | Killed | RecheckUnmade | None:
        verifier = self._rechecks.verifier
        if verifier is None:
            return None
        async with AsyncExitStack() as held:
            try:
                hold = await held.enter_async_context(self._rechecks.enter_binds(root, beneath))
            except (TreeFailed, StoreFailed) as exc:
                return _fail_unmade(word_recheck_unmade(str(exc), self._tree.branch), exc)
            try:
                work_checks = await verifier.read_work_checks(root)
            except CheckoutFailed as exc:
                return _fail_unmade(word_recheck_unread(str(exc), self._tree.branch), exc)
            image = await verifier.images.choose_work_image(root)
            claim = Claim(
                StepContext(image=add_step_binds(image, hold.binds)),
                proofs=hold.proofs,
                work_checks=work_checks,
            )
            return convert_missing(await verifier.check(task_id, NotTaken(), root, claim))


def _fail_unmade(reason: str, failure: Exception) -> RecheckUnmade:
    current_span().error(reason, failure)
    return RecheckUnmade(reason)


def _record_merge(merge: Merge) -> None:
    span = current_span()
    span.set_attributes({AttributeKey.MERGE_RESULT: merge.result})
    if merge.result == "conflict":
        span.event(SpanEventName.MERGE_CONFLICT)
