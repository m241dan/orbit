"""One run's check window: admitting calls, recording and retiring their runs, the baseline of
the agent's processes, and what a claim's verification may count passes from."""

import asyncio
from datetime import timedelta

import pytest

from orbit.agent.application import run_window as run_window_module
from orbit.agent.application.run_window import RunWindow
from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    HOST_ENVIRONMENT,
    CheckRun,
    CheckTicket,
    CompletionTicket,
    Reuse,
)
from orbit.agent.domain.stray_processes import UNSCANNED, ProcessIdentity, ProcessScan
from orbit.protocol import AssistantMessage, ToolCallFinished, ToolCallStarted
from tests.claim_fakes import BUILD, RUNTIME, FakeLiveProcesses
from tests.waiting import eventually

LINT = CheckRun(
    step="Lint",
    command=("ruff", "check"),
    result="passed",
    tree_before="tree",
    tree_after="tree",
    environment=HOST_ENVIRONMENT,
)
"""A passing run of ``Lint`` on an unchanged tree."""


def started(call_id: str, tool: str, **arguments: object) -> ToolCallStarted:
    """The agent's call ``call_id`` of ``tool``, not one of Orbit's, with ``arguments``,
    started."""
    return ToolCallStarted(turn_id="t", call_id=call_id, name=tool, arguments=dict(arguments))


def orbit_started(call_id: str, orbit_tool: str, **arguments: object) -> ToolCallStarted:
    """The agent's call ``call_id`` of Orbit's ``orbit_tool`` with ``arguments``, started and
    marked as Orbit's."""
    return started(call_id, f"mcp__orbit__{orbit_tool}", **arguments).model_copy(
        update={"orbit_tool": orbit_tool}
    )


def lint_started(call_id: str = "lint") -> ToolCallStarted:
    """The agent's ``run_check`` call ``call_id`` of ``Lint``, started."""
    return orbit_started(call_id, "run_check", step="Lint")


DONE = orbit_started("done", "complete_task", summary="done")
"""The agent's ``complete_task`` call with the summary ``done``, started."""


class CountingLiveProcesses(FakeLiveProcesses):
    """Live processes as :class:`FakeLiveProcesses` scans them, recording the tags scanned
    for."""

    def __init__(self, *scans: ProcessScan) -> None:
        super().__init__(*scans)
        self.tags: list[str] = []

    async def __call__(self, tag: str) -> frozenset[ProcessIdentity]:
        self.tags.append(tag)
        return await super().__call__(tag)


class GatedLiveProcesses:
    """Live processes that answer ``RUNTIME`` only once :attr:`gate` is set, :attr:`entered` set
    as the first scan starts waiting."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()

    async def __call__(self, tag: str) -> frozenset[ProcessIdentity]:
        self.entered.set()
        await self.gate.wait()
        return RUNTIME


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have a claim wait a moment for its ``complete_task`` start."""
    monkeypatch.setattr(run_window_module, "COMPLETION_WAIT", timedelta(seconds=0.05))


async def baselined(*scans: ProcessScan) -> RunWindow:
    """A run's window whose baseline was taken, its processes scanned as ``scans`` say."""
    run_window = RunWindow(FakeLiveProcesses(*scans))
    run_window.note_launch("tag")
    await run_window.take_baseline()
    return run_window


def test_a_new_run_window_is_empty() -> None:
    assert RunWindow(None).window == EMPTY_WINDOW


def test_seeing_a_tool_calls_start_and_finish_moves_the_window() -> None:
    run_window = RunWindow(None)

    run_window.see(started("read", "Read"))
    assert run_window.window.in_flight == frozenset({"read"})

    run_window.see(ToolCallFinished(turn_id="t", call_id="read", output=""))
    assert run_window.window.in_flight == frozenset()
    assert run_window.window.position == 1


def test_a_start_marked_as_orbits_run_check_opens_a_check_entry() -> None:
    run_window = RunWindow(None)

    run_window.see(lint_started())

    assert [(entry.call_id, entry.step) for entry in run_window.window.entries] == [
        ("lint", "Lint")
    ]


def test_a_start_of_run_check_without_orbits_mark_clears_the_window() -> None:
    run_window = RunWindow(None)
    run_window.see(lint_started("lint-1"))

    run_window.see(started("lint-2", "mcp__orbit__run_check", step="Lint"))

    assert run_window.window.entries == ()
    assert run_window.window.in_flight == frozenset({"lint-2"})


def test_seeing_an_event_other_than_a_tool_call_leaves_the_window() -> None:
    run_window = RunWindow(None)

    run_window.see(AssistantMessage(turn_id="t", text="hi"))

    assert run_window.window == EMPTY_WINDOW


def test_admitting_check_calls_numbers_them_by_step() -> None:
    run_window = RunWindow(None)

    tickets = [run_window.admit_check(step) for step in ("Lint", "Tests", "Lint")]

    assert tickets == [CheckTicket("Lint", 0), CheckTicket("Tests", 0), CheckTicket("Lint", 1)]


def test_a_recorded_run_attaches_to_its_calls_start() -> None:
    run_window = RunWindow(None)
    run_window.see(lint_started())

    run_window.record(run_window.admit_check("Lint"), LINT)

    [entry] = run_window.window.entries
    assert (entry.call_id, entry.run) == ("lint", LINT)


def test_a_run_recorded_before_its_start_lands_on_its_entry_once_it_arrives() -> None:
    run_window = RunWindow(None)
    run_window.record(run_window.admit_check("Lint"), LINT)

    run_window.see(lint_started())

    [entry] = run_window.window.entries
    assert entry.run == LINT


def test_a_retired_call_leaves_no_entry_for_a_later_run() -> None:
    run_window = RunWindow(None)
    run_window.see(lint_started("lint-1"))
    run_window.retire(run_window.admit_check("Lint"))
    run_window.see(lint_started("lint-2"))

    run_window.record(run_window.admit_check("Lint"), LINT)

    assert [(entry.call_id, entry.run) for entry in run_window.window.entries] == [("lint-2", LINT)]


def test_admitting_completion_calls_numbers_them_by_summary() -> None:
    run_window = RunWindow(None)

    tickets = [run_window.admit_completion(summary) for summary in ("done", None, "done")]

    assert tickets == [
        CompletionTicket("done", 0),
        CompletionTicket(None, 0),
        CompletionTicket("done", 1),
    ]


async def test_the_baseline_is_taken_once_with_the_tag_its_processes_carry() -> None:
    live = CountingLiveProcesses(RUNTIME, RUNTIME)
    run_window = RunWindow(live)
    run_window.note_launch("tag-1")

    await run_window.take_baseline()
    await run_window.take_baseline()
    assert await run_window.check_processes() == "clear"

    assert live.tags == ["tag-1", "tag-1"]


async def test_processes_beyond_the_baseline_are_strays() -> None:
    assert await (await baselined(RUNTIME, RUNTIME | {BUILD})).check_processes() == "strays"


@pytest.mark.parametrize(
    "scans", [(UNSCANNED, RUNTIME), (RUNTIME, UNSCANNED)], ids=["baseline failed", "later failed"]
)
async def test_a_failed_scan_leaves_the_processes_unknown(
    scans: tuple[ProcessScan, ...],
) -> None:
    assert await (await baselined(*scans)).check_processes() == "unknown"


async def test_without_a_baseline_the_processes_are_unknown_and_unscanned() -> None:
    live = CountingLiveProcesses()

    assert await RunWindow(live).check_processes() == "unknown"
    assert live.tags == []


async def test_without_a_scanner_the_processes_are_unknown() -> None:
    run_window = RunWindow(None)
    run_window.note_launch("tag")
    await run_window.take_baseline()

    assert await run_window.check_processes() == "unknown"


async def test_before_the_agent_is_launched_its_processes_are_unknown_and_unscanned() -> None:
    live = CountingLiveProcesses(RUNTIME, RUNTIME)
    run_window = RunWindow(live)
    await run_window.take_baseline()

    assert await run_window.check_processes() == "unknown"
    assert live.tags == []


async def test_a_claim_reported_with_clear_processes_reuses_the_window() -> None:
    run_window = await baselined(RUNTIME, RUNTIME)
    run_window.see(lint_started())
    run_window.record(run_window.admit_check("Lint"), LINT)
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)

    assert await run_window.find_reuse(ticket, HOST_ENVIRONMENT) == Reuse(
        run_window.window, HOST_ENVIRONMENT
    )


async def test_a_claim_waits_for_its_start_to_be_reported() -> None:
    run_window = await baselined(RUNTIME, RUNTIME)
    ticket = run_window.admit_completion("done")
    finding = asyncio.create_task(run_window.find_reuse(ticket, HOST_ENVIRONMENT))
    run_window.see(started("read", "Read"))
    await asyncio.sleep(0)  # fixed wait: one turn of the loop, for the finding to start waiting
    assert not finding.done()

    run_window.see(DONE)
    await eventually(finding.done)

    reuse = finding.result()
    assert reuse is not None
    assert reuse.window.completions == {"done": 1}


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_whose_start_isnt_reported_in_time_reuses_nothing() -> None:
    run_window = await baselined(RUNTIME, RUNTIME)

    assert (
        await run_window.find_reuse(run_window.admit_completion("done"), HOST_ENVIRONMENT) is None
    )


async def test_a_claim_with_strays_reuses_nothing() -> None:
    run_window = await baselined(RUNTIME, RUNTIME | {BUILD})
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)

    assert await run_window.find_reuse(ticket, HOST_ENVIRONMENT) is None


@pytest.mark.parametrize("scans", [(), (UNSCANNED,)], ids=["no baseline", "baseline failed"])
async def test_a_claim_without_known_baseline_processes_reuses_nothing(
    scans: tuple[ProcessScan, ...],
) -> None:
    run_window = RunWindow(FakeLiveProcesses(*scans))
    if scans:
        run_window.note_launch("tag")
        await run_window.take_baseline()
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)

    assert await run_window.find_reuse(ticket, HOST_ENVIRONMENT) is None


async def test_an_orbit_call_of_a_run_on_the_host_takes_no_baseline() -> None:
    live = CountingLiveProcesses(RUNTIME)
    run_window = RunWindow(live)
    run_window.note_launch("tag")

    await run_window.see_orbit_call()

    assert live.tags == []
    assert await run_window.check_processes() == "unknown"


async def test_a_foreign_call_of_a_run_on_the_host_leaves_its_baseline_to_get_task() -> None:
    run_window = RunWindow(FakeLiveProcesses(RUNTIME, RUNTIME))
    run_window.note_launch("tag")
    run_window.see(started("bash", "Bash"))

    await run_window.take_baseline()

    assert await run_window.check_processes() == "clear"


async def test_the_get_task_start_seen_while_the_host_baseline_is_scanned_keeps_it() -> None:
    live = GatedLiveProcesses()
    run_window = RunWindow(live)
    run_window.note_launch("tag")
    taking = asyncio.create_task(run_window.take_baseline())
    await asyncio.wait_for(live.entered.wait(), 5)

    run_window.see(orbit_started("get", "get_task"))
    live.gate.set()
    await asyncio.wait_for(taking, 5)

    assert await run_window.check_processes() == "clear"
