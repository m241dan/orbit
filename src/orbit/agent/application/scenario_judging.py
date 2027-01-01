from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, assert_never

from orbit.agent.application.ports import Publish, Reply, StoreFailed
from orbit.agent.application.scenario_tools import (
    load_scenario_or_reply,
    note_unsaved,
    record_scenario_call,
    refuse_scenario_call,
    reply_unsaved,
)
from orbit.agent.application.scenario_writing import NoWriter, ScenarioRepairs, queue_triggered
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role, find_enabled_role, read_availability, role_task
from orbit.agent.domain.scenario_judging import (
    ArbiterVerdict,
    FixPolicy,
    JudgementStale,
    ScenarioJudgement,
    act_on_judged,
    count_arbiters,
    count_fix,
    decide_arbiter,
    decide_fix,
    find_fixed_scenario,
    find_scenario_plans,
    find_stale,
    is_failure_over,
    list_retired_work,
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
    word_retired_work,
    word_scenario_fix,
)
from orbit.agent.domain.scenario_tools import word_scenario_unsaved
from orbit.agent.domain.scenario_writing import word_disputed_repair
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
    Notice,
    TaskOrigin,
    TaskSpec,
    TaskState,
)

type _NoticeKind = Literal["arbiters", "fixes", "no_coder", "unwritten"]

_FAILURE_NOTICES: Final[tuple[_NoticeKind, ...]] = ("fixes", "no_coder", "unwritten")


@dataclass(frozen=True)
class JudgingParts:
    """What :class:`ScenarioJudging` works with: the session's ``tasks`` and ``scenarios``, the
    ``roles`` as configured now, ``kick`` to start a role's lane, ``repairs`` to send a scenario
    back to its writer and say whether one is enabled, ``publish`` for the owner's notices, and
    ``fallback_fixes``, the fixes a scenario may take, as verification has it now."""

    tasks: Tasks
    scenarios: Scenarios
    roles: Callable[[], Mapping[str, Role]]
    kick: Callable[[str], None]
    repairs: ScenarioRepairs
    publish: Publish
    fallback_fixes: Callable[[], int]


class ScenarioJudging:
    """Owns arbiters' and fixes' tasks for confirmed scenario failures; tells the owner once of
    each cap or missing role a failure meets."""

    def __init__(self, parts: JudgingParts) -> None:
        self._parts = parts
        self._told: frozenset[tuple[_NoticeKind, int]] = frozenset()
        self._unacted: Mapping[int, ArbiterVerdict] = {}

    async def hear_confirmed(self, scenario_ids: Sequence[int]) -> None:
        held = (self._parts.scenarios.find(scenario_id) for scenario_id in scenario_ids)
        for stored in held:
            if stored is not None:
                await self.queue_arbiter(stored)

    def hear_changed(self, stored: StoredScenario) -> None:
        if not is_failure_over(stored):
            return
        self._forget_unacted(stored.id)
        self._told = self._told - {(kind, stored.id) for kind in _FAILURE_NOTICES}

    async def queue_arbiter(self, stored: StoredScenario) -> None:
        role = self._find_role(ARBITER)
        if role is None:
            return
        tasks = self._parts.tasks.board.tasks
        policy = self._read_fix_policy(self._find_role(CODER))
        unacted = self._unacted.get(stored.id)
        match decide_arbiter(stored, tasks, policy, unacted, self._parts.repairs.read_writer()):
            case "queue":
                self._forget_unacted(stored.id)
                prompt = word_arbiter_prompt(stored, find_scenario_plans(stored, tasks))
                await self._queue(role_task(ARBITER, role, prompt), SCENARIO_ORIGIN, stored.id)
            case "capped":
                capped = word_arbiters_capped(stored, count_arbiters(stored.id, tasks))
                await self._tell_once("arbiters", stored.id, capped)
            case "going" | "held" | "unneeded":
                return
            case unexpected:
                assert_never(unexpected)

    async def hear_retired(self, scenario_id: int) -> tuple[TaskState, ...]:
        """Cancel the arbiters' and fixes' tasks still waiting to start for the scenario
        ``scenario_id``, now retired, in one change of the list, returning them cancelled."""
        tasks = self._parts.tasks
        reason = word_retired_work(scenario_id)

        def cancel(board: TaskBoard) -> tuple[TaskState, ...]:
            retired = list_retired_work(scenario_id, board.tasks)
            for task_id in retired:
                board.finish(task_id, "cancelled", tasks.now(), reason)
            return tuple(board.get(task_id) for task_id in retired)

        return await tasks.change(cancel)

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
            note_unsaved(scenario_id, error)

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
            return refuse_scenario_call(refusal, judgement.scenario)
        try:
            acted = await self._act(judgement, loaded.stored)
        except StoreFailed as error:
            unsaved = word_scenario_unsaved(judgement.scenario, str(error))
            return reply_unsaved(unsaved, judgement.scenario)
        if acted is not None:
            return acted
        record_scenario_call("judged", judgement.scenario)
        return Reply(word_judged(judgement))

    async def _load(self, scenario_id: int) -> LoadedScenario | Reply:
        loaded = await load_scenario_or_reply(self._parts.scenarios, scenario_id)
        if isinstance(loaded, Reply) or not is_retired(loaded.stored):
            return loaded
        return refuse_scenario_call(refuse_retired(loaded.stored).reason, scenario_id)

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
                await self._hold("code", "no_coder", stored.id, word_fix_unstaffed(stored))
                return None

    async def _queue_fix(self, stored: StoredScenario, words: str, coder: Role) -> Reply | None:
        counted = await self._change_judged(stored.id, count_fix)
        if not isinstance(counted, StoredScenario):
            return counted
        plans = find_scenario_plans(counted, self._parts.tasks.board.tasks)
        prompt = word_scenario_fix(counted, words, plans)
        await self._queue(role_task(CODER, coder, prompt), SCENARIO_FIX_ORIGIN, counted.id)
        return None

    async def _hold(
        self, verdict: ArbiterVerdict, kind: _NoticeKind, scenario_id: int, message: str
    ) -> None:
        self._unacted = {**self._unacted, scenario_id: verdict}
        await self._tell_once(kind, scenario_id, message)

    async def _tell_once(self, kind: _NoticeKind, scenario_id: int, message: str) -> None:
        if (kind, scenario_id) in self._told:
            return
        self._told = self._told | {(kind, scenario_id)}
        await self._parts.publish(Notice(message=message))

    def _forget_unacted(self, scenario_id: int) -> None:
        self._unacted = {
            held: verdict for held, verdict in self._unacted.items() if held != scenario_id
        }

    async def _dispute(self, stored: StoredScenario, words: str) -> Reply | None:
        async def dispute(scenario_id: int) -> StoredScenario | Reply:
            return await self._change_judged(scenario_id, dispute_scenario)

        def word_prompt(disputed: StoredScenario) -> str:
            return word_disputed_repair(disputed, words)

        sent = await self._parts.repairs.dispute_and_send(stored, dispute, word_prompt)
        match sent:
            case NoWriter():
                message = word_dispute_unstaffed(stored, words)
                await self._hold("scenario", "unwritten", stored.id, message)
                return None
            case StoredScenario():
                return None
            case Reply():
                return sent
            case unexpected:
                assert_never(unexpected)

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
        await self._queue(role_task(ARBITER, arbiter, prompt), SCENARIO_ORIGIN, answered.id)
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
                return refuse_scenario_call(changed.reason, scenario_id)
            case JudgementStale():
                return _reply_stale(changed)
            case unexpected:
                assert_never(unexpected)

    def _read_fix_policy(self, coder: Role | None) -> FixPolicy:
        return FixPolicy(self._parts.fallback_fixes(), read_availability(coder))

    def _find_role(self, name: str) -> Role | None:
        return find_enabled_role(self._parts.roles(), name)

    async def _queue(self, task: TaskSpec, origin: TaskOrigin, scenario_id: int) -> None:
        await queue_triggered(self._parts.tasks, self._parts.kick, task, origin, (scenario_id,))


def _reply_stale(stale: JudgementStale) -> Reply:
    record_scenario_call("stale", stale.scenario_id)
    return Reply(word_judgement_stale(stale))
