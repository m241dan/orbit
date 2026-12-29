import asyncio
import contextlib
from dataclasses import dataclass, field

from orbit.agent.application.background_reports import FindingsReporter, report_findings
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
    reporter: FindingsReporter = field(init=False)

    def __post_init__(self) -> None:
        self.reporter = FindingsReporter(self.store, self.finish_set, lambda: 10)

    async def finish_set(self, outcome: SetOutcome) -> bool:
        self.finished.append(outcome)
        return True

    async def report(self, read: FindingsRead) -> str:
        return await report_findings(self.reporter, FUZZ_TEST, read, "A", lambda: START)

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

    assert (first, second, third) == ("failed", "failed", "quiet")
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
    assert end == "reported"
    assert lane.finished == [failed_with(A), failed_with(B)]
    assert lane.reported == {"a", "b"}
