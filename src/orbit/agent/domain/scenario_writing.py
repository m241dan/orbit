import re
from collections.abc import Sequence

PLAN_RECORD = re.compile(r"docs/plans/[0-9]{5}-[A-Za-z0-9-]+\.md")
NO_PLAN_RECORD = (
    "No plan record is named; read docs/plans/index.md for the plan these tasks belong to."
)
NEEDS_REMINDER = (
    "Name in each scenario's needs the ids of the tasks above that deliver it; their prompts"
    " aren't yours to read."
)


def find_plan_records(prompts: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(path for prompt in prompts for path in PLAN_RECORD.findall(prompt)))


def word_writer_prompt(phase: int, tasks: Sequence[tuple[str, str]], plans: Sequence[str]) -> str:
    """The scenario writer's prompt for phase ``phase``, whose ``tasks`` are ids and titles,
    naming the plan records ``plans``; it never carries a task's prompt."""
    return "\n\n".join(
        (
            f"Write the hidden scenarios of phase {phase}",
            _word_plans(plans),
            _word_tasks(tasks),
            NEEDS_REMINDER,
        )
    )


def _word_plans(plans: Sequence[str]) -> str:
    if not plans:
        return NO_PLAN_RECORD
    return "\n".join(("Read the plan records:", *(f"- {plan}" for plan in plans)))


def _word_tasks(tasks: Sequence[tuple[str, str]]) -> str:
    return "\n".join(("The phase's tasks:", *(f"- {task_id}: {title}" for task_id, title in tasks)))
