import pytest

from orbit.agent.domain.landed_fixes import fill_landed_fixes
from orbit.agent.domain.proofs import ALREADY_FIXED
from orbit.agent.domain.scenario_runs import list_landed_tasks
from orbit.protocol import TaskSpec, TaskState, TaskStatus
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import LANDED, SCENARIO, ScenarioSetRun


def task(
    task_id: str,
    status: TaskStatus,
    commit: str | None = None,
    reason: str = "",
    fixes: str | None = None,
) -> TaskState:
    spec = TaskSpec(prompt="Do it.")
    return TaskState(
        id=task_id, task=spec, status=status, commit=commit, reason=reason, fixes=fixes
    )


@pytest.mark.parametrize(
    ("tasks", "landed"),
    [
        ((task("7", "completed"), task("9", "completed", "abc", fixes="7")), {"7", "9"}),
        (
            (task("7", "completed"), task("9", "completed", reason=ALREADY_FIXED, fixes="7")),
            {"7", "9"},
        ),
        (
            (
                task("7", "completed"),
                task("8", "completed", fixes="7"),
                task("9", "completed", "abc", fixes="8"),
            ),
            {"7", "8", "9"},
        ),
        ((task("7", "completed"), task("9", "completed", fixes="7")), frozenset()),
        ((task("7", "unverified"), task("9", "pending", fixes="7")), frozenset()),
        ((task("7", "unverified"), task("9", "running", fixes="7")), frozenset()),
        ((task("7", "unverified"), task("9", "gave_up", fixes="7")), frozenset()),
        ((task("7", "unverified"), task("9", "completed", "abc", fixes="7")), {"9"}),
        ((task("7", "completed"), task("9", "completed", "abc", fixes="8")), {"9"}),
    ],
)
def test_a_task_saved_before_landed_fixes_has_landed_once_it_or_a_fix_down_its_chain_has(
    tasks: tuple[TaskState, ...], landed: frozenset[str]
) -> None:
    assert list_landed_tasks(fill_landed_fixes(tasks)) == landed


def test_a_task_saved_before_landed_fixes_names_the_first_fix_down_its_chain_that_landed() -> None:
    tasks = (
        task("7", "completed"),
        task("8", "completed", "abc", fixes="7"),
        task("9", "completed", "def", fixes="8"),
    )
    assert [state.landed_fix for state in fill_landed_fixes(tasks)] == ["8", None, None]


def test_a_task_saved_before_landed_fixes_in_a_cycle_of_fixes_is_filled_once() -> None:
    tasks = (task("7", "completed", fixes="9"), task("9", "completed", "abc", fixes="7"))
    assert [state.landed_fix for state in fill_landed_fixes(tasks)] == ["9", None]


def test_landed_tasks_are_read_from_each_task_without_walking_its_chain() -> None:
    tasks = (task("7", "completed"), task("9", "completed", "abc", fixes="7"))
    assert list_landed_tasks(tasks) == {"9"}


async def test_a_scenario_needing_a_task_completed_through_its_landed_fix_is_ready() -> None:
    need = LANDED.model_copy(update={"commit": None, "landed_fix": "2"})
    landed_fix = LANDED.model_copy(update={"id": "2", "fixes": "1"})
    run = ScenarioSetRun(FakeStore(), (need, landed_fix))
    await run.add(SCENARIO)

    assert run.runs.count_ready() == 1
