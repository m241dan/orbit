import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.background_findings_reads import FindingsReads, ReadRequest
from orbit.agent.application.set_trace import RoundTrace, RoundTraces
from orbit.agent.domain.background_findings import FindingFile, FindingsRead, word_findings_skipped
from orbit.agent.domain.background_tests import BackgroundTest
from orbit.tracing import AttributeKey
from tests.background_fakes import (
    START,
    FakeClock,
    FakeRounds,
    FakeWorkspace,
    RecordedSpan,
    RecordingTelemetry,
)
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

FUZZ_TEST = BackgroundTest("a", "fuzz")
OTHER_TEST = BackgroundTest("b", "fuzz")
NULL_DEREF = FindingFile("null-deref", "Null deref", "Null deref\n")
SKIPPING_TXT = FindingsRead((NULL_DEREF,), ("a.txt",), "whole")
QUIET = 1


class Reads:
    """Findings reads over the workspaces :attr:`a` and :attr:`b`, their round spans recorded
    on :attr:`telemetry`, a workspace dropping while :attr:`dropping` names it."""

    def __init__(self) -> None:
        self.telemetry = RecordingTelemetry()
        self.traces = RoundTraces(self.telemetry)
        self.dropping: frozenset[str] = frozenset()
        rounds = FakeRounds()
        self.a = FakeWorkspace("a", rounds)
        self.b = FakeWorkspace("b", rounds)
        self.reads = FindingsReads(
            self.traces, self.telemetry, FakeClock(), lambda each: each in self.dropping
        )

    def trace(self, test: BackgroundTest) -> RoundTrace:
        return self.traces.start(test, "not_asked", START)

    def read(self, test: BackgroundTest, workspace: FakeWorkspace) -> RoundTrace:
        trace = self.trace(test)
        self.reads.read_after_round(test, ReadRequest(workspace, "C1", trace))
        return trace

    async def settle(self) -> None:
        assert await quiet_within(QUIET)


@asynccontextmanager
async def opened() -> AsyncIterator[Reads]:
    reads = Reads()
    try:
        yield reads
    finally:
        await reads.reads.close()


def find_ended(trace: RoundTrace) -> tuple[int, object]:
    span = trace.span
    assert isinstance(span, RecordedSpan)
    return len(span.ends), span.attributes.get(AttributeKey.BACKGROUND_NEW_FINDINGS)


def gate(workspace: FakeWorkspace) -> asyncio.Event:
    held = asyncio.Event()
    workspace.findings_gate = held
    return held


async def read_and_hold(reads: Reads) -> None:
    reads.a.findings = SKIPPING_TXT
    reads.a.queues = False
    reads.read(FUZZ_TEST, reads.a)
    await reads.settle()


async def test_dropping_a_workspace_forgets_its_latest_read() -> None:
    async with opened() as reads:
        await read_and_hold(reads)
        before = reads.reads.find_findings(FUZZ_TEST)
        reads.reads.drop("a")

        assert (before, reads.reads.find_findings(FUZZ_TEST)) == (SKIPPING_TXT, None)


async def test_dropping_a_workspace_forgets_its_held_reports() -> None:
    async with opened() as reads:
        await read_and_hold(reads)
        reads.reads.drop("a")
        reads.reads.retry_held("a", reads.a)
        await reads.settle()

    assert reads.a.findings_reads == ["fuzz"]


async def test_dropping_a_workspace_forgets_the_skipped_names_it_noted() -> None:
    async with opened() as reads:
        await read_and_hold(reads)
        reads.reads.drop("a")
        reads.read(FUZZ_TEST, reads.a)
        await reads.settle()

    assert reads.a.notes == [word_findings_skipped("fuzz", ("a.txt",))] * 2


async def test_dropping_a_workspace_cancels_its_read_and_ends_the_span_of_the_one_waiting() -> None:
    async with opened() as reads:
        released = gate(reads.a)
        going = reads.read(FUZZ_TEST, reads.a)
        await eventually(lambda: reads.a.findings_reads == ["fuzz"])
        waiting = reads.read(FUZZ_TEST, reads.a)
        reads.reads.drop("a")
        await eventually(lambda: reads.a.findings_cancelled == ["fuzz"])
        released.set()
        await reads.settle()

    assert reads.a.findings_reads == ["fuzz"]
    assert (find_ended(going), find_ended(waiting)) == ((1, 0), (1, 0))


async def test_dropping_a_workspace_keeps_another_workspaces_reads() -> None:
    async with opened() as reads:
        released = gate(reads.b)
        reads.read(OTHER_TEST, reads.b)
        waiting = reads.read(OTHER_TEST, reads.b)
        await eventually(lambda: reads.b.findings_reads == ["fuzz"])
        reads.reads.drop("a")
        released.set()
        await eventually(lambda: reads.b.findings_reads == ["fuzz", "fuzz"])
        await reads.settle()

    assert reads.b.findings_cancelled == []
    assert reads.reads.find_findings(OTHER_TEST) == reads.b.findings
    assert find_ended(waiting) == (1, 0)


async def test_a_read_while_its_workspace_drops_reads_nothing_and_ends_its_span() -> None:
    async with opened() as reads:
        reads.dropping = frozenset({"a"})
        trace = reads.read(FUZZ_TEST, reads.a)
        await reads.settle()

    assert reads.a.findings_reads == []
    assert find_ended(trace) == (1, 0)


async def test_closing_cancels_the_read_going_and_ends_the_span_of_the_one_waiting() -> None:
    reads = Reads()
    gate(reads.a)
    going = reads.read(FUZZ_TEST, reads.a)
    await eventually(lambda: reads.a.findings_reads == ["fuzz"])
    waiting = reads.read(FUZZ_TEST, reads.a)
    await reads.reads.close()

    assert reads.a.findings_cancelled == ["fuzz"]
    assert (find_ended(going), find_ended(waiting)) == ((1, 0), (1, 0))
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_a_read_after_closing_reads_nothing_and_ends_its_span() -> None:
    reads = Reads()
    await reads.reads.close()
    trace = reads.read(FUZZ_TEST, reads.a)
    await reads.settle()

    assert reads.a.findings_reads == []
    assert find_ended(trace) == (1, 0)
