from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import assert_never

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
    ReadFailed,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.recipe_images import RecipeImages, read_recipe_files
from orbit.agent.application.spec_change import ComparedWork, read_spec_change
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
    ProposalKept,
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
    restore_unconfirmed,
    show_awaiting,
    word_blocked,
    word_fix_prompt,
    word_held,
    word_landing,
    word_refusal,
    word_unkept,
    word_unsaved,
)
from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatSettings
from orbit.agent.domain.habitat_waits import (
    AskNoBuilder,
    CoderAsking,
    HabitatWait,
    JoinBuilderTask,
    QueueBuilderTask,
    choose_builder_ask,
    choose_last_failure,
)
from orbit.agent.domain.habitats import (
    HabitatRecord,
    ProvenBuild,
    list_dockerfile_candidates,
    prove,
    read_configured_dockerfile,
    refuse_confirmation,
    word_record_save_failure,
)
from orbit.agent.domain.recipes import (
    RecipeAsker,
    RecipeImage,
    choose_recipe_asker,
    name_recipe,
    read_recipe,
)
from orbit.agent.domain.roles import Role, find_enabled_role, role_task
from orbit.agent.domain.spec_folder import refuse_spec_change
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    HABITAT_BUILDER,
    HABITAT_ORIGIN,
    UNSETTLED_STATUSES,
    HabitatAwaiting,
    HabitatStep,
    TaskSpec,
    TaskState,
)
from orbit.tracing import current_span

NO_RECORD = "The habitat isn't detected, so orbit can't build your proposal yet."


@dataclass(frozen=True)
class RecipeKeeping:
    """How a proven proposal a waiting task asked for is kept rather than landed: ``wait`` gives
    the session's id and its wait for the habitat, ``images`` keeps the image proven, and
    ``kept`` is told of it once it's kept; ``asking`` says whether a running coder's call waits
    for the proposal, whose last failure then leaves the habitat as it was, and ``pause`` ends
    that call into the run's pause, keeping its wait, once a proposal waits for the owner or its
    recipe can't be kept."""

    wait: Callable[[], tuple[str, HabitatWait | None]]
    images: RecipeImages
    kept: Callable[[RecipeImage], Awaitable[None]]
    asking: Callable[[], CoderAsking]
    pause: Callable[[], None]


@dataclass(frozen=True)
class ProposalParts:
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
    spec_folder: str | None = field(kw_only=True)
    keeping: RecipeKeeping | None = field(kw_only=True)


@dataclass(frozen=True)
class BuilderQueue:
    tasks: Tasks
    roles: Callable[[], Mapping[str, Role]]
    kick: Callable[[str], None]


@dataclass(frozen=True)
class _Read:
    base: str
    files: ProposalFiles | ProposalRefused


@dataclass(frozen=True)
class _Held:
    proposal: HabitatProposal
    base: str
    files: ProposalFiles


class HabitatProposals:
    """Takes the workspace's habitat proposals and queues its builder's tasks: the owner of the
    proposal awaiting the owner's confirmation."""

    def __init__(self, parts: ProposalParts, queue: BuilderQueue) -> None:
        self._parts = parts
        self._queue = queue
        self._held: _Held | None = None
        self._confirmed = Background("habitat confirmation", parts.publish)

    @property
    def awaiting(self) -> HabitatProposal | None:
        return None if self._held is None else self._held.proposal

    def show_awaiting(self, record: HabitatRecord) -> HabitatAwaiting | None:
        held = self._held
        return None if held is None else show_awaiting(held.proposal, record)

    async def confirm(
        self, verify: Sequence[HabitatStep] | None, allowed_hosts: Sequence[str] | None
    ) -> None:
        """Confirm the proposal waiting with the owner's ``verify`` steps and ``allowed_hosts``,
        then start its build in the background. Raises :class:`Refused` when none waits, or they
        differ from its."""
        held, record = self._held, self._parts.detection.record
        awaiting = None if held is None or record is None else show_awaiting(held.proposal, record)
        refusal = check_confirmation(awaiting, verify, allowed_hosts)
        if refusal is not None:
            raise refuse_confirmation(refusal)
        assert held is not None and record is not None
        self._held = None
        await self._change_or_show(confirm_record(record, held.proposal))
        self._confirmed.start(self._build_confirmed(held, record))

    async def close(self) -> None:
        """Stop a confirmed proposal's build running in the background, if any, and start none
        from now on."""
        await self._confirmed.close()

    async def _build_confirmed(self, held: _Held, unconfirmed: HabitatRecord) -> None:
        record = self._parts.detection.record
        assert record is not None
        try:
            rebased = await self._rebase(held)
            if isinstance(rebased, ProposalRefused):
                await self._fail(True, word_refusal(rebased))
                return
            verdict = await self._build(rebased, True, record, unconfirmed)
        except TreeFailed as exc:
            await self._fail(True, f"Git failed with your proposal: {exc}")
            return
        if isinstance(verdict, ProposalEnded):
            await self._fail(True, verdict.reason)

    async def _rebase(self, held: _Held) -> _Held | ProposalRefused:
        base = await self._parts.tree.base_commit()
        checked = await self._carry(held.base, base, held.files.files, held.proposal)
        if isinstance(checked, ProposalRefused):
            return checked
        return replace(held, base=base, files=checked)

    async def open(self) -> None:
        await self._parts.builder.open()
        record = self._parts.detection.record
        if record is not None and record.dockerfile_path is None:
            await self.queue(CREATE_PROMPT)

    async def queue_fix(self, record: HabitatRecord) -> None:
        await self.queue(word_fix_prompt(record.last_failure or ""))

    async def queue(self, prompt: str) -> None:
        role = find_enabled_role(self._queue.roles(), HABITAT_BUILDER)
        if role is None or self._find_task() is not None:
            return
        await self._queue_first(role_task(HABITAT_BUILDER, role, prompt))

    async def add_need(self, need: str) -> None:
        found = self._find_task()
        if found is None:
            await self.queue(need)
            return
        await self._join(found, need)

    async def ask_anew(self, need: str) -> str | None:
        """Ask the builder for ``need`` in the prompt of its task still to start, or else of a new
        one, first in line, which a task running already doesn't read; returns that task's id,
        none when no builder can be asked."""
        role = find_enabled_role(self._queue.roles(), HABITAT_BUILDER)
        ask = choose_builder_ask(self._find_task(), role)
        match ask:
            case JoinBuilderTask(found=found):
                await self._join(found, need)
                return found.id
            case QueueBuilderTask(role=enabled):
                return await self._queue_first(role_task(HABITAT_BUILDER, enabled, need))
            case AskNoBuilder():
                return None
            case _:
                assert_never(ask)

    async def _queue_first(self, task: TaskSpec) -> str:
        task_id = await self._queue.tasks.change(
            lambda board: board.add_first(task, HABITAT_ORIGIN)
        )
        self._queue.kick(HABITAT_BUILDER)
        return task_id

    async def _join(self, found: TaskState, need: str) -> None:
        prompt = add_need(found.task.prompt, need)
        await self._queue.tasks.change(lambda board: board.set_prompt(found.id, prompt))

    def _find_task(self) -> TaskState | None:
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
        """How ``taken``'s proposal went, a refusal or failure on its last attempt breaking the
        habitat. Raises :class:`StoreFailed` when a proof can't be stored."""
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
        try:
            verdict = await self._build(held, last, record, None)
        except TreeFailed as exc:
            return await self._fail(last, f"Git failed with your proposal: {exc}")
        if isinstance(verdict, ProposalLanded | ProposalLandedUnsaved):
            await self._drop_held()
        return verdict

    async def _read(self, taken: ProposalTaken) -> _Read:
        base = await self._parts.tree.base_commit()
        copy = await self._parts.checkouts.read_changes(taken.root, base)
        return _Read(base, await self._carry(copy.start, base, copy.files, taken.proposal))

    async def _carry(
        self,
        start: str,
        base: str,
        changed: Mapping[str, str | None],
        proposal: HabitatProposal,
    ) -> ProposalFiles | ProposalRefused:
        bases = await self._read_bases(start, base, sorted({*changed, CONFIG_PATH}))
        rebased = rebase_proposal_files(changed, bases)
        if isinstance(rebased, ProposalRefused):
            return rebased
        before = bases.base[CONFIG_PATH]
        after = rebased.get(CONFIG_PATH, before)
        tracked = await self._find_dockerfiles(base, proposal, after)
        checked = check_proposal_files(rebased, proposal, before, after, tracked)
        if isinstance(checked, ProposalRefused):
            return checked
        return await self._refuse_spec_change(base, checked)

    async def _refuse_spec_change(
        self, base: str, files: ProposalFiles
    ) -> ProposalFiles | ProposalRefused:
        spec_folder = self._parts.spec_folder
        changed = tuple(files.files)
        tree = self._parts.tree
        change = await read_spec_change(
            tree, spec_folder, base, ComparedWork(base, files.files), changed
        )
        reason = refuse_spec_change(change, spec_folder, (), (), {})
        return files if reason is None else ProposalRefused("files", reason)

    async def _find_dockerfiles(
        self, base: str, proposal: HabitatProposal, config: str | None
    ) -> frozenset[str]:
        named = (proposal.dockerfile_path, read_configured_dockerfile(config))
        paths = {proposal.dockerfile_path, *list_dockerfile_candidates(named)}
        return await self._parts.tree.find_tracked(base, paths)

    async def _read_bases(self, start: str, base: str, paths: Sequence[str]) -> ProposalBases:
        at_base = await self._read_tracked(base, paths)
        at_start = at_base if start == base else await self._read_tracked(start, paths)
        return ProposalBases(base, at_start, at_base)

    async def _read_tracked(self, commit: str, paths: Sequence[str]) -> dict[str, str | None]:
        tree = self._parts.tree
        tracked = await tree.find_tracked(commit, paths)
        present = [path for path in paths if path in tracked]
        texts = await tree.read_files(commit, present) if present else {}
        return {path: texts.get(path) for path in paths}

    async def _fail(self, last: bool, failure: str) -> ProposalVerdict:
        if not last:
            return ProposalFailed(failure)
        stored = choose_last_failure(self._parts.detection.record, failure, self._read_asking())
        if stored is not None:
            await self._change_or_show(stored)
        return ProposalBroke(failure)

    def _read_asking(self) -> CoderAsking:
        keeping = self._parts.keeping
        return "not_asking" if keeping is None else keeping.asking()

    async def _change_or_show(self, record: HabitatRecord) -> str | None:
        detection = self._parts.detection
        try:
            await detection.change(record)
        except StoreFailed as exc:
            current_span().error(word_record_save_failure(str(exc)), exc)
            await detection.show(record)
            return str(exc)
        return None

    async def _hold(self, held: _Held, record: HabitatRecord) -> ProposalVerdict:
        self._held = held
        await self._parts.detection.show(record)
        if self._parts.keeping is not None:
            self._parts.keeping.pause()
        return ProposalEnded(word_held())

    async def _drop_held(self) -> None:
        if self._held is None:
            return
        self._held = None
        record = self._parts.detection.record
        assert record is not None
        await self._parts.detection.show(record)

    async def _build(
        self, held: _Held, last: bool, record: HabitatRecord, unconfirmed: HabitatRecord | None
    ) -> ProposalVerdict:
        try:
            verdict = await self._build_in_checkout(held, last, record, unconfirmed)
        except TreeFailed, StoreFailed:
            await self._parts.builder.remove_superseded()
            raise
        if not isinstance(verdict, ProposalLanded | ProposalLandedUnsaved):
            await self._parts.builder.remove_superseded()
        return verdict

    async def _build_in_checkout(
        self, held: _Held, last: bool, record: HabitatRecord, unconfirmed: HabitatRecord | None
    ) -> ProposalVerdict:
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
            asker = self._find_asker()
            if asker is not None:
                await self._restore_unconfirmed(unconfirmed)
                return await self._keep(asker, held, candidate, built, last)
            commit = await checkouts.collect(checkout, word_landing(proposal))
            return await self._land(checkout, commit or base, candidate, built)

    async def _restore_unconfirmed(self, unconfirmed: HabitatRecord | None) -> None:
        if unconfirmed is None:
            return
        record = self._parts.detection.record
        assert record is not None
        await self._change_or_show(restore_unconfirmed(record, unconfirmed))

    def _find_asker(self) -> tuple[RecipeKeeping, RecipeAsker] | None:
        parts, keeping = self._parts, self._parts.keeping
        if keeping is None:
            return None
        record = parts.detection.record
        asker = choose_recipe_asker(
            parts.workspace_id, parts.habitats.pod_commands, record, keeping.wait()
        )
        return None if asker is None else (keeping, asker)

    async def _keep(
        self,
        asker: tuple[RecipeKeeping, RecipeAsker],
        held: _Held,
        candidate: HabitatRecord,
        built: ProvenBuild,
        last: bool,
    ) -> ProposalVerdict:
        keeping, asking = asker
        files = await read_recipe_files(partial(self._read_over_base, held))
        base = await read_recipe_files(partial(self._read_tracked, held.base))
        image = RecipeImage(
            name_recipe(read_recipe(files)),
            built.habitat_digest,
            built.slice_digest,
            candidate.allowed_hosts,
            built.proof_id,
            asking.session_id,
            asking.task_id,
            held.files.files,
            name_recipe(read_recipe(base)),
            candidate.dockerfile_path,
            candidate.target,
            built.verify,
        )
        try:
            await keeping.images.keep(image)
        except (ReadFailed, StoreFailed) as exc:
            keeping.pause()
            return await self._fail(last, word_unkept(str(exc)))
        await keeping.kept(image)
        return ProposalKept(asking.task_id)

    async def _read_over_base(self, held: _Held, paths: Sequence[str]) -> dict[str, str | None]:
        written = held.files.files
        at_base = await self._read_tracked(held.base, paths)
        return {path: written[path] if path in written else at_base[path] for path in paths}

    async def _land(
        self, checkout: str, commit: str, candidate: HabitatRecord, built: ProvenBuild
    ) -> ProposalVerdict:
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
