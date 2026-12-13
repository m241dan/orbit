"""The habitat builder's proposals and tasks, one owner per workspace.

A proposal is checked against the files the builder's copy changed since the base: only its
Dockerfile, ``.dockerignore`` and ``[habitat]``'s ``dockerfile``, ``target`` and ``inputs`` in
the project's config may change. One that needs the owner's confirmation, for new hosts or
verify steps, is held as the workspace's awaiting proposal, and the habitat published. Any
other is written into a checkout of the base, built, sliced and proven there by the
:class:`HabitatBuilder`, collected into one commit and landed on the base by fast-forward, and
the proven digests become the habitat's, its inputs read at the landed commit. A refusal or a
failed build goes back to the builder to try again, until its last attempt breaks the habitat.

The builder's tasks are queued here too, with origin ``habitat``: one when the workspace opens
with no habitat Dockerfile, one when a build orbit started breaks, never a second while one is
queued or running; a need added meanwhile joins that task's prompt.
"""

import contextlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from orbit.agent.application.habitat_builder import (
    BuildFailed,
    HabitatBuilder,
    ProposedBuild,
)
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    ProposalTaken,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.habitat_proposals import (
    CONFIG_PATH,
    CREATE_PROMPT,
    HabitatProposal,
    ProposalBases,
    ProposalBroke,
    ProposalEnded,
    ProposalFailed,
    ProposalFiles,
    ProposalLanded,
    ProposalLandedUnsaved,
    ProposalRefused,
    ProposalVerdict,
    add_need,
    check_proposal_files,
    choose_confirmation,
    propose_record,
    rebase_proposal_files,
    word_blocked,
    word_fix_prompt,
    word_held,
    word_landing,
    word_refusal,
    word_unsaved,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import HabitatRecord, ProvenBuild, break_habitat, prove
from orbit.agent.domain.roles import Role, role_task
from orbit.agent.domain.verification import VerificationStep
from orbit.execution.cancelling import waited_out
from orbit.protocol import HABITAT_BUILDER, HABITAT_ORIGIN, UNSETTLED_STATUSES, TaskState
from orbit.tracing import current_span

NO_RECORD = "The habitat isn't detected, so orbit can't build your proposal yet."


@dataclass(frozen=True)
class ProposalParts:
    """What taking proposals uses: the ``workspace_id`` they're of, the ``detection`` owning
    the habitat's record, the ``builder`` that builds them, the ``tree`` whose base they're
    checked against and landed on, the ``checkouts`` they're built in, the project's
    ``[habitat]`` table, ``config``, the ``task_checks`` there are now, and the ``clock`` a
    proof is timed by."""

    workspace_id: str
    detection: HabitatDetection
    builder: HabitatBuilder
    tree: CoderTree
    checkouts: Checkouts
    config: HabitatConfig | None
    task_checks: Callable[[], Sequence[VerificationStep]]
    clock: Callable[[], datetime]


@dataclass(frozen=True)
class BuilderQueue:
    """What queues the builder's tasks: the session's ``tasks``, the ``roles`` there are now,
    and what ``kick``\\s a role's lane."""

    tasks: Tasks
    roles: Callable[[], Mapping[str, Role]]
    kick: Callable[[str], None]


@dataclass(frozen=True)
class _Read:
    """A proposal's files as read at ``base``: what lands, or why it's refused."""

    base: str
    files: ProposalFiles | ProposalRefused


class HabitatProposals:
    """Takes the workspace's habitat proposals, and queues its builder's tasks, with the parts
    in ``parts`` and ``queue``: the owner of the proposal awaiting the owner's confirmation."""

    def __init__(self, parts: ProposalParts, queue: BuilderQueue) -> None:
        self._parts = parts
        self._queue = queue
        self._awaiting: HabitatProposal | None = None
        self._checkouts_made = 0

    @property
    def awaiting(self) -> HabitatProposal | None:
        """The proposal waiting for the owner's confirmation; none if none waits."""
        return self._awaiting

    async def open(self) -> None:
        """Detect the habitat and build it as its workspace opens, then queue a builder's task
        creating it if it has no Dockerfile."""
        await self._parts.builder.open()
        record = self._parts.detection.record
        if record is not None and record.dockerfile_path is None:
            await self.queue(CREATE_PROMPT)

    async def queue_fix(self, record: HabitatRecord) -> None:
        """Queue a builder's task fixing the habitat orbit built, which broke as ``record``
        says."""
        await self.queue(word_fix_prompt(record.last_failure or ""))

    async def queue(self, prompt: str) -> None:
        """Queue a builder's task with ``prompt`` at the front, and kick its lane, unless one
        is queued or running already, or there's no enabled builder."""
        role = self._queue.roles().get(HABITAT_BUILDER)
        if role is None or self._find_task() is not None:
            return
        task = role_task(HABITAT_BUILDER, role, prompt)
        await self._queue.tasks.change(lambda board: board.add_first(task, HABITAT_ORIGIN))
        self._queue.kick(HABITAT_BUILDER)

    async def add_need(self, need: str) -> None:
        """Ask the builder's task queued or running for ``need`` too, in its prompt; queue one
        asking for it if there's none."""
        found = self._find_task()
        if found is None:
            await self.queue(need)
            return
        prompt = add_need(found.task.prompt, need)
        await self._queue.tasks.change(lambda board: board.set_prompt(found.id, prompt))

    def _find_task(self) -> TaskState | None:
        """The builder's task queued or running; none if there's none."""
        board = self._queue.tasks.board
        return next(
            (
                state
                for state in board.tasks
                if state.task.role == HABITAT_BUILDER and state.status in UNSETTLED_STATUSES
            ),
            None,
        )

    async def take(self, taken: ProposalTaken) -> ProposalVerdict:
        """How ``taken``'s proposal went: refused or failed, which breaks the habitat on the
        last attempt; held for the owner's confirmation; blocked from landing; or landed, its
        record saved or not. Raises :class:`StoreFailed` when a proof can't be stored."""
        try:
            read = await self._read(taken)
        except TreeFailed as exc:
            return await self._fail(taken, f"Orbit couldn't read your proposal's files: {exc}")
        if isinstance(read.files, ProposalRefused):
            return await self._fail(taken, word_refusal(read.files))
        record = self._parts.detection.record
        if record is None:
            return await self._fail(taken, NO_RECORD)
        proposal = taken.proposal
        if choose_confirmation(proposal, record, self._parts.task_checks()) == "confirm":
            return await self._hold(proposal, record)
        try:
            return await self._build(taken, read.base, read.files, record)
        except TreeFailed as exc:
            return await self._fail(taken, f"Git failed with your proposal: {exc}")

    async def _read(self, taken: ProposalTaken) -> _Read:
        """``taken``'s files, as its copy changed them since the commit it shares with the
        base, carried onto the base and checked. Raises :class:`TreeFailed` when git fails."""
        tree = self._parts.tree
        base = await tree.base_commit()
        copy = await tree.read_changes(taken.root, base)
        tracked = await tree.tracked_files(base)
        bases = await self._read_bases(copy.start, base, sorted({*copy.files, CONFIG_PATH}))
        rebased = rebase_proposal_files(copy.files, bases)
        if isinstance(rebased, ProposalRefused):
            return _Read(base, rebased)
        before = bases.base[CONFIG_PATH]
        after = rebased.get(CONFIG_PATH, before)
        return _Read(base, check_proposal_files(rebased, taken.proposal, before, after, tracked))

    async def _read_bases(self, start: str, base: str, paths: Sequence[str]) -> ProposalBases:
        """The files at ``paths`` as ``start`` and ``base`` have them, read once when they're
        the same commit. Raises :class:`TreeFailed` when git fails."""
        at_base = await self._read_tracked(base, paths)
        at_start = at_base if start == base else await self._read_tracked(start, paths)
        return ProposalBases(base, at_start, at_base)

    async def _read_tracked(self, commit: str, paths: Sequence[str]) -> dict[str, str | None]:
        """The text of each file at ``paths`` as ``commit`` has it, its ends stripped; none
        for one it doesn't track. Raises :class:`TreeFailed` when git fails."""
        tree = self._parts.tree
        tracked = set(await tree.tracked_files(commit))
        present = [path for path in paths if path in tracked]
        texts = await tree.read_files(commit, present) if present else {}
        return {path: texts.get(path) for path in paths}

    async def _fail(self, taken: ProposalTaken, failure: str) -> ProposalVerdict:
        """``taken``'s proposal failing as ``failure`` says: the builder tries again, unless
        that was its last attempt, which breaks the habitat, published unsaved if its store
        fails."""
        if not taken.last:
            return ProposalFailed(failure)
        record = self._parts.detection.record
        if record is not None:
            await self._change_or_show(break_habitat(record, failure))
        return ProposalBroke(failure)

    async def _change_or_show(self, record: HabitatRecord) -> str | None:
        """Make ``record`` the habitat, saved and published; or, when its store fails,
        published unsaved, the failure recorded on the span current. The store's error, if
        any; none if it was saved."""
        detection = self._parts.detection
        try:
            await detection.change(record)
        except StoreFailed as exc:
            current_span().error(f"The habitat's record couldn't be saved: {exc}", exc)
            await detection.show(record)
            return str(exc)
        return None

    async def _hold(self, proposal: HabitatProposal, record: HabitatRecord) -> ProposalVerdict:
        """``proposal`` held for the owner's confirmation, the habitat as ``record`` has it
        published."""
        self._awaiting = proposal
        await self._parts.detection.show(record)
        return ProposalEnded(word_held())

    async def _build(
        self, taken: ProposalTaken, base: str, files: ProposalFiles, record: HabitatRecord
    ) -> ProposalVerdict:
        """``taken``'s proposal, its ``files`` written into a checkout of ``base``, built and
        proven there, then landed, as ``record`` comes to be; the checkout dropped however it
        ends. Raises :class:`TreeFailed` when git fails."""
        proposal = taken.proposal
        candidate = propose_record(record, proposal)
        checkouts = self._parts.checkouts
        checkout = await self._make_checkout(base)
        try:
            await checkouts.write_files(checkout, files.files)
            proposed = ProposedBuild(checkout, base, candidate, proposal.verify)
            built = await self._parts.builder.build_proposal(proposed)
            if isinstance(built, BuildFailed):
                return await self._fail(taken, built.failure)
            commit = await checkouts.collect(checkout, word_landing(proposal))
            return await self._land(checkout, commit or base, candidate, built)
        finally:
            await waited_out(_drop_quietly(checkouts, checkout))

    async def _land(
        self, checkout: str, commit: str, candidate: HabitatRecord, built: ProvenBuild
    ) -> ProposalVerdict:
        """Land ``commit``, made in ``checkout``, unless it's the base already, then prove
        ``candidate`` on ``built`` with its inputs at ``commit``, published unsaved if its
        store fails; or why it didn't land, leaving the habitat as it was. Raises
        :class:`TreeFailed` when git fails."""
        tree = self._parts.tree
        if commit != built.commit:
            merge = await tree.land(checkout, commit)
            if merge.result != "merged":
                return ProposalEnded(word_blocked(merge.detail))
        inputs = await read_habitat_inputs(
            tree, commit, candidate.dockerfile_path, self._parts.config
        )
        landed = replace(built, commit=commit, inputs=inputs)
        error = await self._change_or_show(prove(candidate, landed, self._parts.clock()))
        if error is not None:
            return ProposalLandedUnsaved(commit, word_unsaved(error))
        return ProposalLanded(commit)

    async def _make_checkout(self, base: str) -> str:
        """A fresh checkout at ``base``, named for a proposal and numbered, one left by an
        earlier orbit under its name dropped first. Raises :class:`TreeFailed` when git
        fails."""
        checkouts = self._parts.checkouts
        self._checkouts_made += 1
        name = f"proposal-{self._checkouts_made}"
        left = await checkouts.find(self._parts.workspace_id, name)
        if left is not None:
            await checkouts.drop(left)
        return await checkouts.make(self._parts.workspace_id, base, name)


async def _drop_quietly(checkouts: Checkouts, checkout: str) -> None:
    """Drop ``checkout``, a git failure ignored, so the proposal's outcome stands."""
    with contextlib.suppress(TreeFailed):
        await checkouts.drop(checkout)
