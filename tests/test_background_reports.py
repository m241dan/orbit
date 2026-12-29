import asyncio
from dataclasses import dataclass, field

from orbit.agent.application.background_reports import ReportDone, count_report
from orbit.agent.application.ports import RoundEnd
from orbit.agent.domain.background_findings import FindingFile, FindingsRead, word_findings_report
from orbit.agent.domain.background_tests import RESTART_GAP, BackgroundTest
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import MAX_OUTPUT_CHARACTERS
from orbit.protocol import TaskChanged, TaskSpec, TaskState, TaskStatus
from orbit.tracing import NoSpan, use_span
from tests.background_fakes import START, FakeWorkspace, Runs, background_set, started
from tests.waiting import eventually

FUZZ = background_set("fuzz")
FUZZ_TEST = BackgroundTest("a", "fuzz")
A = FindingFile("a", "Null deref", "Null deref\nin parse\n")
B = FindingFile("b", "Overflow", "Overflow\nin read\n")


def read_of(*findings: FindingFile) -> FindingsRead:
    return FindingsRead(findings, (), "whole")


def reported(runs: Runs) -> frozenset[str]:
    return frozenset(runs.store.reported.get(("a", "fuzz"), {}))


def failed_with(*findings: FindingFile, commit: str = "A") -> SetOutcome:
    return SetOutcome("fuzz", commit, report=word_findings_report("fuzz", findings))


def review_task(status: TaskStatus) -> TaskChanged:
    task = TaskState(id="r1", task=TaskSpec(prompt="Review."), queued_as="review", status=status)
    return TaskChanged(task=task)


async def run_round(runs: Runs, commit: str = "A") -> None:
    await runs.going(1)
    going = runs.rounds.going[0]
    going.begin(commit, START)
    going.end(RoundEnd("more", commit))
    await runs.settle()


async def run_next_round(runs: Runs, commit: str = "A") -> None:
    runs.clock.move_on(RESTART_GAP)
    runs.sleep.wake()
    await run_round(runs, commit)


def add_fuzz(runs: Runs, *findings: FindingFile) -> FakeWorkspace:
    workspace = runs.add("a", FUZZ)
    workspace.findings = read_of(*findings)
    return workspace


async def test_a_rounds_new_findings_go_out_once_as_a_failed_set_finished_and_are_marked() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A, B)

    async with started(runs):
        await run_round(runs, "C1")

    assert workspace.finished == [failed_with(A, B, commit="C1")]
    assert workspace.finished[0].status == "failed"
    assert runs.store.reported[("a", "fuzz")] == {"a": START, "b": START}


async def test_a_later_round_with_the_same_findings_raises_no_set_finished() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A, B)

    async with started(runs):
        await run_round(runs)
        await run_next_round(runs)

    assert workspace.finished == [failed_with(A, B)]


async def test_a_round_without_findings_raises_no_set_finished() -> None:
    runs = Runs()
    workspace = add_fuzz(runs)

    async with started(runs):
        await run_round(runs)

    assert workspace.finished == []


async def test_a_finding_deleted_and_written_again_is_forgotten_then_reported_again() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)

    async with started(runs):
        await run_round(runs)
        workspace.findings = read_of()
        await run_next_round(runs)
        forgotten = reported(runs)
        workspace.findings = read_of(A)
        await run_next_round(runs)

    assert forgotten == frozenset()
    assert workspace.finished == [failed_with(A), failed_with(A)]
    assert reported(runs) == {"a"}


async def test_a_reported_finding_left_in_the_folder_after_its_dismissal_stays_quiet() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)

    async with started(runs):
        await run_round(runs)
        runs.runs.hear("a", review_task("running"))
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()
        await run_next_round(runs)

    assert workspace.finished == [failed_with(A)]


async def test_a_cut_read_forgets_no_reported_key() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)

    async with started(runs):
        await run_round(runs)
        workspace.findings = FindingsRead((B,), (), "cut")
        await run_next_round(runs)

    assert reported(runs) == {"a", "b"}


async def test_a_report_holds_at_most_lens_findings_and_the_rest_go_out_after_the_next_round() -> (
    None
):
    runs = Runs()
    workspace = add_fuzz(runs, A, B)
    workspace.lens_findings = 1

    async with started(runs):
        await run_round(runs)
        await run_next_round(runs)

    assert workspace.finished == [failed_with(A), failed_with(B)]


async def test_a_report_holds_the_findings_that_fit_the_output_and_the_rest_go_out_next() -> None:
    runs = Runs()
    first, second, third = (FindingFile(key, key.title(), "x" * 3000) for key in ("a", "b", "c"))
    workspace = add_fuzz(runs, first, second, third)

    async with started(runs):
        await run_round(runs)
        await run_next_round(runs)

    assert workspace.finished == [failed_with(first, second), failed_with(third)]
    assert len(workspace.finished[0].report or "") <= MAX_OUTPUT_CHARACTERS


async def test_a_report_a_guard_held_back_marks_nothing_and_adds_no_notice() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)

    assert workspace.finished == [failed_with(A)]
    assert reported(runs) == frozenset()
    assert workspace.notes == []


async def test_a_held_back_report_is_tried_again_when_a_review_task_settles() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs, "C1")
        runs.runs.hear("a", review_task("running"))
        await runs.settle()
        unsettled = len(workspace.finished)
        workspace.queues = True
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()
        retried = (list(workspace.finished), reported(runs))
        await run_next_round(runs)

    assert unsettled == 1
    assert retried == ([failed_with(A, commit="C1")] * 2, frozenset({"a"}))
    assert workspace.finished == [failed_with(A, commit="C1")] * 2


async def test_a_held_back_report_goes_out_once_when_the_next_round_ends_first() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)
        workspace.queues = True
        await run_next_round(runs, "C2")
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()

    assert workspace.finished == [failed_with(A), failed_with(A, commit="C2")]
    assert reported(runs) == {"a"}


async def test_a_held_back_report_that_goes_out_with_the_next_round_leaves_no_retry() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)
        workspace.queues = True
        await run_next_round(runs, "C2")
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()

    assert workspace.findings_reads == ["fuzz", "fuzz"]


async def hold_a_retry_going(runs: Runs, workspace: FakeWorkspace) -> asyncio.Event:
    workspace.queues = False
    await run_round(runs, "C1")
    gate = workspace.finish_gate = asyncio.Event()
    runs.runs.hear("a", review_task("completed"))
    await eventually(lambda: len(workspace.finished) == 2)
    return gate


def settle_another_review(runs: Runs) -> None:
    runs.runs.hear("a", review_task("running"))
    runs.runs.hear("a", review_task("completed"))


async def release_with_a_new_finding(
    runs: Runs, workspace: FakeWorkspace, gate: asyncio.Event
) -> None:
    workspace.findings = read_of(A, B)
    workspace.queues = True
    gate.set()
    await runs.settle()


async def test_a_retry_queued_after_a_rounds_read_leaves_the_rounds_commit() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)

    async with started(runs):
        gate = await hold_a_retry_going(runs, workspace)
        await run_next_round(runs, "C2")
        settle_another_review(runs)
        await runs.settle()
        await release_with_a_new_finding(runs, workspace, gate)

    assert workspace.finished[2:] == [failed_with(B, commit="C2")]


async def test_a_rounds_read_queued_after_a_retry_takes_the_rounds_commit() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)

    async with started(runs):
        gate = await hold_a_retry_going(runs, workspace)
        settle_another_review(runs)
        await runs.settle()
        await run_next_round(runs, "C2")
        await release_with_a_new_finding(runs, workspace, gate)

    assert workspace.finished[2:] == [failed_with(B, commit="C2")]


async def test_a_review_settling_while_a_rounds_report_waits_reports_it_once() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)
        workspace.queues = True
        gate = workspace.finish_gate = asyncio.Event()
        runs.clock.move_on(RESTART_GAP)
        runs.sleep.wake()
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("C2", START)
        going.end(RoundEnd("more", "C2"))
        await eventually(lambda: len(workspace.finished) == 2)
        runs.runs.hear("a", review_task("completed"))
        gate.set()
        await runs.settle()

    assert workspace.finished == [failed_with(A), failed_with(A, commit="C2")]
    assert workspace.findings_reads == ["fuzz", "fuzz", "fuzz"]


async def test_a_review_settling_tries_no_held_back_report_of_a_dropped_workspace() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()

    assert workspace.findings_reads == ["fuzz"]


async def test_a_review_settling_without_a_held_back_report_reads_nothing() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)

    async with started(runs):
        await run_round(runs)
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()

    assert workspace.findings_reads == ["fuzz"]


async def test_reviews_settling_while_a_retry_waits_read_the_folder_once_more() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)
        gate = workspace.finish_gate = asyncio.Event()
        runs.runs.hear("a", review_task("completed"))
        await eventually(lambda: len(workspace.finished) == 2)
        for status in ("running", "completed", "running", "completed"):
            runs.runs.hear("a", review_task(status))
        gate.set()
        await runs.settle()

    assert workspace.findings_reads == ["fuzz"] * 3


async def test_a_review_settling_retries_only_its_own_workspaces_held_back_reports() -> None:
    runs = Runs()
    first = add_fuzz(runs, A)
    other = runs.add("b", FUZZ)
    other.findings = read_of(A)
    first.queues = other.queues = False

    async with started(runs):
        await runs.going(2)
        for going in runs.rounds.going:
            going.begin("A", START)
            going.end(RoundEnd("more", "A"))
        await runs.settle()
        runs.runs.hear("a", review_task("completed"))
        await runs.settle()

    assert (first.findings_reads, other.findings_reads) == (["fuzz"] * 2, ["fuzz"])


async def test_a_review_settling_once_the_runs_closed_retries_nothing() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    workspace.queues = False

    async with started(runs):
        await run_round(runs)
    runs.runs.hear("a", review_task("completed"))
    await runs.settle()

    assert workspace.findings_reads == ["fuzz"]


async def test_dropping_a_workspace_cancels_its_report_going_and_marks_nothing() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    other = runs.add("b", FUZZ)
    other.findings = read_of(A)
    workspace.finish_gate = other.finish_gate = asyncio.Event()

    async with started(runs):
        await runs.going(2)
        for going in runs.rounds.going:
            going.begin("A", START)
            going.end(RoundEnd("more", "A"))
        await eventually(lambda: len(workspace.finished) == len(other.finished) == 1)
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        workspace.finish_gate.set()
        await runs.settle()

    assert reported(runs) == frozenset()
    assert frozenset(runs.store.reported[("b", "fuzz")]) == {"a"}


async def test_after_a_restart_marked_findings_stay_quiet_and_held_back_ones_go_out() -> None:
    before = Runs()
    earlier = add_fuzz(before, A)
    async with started(before):
        await run_round(before)
        earlier.findings = read_of(A, B)
        earlier.queues = False
        await run_next_round(before)
    after = Runs()
    after.store = before.store
    workspace = add_fuzz(after, A, B)

    async with started(after):
        await run_round(after)

    assert earlier.finished == [failed_with(A), failed_with(B)]
    assert workspace.finished == [failed_with(B)]
    assert reported(after) == {"a", "b"}


async def test_findings_whose_marking_fails_are_marked_after_the_next_round_not_raised() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    runs.store.failing_key = "a"

    async with started(runs):
        await run_round(runs)
        unmarked = reported(runs)
        runs.store.failing_key = None
        await run_next_round(runs)

    assert unmarked == frozenset()
    assert workspace.finished == [failed_with(A)]
    assert reported(runs) == {"a"}


async def test_an_unmarked_finding_whose_file_is_gone_is_forgotten_once_marked() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    reporter = workspace.findings_reporter
    runs.store.failing_key = "a"
    await count_report(reporter, FUZZ_TEST, read_of(A), "A", runs.clock)
    runs.store.failing_key = None

    gone = await count_report(reporter, FUZZ_TEST, read_of(), "A", runs.clock)
    back = await count_report(reporter, FUZZ_TEST, read_of(A), "A", runs.clock)

    assert (gone, back) == (ReportDone("quiet"), ReportDone("reported", 1))
    assert workspace.finished == [failed_with(A), failed_with(A)]


async def test_findings_whose_reported_keys_cant_be_listed_raise_no_set_finished() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    runs.store.list_failure = "disk gone"

    async with started(runs):
        await run_round(runs)

    assert workspace.finished == []


@dataclass(frozen=True, eq=False)
class ErrorSpan(NoSpan):
    errors: list[str] = field(default_factory=list)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)


async def test_a_store_failure_while_reporting_is_recorded_on_the_span() -> None:
    runs = Runs()
    workspace = add_fuzz(runs, A)
    runs.store.failing_key = "a"
    span = ErrorSpan("background")

    with use_span(span):
        done = await count_report(
            workspace.findings_reporter, FUZZ_TEST, read_of(A), "A", runs.clock
        )

    assert done == ReportDone("failed", 1)
    assert span.errors == ["Couldn't report the findings of fuzz: Couldn't write the key a"]
