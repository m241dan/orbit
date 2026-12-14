"""Check reuse in a contained run: each turn's container scanned through the habitat runtime,
every process in it, its baseline retaken at the turn's first tool call and compared at
``complete_task``; a turn whose first call is foreign reuses nothing."""

import asyncio
from datetime import timedelta

import pytest

from orbit.agent.application import run_window as run_window_module
from orbit.agent.application.container_processes import make_container_scanner
from orbit.agent.application.ports import ProcessScanFailed
from orbit.agent.application.run_window import RunWindow
from orbit.agent.domain.check_reuse import HOST_ENVIRONMENT, CompletionTicket, Reuse
from orbit.agent.domain.stray_processes import UNSCANNED, ProcessIdentity, ProcessScan
from orbit.protocol import AssistantMessage, ToolCallStarted
from tests.loop_quiet import quiet_within
from tests.runtime_fakes import FakeHabitatRuntime

AGENT = frozenset({ProcessIdentity(pid=1, start_ticks=50), ProcessIdentity(pid=7, start_ticks=60)})
"""The container's init, and the agent's runtime with its MCP servers, up by its first call."""

STRAY = ProcessIdentity(pid=31, start_ticks=900)
"""A process the agent started in the container and left running."""

DONE = ToolCallStarted(
    turn_id="t",
    call_id="done",
    name="mcp__orbit__complete_task",
    arguments={"summary": "done"},
    orbit_tool="complete_task",
)
"""The agent's ``complete_task`` call with the summary ``done``, started."""

GET_TASK = ToolCallStarted(
    turn_id="t", call_id="get", name="mcp__orbit__get_task", arguments={}, orbit_tool="get_task"
)
"""The agent's ``get_task`` call, started."""

BASH = ToolCallStarted(turn_id="t", call_id="bash", name="Bash", arguments={})
"""The agent's call of Bash, not one of Orbit's tools, started."""


def turn_window(runtime: FakeHabitatRuntime, *container_ids: str) -> RunWindow:
    """A run's window whose turns scan the containers ``container_ids`` through ``runtime``,
    the last one's turn started."""
    run_window = RunWindow(None)
    scan_container = make_container_scanner(runtime)
    for container_id in container_ids:
        run_window.start_turn(scan_container(container_id))
    return run_window


async def claim_reuse(run_window: RunWindow) -> Reuse | None:
    """What a claim made by ``complete_task`` in the turn may count passes from, its start
    reported."""
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)
    return await run_window.find_reuse(ticket, HOST_ENVIRONMENT)


async def reuse_after(*scans: ProcessScan) -> Reuse | None:
    """What a claim may count passes from in a turn whose container ``c1`` is scanned as
    ``scans`` say, at its first Orbit tool call and then at ``complete_task``."""
    run_window = turn_window(FakeHabitatRuntime(scans={"c1": scans}), "c1")
    await run_window.see_orbit_call()
    return await claim_reuse(run_window)


async def held_on_own_start(runtime: FakeHabitatRuntime) -> tuple[RunWindow, CompletionTicket]:
    """A run's window whose ``complete_task`` call, with the returned ticket, was reported in
    its first turn, in container ``c1``, and whose second turn, in ``c2``, took its baseline at
    an Orbit call whose own start isn't reported yet."""
    run_window = turn_window(runtime, "c1")
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)
    run_window.start_turn(make_container_scanner(runtime)("c2"))
    await run_window.see_orbit_call()
    return run_window, ticket


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have a claim wait a moment for the starts it waits on."""
    monkeypatch.setattr(run_window_module, "COMPLETION_WAIT", timedelta(seconds=0.05))


async def test_the_scanner_lists_every_process_in_the_container_whatever_the_tag() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT]})

    assert await make_container_scanner(runtime)("c1")() == AGENT
    assert runtime.scanned == ["c1"]


@pytest.mark.parametrize("scans", [{"c1": [UNSCANNED]}, {}], ids=["runtime failed", "gone"])
async def test_a_failing_runtime_or_a_missing_container_fails_the_scan(
    scans: dict[str, list[ProcessScan]],
) -> None:
    scan = make_container_scanner(FakeHabitatRuntime(scans=scans))("c1")

    with pytest.raises(ProcessScanFailed):
        await scan()


async def test_the_same_processes_at_complete_task_as_at_the_first_call_allow_reuse() -> None:
    assert await reuse_after(AGENT, AGENT) is not None


async def test_one_extra_process_at_complete_task_reuses_nothing() -> None:
    assert await reuse_after(AGENT, AGENT | {STRAY}) is None


@pytest.mark.parametrize(
    "scans",
    [(UNSCANNED, AGENT), (AGENT, UNSCANNED), (AGENT,)],
    ids=["baseline failed", "later failed", "container gone"],
)
async def test_a_scan_failure_reuses_nothing(scans: tuple[ProcessScan, ...]) -> None:
    assert await reuse_after(*scans) is None


async def test_the_baseline_is_taken_once_at_the_turns_first_orbit_call() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT, AGENT]})
    run_window = turn_window(runtime, "c1")

    await run_window.see_orbit_call()
    await run_window.take_baseline()

    assert runtime.scanned == ["c1"]
    assert await run_window.check_processes() == "clear"


async def test_a_second_turns_baseline_is_taken_afresh_in_its_own_container() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT], "c2": [AGENT | {STRAY}, AGENT | {STRAY}]})
    run_window = turn_window(runtime, "c1")
    await run_window.see_orbit_call()

    run_window.start_turn(make_container_scanner(runtime)("c2"))
    await run_window.see_orbit_call()

    assert runtime.scanned == ["c1", "c2"]
    assert await claim_reuse(run_window) is not None


async def test_a_turn_without_a_scanner_reuses_nothing() -> None:
    run_window = RunWindow(None)
    run_window.start_turn(None)
    await run_window.see_orbit_call()

    assert await claim_reuse(run_window) is None


class GatedScan:
    """A scan that answers ``AGENT`` only once :attr:`gate` is set, :attr:`entered` set as it
    starts waiting."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()

    async def __call__(self) -> frozenset[ProcessIdentity]:
        self.entered.set()
        await self.gate.wait()
        return AGENT


async def test_a_baseline_scan_a_new_turn_overtakes_is_dropped() -> None:
    gated = GatedScan()
    run_window = RunWindow(None)
    run_window.start_turn(gated)
    taking = asyncio.create_task(run_window.see_orbit_call())
    await asyncio.wait_for(gated.entered.wait(), 5)

    run_window.start_turn(make_container_scanner(FakeHabitatRuntime(scans={"c2": [AGENT]}))("c2"))
    gated.gate.set()
    await asyncio.wait_for(taking, 5)

    assert await run_window.check_processes() == "unknown"


async def test_a_stray_started_by_a_turns_first_call_being_foreign_reuses_nothing() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT | {STRAY}] * 4})
    run_window = turn_window(runtime, "c1")
    run_window.see(BASH)

    for _ in range(3):
        await run_window.see_orbit_call()

    assert runtime.scanned == []
    assert await claim_reuse(run_window) is None


async def test_a_turn_whose_processes_stay_those_at_its_first_call_allows_reuse() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT, AGENT]})
    run_window = turn_window(runtime, "c1")
    run_window.see(GET_TASK)
    await run_window.see_orbit_call()

    run_window.see(BASH)

    assert await claim_reuse(run_window) is not None


async def test_a_foreign_call_started_while_the_baseline_is_scanned_refuses_it() -> None:
    gated = GatedScan()
    run_window = RunWindow(None)
    run_window.start_turn(gated)
    taking = asyncio.create_task(run_window.see_orbit_call())
    await asyncio.wait_for(gated.entered.wait(), 5)

    run_window.see(BASH)
    gated.gate.set()
    await asyncio.wait_for(taking, 5)

    assert await claim_reuse(run_window) is None


async def test_a_foreign_start_before_the_baseline_calls_own_start_refuses_a_landed_baseline() -> (
    None
):
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT | {STRAY}, AGENT | {STRAY}]})
    run_window = turn_window(runtime, "c1")
    await run_window.see_orbit_call()

    run_window.see(BASH)
    run_window.see(GET_TASK)

    assert await claim_reuse(run_window) is None


async def test_the_baseline_calls_own_start_before_any_foreign_one_allows_reuse() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT, AGENT]})
    run_window = turn_window(runtime, "c1")
    await run_window.see_orbit_call()

    run_window.see(GET_TASK)
    run_window.see(BASH)

    assert await claim_reuse(run_window) is not None


async def test_the_own_start_and_a_message_seen_while_the_baseline_is_scanned_keep_it() -> None:
    gated = GatedScan()
    run_window = RunWindow(None)
    run_window.start_turn(gated)
    taking = asyncio.create_task(run_window.see_orbit_call())
    await asyncio.wait_for(gated.entered.wait(), 5)

    run_window.see(GET_TASK)
    run_window.see(AssistantMessage(turn_id="t", text="Reading the task."))
    gated.gate.set()
    await asyncio.wait_for(taking, 5)

    assert await claim_reuse(run_window) is not None


async def test_a_turns_container_is_scanned_whole_whatever_tag_the_agent_launched_with() -> None:
    runtime = FakeHabitatRuntime(scans={"c1": [AGENT, AGENT]})
    run_window = turn_window(runtime, "c1")
    run_window.note_launch("tag")

    await run_window.see_orbit_call()

    assert await run_window.check_processes() == "clear"


async def test_a_claim_reported_before_the_turn_waits_for_the_baseline_calls_own_start() -> None:
    run_window, ticket = await held_on_own_start(FakeHabitatRuntime(scans={"c2": [AGENT, AGENT]}))
    finding = asyncio.create_task(run_window.find_reuse(ticket, HOST_ENVIRONMENT))
    assert await quiet_within(1)
    assert not finding.done()

    run_window.see(GET_TASK)

    assert await asyncio.wait_for(finding, 5) is not None


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_whose_baseline_calls_own_start_never_comes_reuses_nothing() -> None:
    run_window, ticket = await held_on_own_start(FakeHabitatRuntime(scans={"c2": [AGENT, AGENT]}))

    assert await run_window.find_reuse(ticket, HOST_ENVIRONMENT) is None
