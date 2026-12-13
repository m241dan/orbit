"""Landing a task's verified work: committing it in the coder's tree and merging it, with any
work stacked beneath it there, which waited for merges to resume."""

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import CoderTree, Merge, SetAside
from orbit.agent.application.verifier import Failure, Verifier, convert_missing
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.coder_tree import word_conflict_set_aside
from orbit.agent.domain.habitats import (
    DetectionView,
    LandingChange,
    read_configured_dockerfile,
)
from orbit.agent.domain.merge_holds import stacked_commits
from orbit.agent.domain.verification import Killed
from orbit.execution.cancelling import waited_out
from orbit.protocol import MergeResult, TaskMerged
from orbit.tracing import AttributeKey, SpanEventName, current_span

# Times the work is rebased onto a base that keeps moving before orbit stops trying.
MAX_REBASES = 3

PublishMerge = Callable[[TaskMerged], Awaitable[None]]
"""Publishes what came of merging a task's work."""

RefuseChanges = Callable[[LandingChange], str | None]
"""Why a landing that made the change given is refused; none if it may merge."""


@dataclass(frozen=True)
class Refusal:
    """Why a landing was refused before it merged, ``reason``: the work that made the change is
    set aside, off the tree's branch, so no later landing carries it to the base."""

    reason: str


@dataclass(frozen=True)
class Landing:
    """What landing a task's work came to: the commit it made, if any, and the ``result`` of
    merging it, or why the work didn't merge: a step's failure, or the step the system killed
    every time it ran, as the work was verified again after being rebased onto a moved base, or
    the landing's refusal, as its changes may not merge.
    Only a ``merged`` commit is on the base. ``detail`` says why the work didn't merge, as the
    tree told. ``stacked`` is, for each piece of work stacked beneath it, in order, the last
    commit it landed with, if it merged, as its commits' subjects find it after any rebase: none
    if the rebase dropped all its commits, left empty, or it was set aside as refused, and the
    last commit of the landing if its subjects aren't known."""

    commit: str | None = None
    result: MergeResult | None = None
    failure: Failure | Killed | Refusal | None = None
    stacked: tuple[str | None, ...] = ()
    detail: str = ""

    @property
    def merged(self) -> str | None:
        """The commit the work landed on the base, if it merged."""
        return self.commit if self.result == "merged" else None


Stacked = tuple[str, tuple[str, ...]]
"""A piece of work waiting in the tree: the id of the task whose it is, and the subjects of the
commits it made, oldest first; none if they aren't known."""


@dataclass(frozen=True)
class _Stack:
    """The work in the tree ahead of the base's ``base`` commit: the subjects of the commits
    each piece of it made, as :data:`Stacked` gives them, in order, oldest first, the last of
    them the landing task's own if it lands with them."""

    base: str
    pieces: tuple[tuple[str, ...], ...]


class Lander:
    """Commits and merges tasks' work from ``tree``, verifying it again after a rebase; the
    merge's result is recorded on the current span. :attr:`merged` is the commit the work
    landed on the base, if it merged, even when the landing was cancelled after the merge, and
    :attr:`stacked` the commits that landed with it, as :attr:`Landing.stacked` says. Each
    piece of work that merges is published as merged, those stacked first, in order. With
    ``refuse``, work whose changes it refuses doesn't merge, and is set aside."""

    def __init__(
        self,
        tree: CoderTree,
        verifier: Verifier | None,
        publish: PublishMerge,
        refuse: RefuseChanges | None = None,
    ) -> None:
        self._tree = tree
        self._verifier = verifier
        self._publish = publish
        self._refuse = refuse
        self.merged: str | None = None
        self.stacked: tuple[str | None, ...] = ()

    async def land(
        self, task_id: str, message: str, root: str, start: str, beneath: Sequence[Stacked] = ()
    ) -> Landing:
        """Commit task ``task_id``'s work with ``message`` and merge it; ``start`` is the tree's
        head before the task, so commits the agent made itself count too. The work stacked
        ``beneath`` it, in order, merges with it. When what would reach the base is refused,
        the commits that made the change are set aside: the task's own, which refuses it, or
        else everything beneath them, which is told of as blocked while its own lands alone."""
        await self._tree.commit(message)
        refusal = await self._find_refusal(await self._tree.base_commit())
        if refusal is None:
            return await self._merge(task_id, root, start, beneath)
        if await self._find_refusal(start) is not None:
            await self._tree.set_aside(start, await self._tree.head())
            return Landing(failure=refusal)
        return await self._land_alone(task_id, root, start, (beneath, refusal))

    async def _merge(
        self, task_id: str, root: str, start: str, beneath: Sequence[Stacked]
    ) -> Landing:
        """Merge task ``task_id``'s work, committed since ``start``, with the work stacked
        ``beneath`` it, as :meth:`land` does once nothing refuses it."""
        stack = await self._stack(start, beneath)
        merge = await self._integrate(task_id, root)
        if not isinstance(merge, Merge):
            return Landing(failure=merge)
        _record_merge(merge)
        # Waited out: work that merged is on the base, so it's always noted and told of.
        return await waited_out(self._report(task_id, merge, start, (beneath, stack)))

    async def _land_alone(
        self,
        task_id: str,
        root: str,
        start: str,
        refused: tuple[Sequence[Stacked], Refusal],
    ) -> Landing:
        """Set aside the commits beneath task ``task_id``'s own, since ``start``, as the change
        refused is theirs, telling the work stacked there as blocked for the refusal, and merge
        its own alone, replayed onto the base, once it's verified again there, as it was only
        verified on top of them; a conflict without them sets its own aside too, told of as
        one."""
        base = await self._tree.base_commit()
        # Waited out: work taken off the tree is always told of.
        aside = await waited_out(self._set_beneath_aside(base, start, refused))
        if aside.replay == "replayed":
            failure = await self._recheck(task_id, root)
            if failure is not None:
                return Landing(failure=failure)
            return await self._merge(task_id, root, base, ())
        detail = word_conflict_set_aside(aside.ref)
        await self._publish(TaskMerged(task_id=task_id, result="conflict", detail=detail))
        return Landing(result="conflict", detail=detail)

    async def _set_beneath_aside(
        self, base: str, start: str, refused: tuple[Sequence[Stacked], Refusal]
    ) -> SetAside:
        """What setting aside the commits after ``base`` up to ``start`` came to, the work
        stacked there, of ``refused``, noted as :attr:`stacked` with nothing landed and published
        as blocked for its refusal."""
        beneath, refusal = refused
        aside = await self._tree.set_aside(base, start)
        self.stacked = tuple(None for _ in beneath)
        for each, _ in beneath:
            await self._publish(TaskMerged(task_id=each, result="blocked", detail=refusal.reason))
        return aside

    async def land_stacked(self, root: str, stacked: Sequence[Stacked]) -> Landing:
        """Merge the work ``stacked`` in the tree, in order, rechecking it after a rebase as
        the last piece's task's, at ``root``; nothing is committed, and nothing merges if its
        changes are refused, which sets all of it aside. Its result is published for the pieces
        that merge."""
        stack = _Stack(await self._tree.base_commit(), tuple(subjects for _, subjects in stacked))
        refusal = await self._find_refusal(stack.base)
        if refusal is not None:
            await self._tree.set_aside(stack.base, await self._tree.head())
            return Landing(failure=refusal)
        merge = await self._integrate(stacked[-1][0], root)
        if not isinstance(merge, Merge):
            return Landing(failure=merge)
        _record_merge(merge)
        return await waited_out(self._landed(merge, stacked, stack))

    async def _find_refusal(self, start: str) -> Refusal | None:
        """Why the work in the tree since ``start`` is refused, if ``refuse`` refuses the
        change it made; none if it may merge, or nothing refuses."""
        if self._refuse is None:
            return None
        head = await self._tree.head()
        changed = tuple(await self._tree.changed_files(start, head))
        reason = self._refuse(await self._read_change(changed, start, head))
        return None if reason is None else Refusal(reason)

    async def _read_change(self, changed: tuple[str, ...], start: str, head: str) -> LandingChange:
        """The change made by the commits after ``start`` up to ``head``, which changed the
        files ``changed``, with the project's config as each has it, if they changed it, and
        what detection sees at each."""
        at_head, after = await self._read_view(head)
        if CONFIG_PATH not in changed:
            start_files = frozenset(await self._tree.tracked_files(start))
            at_start = DetectionView(start_files, at_head.configured)
            return LandingChange(changed, start=at_start, head=at_head)
        at_start, before = await self._read_view(start)
        return LandingChange(changed, before, after, at_start, at_head)

    async def _read_view(self, commit: str) -> tuple[DetectionView, str | None]:
        """What detection sees at ``commit``, and the project's config as it has it; none if
        it tracks none."""
        files = frozenset(await self._tree.tracked_files(commit))
        config = await self._read_config(commit, files)
        return DetectionView(files, read_configured_dockerfile(config)), config

    async def _read_config(self, commit: str, tracked: Collection[str]) -> str | None:
        """The project's config as ``commit``, tracking the files ``tracked``, has it; none if
        it tracks none."""
        if CONFIG_PATH not in tracked:
            return None
        return (await self._tree.read_files(commit, [CONFIG_PATH]))[CONFIG_PATH]

    async def _stack(self, start: str, beneath: Sequence[Stacked]) -> _Stack | None:
        """The work stacked in the tree, with the commits since ``start`` its own on top of the
        work ``beneath``; none if nothing's beneath it."""
        if not beneath:
            return None
        own = await self._tree.list_commits(start, await self._tree.head())
        pieces = (*(subjects for _, subjects in beneath), tuple(c.subject for c in own))
        return _Stack(await self._tree.base_commit(), pieces)

    async def _report(
        self,
        task_id: str,
        merge: Merge,
        start: str,
        beneath: tuple[Sequence[Stacked], _Stack | None],
    ) -> Landing:
        """What task ``task_id``'s ``merge`` landed, from the tree's head before the task,
        ``start``, with the work stacked ``beneath`` it, if any, noted and published."""
        # Read after any rebase, which rewrites the commits.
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
        """What ``merge`` landed of the work ``pieces``, stacked as ``stack`` says, noted as
        :attr:`merged` and :attr:`stacked` and published."""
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
        """Publish each of the work ``pieces`` that landed as merged, with its last commit, of
        ``commits``, in order; none if none merged."""
        for (task_id, _), commit in zip(pieces, commits, strict=False):
            if commit is not None:
                await self._publish(TaskMerged(task_id=task_id, result="merged", commit=commit))

    async def _stacked(self, merge: Merge, head: str, stack: _Stack) -> tuple[str | None, ...]:
        """The last commit each piece of ``stack``'s work landed with, up to ``head``, if
        ``merge`` merged it; none otherwise."""
        if merge.result != "merged":
            return ()
        return stacked_commits(await self._tree.list_commits(stack.base, head), stack.pieces)

    async def _integrate(self, task_id: str, root: str) -> Merge | Failure | Killed:
        """Merge the tree's work, rechecking it after each of at most MAX_REBASES rebases;
        the first recheck that fails is returned instead."""
        merge = await self._tree.integrate()
        for _ in range(MAX_REBASES):
            if merge.result != "rebased":
                return merge
            failure = await self._recheck(task_id, root)
            if failure is not None:
                return failure
            merge = await self._tree.integrate()
        if merge.result == "rebased":
            return Merge(
                "rebased", f"The base branch kept moving; the work is on {self._tree.branch}."
            )
        return merge

    async def _recheck(self, task_id: str, root: str) -> Failure | Killed | None:
        if self._verifier is None:
            return None
        return convert_missing(await self._verifier.check(task_id, None, root))


def _record_merge(merge: Merge) -> None:
    """Record what came of ``merge`` on the current span, and a conflict as an event."""
    span = current_span()
    span.set_attributes({AttributeKey.MERGE_RESULT: merge.result})
    if merge.result == "conflict":
        span.event(SpanEventName.MERGE_CONFLICT)
