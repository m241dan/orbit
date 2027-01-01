from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    CopyChanges,
    FilesTooLarge,
    ReadFailed,
    Reply,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.domain.proving import MAX_PROOF_BYTES, word_copy_size
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.scenario_history import QueuedStepKind, build_step, take_stopped_step
from orbit.agent.domain.scenario_runs import UnrecordedReason
from orbit.agent.domain.scenario_tools import (
    NO_COPY,
    NO_SCENARIO_TOOLS,
    ScenarioProposal,
    ScenarioSave,
    key_scenario_files,
    read_scenario_proposal,
    refuse_scenario_proposal,
    word_scenario,
    word_scenario_list,
    word_scenario_proposed,
    word_scenario_saved,
    word_scenario_unloaded,
    word_scenario_unproposed,
    word_scenario_unread,
    word_scenario_unsaved,
)
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    Scenario,
    ScenarioFiles,
    ScenarioRefused,
    ScenarioStop,
    StoredScenario,
    word_unknown_scenario,
)
from orbit.execution import ignore_awaited
from orbit.protocol.scenarios import WRITTEN_STEP
from orbit.tracing import AttributeKey, SpanEventName, current_span

ScenarioCallOutcome = Literal[
    "proposed",
    "saved",
    "listed",
    "read",
    "judged",
    "stale",
    "refused",
    "unknown",
    "unread",
    "unsaved",
]

LinkScenario = Callable[[int], Awaitable[None]]
"""Links the scenario of the id given, just proposed, to the task of the agent that proposed
it, when that task works on the scenarios it proposes."""


def record_scenario_call(outcome: ScenarioCallOutcome, scenario_id: int | None = None) -> None:
    """Record on the span current a scenario tool call's ``outcome`` and the scenario it named;
    never its sentence, files or command."""
    named = {} if scenario_id is None else {AttributeKey.SCENARIO_ID: scenario_id}
    current_span().set_attributes({AttributeKey.SCENARIO_OUTCOME: outcome, **named})


def note_unsaved(scenario_id: int, error: StoreFailed) -> None:
    current_span().event(
        SpanEventName.SCENARIO_UNSAVED,
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.ERROR_MESSAGE: str(error)},
    )


SaveStopped = Callable[[int, ScenarioStop | None], Awaitable[None]]
"""Saves why Orbit stopped working on the scenario of the id given, in the same change that
checks it's still in the stop's scope, none clearing it, with the ``stopped`` step of its
history a new stop takes; a save that fails is noted on the span current, never raised."""


async def save_stopped(
    scenarios: Scenarios, clock: Clock, scenario_id: int, stop: ScenarioStop | None
) -> None:
    """Save ``stop`` for the scenario ``scenario_id`` of ``scenarios`` at the ``clock``'s time,
    as :data:`SaveStopped` says."""
    at = clock()

    def mark(stored: StoredScenario) -> StoredScenario:
        return take_stopped_step(stored, stop, at)

    try:
        await scenarios.change(scenario_id, mark)
    except StoreFailed as error:
        note_unsaved(scenario_id, error)


RecordQueued = Callable[[int, str], Awaitable[None]]
"""Records in the history of the scenario of the id given that the task of the id given was
queued for it; a save that fails is noted on the span current, never raised, leaving the task
queued."""


async def record_queued(
    scenarios: Scenarios, clock: Clock, kind: QueuedStepKind, scenario_id: int, task_id: str
) -> None:
    """Add the step of ``kind`` for the task ``task_id``, queued for the scenario
    ``scenario_id`` of ``scenarios``, at the ``clock``'s time, as :data:`RecordQueued` says."""
    step = build_step(clock(), kind, task_id)
    try:
        await scenarios.add_steps(scenario_id, (step,))
    except StoreFailed as error:
        note_unsaved(scenario_id, error)


def note_unrecorded(scenario_id: int, reason: UnrecordedReason) -> None:
    current_span().event(
        SpanEventName.SCENARIO_UNRECORDED,
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_REASON: reason},
    )


def note_flaky(scenario_id: int) -> None:
    current_span().event(SpanEventName.SCENARIO_FLAKY, {AttributeKey.SCENARIO_ID: scenario_id})


def note_unrepaired(scenario_id: int) -> None:
    current_span().event(SpanEventName.SCENARIO_UNREPAIRED, {AttributeKey.SCENARIO_ID: scenario_id})


def refuse_scenario_call(refusal: str, scenario_id: int | None = None) -> Reply:
    record_scenario_call("refused", scenario_id)
    return Reply(refusal, is_error=True)


def reply_unknown_scenario(scenario_id: int) -> Reply:
    record_scenario_call("unknown", scenario_id)
    return Reply(word_unknown_scenario(scenario_id), is_error=True)


def reply_unread(reason: str, scenario_id: int) -> Reply:
    record_scenario_call("unread", scenario_id)
    return Reply(reason, is_error=True)


def reply_unsaved(reason: str, scenario_id: int | None = None) -> Reply:
    record_scenario_call("unsaved", scenario_id)
    return Reply(reason, is_error=True)


async def load_scenario_or_reply(scenarios: Scenarios, scenario_id: int) -> LoadedScenario | Reply:
    """The scenario ``scenario_id`` as the store holds it, or the error reply, recorded on the
    span current, for one the store can't read or the session hasn't."""
    try:
        loaded = await scenarios.load(scenario_id)
    except ReadFailed as error:
        return reply_unread(word_scenario_unloaded(scenario_id, str(error)), scenario_id)
    if loaded is None:
        return reply_unknown_scenario(scenario_id)
    return loaded


@dataclass(frozen=True)
class ScenarioCopies:
    """Reads a scenario's files from an agent's copy: ``checkouts`` reads them as the copy
    changed them since the commit it shares with the ``tree``'s base."""

    tree: CoderTree
    checkouts: Checkouts

    async def read(self, copy_root: str, names: Sequence[str]) -> CopyChanges | FilesTooLarge:
        """The files among ``names`` the copy at ``copy_root`` changed, with their text, or their
        size past :data:`MAX_PROOF_BYTES`. Raises :class:`TreeFailed` when git can't read them,
        one isn't a regular file of the copy's own, or one isn't text."""
        base = await self.tree.base_commit()
        return await self.checkouts.read_files(copy_root, base, names, MAX_PROOF_BYTES)


@dataclass(frozen=True)
class ScenarioHeard:
    """What hears the scenario tools: ``proposed`` each proposal stored, ``saved`` each save
    that succeeds."""

    proposed: Callable[[], Awaitable[None]]
    saved: Callable[[], Awaitable[None]]


class ScenarioTools:
    """The scenario tools' answers over the open session's ``scenarios``: proposals are of the
    session ``session`` names, written at the ``clock``'s time, and files are read through
    ``copies``, none being saved without them; ``heard`` hears each proposal and save that
    succeeds."""

    def __init__(
        self,
        scenarios: Scenarios,
        session: Callable[[], str],
        clock: Callable[[], datetime],
        copies: ScenarioCopies | None,
        heard: ScenarioHeard,
    ) -> None:
        self._scenarios = scenarios
        self._session = session
        self._clock = clock
        self._copies = copies
        self._heard = heard

    async def propose(
        self, proposal: ScenarioProposal, author: str, link: LinkScenario = ignore_awaited
    ) -> Reply:
        """Store ``proposal``, written by ``author``, and hand its id to ``link``, by default
        linking it to no task; a proposal refused or left unsaved links nothing."""
        scenario = Scenario(
            session_id=self._session(),
            title=proposal.title,
            sentence=proposal.sentence,
            interface=proposal.interface,
            needs=proposal.needs,
            author=author,
            at=self._clock(),
            without=proposal.without,
            adds=proposal.adds,
        )
        try:
            stored = await self._scenarios.add(scenario)
        except StoreFailed as error:
            return reply_unsaved(word_scenario_unproposed(str(error)))
        if isinstance(stored, ScenarioRefused):
            return refuse_scenario_call(stored.reason)
        record_scenario_call("proposed", stored.id)
        await link(stored.id)
        await self._heard.proposed()
        return Reply(word_scenario_proposed(stored))

    async def save(self, save: ScenarioSave, copy_root: str, task_id: str) -> Reply:
        """Save the files ``save`` names, read from the copy at ``copy_root``, and its command,
        as the writer's task ``task_id`` wrote them; refused for a scenario the session hasn't,
        and nothing changed when they can't be read or stored."""
        scenario_id = save.scenario
        if self._scenarios.find(scenario_id) is None:
            return reply_unknown_scenario(scenario_id)
        files = await self._read_files(save, copy_root)
        if isinstance(files, Reply):
            return files
        written = ScenarioFiles(files, save.command)
        return await self._save_files(scenario_id, written, task_id)

    async def _read_files(self, save: ScenarioSave, copy_root: str) -> dict[str, str] | Reply:
        if self._copies is None:
            return refuse_scenario_call(NO_COPY, save.scenario)
        try:
            copy = await self._copies.read(copy_root, save.files)
        except TreeFailed as error:
            return reply_unread(word_scenario_unread(str(error)), save.scenario)
        keyed = (
            ScenarioRefused(word_copy_size(copy.size, "scenario"))
            if isinstance(copy, FilesTooLarge)
            else key_scenario_files(save.files, copy.files)
        )
        if isinstance(keyed, ScenarioRefused):
            return refuse_scenario_call(keyed.reason, save.scenario)
        return keyed

    async def _save_files(self, scenario_id: int, written: ScenarioFiles, task_id: str) -> Reply:
        step = build_step(self._clock(), WRITTEN_STEP, task_id)
        try:
            changed = await self._scenarios.save_files(scenario_id, written, step)
        except StoreFailed as error:
            return reply_unsaved(word_scenario_unsaved(scenario_id, str(error)), scenario_id)
        if isinstance(changed, ScenarioRefused):
            return refuse_scenario_call(changed.reason, scenario_id)
        record_scenario_call("saved", scenario_id)
        await self._heard.saved()
        return Reply(word_scenario_saved(scenario_id, len(written.files)))

    def list(self) -> Reply:
        record_scenario_call("listed")
        return Reply(word_scenario_list(self._scenarios.stored))

    async def read(self, scenario_id: int) -> Reply:
        """The scenario ``scenario_id`` with its files and command as saved, read from the
        store."""
        loaded = await load_scenario_or_reply(self._scenarios, scenario_id)
        if isinstance(loaded, Reply):
            return loaded
        record_scenario_call("read", scenario_id)
        return Reply(word_scenario(loaded))


class ScenarioProposals:
    """One agent's ``propose_scenario`` calls, at most :data:`MAX_SCENARIO_PROPOSALS` of them: a
    proposal counts from when it's taken, so calls at once share the limit, and one the tools
    refuse doesn't count."""

    def __init__(self) -> None:
        self._count = 0

    async def propose(
        self,
        tools: ScenarioTools | None,
        arguments: Mapping[str, Any],
        tasks: Collection[str],
        author: str,
        link: LinkScenario,
    ) -> Reply:
        """Propose the scenario ``arguments`` give through ``tools``, written by ``author``, its
        needs among ``tasks``, the ids of the tasks on the board, its id handed to ``link``; or
        say why it's refused."""
        if tools is None:
            return refuse_scenario_call(NO_SCENARIO_TOOLS)
        proposal = read_scenario_proposal(arguments, tasks)
        if isinstance(proposal, ArgumentsRefused):
            return refuse_scenario_call(proposal.text)
        refusal = refuse_scenario_proposal(self._count)
        if refusal is not None:
            return refuse_scenario_call(refusal)
        self._count += 1
        reply = await tools.propose(proposal, author, link)
        if reply.is_error:
            self._count -= 1
        return reply
