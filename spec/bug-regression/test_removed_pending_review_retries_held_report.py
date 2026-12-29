import contextlib

from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_findings import FindingFile, FindingsRead, word_findings_report
from orbit.agent.domain.triggers import SetOutcome
from orbit.protocol import TaskChanged, TaskListChanged, TaskSpec, TaskState, TaskStatus
from tests.background_fakes import START, FakeWorkspace, Runs, background_set, started
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

FUZZ = background_set("fuzz")
A = FindingFile("a", "Null deref", "Null deref\nin parse\n")


def failed_with(commit: str) -> SetOutcome:
    return SetOutcome("fuzz", commit, report=word_findings_report("fuzz", (A,)))


def review_task(status: TaskStatus) -> TaskChanged:
    task = TaskState(id="r1", task=TaskSpec(prompt="Review."), queued_as="review", status=status)
    return TaskChanged(task=task)


def add_fuzz(runs: Runs) -> FakeWorkspace:
    workspace = runs.add("a", FUZZ)
    workspace.findings = FindingsRead((A,), (), "whole")
    return workspace


async def run_round(runs: Runs, workspace: FakeWorkspace, commit: str) -> None:
    await runs.going(1)
    going = runs.rounds.going[0]
    going.begin(commit, START)
    going.end(RoundEnd("more", commit))
    await eventually(lambda: workspace.finished == [failed_with(commit)])
    await quiet_within(1)


async def count_reports_after_retry(workspace: FakeWorkspace) -> int:
    with contextlib.suppress(TimeoutError):
        await eventually(lambda: len(workspace.finished) == 2, timeout=1)
    return len(workspace.finished)


async def test_a_held_back_report_is_tried_again_when_the_pending_review_task_is_removed() -> None:
    runs = Runs()
    workspace = add_fuzz(runs)
    workspace.queues = False

    async with started(runs):
        await run_round(runs, workspace, "C1")
        runs.runs.hear("a", review_task("pending"))
        held = list(workspace.finished)
        workspace.queues = True
        runs.runs.hear("a", TaskListChanged(removed=("r1",), order=()))
        after_removal = await count_reports_after_retry(workspace)

    assert held == [failed_with("C1")]
    assert after_removal == 2
