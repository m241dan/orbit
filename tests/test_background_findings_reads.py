import asyncio

import pytest
from opentelemetry.trace import StatusCode

from orbit.agent.application.ports import FindingsUnread, RoundEnd
from orbit.agent.domain.background_findings import (
    FindingFile,
    FindingsRead,
    word_findings_skipped,
)
from orbit.agent.domain.background_tests import RESTART_GAP, BackgroundTest, RoundEnding
from orbit.tracing import AttributeKey, SpanName
from tests.background_fakes import START, FakeWorkspace, Runs, background_set, started
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

FUZZ = background_set("fuzz")
FUZZ_TEST = BackgroundTest("a", "fuzz")
NULL_DEREF = FindingFile("null-deref", "Null deref", "Null deref\n")
SKIPPING_TXT = FindingsRead((NULL_DEREF,), ("a.txt",), "whole")
UNLISTABLE = FindingsUnread("Couldn't list findings: Permission denied")
UNREAD_ERROR = "Couldn't read the findings of fuzz: Couldn't list findings: Permission denied"


async def run_round(runs: Runs, end: RoundEnd) -> None:
    await runs.going(1)
    going = runs.rounds.going[0]
    going.begin("A", START)
    going.end(end)
    await runs.settle()


async def run_round_after_gap(runs: Runs, end: RoundEnd) -> None:
    runs.clock.move_on(RESTART_GAP)
    runs.sleep.wake()
    await run_round(runs, end)


@pytest.mark.parametrize("ending", ["finished", "more", "broken", "overtime", "stopped"])
async def test_a_started_round_reads_its_sets_findings_once_however_it_ends(
    ending: RoundEnding,
) -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ, background_set("mutation"))
    workspace.findings = SKIPPING_TXT

    async with started(runs):
        await runs.going(2)
        going = runs.rounds.find_going("a", "fuzz")
        going.begin("A", START)
        going.end(RoundEnd(ending, "A", "boom"))
        await runs.settle()
        held = runs.runs.find_findings(FUZZ_TEST)

    assert workspace.findings_reads == ["fuzz"]
    assert held == SKIPPING_TXT


async def test_a_round_cancelled_from_the_agents_pane_reads_its_findings_without_waiting() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    workspace.findings_gate = asyncio.Event()

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        runs.runs.cancel("a", "background-fuzz")
        await eventually(lambda: runs.runs.find_agents("a") == () and going.cancelled)
        await runs.settle()
        pending = (workspace.findings_reads, runs.runs.find_findings(FUZZ_TEST))
        workspace.findings_gate.set()
        await runs.settle()
        held = runs.runs.find_findings(FUZZ_TEST)

    assert pending == (["fuzz"], None)
    assert held == workspace.findings


async def test_a_round_stopped_by_a_halt_reads_its_findings() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].begin("A", START)
        workspace.readiness = "halted"
        await runs.kick()

    assert workspace.findings_reads == ["fuzz"]


async def test_a_round_that_never_started_reads_no_findings() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        runs.rounds.going[0].end(RoundEnd("broken", None, "not a repository"))
        await runs.settle()

    assert workspace.findings_reads == []


async def test_a_round_cancelled_while_waiting_for_memory_reads_no_findings() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)

    async with started(runs):
        await runs.going(1)
        workspace.readiness = "halted"
        await runs.kick()

    assert workspace.findings_reads == []


async def test_skipped_names_are_noted_once_and_again_only_when_they_change() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    workspace.findings = SKIPPING_TXT
    changed = FindingsRead((), ("a.txt", "sub"), "whole")

    async with started(runs):
        await run_round(runs, RoundEnd("more", "A"))
        await run_round_after_gap(runs, RoundEnd("more", "A"))
        same = list(workspace.notes)
        workspace.findings = changed
        await run_round_after_gap(runs, RoundEnd("more", "A"))

    assert workspace.findings_reads == ["fuzz", "fuzz", "fuzz"]
    assert same == [word_findings_skipped("fuzz", ("a.txt",))]
    assert workspace.notes == [*same, word_findings_skipped("fuzz", ("a.txt", "sub"))]


async def test_an_unlisted_findings_folder_keeps_the_skipped_names_last_noted() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    workspace.findings = SKIPPING_TXT

    async with started(runs):
        await run_round(runs, RoundEnd("more", "A"))
        workspace.findings_failure = FindingsUnread("Couldn't list findings: Permission denied")
        await run_round_after_gap(runs, RoundEnd("more", "A"))
        workspace.findings_failure = None
        await run_round_after_gap(runs, RoundEnd("more", "A"))

    assert workspace.findings_reads == ["fuzz", "fuzz", "fuzz"]
    assert workspace.notes == [word_findings_skipped("fuzz", ("a.txt",))]


async def test_findings_that_cant_be_listed_add_no_notice_and_hold_nothing() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    workspace.findings_failure = FindingsUnread("Couldn't list findings: Permission denied")

    async with started(runs):
        await run_round(runs, RoundEnd("more", "A"))
        held = runs.runs.find_findings(FUZZ_TEST)

    assert workspace.findings_reads == ["fuzz"]
    assert workspace.notes == []
    assert held is None


async def test_findings_that_cant_be_listed_are_an_error_on_the_reads_own_span() -> None:
    traced = Traced()
    runs = Runs(traced.telemetry)
    workspace = runs.add("a", FUZZ)
    workspace.findings_failure = UNLISTABLE

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        going.end(RoundEnd("more", "A"))
        await eventually(lambda: workspace.findings_reads == ["fuzz"])

    [span] = traced.spans(SpanName.BACKGROUND_FINDINGS)
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == UNREAD_ERROR
    assert span.parent is None
    assert dict(span.attributes or {}) == {
        AttributeKey.WORKSPACE_ID: "a",
        AttributeKey.VERIFY_SET: "fuzz",
    }


async def test_findings_of_a_cancelled_round_that_cant_be_listed_are_an_error_on_a_span() -> None:
    traced = Traced()
    runs = Runs(traced.telemetry)
    workspace = runs.add("a", FUZZ)
    workspace.findings_failure = UNLISTABLE

    async with started(runs):
        await runs.going(1)
        going = runs.rounds.going[0]
        going.begin("A", START)
        runs.runs.cancel("a", "background-fuzz")
        await eventually(lambda: going.cancelled and workspace.findings_reads == ["fuzz"])

    [span] = traced.spans(SpanName.BACKGROUND_FINDINGS)
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == UNREAD_ERROR


async def test_closing_the_runs_cancels_a_pending_findings_read() -> None:
    runs = Runs()
    workspace = runs.add("a", FUZZ)
    workspace.findings_gate = asyncio.Event()

    async with started(runs):
        await run_round(runs, RoundEnd("more", "A"))

    assert workspace.findings_cancelled == ["fuzz"]
    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_a_dropped_workspaces_rounds_read_no_findings_and_its_findings_are_forgotten() -> (
    None
):
    runs = Runs()
    workspace: FakeWorkspace = runs.add("a", FUZZ, background_set("mutation"))

    async with started(runs):
        await runs.going(2)
        runs.rounds.find_going("a", "mutation").begin("A", START)
        fuzz = runs.rounds.find_going("a", "fuzz")
        fuzz.begin("A", START)
        fuzz.end(RoundEnd("more", "A"))
        await runs.settle()
        read = runs.runs.find_findings(FUZZ_TEST)
        runs.workspaces.remove(workspace)
        await runs.runs.drop("a")
        await runs.settle()
        forgotten = runs.runs.find_findings(FUZZ_TEST)

    assert workspace.findings_reads == ["fuzz"]
    assert (read, forgotten) == (workspace.findings, None)
