from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, assert_never

from orbit.agent.application.ports import Publish, ReadFailed, Reply, StoreFailed
from orbit.agent.application.scenario_tools import record_scenario_call
from orbit.agent.application.scenario_writing import ScenarioRepairs
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.roles import Role, role_task
from orbit.agent.domain.scenario_judging import (
    FixPolicy,
    JudgementStale,
    ScenarioJudgement,
    ScenarioVerdict,
    Staffing,
    act_on_judged,
    count_arbiters,
    count_fix,
    decide_arbiter,
    decide_fix,
    find_fixed_scenario,
    find_scenario_plans,
    find_stale,
    is_failure_over,
    refuse_quoting,
    reopen_fixed,
    word_answered_arbiter_prompt,
    word_arbiter_prompt,
    word_arbiters_capped,
    word_dispute_unstaffed,
    word_fix_capped,
    word_fix_unstaffed,
    word_judged,
    word_judgement_stale,
    word_question_waiting,
    word_scenario_fix,
)
from orbit.agent.domain.scenario_tools import word_scenario_unloaded, word_scenario_unsaved
from orbit.agent.domain.scenario_writing import WriterRole
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    ScenarioRefused,
    StoredScenario,
    answer_owner,
    ask_owner,
    dispute_scenario,
    is_retired,
    read_question,
    refuse_retired,
    word_unknown_scenario,
)
from orbit.protocol import (
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    Notice,
    TaskOrigin,
    TaskSpec,
    TaskState,
)
from orbit.tracing import AttributeKey, SpanEventName, current_span

type _CapKind = Literal["arbiters", "fixes", "unstaffed", "unwritten"]

_FAILURE_NOTICES: Final[tuple[_CapKind, ...]] = ("fixes", "unstaffed", "unwritten")


@dataclass(frozen=True)
class JudgingParts:
    """What :class:`ScenarioJudging` works with: the session's ``tasks`` and ``scenarios``, the
    ``roles`` as configured now, ``kick`` to start a role's lane, ``repairs`` to send a scenario
    back to its writer, ``publish`` for the owner's notices, and ``fallback_fixes``, the fixes a
    scenario may take, as verification has it now."""

    tasks: Tasks
    scenarios: Scenarios
    roles: Callable[[], Mapping[str, Role]]
    kick: Callable[[str], None]
    repairs: ScenarioRepairs
    publish: Publish
    fallback_fixes: Callable[[], int]


class ScenarioJudging:
    """Queues an arbiter's task for each approved scenario whose failure is confirmed, again on
    each run that finds it still failing, or that is approved while failing, unless one judges or
    fixes it already, its arbiters reach their cap, which the owner is told of once, or the role
    is missing or disabled, and acts on the arbiter's judgement: a coder's fix task worded by
    behaviour, until the scenario's fixes reach the cap, which the owner is told of once, or the
    scenario disputed and sent back to its writer, or disputed while its question waits for the
    owner, who is told, and judged again once answered; with no coder enabled, or no writer
    enabled to repair a disputed scenario, which is then left failing, the owner is told once. A
    ``code`` verdict left unacted holds back the next arbiter until a fix could be queued, and a
    ``scenario`` one until a writer is enabled, or until the failure it judged is over, which
    forgets it and the owner's notices of that failure. A fix that lands leaves its scenario
    waiting, so its next failure is confirmed and judged afresh."""

    def __init__(self, parts: JudgingParts) -> None:
        self._parts = parts
        self._capped: frozenset[tuple[_CapKind, int]] = frozenset()
        self._unacted: Mapping[int, ScenarioVerdict] = {}

    async def hear_confirmed(self, scenario_ids: Sequence[int]) -> None:
        held = (self._parts.scenarios.find(scenario_id) for scenario_id in scenario_ids)
        for stored in held:
            if stored is not None:
                await self.queue_arbiter(stored)

    def hear_changed(self, stored: StoredScenario) -> None:
        if not is_failure_over(stored):
            return
        self._forget_unacted(stored.id)
        self._capped = self._capped - {(kind, stored.id) for kind in _FAILURE_NOTICES}

    async def queue_arbiter(self, stored: StoredScenario) -> None:
        role = self._find_role(ARBITER)
        if role is None:
            return
        tasks = self._parts.tasks.board.tasks
        policy = self._read_fix_policy(self._find_role(CODER))
        unacted = self._unacted.get(stored.id)
        match decide_arbiter(stored, tasks, policy, unacted, self._read_writer()):
            case "queue":
                self._forget_unacted(stored.id)
                prompt = word_arbiter_prompt(stored, find_scenario_plans(stored, tasks))
                await self._queue(role_task(ARBITER, role, prompt), SCENARIO_ORIGIN)
            case "capped":
                capped = word_arbiters_capped(stored, count_arbiters(stored.id, tasks))
                await self._tell_capped("arbiters", stored.id, capped)
            case "going" | "held" | "unneeded":
                return
            case unexpected:
                assert_never(unexpected)

    async def hear_landed(self, state: TaskState) -> None:
        """Leave the scenario whose fix task ``state`` is waiting, if it's failing; a save that
        fails is noted on the span current."""
        scenarios = self._parts.scenarios
        scenario_id = find_fixed_scenario(state, scenarios.stored)
        if scenario_id is None:
            return
        try:
            await scenarios.change(scenario_id, reopen_fixed)
        except StoreFailed as error:
            current_span().event(
                SpanEventName.SCENARIO_UNSAVED,
                {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.ERROR_MESSAGE: str(error)},
            )

    async def judge(self, judgement: ScenarioJudgement) -> Reply:
        """Act on ``judgement``, refused for a scenario the session hasn't or that's retired,
        one the store can't read or save, and words that repeat its files or output, each
        acting on nothing. A scenario no longer approved and failing, or with a fix going, is
        left as it is, with a reply saying so."""
        loaded = await self._load(judgement.scenario)
        if isinstance(loaded, Reply):
            return loaded
        refusal = refuse_quoting(judgement.words, loaded)
        if refusal is not None:
            record_scenario_call("refused", judgement.scenario)
            return Reply(refusal, is_error=True)
        try:
            acted = await self._act(judgement, loaded.stored)
        except StoreFailed as error:
            record_scenario_call("unsaved", judgement.scenario)
            return Reply(word_scenario_unsaved(judgement.scenario, str(error)), is_error=True)
        if acted is not None:
            return acted
        record_scenario_call("judged", judgement.scenario)
        return Reply(word_judged(judgement))

    async def _load(self, scenario_id: int) -> LoadedScenario | Reply:
        try:
            loaded = await self._parts.scenarios.load(scenario_id)
        except ReadFailed as error:
            record_scenario_call("unread", scenario_id)
            return Reply(word_scenario_unloaded(scenario_id, str(error)), is_error=True)
        if loaded is None:
            record_scenario_call("unknown", scenario_id)
            return Reply(word_unknown_scenario(scenario_id), is_error=True)
        if is_retired(loaded.stored):
            return _refuse(scenario_id, refuse_retired(loaded.stored))
        return loaded

    async def _act(self, judgement: ScenarioJudgement, stored: StoredScenario) -> Reply | None:
        stale = find_stale(stored, self._parts.tasks.board.tasks)
        if stale is not None:
            return _reply_stale(stale)
        match judgement.verdict:
            case "code":
                return await self._fix(stored, judgement.words)
            case "scenario":
                return await self._dispute(stored, judgement.words)
            case "unclear":
                return await self._ask(stored, judgement.words)
            case unexpected:
                assert_never(unexpected)

    async def _fix(self, stored: StoredScenario, words: str) -> Reply | None:
        coder = self._find_role(CODER)
        match decide_fix(stored, self._read_fix_policy(coder)):
            case "capped":
                await self._hold("code", "fixes", stored.id, word_fix_capped(stored))
                return None
            case "queue" if coder is not None:
                return await self._queue_fix(stored, words, coder)
            case _:
                await self._hold("code", "unstaffed", stored.id, word_fix_unstaffed(stored))
                return None

    async def _queue_fix(self, stored: StoredScenario, words: str, coder: Role) -> Reply | None:
        counted = await self._change_judged(stored.id, count_fix)
        if not isinstance(counted, StoredScenario):
            return counted
        plans = find_scenario_plans(counted, self._parts.tasks.board.tasks)
        prompt = word_scenario_fix(counted, words, plans)
        await self._queue(role_task(CODER, coder, prompt), SCENARIO_FIX_ORIGIN)
        return None

    async def _hold(
        self, verdict: ScenarioVerdict, kind: _CapKind, scenario_id: int, message: str
    ) -> None:
        self._unacted = {**self._unacted, scenario_id: verdict}
        await self._tell_capped(kind, scenario_id, message)

    async def _tell_capped(self, kind: _CapKind, scenario_id: int, message: str) -> None:
        if (kind, scenario_id) in self._capped:
            return
        self._capped = self._capped | {(kind, scenario_id)}
        await self._parts.publish(Notice(message=message))

    def _forget_unacted(self, scenario_id: int) -> None:
        self._unacted = {
            held: verdict for held, verdict in self._unacted.items() if held != scenario_id
        }

    async def _dispute(self, stored: StoredScenario, words: str) -> Reply | None:
        if self._parts.repairs.decide_repair(stored) == "no_writer":
            current_span().event(
                SpanEventName.SCENARIO_UNREPAIRED, {AttributeKey.SCENARIO_ID: stored.id}
            )
            message = word_dispute_unstaffed(stored, words)
            await self._hold("scenario", "unwritten", stored.id, message)
            return None
        disputed = await self._change_judged(stored.id, dispute_scenario)
        if not isinstance(disputed, StoredScenario):
            return disputed
        await self._parts.repairs.dispute(disputed, words)
        return None

    async def _ask(self, stored: StoredScenario, question: str) -> Reply | None:
        def ask(held: StoredScenario) -> StoredScenario | ScenarioRefused:
            return ask_owner(held, question)

        asked = await self._change_judged(stored.id, ask)
        if not isinstance(asked, StoredScenario):
            return asked
        await self._parts.publish(Notice(message=word_question_waiting(asked, question)))
        return None

    async def answer(self, scenario_id: int, answer: str, arbiter: Role) -> ScenarioRefused | None:
        """Pass the owner's ``answer`` to the question the scenario ``scenario_id`` waits on to
        a new task in the role ``arbiter``, leaving it failing; the caller has checked that role
        may work. Refused, changing nothing, for a scenario the session hasn't, a retired one or
        one with no question waiting; a failed save raises :class:`StoreFailed`, queueing
        nothing."""
        held = self._parts.scenarios.find(scenario_id)
        if held is None:
            return ScenarioRefused(word_unknown_scenario(scenario_id))
        question = read_question(held)
        if isinstance(question, ScenarioRefused):
            return question
        answered = await self._parts.scenarios.change(scenario_id, answer_owner)
        if isinstance(answered, ScenarioRefused):
            return answered
        plans = find_scenario_plans(answered, self._parts.tasks.board.tasks)
        prompt = word_answered_arbiter_prompt(answered, plans, question, answer)
        await self._queue(role_task(ARBITER, arbiter, prompt), SCENARIO_ORIGIN)
        return None

    async def _change_judged(
        self, scenario_id: int, act: Callable[[StoredScenario], StoredScenario | ScenarioRefused]
    ) -> StoredScenario | Reply:
        board = self._parts.tasks.board

        def act_judged(stored: StoredScenario) -> StoredScenario | ScenarioRefused | JudgementStale:
            return act_on_judged(stored, board.tasks, act)

        changed: (
            StoredScenario | ScenarioRefused | JudgementStale
        ) = await self._parts.scenarios.change(scenario_id, act_judged)
        match changed:
            case StoredScenario():
                return changed
            case ScenarioRefused():
                return _refuse(scenario_id, changed)
            case JudgementStale():
                return _reply_stale(changed)
            case unexpected:
                assert_never(unexpected)

    def _read_writer(self) -> WriterRole:
        return "unavailable" if self._find_role(SCENARIO_WRITER) is None else "available"

    def _read_fix_policy(self, coder: Role | None) -> FixPolicy:
        staffing: Staffing = "unstaffed" if coder is None else "staffed"
        return FixPolicy(self._parts.fallback_fixes(), staffing)

    def _find_role(self, name: str) -> Role | None:
        role = self._parts.roles().get(name)
        return role if role is not None and role.enabled else None

    async def _queue(self, task: TaskSpec, origin: TaskOrigin) -> None:
        await self._parts.tasks.change(lambda board: board.add_triggered(task, origin))
        self._parts.kick(task.role)


def _reply_stale(stale: JudgementStale) -> Reply:
    record_scenario_call("stale", stale.scenario_id)
    return Reply(word_judgement_stale(stale))


def _refuse(scenario_id: int, refused: ScenarioRefused) -> Reply:
    record_scenario_call("refused", scenario_id)
    return Reply(refused.reason, is_error=True)
