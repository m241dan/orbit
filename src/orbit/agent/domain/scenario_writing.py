import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from orbit.agent.domain.scenarios import StoredScenario, is_retired
from orbit.protocol import SCENARIO_WRITER, TaskState
from orbit.protocol.scenarios import name_scenario

PLAN_RECORD = re.compile(r"docs/plans/[0-9]{5}-[A-Za-z0-9-]+\.md")
PLAN_FRONT_MATTER = re.compile(
    r"^---[ \t]*\n(?:(?!---)[^\n]*\n)*?type:[ \t]*plan[ \t]*\n", re.MULTILINE
)
NO_PLAN_RECORD = (
    "No plan record is named; read docs/plans/index.md for the plan these tasks belong to."
)
NO_SCENARIO_LINES = (
    "No scenario line names these tasks yet; list_scenarios shows any proposed since."
)
NEEDS_REMINDER = (
    "Name in each scenario's needs the ids of the tasks above that deliver it; their prompts"
    " aren't yours to read."
)


def is_background_task(task: TaskState) -> bool:
    return task.task.role == SCENARIO_WRITER


@dataclass(frozen=True)
class HeldPlan:
    """What the session holds of a phase's plan when the phase is queued: the texts of the
    plan ``records`` its tasks write, the record ``paths`` they name, and the scenario ``lines``
    proposed for them."""

    records: tuple[str, ...]
    paths: tuple[str, ...]
    lines: tuple[StoredScenario, ...]


def find_plan_records(prompts: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(path for prompt in prompts for path in PLAN_RECORD.findall(prompt)))


def find_plan_texts(prompts: Sequence[str]) -> tuple[str, ...]:
    """The plan records' texts the ``prompts`` carry, each from its ``type: plan`` front matter
    to the end of its prompt, as the task writing a record carries it."""
    found = (PLAN_FRONT_MATTER.search(prompt) for prompt in prompts)
    return tuple(dict.fromkeys(match.string[match.start() :].strip() for match in found if match))


def find_phase_lines(
    scenarios: Sequence[StoredScenario], task_ids: Collection[str]
) -> tuple[StoredScenario, ...]:
    return tuple(
        stored
        for stored in scenarios
        if not is_retired(stored) and any(need in task_ids for need in stored.scenario.needs)
    )


def word_writer_prompt(phase: int, tasks: Sequence[tuple[str, str]], plan: HeldPlan) -> str:
    """The scenario writer's prompt for phase ``phase``, whose ``tasks`` are ids and titles,
    carrying the requirements and scenario lines of ``plan``; it never carries a task's prompt
    nor a scenario's files."""
    return "\n\n".join(
        (
            f"Write the hidden scenarios of phase {phase}",
            _word_plan(plan),
            _word_lines(plan.lines),
            _word_tasks(tasks),
            NEEDS_REMINDER,
        )
    )


def _word_plan(plan: HeldPlan) -> str:
    if plan.records:
        return "\n\n".join(("The plan's requirements, as its record reads:", *plan.records))
    if not plan.paths:
        return NO_PLAN_RECORD
    return "\n".join(("Read the plan records:", *(f"- {path}" for path in plan.paths)))


def _word_lines(lines: Sequence[StoredScenario]) -> str:
    if not lines:
        return NO_SCENARIO_LINES
    return "\n".join(("The plan's scenario lines:", *map(_word_line, lines)))


def _word_line(stored: StoredScenario) -> str:
    scenario = stored.scenario
    needs = ", ".join(scenario.needs)
    return f"- {name_scenario(stored.id)}: {scenario.title}: {scenario.sentence} (needs {needs})"


def _word_tasks(tasks: Sequence[tuple[str, str]]) -> str:
    return "\n".join(("The phase's tasks:", *(f"- {task_id}: {title}" for task_id, title in tasks)))
