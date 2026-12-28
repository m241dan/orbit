from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.scenario_tools import read_scenario_id
from orbit.agent.domain.scenario_writing import find_plan_records, word_plan_paths
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    ScenarioRefused,
    StoredScenario,
    count_scenario_fix,
    is_retired,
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
from orbit.protocol.scenarios import name_scenario

type ScenarioVerdict = Literal["code", "scenario"]
type ArbiterNext = Literal["queue", "going", "unneeded"]
type FixNext = Literal["queue", "capped"]

VERDICTS: Final[tuple[ScenarioVerdict, ...]] = ("code", "scenario")
MAX_JUDGEMENT_CHARACTERS: Final = 2000
MIN_QUOTED_CHARACTERS: Final = 16

NO_VERDICT = 'Give the verdict as "code" or "scenario".'
NO_WORDS = f"Word your judgement, in at most {MAX_JUDGEMENT_CHARACTERS} characters."
QUOTED = "Word it by behaviour: your text repeats the scenario's files or output."
HIDDEN_FIX = (
    "A hidden scenario checks this behaviour through the declared interface; you can't see it."
    " Fix the code so the behaviour holds, with your own tests of it; the scenario runs again"
    " when your work lands."
)
FIX_DONE = "- The behaviour holds as the sentence says, pinned by your tests."


@dataclass(frozen=True)
class ScenarioJudgement:
    """The arbiter's ``verdict`` on the scenario ``scenario``: which side is wrong, the code or
    the scenario, in its ``words``."""

    scenario: int
    verdict: ScenarioVerdict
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


def _read_verdict(arguments: Mapping[str, Any]) -> ScenarioVerdict | None:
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


def decide_arbiter(stored: StoredScenario, tasks: Sequence[TaskState]) -> ArbiterNext:
    """Whether ``stored`` gets an arbiter: only once it's approved and failing, and not while one
    of ``tasks`` judges it or fixes it."""
    scenario = stored.scenario
    if scenario.approval != APPROVED_SCENARIO or scenario.status != FAILING_SCENARIO:
        return "unneeded"
    going = any(is_judging(state, stored.id) or is_fixing(state, stored.id) for state in tasks)
    return "going" if going else "queue"


def decide_fix(stored: StoredScenario, limit: int) -> FixNext:
    """Whether the code ``stored`` found wrong gets a fix task: not once it has taken ``limit``."""
    return "capped" if stored.scenario.fix_attempts >= limit else "queue"


def is_judging(state: TaskState, scenario_id: int) -> bool:
    """Whether ``state`` is an arbiter's task, pending or running, judging ``scenario_id``."""
    return (
        state.task.role == ARBITER
        and state.origin == SCENARIO_ORIGIN
        and _is_titled(state, _word_arbiter_head(scenario_id))
    )


def is_fixing(state: TaskState, scenario_id: int) -> bool:
    """Whether ``state`` is a fix task, pending or running, for the code ``scenario_id`` found
    wrong."""
    return state.origin == SCENARIO_FIX_ORIGIN and _is_titled(state, _word_fix_head(scenario_id))


def _is_titled(state: TaskState, head: str) -> bool:
    return state.status in UNSETTLED_STATUSES and extract_title(state.task.prompt).startswith(head)


def find_fixed_scenario(state: TaskState, scenarios: Sequence[StoredScenario]) -> int | None:
    """The scenario of ``scenarios`` whose fix task ``state`` is, if it is one."""
    if state.origin != SCENARIO_FIX_ORIGIN:
        return None
    title = extract_title(state.task.prompt)
    found = (stored.id for stored in scenarios if title.startswith(_word_fix_head(stored.id)))
    return next(found, None)


def count_fix(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
    """``stored`` with one more fix counted, refused once it's retired."""
    return refuse_retired(stored) if is_retired(stored) else count_scenario_fix(stored)


def reopen_fixed(stored: StoredScenario) -> StoredScenario:
    """``stored`` once a fix for it lands: waiting if it was failing, so its next failure is
    confirmed afresh."""
    return wait_scenario(stored) if stored.scenario.status == FAILING_SCENARIO else stored


def find_scenario_plans(stored: StoredScenario, tasks: Sequence[TaskState]) -> tuple[str, ...]:
    """The plan records the prompts of the tasks ``stored`` needs name, among ``tasks``."""
    needs = stored.scenario.needs
    return find_plan_records([state.task.prompt for state in tasks if state.id in needs])


def _word_arbiter_head(scenario_id: int) -> str:
    return f"Judge hidden scenario {name_scenario(scenario_id)}:"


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


def word_fix_capped(stored: StoredScenario) -> str:
    return (
        f"{name_scenario(stored.id)} still fails after {stored.scenario.fix_attempts} fixes,"
        f" so Orbit has stopped fixing it: {stored.scenario.sentence}"
    )
