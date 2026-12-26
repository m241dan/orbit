from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass, replace
from typing import Literal

from orbit.agent.application.ports import CoderTree, Merge, SetAside, StoreFailed, TreeFailed
from orbit.agent.application.verifier import (
    NO_CONTEXT,
    Claim,
    Failure,
    StepContext,
    Verifier,
    convert_missing,
)
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.coder_tree import word_conflict_set_aside, word_recheck_unmade
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.habitats import (
    DetectionView,
    LandingChange,
    list_dockerfile_candidates,
    read_configured_dockerfile,
)
from orbit.agent.domain.merge_holds import Beneath, stacked_commits
from orbit.agent.domain.proofs import StoredProof, find_spec_candidates
from orbit.agent.domain.spec_folder import find_spec_changes
from orbit.agent.domain.step_images import add_step_binds
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.verification import Killed
from orbit.execution.cancelling import waited_out
from orbit.protocol import MergeResult, TaskMerged
from orbit.tracing import AttributeKey, SpanEventName, current_span

MAX_REBASES = 3

PublishMerge = Callable[[TaskMerged], Awaitable[None]]

RefuseChanges = Callable[[LandingChange], Awaitable[str | None]]
"""Why a landing that made the change given is refused; none if it may merge."""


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
    beneath it, in order, the last commit it landed with: none if a rebase dropped its commits or it
    was set aside as refused, and the landing's last commit if its subjects aren't known."""

    commit: str | None = None
    result: MergeResult | None = None
    failure: Failure | Killed | Refusal | RecheckUnmade | None = None
    stacked: tuple[str | None, ...] = ()
    detail: str = ""

    @property
    def merged(self) -> str | None:
        return self.commit if self.result == "merged" else None


Stacked = tuple[str, tuple[str, ...]]
"""A piece of work waiting in the tree: its task's id and its commits' subjects, oldest first, or
none if they aren't known."""


@dataclass(frozen=True)
class _Stack:
    base: str
    pieces: tuple[tuple[str, ...], ...]


class Lander:
    """:attr:`merged` is set even when the landing is cancelled after the merge, and each piece of
    work that merges is published as merged, those stacked first, in order. Work whose changes
    ``refusals`` refuses doesn't merge, and is set aside. A recheck after a rebase runs the proofs
    ``enter_binds`` gives it, told whether the work beneath was set aside, then its steps, with the
    binds it makes for it added to the image the habitat stands at."""

    def __init__(
        self,
        tree: CoderTree,
        verifier: Verifier | None,
        publish: PublishMerge,
        refusals: LandingRefusals | None,
        enter_binds: EnterCheckBinds,
    ) -> None:
        self._tree = tree
        self._verifier = verifier
        self._publish = publish
        self._refusals = refusals
        self._enter_binds = enter_binds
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
        refusal = await self._find_refusal(await self._tree.base_commit())
        if refusal is None:
            return await self._merge(task_id, root, start, beneath, "kept")
        if await self._find_refusal(start) is not None:
            await self._tree.set_aside(start, await self._tree.head())
            return Landing(failure=refusal)
        return await self._land_alone(task_id, root, start, (beneath, refusal))

    async def _merge(
        self, task_id: str, root: str, start: str, beneath: Sequence[Stacked], kept_beneath: Beneath
    ) -> Landing:
        stack = await self._stack(start, beneath)
        merge = await self._integrate(task_id, root, kept_beneath)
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
        stack = _Stack(await self._tree.base_commit(), tuple(subjects for _, subjects in stacked))
        refusal = await self._find_refusal(stack.base)
        if refusal is not None:
            await self._tree.set_aside(stack.base, await self._tree.head())
            return Landing(failure=refusal)
        merge = await self._integrate(stacked[-1][0], root, "kept")
        if not isinstance(merge, Merge):
            return Landing(failure=merge)
        _record_merge(merge)
        return await waited_out(self._landed(merge, stacked, stack))

    async def _find_refusal(self, start: str) -> Refusal | None:
        refusals = self._refusals
        if refusals is None:
            return None
        head = await self._tree.head()
        changed = tuple(await self._tree.changed_files(start, head))
        change = await self._read_change(changed, (start, head), refusals)
        reason = await refusals.refuse(change)
        return None if reason is None else Refusal(reason)

    async def _read_change(
        self, changed: tuple[str, ...], trees: tuple[str, str], refusals: LandingRefusals
    ) -> LandingChange:
        change = (
            await self._read_habitat_change(changed, trees)
            if refusals.habitat == "guarded"
            else await self._read_config_change(changed, trees)
        )
        under = find_spec_changes(changed, refusals.spec_folder)
        if not under:
            return change
        return await self._read_spec_change(change, under, trees, refusals.spec_folder)

    async def _read_habitat_change(
        self, changed: tuple[str, ...], trees: tuple[str, str]
    ) -> LandingChange:
        start, head = trees
        after = await self._read_config(head)
        before = await self._read_config(start) if CONFIG_PATH in changed else after
        configured = (read_configured_dockerfile(before), read_configured_dockerfile(after))
        paths = list_dockerfile_candidates(configured) | frozenset(changed)
        at_start = DetectionView(await self._tree.find_tracked(start, paths), configured[0])
        at_head = DetectionView(await self._tree.find_tracked(head, paths), configured[1])
        configs = (before, after) if CONFIG_PATH in changed else (None, None)
        return LandingChange(changed, *configs, at_start, at_head)

    async def _read_config_change(
        self, changed: tuple[str, ...], trees: tuple[str, str]
    ) -> LandingChange:
        if CONFIG_PATH not in changed:
            return LandingChange(changed)
        start, head = trees
        return LandingChange(changed, await self._read_config(start), await self._read_config(head))

    async def _read_spec_change(
        self,
        change: LandingChange,
        under: tuple[str, ...],
        trees: tuple[str, str],
        spec_folder: str | None,
    ) -> LandingChange:
        start, head = trees
        listed = await self._tree.list_tracked_under(start, find_spec_candidates(spec_folder))
        work = await self._read_present(head, under)
        base = await self._read_present(start, under)
        files = {path: work.get(path) for path in under}
        return replace(change, spec_listed=tuple(listed), spec_files=files, spec_base=base)

    async def _read_present(self, commit: str, paths: tuple[str, ...]) -> Mapping[str, str]:
        found = await self._tree.find_tracked(commit, paths)
        return await self._tree.read_files(commit, sorted(found)) if found else {}

    async def _read_config(self, commit: str) -> str | None:
        if not await self._tree.find_tracked(commit, [CONFIG_PATH]):
            return None
        return (await self._tree.read_files(commit, [CONFIG_PATH]))[CONFIG_PATH]

    async def _stack(self, start: str, beneath: Sequence[Stacked]) -> _Stack | None:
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
        return stacked_commits(await self._tree.list_commits(stack.base, head), stack.pieces)

    async def _integrate(
        self, task_id: str, root: str, beneath: Beneath
    ) -> Merge | Failure | Killed | RecheckUnmade:
        merge = await self._tree.integrate()
        for _ in range(MAX_REBASES):
            if merge.result != "rebased":
                return merge
            failure = await self._recheck(task_id, root, beneath)
            if failure is not None:
                return failure
            merge = await self._tree.integrate()
        if merge.result == "rebased":
            return Merge(
                "rebased", f"The base branch kept moving; the work is on {self._tree.branch}."
            )
        return merge

    async def _recheck(
        self, task_id: str, root: str, beneath: Beneath
    ) -> Failure | Killed | RecheckUnmade | None:
        verifier = self._verifier
        if verifier is None:
            return None
        async with AsyncExitStack() as held:
            try:
                hold = await held.enter_async_context(self._enter_binds(root, beneath))
            except (TreeFailed, StoreFailed) as exc:
                reason = word_recheck_unmade(str(exc), self._tree.branch)
                current_span().error(reason, exc)
                return RecheckUnmade(reason)
            context = (
                StepContext(image=add_step_binds(verifier.images.choose_image(), hold.binds))
                if hold.binds
                else NO_CONTEXT
            )
            claim = Claim(context, proofs=hold.proofs)
            return convert_missing(await verifier.check(task_id, NotTaken(), root, claim))


def _record_merge(merge: Merge) -> None:
    span = current_span()
    span.set_attributes({AttributeKey.MERGE_RESULT: merge.result})
    if merge.result == "conflict":
        span.event(SpanEventName.MERGE_CONFLICT)
