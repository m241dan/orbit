from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from orbit.agent.application.ports import HeldScenarios, Publish, ReadFailed, StoreFailed
from orbit.agent.application.scenario_tools import (
    RecordQueued,
    SaveStopped,
    note_unrepaired,
    note_unsaved,
)
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.proofs import Proof, ProofFiling, StoredProof, is_filed_proof
from orbit.agent.domain.reviews import Finding
from orbit.agent.domain.roles import (
    Role,
    RoleAvailability,
    find_enabled_role,
    read_availability,
    role_task,
)
from orbit.agent.domain.scenario_writing import (
    REPAIRS_STOPPED,
    HeldPlan,
    RepairNext,
    decide_repair,
    find_late_lines,
    find_phase_lines,
    find_plan_records,
    find_plan_texts,
    is_background_task,
    is_starting_scenario,
    list_affected_scenarios,
    word_interface_repair,
    word_late_title,
    word_phase_title,
    word_proof_scenario,
    word_proof_scenarios_unread,
    word_repair_capped,
    word_scenario_repair,
    word_writer_prompt,
)
from orbit.agent.domain.scenarios import ScenarioStop, StoredScenario, dispute_scenario
from orbit.execution import ignore_awaited
from orbit.protocol import (
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    Notice,
    TaskOrigin,
    TaskSpec,
    TaskState,
    extract_title,
)
from orbit.tracing import current_span


class ScenarioWriting:
    """Queues one scenario writer's task beside each phase's tasks, at the end of the board and
    unarmed, so neither the coders nor the phase wait for it. Its prompt carries the plan the
    session holds when the phase is queued: the record's text from the tasks' proposals and the
    lines of the ``scenarios`` proposed for them, so a record that hasn't landed still reaches
    the writer. While a phase opens, from its first accept until its writer's task is on the
    board, its tasks are held as :attr:`opening`, so a line approved meanwhile is left to that
    writer. A line found late as it was approved, which no phase's writer lists, gets a writer's
    task of its own. A scenario whose run couldn't start gets a writer's task to repair it, until
    its writes reach the cap; each such task queued is told to :attr:`repair_queued`, which
    ignores it until set."""

    def __init__(
        self,
        tasks: Tasks,
        roles: Callable[[], Mapping[str, Role]],
        kick: Callable[[str], None],
        scenarios: HeldScenarios,
    ) -> None:
        self._tasks = tasks
        self._roles = roles
        self._kick = kick
        self._scenarios = scenarios
        self._opening: frozenset[str] = frozenset()
        self.repair_queued: RecordQueued = ignore_awaited

    @property
    def opening(self) -> frozenset[str]:
        return self._opening

    def open_phase(self, task_ids: Collection[str]) -> None:
        """Hold ``task_ids`` as the tasks of the phase opening, until :meth:`queue_phase` queues
        its writer or this is called again, with none to let them go."""
        self._opening = frozenset(task_ids)

    def is_writing(self, task_id: str) -> bool:
        found = self._tasks.board.find(task_id)
        return found is not None and is_background_task(found)

    async def queue_phase(self, task_ids: Sequence[str], phase: int) -> None:
        self._opening = frozenset()
        role = self._find_writer()
        if role is None:
            return
        board = self._tasks.board
        states = [state for state in map(board.find, task_ids) if state is not None]
        plan = _hold_plan(states, self._scenarios())
        prompt = _word_prompt(word_phase_title(phase), states, plan)
        await self._queue(role_task(SCENARIO_WRITER, role, prompt), _list_ids(plan.lines))

    async def queue_late_lines(self) -> None:
        """Queue one writer's task for the lines :func:`find_late_lines` finds, unless there are
        none or the role is missing or disabled; once queued, it carries them, so another call
        queues none for them."""
        role = self._find_writer()
        if role is None:
            return
        late = find_late_lines(self._scenarios(), self._tasks.board.tasks)
        if late:
            task = role_task(SCENARIO_WRITER, role, self._word_late_prompt(late))
            await self._queue(task, _list_ids(late))

    def _word_late_prompt(self, late: Sequence[StoredScenario]) -> str:
        board = self._tasks.board
        needs = dict.fromkeys(need for stored in late for need in stored.scenario.needs)
        states = [state for state in map(board.find, needs) if state is not None]
        plan = replace(_hold_plan(states, self._scenarios()), lines=tuple(late))
        return _word_prompt(word_late_title(late), states, plan)

    def read_writer(self) -> RoleAvailability:
        return read_availability(self._find_writer())

    def decide_repair(self, stored: StoredScenario) -> RepairNext:
        return self._decide_repair(stored, self._find_writer())

    async def queue_repair(self, stored: StoredScenario, prompt: str) -> RepairNext:
        """Queue a writer's task with ``prompt`` to repair ``stored``, unless one pending or
        running repairs it already, its writes have reached the cap, or the role is missing or
        disabled; returns which of those :func:`decide_repair` found."""
        role = self._find_writer()
        decided = self._decide_repair(stored, role)
        if decided == "queue" and role is not None:
            task_id = await self._queue(role_task(SCENARIO_WRITER, role, prompt), (stored.id,))
            await self.repair_queued(stored.id, task_id)
        return decided

    def _decide_repair(self, stored: StoredScenario, role: Role | None) -> RepairNext:
        return decide_repair(stored, self._tasks.board.tasks, read_availability(role))

    async def queue_proof(self, proof: Proof, finding: Finding, fix_task_id: str) -> None:
        """Queue a writer's task to start a hidden scenario from ``finding``, whose confirmed
        ``proof`` was just given the task ``fix_task_id``, when :func:`is_starting_scenario`
        allows it and the role is present and enabled; the prompt never holds the proof's hidden
        variant."""
        role = self._find_writer()
        allowed = is_starting_scenario(
            proof, finding.title, self._scenarios(), self._tasks.board.tasks
        )
        if role is None or not allowed:
            return
        prompt = word_proof_scenario(
            proof.finding, finding.title, finding.body, tuple(proof.files), fix_task_id
        )
        await self._queue(role_task(SCENARIO_WRITER, role, prompt), ())

    def _find_writer(self) -> Role | None:
        return find_enabled_role(self._roles(), SCENARIO_WRITER)

    async def _queue(self, task: TaskSpec, scenarios: tuple[int, ...]) -> str:
        return await queue_triggered(self._tasks, self._kick, task, SCENARIO_ORIGIN, scenarios)


async def queue_triggered(
    tasks: Tasks,
    kick: Callable[[str], None],
    task: TaskSpec,
    origin: TaskOrigin,
    scenarios: tuple[int, ...],
) -> str:
    """Add ``task`` to the board, working on ``scenarios``, and kick its role; returns its id."""
    task_id = await tasks.change(
        lambda board: board.add_triggered(task, origin, scenarios=scenarios)
    )
    kick(task.role)
    return task_id


TaskProofs = Callable[[str, Collection[str]], Awaitable[Sequence[StoredProof]]]
"""The proofs of the session given whose task is one of those given, confirmed or landed,
oldest first. Raises :class:`ReadFailed` when they can't be read."""

FindFinding = Callable[[str, str], Finding | None]
"""The finding of the batch given with the id given, while its review holds it."""


class ProofScenarios:
    """Hears each filing whose proofs were given their fix task, reads those proofs through
    ``read`` and each one's finding through ``find``, and asks ``writing`` to start a hidden
    scenario from each. Proofs that can't be read are noted on the span current, and start
    nothing."""

    def __init__(self, writing: ScenarioWriting, read: TaskProofs, find: FindFinding) -> None:
        self._writing = writing
        self._read = read
        self._find = find

    async def hear_given(self, filing: ProofFiling) -> None:
        for stored in await self._read_filed(filing):
            finding = self._find(filing.batch, stored.proof.finding)
            if finding is not None:
                await self._writing.queue_proof(stored.proof, finding, filing.task)

    async def _read_filed(self, filing: ProofFiling) -> Sequence[StoredProof]:
        try:
            proofs = await self._read(filing.session_id, (filing.task,))
        except ReadFailed as error:
            current_span().error(word_proof_scenarios_unread(filing.task, str(error)), error)
            return ()
        return [stored for stored in proofs if is_filed_proof(stored.proof, filing)]


@dataclass(frozen=True)
class NoWriter:
    """No writer is enabled to repair the scenario ``scenario_id``, so it was left undisputed."""

    scenario_id: int


class ScenarioRepairs:
    """Sends each scenario whose run couldn't start, or that is disputed, back to its writer
    through ``writing``, and tells the owner with ``publish``, once per scenario, of one whose
    writes reached the cap. Why Orbit stopped on a scenario is saved through :attr:`stop`, which
    ignores it until set: the cap's reason each time a repair meets it, and none as a repair is
    queued."""

    def __init__(self, writing: ScenarioWriting, publish: Publish) -> None:
        self._writing = writing
        self._publish = publish
        self._capped: frozenset[int] = frozenset()
        self.stop: SaveStopped = ignore_awaited

    def read_writer(self) -> RoleAvailability:
        return self._writing.read_writer()

    async def repair(self, stored: StoredScenario) -> None:
        await self._send(stored, word_scenario_repair(stored))

    async def dispute_and_send[T](
        self,
        stored: StoredScenario,
        change: Callable[[int], Awaitable[StoredScenario | T]],
        prompt_for: Callable[[StoredScenario], str],
    ) -> StoredScenario | T | NoWriter:
        """Dispute ``stored`` through ``change`` and send it back to its writer with the prompt
        ``prompt_for`` words for it disputed, returning it disputed or what ``change`` returned
        instead, which sends nothing. With no writer enabled to repair it, it's noted on the span
        current and left as it is, returning :class:`NoWriter`."""
        if self._writing.decide_repair(stored) == "no_writer":
            note_unrepaired(stored.id)
            return NoWriter(stored.id)
        disputed = await change(stored.id)
        if not isinstance(disputed, StoredScenario):
            return disputed
        await self._send(disputed, prompt_for(disputed))
        return disputed

    async def _send(self, stored: StoredScenario, prompt: str) -> None:
        if self._writing.decide_repair(stored) == "queue":
            await self.stop(stored.id, None)
        decided = await self._writing.queue_repair(stored, prompt)
        if decided != "capped":
            return
        await self.stop(stored.id, ScenarioStop(REPAIRS_STOPPED, "live"))
        if stored.id in self._capped:
            return
        self._capped = self._capped | {stored.id}
        await self._publish(Notice(message=word_repair_capped(stored)))


class InterfaceChanges:
    """Disputes each scenario of ``scenarios`` that isn't retired and needs a task that said it
    changed a declared interface, so the triggers its landing fires don't run it, and sends it
    back to its writer through ``repairs``. A scenario no writer can repair, or a dispute whose
    save fails, is noted on the span current, and that scenario left as it is."""

    def __init__(self, scenarios: Scenarios, repairs: ScenarioRepairs) -> None:
        self._scenarios = scenarios
        self._repairs = repairs

    async def hear_landed(self, state: TaskState, changes: Sequence[str]) -> None:
        for stored in list_affected_scenarios(self._scenarios.stored, state.id):
            await self._hear_affected(stored, state.id, changes)

    async def _hear_affected(
        self, stored: StoredScenario, task_id: str, changes: Sequence[str]
    ) -> None:
        def word_prompt(disputed: StoredScenario) -> str:
            return word_interface_repair(disputed, task_id, changes)

        await self._repairs.dispute_and_send(stored, self._dispute, word_prompt)

    async def _dispute(self, scenario_id: int) -> StoredScenario | None:
        try:
            disputed = await self._scenarios.change(scenario_id, dispute_scenario)
        except StoreFailed as error:
            note_unsaved(scenario_id, error)
            return None
        return disputed if isinstance(disputed, StoredScenario) else None


def _hold_plan(states: Sequence[TaskState], scenarios: Sequence[StoredScenario]) -> HeldPlan:
    prompts = [state.task.prompt for state in states]
    lines = find_phase_lines(scenarios, {state.id for state in states})
    return HeldPlan(find_plan_texts(prompts), find_plan_records(prompts), lines)


def _list_ids(lines: Sequence[StoredScenario]) -> tuple[int, ...]:
    return tuple(stored.id for stored in lines)


def _word_prompt(title: str, states: Sequence[TaskState], plan: HeldPlan) -> str:
    tasks = [(state.id, extract_title(state.task.prompt)) for state in states]
    return word_writer_prompt(title, tasks, plan)
