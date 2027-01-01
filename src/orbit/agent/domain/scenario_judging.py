from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import RoleAvailability
from orbit.agent.domain.scenario_tools import read_scenario_id
from orbit.agent.domain.scenario_writing import (
    find_plan_records,
    is_on_scenario,
    word_plan_paths,
)
from orbit.agent.domain.scenarios import (
    ArbiterVerdict,
    LoadedScenario,
    ScenarioRefused,
    ScenarioVerdict,
    StoredScenario,
    count_scenario_fix,
    is_retired,
    keep_verdict,
    mark_stopped,
    refuse_retired,
    wait_scenario,
)
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import (
    APPROVED_SCENARIO,
    ARBITER,
    FAILING_SCENARIO,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    UNSETTLED_STATUSES,
    TaskState,
    extract_title,
)
from orbit.protocol.scenarios import name_scenario, parse_scenario_name

type ArbiterNext = Literal["queue", "going", "capped", "held", "unneeded"]
type FixNext = Literal["queue", "capped", "no_coder"]

VERDICTS: Final[tuple[ArbiterVerdict, ...]] = ("code", "scenario", "unclear")
MAX_JUDGEMENT_CHARACTERS: Final = 2000
MIN_QUOTED_CHARACTERS: Final = 16
SPARE_ARBITERS: Final = 2

NO_VERDICT = 'Give the verdict as "code", "scenario" or "unclear".'
NO_WORDS = f"Word your judgement, in at most {MAX_JUDGEMENT_CHARACTERS} characters."
QUOTED = "Word it by behaviour: your text repeats the scenario's files or output."
HIDDEN_FIX = (
    "A hidden scenario checks this behaviour through the declared interface; you can't see it."
    " Fix the code so the behaviour holds, with your own tests of it; the scenario runs again"
    " when your work lands."
)
FIX_DONE = "- The behaviour holds as the sentence says, pinned by your tests."
NOT_ARBITER = "This task judges no hidden scenario."
NO_CODER_STOPPED = "No coder is enabled to fix it."
NO_WRITER_STOPPED = "No scenario writer is enabled to repair it."
ARBITER_HEAD_PREFIX: Final = "Judge hidden scenario "
_RETIRED_HEAD: Final = "Cancelled: "
_RETIRED_TAIL: Final = " was retired"
_JUDGING_ORIGINS: Final = frozenset({SCENARIO_ORIGIN, SCENARIO_FIX_ORIGIN})


@dataclass(frozen=True)
class JudgementStale:
    """The judged scenario ``scenario_id`` needs no verdict now: it isn't approved and failing,
    or a fix for it is going."""

    scenario_id: int


@dataclass(frozen=True)
class FixPolicy:
    """The fixes a scenario may take, ``limit``, and whether a coder is enabled to make them,
    ``coder``."""

    limit: int
    coder: RoleAvailability


@dataclass(frozen=True)
class ScenarioJudgement:
    """The arbiter's ``verdict`` on the scenario ``scenario``: which side is wrong, the code or
    the scenario, in its ``words``, or that the requirement is unclear, its ``words`` then the
    question for the owner."""

    scenario: int
    verdict: ArbiterVerdict
    words: str


def read_judgement(arguments: Mapping[str, Any]) -> ScenarioJudgement | ArgumentsRefused:
    scenario = read_scenario_id(arguments, "scenario")
    if isinstance(scenario, ArgumentsRefused):
        return scenario
    verdict = _read_verdict(arguments)
    if verdict is None:
        return ArgumentsRefused(NO_VERDICT)
    words = read_text(arguments, "words").strip()
    if not words or len(words) > MAX_JUDGEMENT_CHARACTERS:
        return ArgumentsRefused(NO_WORDS)
    return ScenarioJudgement(scenario, verdict, words)


def _read_verdict(arguments: Mapping[str, Any]) -> ArbiterVerdict | None:
    given = read_text(arguments, "verdict")
    return next((known for known in VERDICTS if known == given), None)


def find_quoted(words: str, files: Mapping[str, str], output: str | None) -> tuple[str, ...]:
    """Each line of ``files`` or ``output`` that ``words`` repeats, once: a line counts when it
    holds at least :data:`MIN_QUOTED_CHARACTERS` characters besides spaces."""
    texts = (*files.values(), *(() if output is None else (output,)))
    return tuple(dict.fromkeys(line for line in _list_lines(texts) if line in words))


def _list_lines(texts: Sequence[str]) -> list[str]:
    stripped = (line.strip() for text in texts for line in text.splitlines())
    return [line for line in stripped if _is_long(line)]


def _is_long(line: str) -> bool:
    return len("".join(line.split())) >= MIN_QUOTED_CHARACTERS


def refuse_quoting(words: str, loaded: LoadedScenario) -> str | None:
    """Why ``words`` can't be the arbiter's on ``loaded``, or none: they may repeat its sentence
    and interface, which the coders see, but no other line of its files or last output."""
    scenario = loaded.stored.scenario
    quoted = find_quoted(words, loaded.written.files, loaded.last_output)
    hidden = [
        line for line in quoted if line not in scenario.sentence and line not in scenario.interface
    ]
    return QUOTED if hidden else None


def decide_arbiter(
    stored: StoredScenario,
    tasks: Sequence[TaskState],
    policy: FixPolicy,
    unacted: ArbiterVerdict | None,
    writer: RoleAvailability,
) -> ArbiterNext:
    """What ``stored`` gets next; ``unacted`` is its last verdict left unacted, held until
    ``policy`` gives a fix or ``writer`` can repair it."""
    if not _is_approved_failing(stored):
        return "unneeded"
    if _is_going(stored.id, tasks):
        return "going"
    if count_arbiters(stored.id, tasks) >= find_arbiter_limit(policy.limit):
        return "capped"
    return "held" if _is_held(stored, policy, unacted, writer) else "queue"


def _is_going(scenario_id: int, tasks: Sequence[TaskState]) -> bool:
    return any(is_judging(state, scenario_id) or is_fixing(state, scenario_id) for state in tasks)


def _is_held(
    stored: StoredScenario,
    policy: FixPolicy,
    unacted: ArbiterVerdict | None,
    writer: RoleAvailability,
) -> bool:
    match unacted:
        case "code":
            return decide_fix(stored, policy) != "queue"
        case "scenario":
            return writer == "missing"
        case _:
            return False


def find_arbiter_limit(fixes: int) -> int:
    """The arbiters a scenario that may take ``fixes`` fixes gets: one to judge each fix, and
    :data:`SPARE_ARBITERS` more for those that end without a verdict acted on."""
    return fixes + SPARE_ARBITERS


def count_arbiters(scenario_id: int, tasks: Sequence[TaskState]) -> int:
    """How many of ``tasks``, settled or not, are arbiters' tasks judging ``scenario_id``."""
    head = _word_arbiter_head(scenario_id)
    return sum(
        1 for state in tasks if _is_arbiter_task(state) and is_on_scenario(state, scenario_id, head)
    )


def find_stale(stored: StoredScenario, tasks: Sequence[TaskState]) -> JudgementStale | None:
    """Why a verdict on ``stored`` can't be acted on now, or none: it must still be approved and
    failing, with none of ``tasks`` fixing it; arbiters' tasks, the judging one's included, don't
    count."""
    needed = _is_approved_failing(stored) and not any(
        is_fixing(state, stored.id) for state in tasks
    )
    return None if needed else JudgementStale(stored.id)


def _is_approved_failing(stored: StoredScenario) -> bool:
    scenario = stored.scenario
    return scenario.approval == APPROVED_SCENARIO and scenario.status == FAILING_SCENARIO


def is_failure_over(stored: StoredScenario) -> bool:
    """Whether the failure a verdict on ``stored`` judged is over: it's no longer approved and
    failing, as once it passes, is disputed, edited or retired."""
    return not _is_approved_failing(stored)


def act_on_judged(
    stored: StoredScenario,
    tasks: Sequence[TaskState],
    verdict: ScenarioVerdict,
    act: Callable[[StoredScenario], StoredScenario | ScenarioRefused],
) -> StoredScenario | ScenarioRefused | JudgementStale:
    """``stored`` changed by ``act`` on its ``verdict``, which it keeps, refused once it's
    retired, and left stale when :func:`find_stale` finds it so among ``tasks``."""
    if is_retired(stored):
        return refuse_retired(stored)
    stale = find_stale(stored, tasks)
    if stale is not None:
        return stale
    acted = act(stored)
    return acted if isinstance(acted, ScenarioRefused) else keep_verdict(acted, verdict)


def decide_fix(stored: StoredScenario, policy: FixPolicy) -> FixNext:
    """Whether the code ``stored`` found wrong gets a fix task: not once it has taken
    ``policy``'s limit, nor while no coder is enabled to make it."""
    if stored.scenario.fix_attempts >= policy.limit:
        return "capped"
    return "queue" if policy.coder == "enabled" else "no_coder"


def is_judging(state: TaskState, scenario_id: int) -> bool:
    """Whether ``state`` is an arbiter's task, pending or running, judging ``scenario_id``."""
    return (
        _is_arbiter_task(state)
        and state.status in UNSETTLED_STATUSES
        and is_on_scenario(state, scenario_id, _word_arbiter_head(scenario_id))
    )


def _is_arbiter_task(state: TaskState) -> bool:
    return state.task.role == ARBITER and state.origin == SCENARIO_ORIGIN


def is_fixing(state: TaskState, scenario_id: int) -> bool:
    """Whether ``state`` is a fix task, pending or running, for the code ``scenario_id`` found
    wrong."""
    return (
        state.origin == SCENARIO_FIX_ORIGIN
        and state.status in UNSETTLED_STATUSES
        and is_on_scenario(state, scenario_id, _word_fix_head(scenario_id))
    )


def list_retired_work(scenario_id: int, tasks: Sequence[TaskState]) -> tuple[str, ...]:
    """The ids of the arbiters' and fixes' tasks among ``tasks`` still waiting to start for
    ``scenario_id``, which retiring it cancels; one already running carries on, and what it
    reports finds the scenario retired."""
    return tuple(
        state.id
        for state in tasks
        if state.status == "pending"
        and (is_judging(state, scenario_id) or is_fixing(state, scenario_id))
    )


def word_retired_work(scenario_id: int) -> str:
    return f"{_RETIRED_HEAD}{name_scenario(scenario_id)}{_RETIRED_TAIL}"


def is_retired_work(state: TaskState) -> bool:
    """Whether ``state`` is an arbiter's or a fix's task cancelled as its scenario was retired,
    which never runs again."""
    if state.status != "cancelled" or state.origin not in _JUDGING_ORIGINS:
        return False
    named = state.reason.removeprefix(_RETIRED_HEAD).removesuffix(_RETIRED_TAIL)
    scenario_id = parse_scenario_name(named)
    return scenario_id is not None and state.reason == word_retired_work(scenario_id)


def find_fixed_scenario(state: TaskState, scenarios: Sequence[StoredScenario]) -> int | None:
    """The scenario of ``scenarios`` whose fix task ``state`` is, if it is one."""
    if state.origin != SCENARIO_FIX_ORIGIN:
        return None
    found = (
        stored.id
        for stored in scenarios
        if is_on_scenario(state, stored.id, _word_fix_head(stored.id))
    )
    return next(found, None)


def count_fix(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    """``stored`` with one more fix counted, as its fix is queued, so no longer stopped on;
    refused once it's retired."""
    if is_retired(stored):
        return refuse_retired(stored)
    return mark_stopped(count_scenario_fix(stored), None)


def reopen_fixed(stored: StoredScenario) -> StoredScenario:
    """``stored`` once a fix for it lands: waiting if it was failing, so its next failure is
    confirmed afresh."""
    return wait_scenario(stored) if stored.scenario.status == FAILING_SCENARIO else stored


def find_scenario_plans(stored: StoredScenario, tasks: Sequence[TaskState]) -> tuple[str, ...]:
    """The plan records the prompts of the tasks ``stored`` needs name, among ``tasks``."""
    needs = stored.scenario.needs
    return find_plan_records([state.task.prompt for state in tasks if state.id in needs])


def _word_arbiter_head(scenario_id: int) -> str:
    return f"{ARBITER_HEAD_PREFIX}{name_scenario(scenario_id)}:"


def read_judged_scenario(state: TaskState) -> int | None:
    """The scenario the arbiter's task ``state`` judges, by its ``scenarios``, or, for one saved
    before they were kept, by its prompt's title; none when it isn't one."""
    if state.scenarios:
        return state.scenarios[0] if state.task.role == ARBITER else None
    title = extract_title(state.task.prompt)
    if not title.startswith(ARBITER_HEAD_PREFIX):
        return None
    name, colon, _ = title.removeprefix(ARBITER_HEAD_PREFIX).partition(":")
    return parse_scenario_name(name) if colon else None


def refuse_judging(state: TaskState | None, scenario_id: int) -> str | None:
    """Why the task ``state`` can't judge the scenario ``scenario_id``, or none: an arbiter
    judges only the scenario it was queued for, and a task off the board judges none."""
    judged = None if state is None else read_judged_scenario(state)
    if judged is None:
        return NOT_ARBITER
    if judged != scenario_id:
        return f"This task judges {name_scenario(judged)} only, not {name_scenario(scenario_id)}."
    return None


def _word_fix_head(scenario_id: int) -> str:
    return f"Make {name_scenario(scenario_id)}'s behaviour hold:"


def word_arbiter_prompt(stored: StoredScenario, plans: Sequence[str]) -> str:
    """The arbiter's prompt to judge ``stored``, whose plan records are ``plans``; it never
    carries the scenario's files nor its output."""
    scenario = stored.scenario
    return "\n\n".join(
        (
            f"{_word_arbiter_head(stored.id)} {scenario.title}",
            f"A second run confirmed {name_scenario(stored.id)}'s failure. Call read_scenario with"
            f" id {stored.id} for its files, command and last output, read the code in your copy,"
            f" and call judge_scenario with scenario {stored.id} and your verdict.",
            f"Sentence: {scenario.sentence}",
            f"Interface: {scenario.interface}",
            word_plan_paths(plans),
        )
    )


def word_answered_arbiter_prompt(
    stored: StoredScenario, plans: Sequence[str], question: str, answer: str
) -> str:
    """The arbiter's prompt to judge ``stored`` again, as :func:`word_arbiter_prompt` words it,
    with the owner's ``answer`` to the arbiter's ``question``."""
    answered = f'The owner answered your question "{question}": {answer}'
    return f"{word_arbiter_prompt(stored, plans)}\n\n{answered}"


def word_scenario_fix(stored: StoredScenario, words: str, plans: Sequence[str]) -> str:
    """The coder's prompt to make ``stored``'s behaviour hold, worded by the arbiter's checked
    ``words``, with the plan records ``plans``; it never carries the scenario's files nor its
    output."""
    scenario = stored.scenario
    return "\n\n".join(
        (
            f"{_word_fix_head(stored.id)} {scenario.title}",
            f"Where\n{word_plan_paths(plans)}",
            "\n".join(
                (
                    "Change",
                    f"- Sentence: {scenario.sentence}",
                    f"- Interface: {scenario.interface}",
                    f"- What the code does wrong: {words}",
                    f"- {HIDDEN_FIX}",
                )
            ),
            f"Done\n{FIX_DONE}",
        )
    )


def word_judged(judgement: ScenarioJudgement) -> str:
    return f"Judged {name_scenario(judgement.scenario)}: {judgement.verdict}."


def word_judgement_stale(stale: JudgementStale) -> str:
    return (
        f"{name_scenario(stale.scenario_id)} needs no verdict now: it isn't failing, or a fix"
        " for it is going."
    )


def word_fix_capped(stored: StoredScenario) -> str:
    return (
        f"{name_scenario(stored.id)} still fails after {stored.scenario.fix_attempts} fixes,"
        f" so Orbit has stopped fixing it: {stored.scenario.sentence}"
    )


def word_fixes_stopped(stored: StoredScenario) -> str:
    return f"Orbit stopped fixing it after {stored.scenario.fix_attempts} fixes."


def word_arbiters_capped(stored: StoredScenario, arbiters: int) -> str:
    return (
        f"{name_scenario(stored.id)} still fails after {arbiters} arbiters, so Orbit has stopped"
        f" judging it: {stored.scenario.sentence}"
    )


def word_arbiters_stopped(arbiters: int) -> str:
    return f"Orbit stopped judging it after {arbiters} arbiters."


def word_question_waiting(stored: StoredScenario, question: str) -> str:
    return (
        f"{name_scenario(stored.id)} waits for your answer, as its requirement is unclear:"
        f" {question}"
    )


def word_fix_unstaffed(stored: StoredScenario) -> str:
    return (
        f"{name_scenario(stored.id)} still fails, and no coder is enabled to fix it:"
        f" {stored.scenario.sentence}"
    )


def word_dispute_unstaffed(stored: StoredScenario, words: str) -> str:
    return (
        f"The arbiter found {name_scenario(stored.id)} wrong, and no scenario writer is enabled"
        f" to repair it: {words}"
    )
