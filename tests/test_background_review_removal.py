from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_findings import FindingFile, FindingsRead
from orbit.protocol import TaskChanged, TaskListChanged, TaskSpec, TaskState, TaskStatus
from tests.background_fakes import START, FakeWorkspace, Runs, background_set, started

FUZZ = background_set("fuzz")
A = FindingFile("a", "Null deref", "Null deref\nin parse\n")


def review_task(status: TaskStatus) -> TaskChanged:
    task = TaskState(id="r1", task=TaskSpec(prompt="Review."), queued_as="review", status=status)
    return TaskChanged(task=task)


def add_fuzz(runs: Runs) -> FakeWorkspace:
    workspace = runs.add("a", FUZZ)
    workspace.findings = FindingsRead((A,), (), "whole")
    return workspace


async def run_round(runs: Runs, commit: str) -> None:
    await runs.going(1)
    going = runs.rounds.going[0]
    going.begin(commit, START)
    going.end(RoundEnd("more", commit))
    await runs.settle()


async def count_reports_on_removal(
    runs: Runs, workspace: FakeWorkspace, held: TaskChanged
) -> tuple[int, int]:
    workspace.queues = False
    async with started(runs):
        await run_round(runs, "C1")
        runs.runs.hear("a", held)
        await runs.settle()
        before = len(workspace.finished)
        workspace.queues = True
        runs.runs.hear("a", TaskListChanged(removed=("r1",), order=("t2",)))
        await runs.settle()
    return before, len(workspace.finished)


async def test_a_held_back_report_is_tried_again_when_a_running_review_task_is_removed() -> None:
    runs = Runs()
    workspace = add_fuzz(runs)

    counts = await count_reports_on_removal(runs, workspace, review_task("running"))

    assert counts == (1, 2)


async def test_removing_a_review_task_already_final_tries_no_held_back_report() -> None:
    runs = Runs()
    workspace = add_fuzz(runs)

    before, after = await count_reports_on_removal(runs, workspace, review_task("completed"))

    assert after == before


async def test_removing_a_task_that_is_no_reviews_tries_no_held_back_report() -> None:
    runs = Runs()
    workspace = add_fuzz(runs)
    task = TaskState(id="r1", task=TaskSpec(prompt="Do it."), status="running")

    counts = await count_reports_on_removal(runs, workspace, TaskChanged(task=task))

    assert counts == (1, 1)
