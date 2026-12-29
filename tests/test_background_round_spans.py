import asyncio
from collections.abc import Callable
from datetime import timedelta

from orbit.agent.application.ports import RoundEnd
from orbit.agent.application.set_trace import RoundTraces
from orbit.agent.domain.background_findings import FindingFile, FindingsRead
from orbit.agent.domain.background_tests import RESTART_GAP, BackgroundTest, NotInUse
from orbit.tracing import (
    LONGEST_SPAN_TEXT,
    AttributeKey,
    NoSpan,
    SpanName,
    cut_span_text,
    use_span,
)
from tests.background_fakes import (
    START,
    FakeWorkspace,
    HeldRound,
    RecordedSpan,
    RecordingTelemetry,
    Runs,
    background_set,
    started,
)
from tests.waiting import eventually

FUZZ = background_set("fuzz")
A = FindingFile("a", "Null deref", "Null deref\nin parse\n")
B = FindingFile("b", "Overflow", "Overflow\nin read\n")
C = FindingFile("c", "Use after free", "Use after free\nin close\n")
WAIT = timedelta(minutes=2)
RUN = timedelta(minutes=10)


def read_of(*findings: FindingFile) -> FindingsRead:
    return FindingsRead(findings, (), "whole")


def add_fuzz(runs: Runs, *findings: FindingFile) -> FakeWorkspace:
    workspace = runs.add("a", FUZZ)
    workspace.findings = read_of(*findings)
    return workspace


def round_spans(telemetry: RecordingTelemetry) -> list[RecordedSpan]:
    return telemetry.named(SpanName.CHECK_SET)


async def begin_after_wait(runs: Runs) -> HeldRound:
    await runs.going(1)
    going = runs.rounds.going[0]
    runs.clock.move_on(WAIT)
    going.begin("A", runs.clock())
    runs.clock.move_on(RUN)
    return going


async def wait_and_run(runs: Runs, end: RoundEnd) -> HeldRound:
    going = await begin_after_wait(runs)
    going.end(end)
    await runs.settle()
    return going


async def test_a_round_records_its_wait_run_ending_and_new_findings_on_its_check_set_span() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    add_fuzz(runs, A, B, C)

    async with started(runs):
        await wait_and_run(runs, RoundEnd("more", "A"))
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert span.attributes == {
        AttributeKey.WORKSPACE_ID: "a",
        AttributeKey.VERIFY_SET: "fuzz",
        AttributeKey.VERIFY_BACKGROUND: True,
        AttributeKey.BACKGROUND_ASKED: False,
        AttributeKey.BACKGROUND_WAIT_SECONDS: 120.0,
        AttributeKey.BACKGROUND_RUN_SECONDS: 600.0,
        AttributeKey.BACKGROUND_ENDING: "more",
        AttributeKey.BACKGROUND_NEW_FINDINGS: 3,
    }
    assert span.errors == []


async def test_a_rounds_span_stays_open_until_its_findings_report_ends() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)
    gate = workspace.finish_gate = asyncio.Event()

    async with started(runs):
        await wait_and_run(runs, RoundEnd("more", "A"))
        span = round_spans(telemetry)[0]
        open_while_reporting = (list(span.ends), len(workspace.finished))
        gate.set()
        await runs.settle()
        ended = list(span.ends)

    assert open_while_reporting == ([], 1)
    assert ended == [None]
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 1


async def test_a_rounds_steps_run_with_its_span_current() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    add_fuzz(runs)

    async with started(runs):
        await wait_and_run(runs, RoundEnd("more", "A"))

    assert runs.rounds.current_spans == round_spans(telemetry)


async def test_a_round_cancelled_while_waiting_has_no_times_and_ends_cancelled_by_orbit() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)

    async with started(runs):
        await runs.going(1)
        workspace.readiness = "halted"
        await runs.kick()
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert AttributeKey.BACKGROUND_WAIT_SECONDS not in span.attributes
    assert AttributeKey.BACKGROUND_RUN_SECONDS not in span.attributes
    assert span.attributes[AttributeKey.BACKGROUND_ENDING] == "cancelled"
    assert span.attributes[AttributeKey.BACKGROUND_CANCELLED_BY] == "orbit"
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 0
    assert workspace.findings_reads == []


async def test_a_round_cancelled_from_the_agents_pane_is_cancelled_by_the_user() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    add_fuzz(runs, A)

    async with started(runs):
        going = await begin_after_wait(runs)
        runs.runs.cancel("a", "background-fuzz")
        await eventually(lambda: going.cancelled)
        await runs.settle()
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert span.attributes[AttributeKey.BACKGROUND_ENDING] == "cancelled"
    assert span.attributes[AttributeKey.BACKGROUND_CANCELLED_BY] == "user"
    assert span.attributes[AttributeKey.BACKGROUND_WAIT_SECONDS] == 120.0
    assert span.attributes[AttributeKey.BACKGROUND_RUN_SECONDS] == 600.0
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 1


async def test_a_broken_round_has_its_cut_reason_as_the_spans_error_and_no_finding_text() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    add_fuzz(runs, A)
    reason = "Smoke failed:\n" + "x" * (2 * LONGEST_SPAN_TEXT)

    async with started(runs):
        await wait_and_run(runs, RoundEnd("broken", "A", reason))

    span = round_spans(telemetry)[0]
    assert span.errors == [cut_span_text(reason)]
    assert span.errors != [reason]
    assert span.attributes[AttributeKey.BACKGROUND_ENDING] == "broken"
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 1
    recorded = f"{span.errors}{span.attributes}"
    assert A.title not in recorded


async def test_a_round_that_raises_has_the_error_on_its_span() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    add_fuzz(runs)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].fail(RuntimeError("place broke"))
        await runs.settle()
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert span.errors == ["place broke"]
    assert span.attributes[AttributeKey.BACKGROUND_ENDING] == "raised"


async def test_a_round_whose_report_was_held_back_counts_no_new_findings() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A, B)
    workspace.queues = False

    async with started(runs):
        await wait_and_run(runs, RoundEnd("more", "A"))
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert len(workspace.finished) == 1
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 0


async def test_a_round_asked_for_is_recorded_as_asked() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = runs.add("a", background_set("fuzz", "off"))
    workspace.use = NotInUse()

    async with started(runs):
        await runs.settle()
        runs.runs.ask(workspace, ["fuzz"], timedelta(hours=1))
        await wait_and_run(runs, RoundEnd("more", "A"))

    span = round_spans(telemetry)[0]
    assert span.attributes[AttributeKey.BACKGROUND_ASKED] is True


async def test_a_rounds_span_is_no_child_of_the_span_that_started_or_kicked_the_runs() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    starter = RecordedSpan("starter", NoSpan("none"), {})

    with use_span(starter):
        async with started(runs):
            await runs.settle()
            add_fuzz(runs)
            await runs.kick()
            await wait_and_run(runs, RoundEnd("more", "A"))

    span = round_spans(telemetry)[0]
    assert span.parent is not starter
    assert not isinstance(span.parent, RecordedSpan)


async def test_a_round_whose_queued_report_another_round_replaced_counts_no_new_findings() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)
    gate = workspace.findings_gate = asyncio.Event()

    async with started(runs):
        for _ in range(3):
            await wait_and_run(runs, RoundEnd("more", "A"))
            runs.clock.move_on(RESTART_GAP)
            runs.sleep.wake()
        await runs.going(1)
        gate.set()
        await runs.settle()
        ended = [list(span.ends) for span in round_spans(telemetry)]

    counts = [
        span.attributes.get(AttributeKey.BACKGROUND_NEW_FINDINGS) for span in round_spans(telemetry)
    ]
    assert workspace.findings_reads == ["fuzz", "fuzz"]
    assert ended == [[None], [None], [None], []]
    assert counts == [1, 0, 0, 0]


async def test_dropping_a_workspace_ends_the_spans_of_its_rounds_still_reporting() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)
    workspace.findings_gate = asyncio.Event()

    async with started(runs):
        await wait_and_run(runs, RoundEnd("more", "A"))
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 0


async def test_dropping_a_workspace_ends_the_spans_of_its_rounds_going() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)

    async with started(runs):
        await begin_after_wait(runs)
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert ended == [None]
    assert span.attributes[AttributeKey.BACKGROUND_ENDING] == "cancelled"
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 0


async def test_closing_the_runs_ends_the_spans_of_rounds_going_and_reporting() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)
    runs.add("b", FUZZ)
    workspace.findings_gate = asyncio.Event()

    async with started(runs):
        await runs.going(2)
        reporting = runs.rounds.find_going("a", "fuzz")
        reporting.begin("A", runs.clock())
        reporting.end(RoundEnd("more", "A"))
        runs.rounds.find_going("b", "fuzz").begin("A", runs.clock())
        await eventually(lambda: workspace.findings_reads == ["fuzz"])

    assert [list(span.ends) for span in round_spans(telemetry)] == [[None], [None]]


async def test_a_round_cancelled_before_it_ran_ends_its_span_cancelled() -> None:
    telemetry = RecordingTelemetry()
    stops: list[Callable[[], object]] = []

    async def stop_once() -> None:
        for stop in stops:
            stop()
        stops.clear()

    runs = Runs(telemetry, stop_once)
    workspace = runs.add("a", background_set("fuzz", "off"))
    workspace.use = NotInUse()

    async with started(runs):
        await runs.settle()
        runs.runs.ask(workspace, ["fuzz"], timedelta(hours=1))
        stops.append(lambda: runs.runs.ask(workspace, ["fuzz"], timedelta(0)))
        await runs.settle()
        span = round_spans(telemetry)[0]
        ended = list(span.ends)

    assert runs.rounds.rounds == []
    assert ended == [None]
    assert span.attributes[AttributeKey.BACKGROUND_ENDING] == "cancelled"
    assert span.attributes[AttributeKey.BACKGROUND_CANCELLED_BY] == "orbit"
    assert span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS] == 0


def test_a_rounds_span_starts_its_own_trace_under_any_current_span() -> None:
    telemetry = RecordingTelemetry()
    current = RecordedSpan("current", NoSpan("none"), {})

    with use_span(current):
        trace = RoundTraces(telemetry).start(BackgroundTest("a", "fuzz"), "not_asked", START)

    [span] = round_spans(telemetry)
    assert span is trace.span
    assert not isinstance(span.parent, RecordedSpan)


async def test_closing_the_runs_ends_the_span_of_a_round_whose_report_waits_behind_a_read() -> None:
    telemetry = RecordingTelemetry()
    runs = Runs(telemetry)
    workspace = add_fuzz(runs, A)
    workspace.findings_gate = asyncio.Event()

    async with started(runs):
        await wait_and_run(runs, RoundEnd("more", "A"))
        runs.clock.move_on(RESTART_GAP)
        runs.sleep.wake()
        await wait_and_run(runs, RoundEnd("more", "A"))
        waiting = [list(span.ends) for span in round_spans(telemetry)[:2]]

    assert waiting == [[], []]
    assert workspace.findings_reads == ["fuzz"]
    assert [list(span.ends) for span in round_spans(telemetry)[:2]] == [[None], [None]]


def test_ending_every_round_span_ends_each_open_one_once_with_no_new_findings() -> None:
    telemetry = RecordingTelemetry()
    traces = RoundTraces(telemetry)
    ended = traces.start(BackgroundTest("a", "fuzz"), "not_asked", START)
    traces.end(ended, 2)
    traces.start(BackgroundTest("b", "fuzz"), "not_asked", START)

    traces.end_every()

    assert [
        (len(span.ends), span.attributes[AttributeKey.BACKGROUND_NEW_FINDINGS])
        for span in round_spans(telemetry)
    ] == [(1, 2), (1, 0)]
