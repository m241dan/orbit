"""The habitat builder's proposals and tasks, one owner per workspace.

A proposal naming hosts beyond the mirrors while the network is ``mirrors-only`` is refused.
Any other is checked against the files the builder's copy changed since the base: only its
Dockerfile, ``.dockerignore`` and ``[habitat]``'s ``dockerfile``, ``target`` and ``inputs`` in
the project's config may change. One that needs the owner's confirmation, for new hosts or
verify steps, is held as the workspace's awaiting proposal, with its files as read then, and the
habitat published showing it; once the owner confirms it, its hosts and steps become the
habitat's, its files are carried onto the base as it is then, and it's built in the background
as any other is, a refusal, a failure or a blocked landing breaking the habitat, as no builder
waits to try again; a later proposal landing first drops it. Any other is written into a
checkout of the base, built, sliced and proven there by the :class:`HabitatBuilder`, collected
into one commit and landed on the base by fast-forward, and the proven digests become the
habitat's, its inputs read at the landed commit. A refusal or a failed build goes back to the
builder to try again, until its last attempt breaks the habitat.

The builder's tasks are queued here too, with origin ``habitat``: one when the workspace opens
with no habitat Dockerfile, one when a build orbit started breaks, never a second while one is
queued or running; a need added meanwhile joins that task's prompt.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from orbit.agent.application.habitat_builder import (
    BuildFailed,
    HabitatBuilder,
    ProposedBuild,
)
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.lanes import Background
from orbit.agent.application.ports import (
    CoderTree,
    ProposalTaken,
    Publish,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitat_proposals import (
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
    check_confirmation,
    check_mirror_hosts,
    check_proposal_files,
    choose_confirmation,
    confirm_record,
    propose_record,
    rebase_proposal_files,
    show_awaiting,
    word_blocked,
    word_fix_prompt,
    word_held,
    word_landing,
    word_refusal,
    word_unsaved,
)
from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatSettings
from orbit.agent.domain.habitats import (
    HabitatRecord,
    ProvenBuild,
    break_habitat,
    list_dockerfile_candidates,
    prove,
    read_configured_dockerfile,
    refuse_confirmation,
    word_record_save_failure,
)
from orbit.agent.domain.roles import Role, role_task
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    HABITAT_BUILDER,
    HABITAT_ORIGIN,
    UNSETTLED_STATUSES,
    HabitatAwaiting,
    HabitatStep,
    TaskState,
)
from orbit.tracing import current_span

NO_RECORD = "The habitat isn't detected, so orbit can't build your proposal yet."


@dataclass(frozen=True)
class ProposalParts:
    """What taking proposals uses: the ``workspace_id`` they're of, the ``detection`` owning
    the habitat's record, the ``builder`` that builds them, the ``tree`` whose base they're
    checked against and landed on, the ``checkouts`` they're built in, the project's
    ``[habitat]`` table, ``config``, the ``task_checks`` there are now, the ``clock`` a
    proof is timed by, what ``publish``\es the crash of a confirmed proposal's build, and the
    machine's ``habitats`` settings, whose network mode says which hosts a proposal may name."""

    workspace_id: str
    detection: HabitatDetection
    builder: HabitatBuilder
    tree: CoderTree
    checkouts: NumberedCheckouts
    config: HabitatConfig | None
    task_checks: Callable[[], Sequence[VerificationStep]]
    clock: Callable[[], datetime]
    publish: Publish
    habitats: HabitatSettings = field(default_factory=HabitatSettings)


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


@dataclass(frozen=True)
class _Held:
    """A ``proposal`` to build, its ``files`` as read at ``base``."""

    proposal: HabitatProposal
    base: str
    files: ProposalFiles


class HabitatProposals:
    """Takes the workspace's habitat proposals, and queues its builder's tasks, with the parts
    in ``parts`` and ``queue``: the owner of the proposal awaiting the owner's confirmation."""

    def __init__(self, parts: ProposalParts, queue: BuilderQueue) -> None:
        self._parts = parts
        self._queue = queue
        self._held: _Held | None = None
        self._confirmed = Background("habitat confirmation", parts.publish)

    @property
    def awaiting(self) -> HabitatProposal | None:
        """The proposal waiting for the owner's confirmation; none if none waits."""
        return None if self._held is None else self._held.proposal

    def show_awaiting(self, record: HabitatRecord) -> HabitatAwaiting | None:
        """How the proposal waiting for the owner's confirmation is shown beside ``record``;
        none if none waits."""
        held = self._held
        return None if held is None else show_awaiting(held.proposal, record)

    async def confirm(
        self, verify: Sequence[HabitatStep] | None, allowed_hosts: Sequence[str] | None
    ) -> None:
        """Confirm the proposal waiting, as the owner names its ``verify`` steps and new
        ``allowed_hosts`` (none for none): they become the habitat's, saved and published, or
        published unsaved if its store fails, and the proposal's build starts in the
        background. Raises :class:`Refused` when none waits, or they differ from its."""
        held, record = self._held, self._parts.detection.record
        awaiting = None if held is None or record is None else show_awaiting(held.proposal, record)
        refusal = check_confirmation(awaiting, verify, allowed_hosts)
        if refusal is not None:
            raise refuse_confirmation(refusal)
        assert held is not None and record is not None  # check_confirmation refuses without.
        self._held = None
        await self._change_or_show(confirm_record(record, held.proposal))
        self._confirmed.start(self._build_confirmed(held))

    async def close(self) -> None:
        """Stop a confirmed proposal's build running in the background, if any, and start none
        from now on."""
        await self._confirmed.close()

    async def _build_confirmed(self, held: _Held) -> None:
        """Build ``held``'s proposal, confirmed, its files carried onto the base as it is now,
        as the builder's last attempt, since none waits to try again: a refusal, a failure or
        a blocked landing breaks the habitat."""
        record = self._parts.detection.record
        assert record is not None  # Only a habitat detected holds a proposal.
        try:
            rebased = await self._rebase(held)
            if isinstance(rebased, ProposalRefused):
                await self._fail(True, word_refusal(rebased))
                return
            verdict = await self._build(rebased, True, record)
        except TreeFailed as exc:
            await self._fail(True, f"Git failed with your proposal: {exc}")
            return
        if isinstance(verdict, ProposalEnded):  # Its landing was blocked.
            await self._fail(True, verdict.reason)

    async def _rebase(self, held: _Held) -> _Held | ProposalRefused:
        """``held`` with its files carried from the base it was read at onto the base's latest
        commit and checked there; or why they're refused, the base having changed them too, or
        no longer finding its Dockerfile or target. Raises :class:`TreeFailed` when git
        fails."""
        base = await self._parts.tree.base_commit()
        checked = await self._carry(held.base, base, held.files.files, held.proposal)
        if isinstance(checked, ProposalRefused):
            return checked
        return replace(held, base=base, files=checked)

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
        last attempt, as one naming hosts beyond the mirrors in ``mirrors-only`` is before it's
        read; held for the owner's confirmation; blocked from landing; or landed, its record
        saved or not. Raises :class:`StoreFailed` when a proof can't be stored."""
        outside = check_mirror_hosts(taken.proposal, self._parts.habitats)
        if outside is not None:
            return await self._fail(taken.last, word_refusal(outside))
        try:
            read = await self._read(taken)
        except TreeFailed as exc:
            return await self._fail(taken.last, f"Orbit couldn't read your proposal's files: {exc}")
        if isinstance(read.files, ProposalRefused):
            return await self._fail(taken.last, word_refusal(read.files))
        record = self._parts.detection.record
        if record is None:
            return await self._fail(taken.last, NO_RECORD)
        held = _Held(taken.proposal, read.base, read.files)
        if choose_confirmation(held.proposal, record, self._parts.task_checks()) == "confirm":
            return await self._hold(held, record)
        return await self._build_taken(held, taken.last, record)

    async def _build_taken(self, held: _Held, last: bool, record: HabitatRecord) -> ProposalVerdict:
        """How ``held``'s proposal, needing no confirmation, went once built as ``record``
        comes to be, a failure breaking the habitat if it's the ``last`` attempt; any proposal
        held for the owner's confirmation dropped once it lands."""
        try:
            verdict = await self._build(held, last, record)
        except TreeFailed as exc:
            return await self._fail(last, f"Git failed with your proposal: {exc}")
        if isinstance(verdict, ProposalLanded | ProposalLandedUnsaved):
            await self._drop_held()
        return verdict

    async def _read(self, taken: ProposalTaken) -> _Read:
        """``taken``'s files, as its copy changed them since the commit it shares with the
        base, carried onto the base and checked. Raises :class:`TreeFailed` when git fails."""
        tree = self._parts.tree
        base = await tree.base_commit()
        copy = await tree.read_changes(taken.root, base)
        return _Read(base, await self._carry(copy.start, base, copy.files, taken.proposal))

    async def _carry(
        self,
        start: str,
        base: str,
        changed: Mapping[str, str | None],
        proposal: HabitatProposal,
    ) -> ProposalFiles | ProposalRefused:
        """The files ``changed`` since ``start``, carried onto the commit ``base`` and checked
        as ``proposal``'s, the config compared as ``base`` has it and as it lands; or why
        they're refused, a rebase's refusal coming before the check's. Raises
        :class:`TreeFailed` when git fails."""
        bases = await self._read_bases(start, base, sorted({*changed, CONFIG_PATH}))
        rebased = rebase_proposal_files(changed, bases)
        if isinstance(rebased, ProposalRefused):
            return rebased
        before = bases.base[CONFIG_PATH]
        after = rebased.get(CONFIG_PATH, before)
        tracked = await self._find_dockerfiles(base, proposal, after)
        return check_proposal_files(rebased, proposal, before, after, tracked)

    async def _find_dockerfiles(
        self, base: str, proposal: HabitatProposal, config: str | None
    ) -> frozenset[str]:
        """The Dockerfiles checking ``proposal`` could look for that ``base`` tracks: its own,
        and those detection could find under ``config``, TOML text or none for no config.
        Raises :class:`TreeFailed` when git fails."""
        named = (proposal.dockerfile_path, read_configured_dockerfile(config))
        paths = {proposal.dockerfile_path, *list_dockerfile_candidates(named)}
        return await self._parts.tree.find_tracked(base, paths)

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
        tracked = await tree.find_tracked(commit, paths)
        present = [path for path in paths if path in tracked]
        texts = await tree.read_files(commit, present) if present else {}
        return {path: texts.get(path) for path in paths}

    async def _fail(self, last: bool, failure: str) -> ProposalVerdict:
        """A proposal failing as ``failure`` says: the builder tries again, unless that was its
        ``last`` attempt, which breaks the habitat, published unsaved if its store fails."""
        if not last:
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
            current_span().error(word_record_save_failure(str(exc)), exc)
            await detection.show(record)
            return str(exc)
        return None

    async def _hold(self, held: _Held, record: HabitatRecord) -> ProposalVerdict:
        """``held``'s proposal held for the owner's confirmation, in place of any held before,
        the habitat as ``record`` has it published showing it."""
        self._held = held
        await self._parts.detection.show(record)
        return ProposalEnded(word_held())

    async def _drop_held(self) -> None:
        """Drop the proposal held for the owner's confirmation, if any, its files read at a
        base a landing has since moved, publishing the habitat without it."""
        if self._held is None:
            return
        self._held = None
        record = self._parts.detection.record
        assert record is not None  # The proposal that just landed proved it.
        await self._parts.detection.show(record)

    async def _build(self, held: _Held, last: bool, record: HabitatRecord) -> ProposalVerdict:
        """``held``'s proposal built and landed, as :meth:`_build_in_checkout` says, its images
        removed by the builder unless it lands. Raises :class:`TreeFailed` when git fails, and
        :class:`StoreFailed` when its proof can't be stored."""
        try:
            verdict = await self._build_in_checkout(held, last, record)
        except TreeFailed, StoreFailed:
            await self._parts.builder.remove_superseded()
            raise
        if not isinstance(verdict, ProposalLanded | ProposalLandedUnsaved):
            await self._parts.builder.remove_superseded()
        return verdict

    async def _build_in_checkout(
        self, held: _Held, last: bool, record: HabitatRecord
    ) -> ProposalVerdict:
        """``held``'s proposal, its files written into a checkout of its base, built and proven
        there, then landed, as ``record`` comes to be; a failure breaking the habitat if it's
        the ``last`` attempt; the checkout dropped however it ends. Raises :class:`TreeFailed`
        when git fails."""
        proposal, base = held.proposal, held.base
        candidate = propose_record(record, proposal)
        checkouts = self._parts.checkouts
        async with checkouts.enter(base, "proposal") as checkout:
            await checkouts.write_files(checkout, held.files.files)
            built = await self._parts.builder.build_proposal(
                ProposedBuild(checkout, base, candidate)
            )
            if isinstance(built, BuildFailed):
                return await self._fail(last, built.failure)
            commit = await checkouts.collect(checkout, word_landing(proposal))
            return await self._land(checkout, commit or base, candidate, built)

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
