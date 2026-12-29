import asyncio
import contextlib
from dataclasses import dataclass, field

from orbit.agent.application.background_reports import (
    FindingsReporter,
    ReportDone,
    count_report,
    report_findings,
)
from orbit.agent.domain.background_findings import FindingFile, FindingsRead, word_findings_report
from orbit.agent.domain.background_tests import BackgroundTest
from orbit.agent.domain.triggers import SetOutcome
from tests.agent_fakes import FakeBackgroundFindings
from tests.background_fakes import START
from tests.waiting import eventually

FUZZ_TEST = BackgroundTest("a", "fuzz")
A = FindingFile("a", "Null deref", "Null deref\nin parse\n")
B = FindingFile("b", "Overflow", "Overflow\nin read\n")


def read_of(*findings: FindingFile) -> FindingsRead:
    return FindingsRead(findings, (), "whole")


def failed_with(*findings: FindingFile) -> SetOutcome:
    return SetOutcome("fuzz", "A", report=word_findings_report("fuzz", findings))


@dataclass
class Lane:
    store: FakeBackgroundFindings = field(default_factory=FakeBackgroundFindings)
    finished: list[SetOutcome] = field(default_factory=list)
    queues: bool = True
    reporter: FindingsReporter = field(init=False)

    def __post_init__(self) -> None:
        self.reporter = FindingsReporter(self.store, self.finish_set, lambda: 10)

    async def finish_set(self, outcome: SetOutcome) -> bool:
        self.finished.append(outcome)
        return self.queues

    async def report(self, read: FindingsRead) -> ReportDone:
        return await count_report(self.reporter, FUZZ_TEST, read, "A", lambda: START)

    @property
    def reported(self) -> frozenset[str]:
        return frozenset(self.store.reported.get(("a", "fuzz"), {}))


async def test_findings_queued_while_the_store_keeps_failing_are_raised_once() -> None:
    lane = Lane()
    lane.store.failing_key = "a"

    first = await lane.report(read_of(A))
    second = await lane.report(read_of(A))
    lane.store.failing_key = None
    third = await lane.report(read_of(A))

    assert (first, second, third) == (
        ReportDone("failed", 1),
        ReportDone("failed"),
        ReportDone("quiet"),
    )
    assert lane.finished == [failed_with(A)]
    assert lane.reported == {"a"}


async def test_findings_whose_marking_is_cancelled_are_not_raised_by_the_next_report() -> None:
    lane = Lane()
    lane.store.write_gate = asyncio.Event()
    first = asyncio.create_task(lane.report(read_of(A)))
    await eventually(lambda: lane.store.writes_begun == 1)
    first.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await first
    unmarked = lane.reported
    lane.store.write_gate.set()

    end = await lane.report(read_of(A, B))

    assert first.cancelled()
    assert unmarked == frozenset()
    assert end == ReportDone("reported", 1)
    assert lane.finished == [failed_with(A), failed_with(B)]
    assert lane.reported == {"a", "b"}


async def test_a_report_no_trigger_took_is_held_with_no_new_findings_counted() -> None:
    lane = Lane(queues=False)

    end = await lane.report(read_of(A, B))

    assert end == ReportDone("held")
    assert lane.finished == [failed_with(A, B)]
    assert lane.reported == frozenset()


async def test_report_findings_says_only_how_the_report_ended() -> None:
    lane = Lane()

    end = await report_findings(lane.reporter, FUZZ_TEST, read_of(A), "A", lambda: START)

    assert end == "reported"
