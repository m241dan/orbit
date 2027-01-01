import asyncio
from datetime import timedelta
from functools import partial

import pytest

from orbit.agent.application import run_window as run_window_module
from orbit.agent.application.run_window import RunWindow
from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    SCAN_FAILED,
    CheckRun,
    CheckTicket,
    CompletionTicket,
    Reuse,
    ReuseStop,
    count_reusable_steps,
)
from orbit.agent.domain.stray_processes import UNSCANNED, ProcessIdentity, ProcessScan
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import AssistantMessage, ToolCallFinished, ToolCallStarted
from tests.claim_fakes import BUILD, RUNTIME, FakeLiveProcesses
from tests.waiting import eventually, pause_for

LOCAL_ENVIRONMENT = "digest:local"


LINT = CheckRun(
    step="Lint",
    command=("ruff", "check"),
    result="passed",
    tree_before="tree",
    tree_after="tree",
    environment=LOCAL_ENVIRONMENT,
)

LINT_STEP = VerificationStep(name="Lint", command=("ruff", "check"))


def started(call_id: str, tool: str, **arguments: object) -> ToolCallStarted:
    return ToolCallStarted(turn_id="t", call_id=call_id, name=tool, arguments=dict(arguments))


def orbit_started(call_id: str, orbit_tool: str, **arguments: object) -> ToolCallStarted:
    return started(call_id, f"mcp__orbit__{orbit_tool}", **arguments).model_copy(
        update={"orbit_tool": orbit_tool}
    )


def lint_started(call_id: str = "lint") -> ToolCallStarted:
    return orbit_started(call_id, "run_check", step="Lint")


DONE = orbit_started("done", "complete_task", summary="done")


class CountingLiveProcesses(FakeLiveProcesses):
    def __init__(self, *scans: ProcessScan) -> None:
        super().__init__(*scans)
        self.tags: list[str] = []

    async def __call__(self, tag: str) -> frozenset[ProcessIdentity]:
        self.tags.append(tag)
        return await super().__call__(tag)


def in_turn(live: FakeLiveProcesses, container: str = "c1") -> RunWindow:
    run_window = RunWindow()
    run_window.start_turn(partial(live, container))
    return run_window


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_window_module, "COMPLETION_WAIT", timedelta(seconds=0.05))


async def baselined(*scans: ProcessScan) -> RunWindow:
    run_window = in_turn(FakeLiveProcesses(*scans))
    await run_window.take_baseline()
    return run_window


def test_a_new_run_window_is_empty() -> None:
    assert RunWindow().window == EMPTY_WINDOW


def test_seeing_a_tool_calls_start_and_finish_moves_the_window() -> None:
    run_window = RunWindow()

    run_window.see(started("bash", "Bash"))
    assert run_window.window.in_flight == frozenset({"bash"})

    run_window.see(ToolCallFinished(turn_id="t", call_id="bash", output=""))
    assert run_window.window.in_flight == frozenset()
    assert run_window.window.position == 1


def test_a_start_marked_as_orbits_run_check_opens_a_check_entry() -> None:
    run_window = RunWindow()

    run_window.see(lint_started())

    assert [(entry.call_id, entry.step) for entry in run_window.window.entries] == [
        ("lint", "Lint")
    ]


def test_a_start_of_run_check_without_orbits_mark_clears_the_window() -> None:
    run_window = RunWindow()
    run_window.see(lint_started("lint-1"))

    run_window.see(started("lint-2", "mcp__orbit__run_check", step="Lint"))

    assert run_window.window.entries == ()
    assert run_window.window.in_flight == frozenset({"lint-2"})


def test_seeing_an_event_other_than_a_tool_call_leaves_the_window() -> None:
    run_window = RunWindow()

    run_window.see(AssistantMessage(turn_id="t", text="hi"))

    assert run_window.window == EMPTY_WINDOW


def checked_then_bash_started() -> RunWindow:
    run_window = RunWindow()
    run_window.see(lint_started())
    run_window.record(run_window.admit_check("Lint"), LINT)
    run_window.see(started("bash", "Bash"))
    return run_window


def find_stop(run_window: RunWindow) -> ReuseStop | None:
    return count_reusable_steps(run_window.window, [LINT_STEP], "tree", LOCAL_ENVIRONMENT).stop


def test_a_foreign_call_in_flight_stops_reuse_naming_its_tool() -> None:
    assert find_stop(checked_then_bash_started()) == ReuseStop("foreign_in_flight", "Bash")


def test_a_finished_foreign_call_that_cleared_the_window_stops_reuse_naming_its_tool() -> None:
    run_window = checked_then_bash_started()

    run_window.see(ToolCallFinished(turn_id="t", call_id="bash", output=""))

    assert find_stop(run_window) == ReuseStop("window_empty", "Bash")


def test_admitting_check_calls_numbers_them_by_step() -> None:
    run_window = RunWindow()

    tickets = [run_window.admit_check(step) for step in ("Lint", "Tests", "Lint")]

    assert tickets == [CheckTicket("Lint", 0), CheckTicket("Tests", 0), CheckTicket("Lint", 1)]


def test_a_recorded_run_attaches_to_its_calls_start() -> None:
    run_window = RunWindow()
    run_window.see(lint_started())

    run_window.record(run_window.admit_check("Lint"), LINT)

    [entry] = run_window.window.entries
    assert (entry.call_id, entry.run) == ("lint", LINT)


def test_a_run_recorded_before_its_start_lands_on_its_entry_once_it_arrives() -> None:
    run_window = RunWindow()
    run_window.record(run_window.admit_check("Lint"), LINT)

    run_window.see(lint_started())

    [entry] = run_window.window.entries
    assert entry.run == LINT


def test_a_retired_call_leaves_no_entry_for_a_later_run() -> None:
    run_window = RunWindow()
    run_window.see(lint_started("lint-1"))
    run_window.retire(run_window.admit_check("Lint"))
    run_window.see(lint_started("lint-2"))

    run_window.record(run_window.admit_check("Lint"), LINT)

    assert [(entry.call_id, entry.run) for entry in run_window.window.entries] == [("lint-2", LINT)]


def test_admitting_completion_calls_numbers_them_by_summary() -> None:
    run_window = RunWindow()

    tickets = [run_window.admit_completion(summary) for summary in ("done", None, "done")]

    assert tickets == [
        CompletionTicket("done", 0),
        CompletionTicket(None, 0),
        CompletionTicket("done", 1),
    ]


async def test_the_baseline_is_taken_once_in_the_turns_container() -> None:
    live = CountingLiveProcesses(RUNTIME, RUNTIME)
    run_window = in_turn(live, "c1")

    await run_window.take_baseline()
    await run_window.take_baseline()
    assert await run_window.find_strays() == frozenset()

    assert live.tags == ["c1", "c1"]


async def test_processes_beyond_the_baseline_are_strays() -> None:
    assert await (await baselined(RUNTIME, RUNTIME | {BUILD})).find_strays() == frozenset({BUILD})


FORWARDER = ProcessIdentity(pid=20, start_ticks=3, parent_pid=1)

CONNECTION = ProcessIdentity(pid=21, start_ticks=4, parent_pid=20)


async def test_a_process_under_one_the_turn_noted_is_no_stray() -> None:
    baseline = RUNTIME | {FORWARDER}
    live = FakeLiveProcesses(baseline, baseline | {CONNECTION, BUILD})
    run_window = RunWindow()
    note = run_window.start_turn(partial(live, "c1"))
    note(FORWARDER)
    await run_window.take_baseline()

    assert await run_window.find_strays() == frozenset({BUILD})


async def test_a_note_from_an_earlier_turn_leaves_nothing_out_of_the_next() -> None:
    run_window = RunWindow()
    earlier = run_window.start_turn(None)
    run_window.start_turn(partial(FakeLiveProcesses(RUNTIME, RUNTIME | {CONNECTION}), "c2"))
    earlier(ProcessIdentity(pid=21, start_ticks=4))
    await run_window.take_baseline()

    assert await run_window.find_strays() == frozenset({CONNECTION})


@pytest.mark.parametrize(
    "scans", [(UNSCANNED, RUNTIME), (RUNTIME, UNSCANNED)], ids=["baseline failed", "later failed"]
)
async def test_a_failed_scan_leaves_the_processes_unknown(
    scans: tuple[ProcessScan, ...],
) -> None:
    assert await (await baselined(*scans)).find_strays() == UNSCANNED


async def test_without_a_baseline_the_processes_are_unknown_and_unscanned() -> None:
    live = CountingLiveProcesses()

    assert await in_turn(live).find_strays() == UNSCANNED
    assert live.tags == []


async def test_without_a_scanner_the_processes_are_unknown() -> None:
    run_window = RunWindow()
    run_window.start_turn(None)
    await run_window.take_baseline()

    assert await run_window.find_strays() == UNSCANNED


async def test_before_a_turn_starts_its_processes_are_unknown() -> None:
    run_window = RunWindow()
    await run_window.take_baseline()

    assert await run_window.find_strays() == UNSCANNED


async def test_a_claim_reported_with_clear_processes_reuses_the_window() -> None:
    run_window = await baselined(RUNTIME, RUNTIME)
    run_window.see(lint_started())
    run_window.record(run_window.admit_check("Lint"), LINT)
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)

    assert await run_window.find_reuse(ticket, LOCAL_ENVIRONMENT) == Reuse(
        run_window.window, LOCAL_ENVIRONMENT
    )


async def test_a_claim_waits_for_its_start_to_be_reported() -> None:
    run_window = await baselined(RUNTIME, RUNTIME)
    run_window.see(orbit_started("get", "get_task"))
    ticket = run_window.admit_completion("done")
    finding = asyncio.create_task(run_window.find_reuse(ticket, LOCAL_ENVIRONMENT))
    run_window.see(started("bash", "Bash"))
    await pause_for(0, why="one turn of the loop, for the finding to start waiting")
    assert not finding.done()

    run_window.see(DONE)
    await eventually(finding.done)

    reuse = finding.result()
    assert isinstance(reuse, Reuse)
    assert reuse.window.completions == {"done": 1}


@pytest.mark.usefixtures("short_wait")
async def test_a_claim_whose_start_isnt_reported_in_time_reuses_nothing() -> None:
    run_window = await baselined(RUNTIME, RUNTIME)

    assert await run_window.find_reuse(
        run_window.admit_completion("done"), LOCAL_ENVIRONMENT
    ) == ReuseStop("completion_not_seen", "")


async def test_a_claim_with_strays_reuses_nothing() -> None:
    run_window = await baselined(RUNTIME, RUNTIME | {BUILD})
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)

    assert await run_window.find_reuse(ticket, LOCAL_ENVIRONMENT) == ReuseStop(
        "strays", f"pid {BUILD.pid}", 1
    )


@pytest.mark.parametrize("scans", [(), (UNSCANNED,)], ids=["no baseline", "baseline failed"])
async def test_a_claim_without_known_baseline_processes_reuses_nothing(
    scans: tuple[ProcessScan, ...],
) -> None:

    run_window = in_turn(FakeLiveProcesses(*scans)) if scans else RunWindow()
    await run_window.take_baseline()
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)

    assert await run_window.find_reuse(ticket, LOCAL_ENVIRONMENT) == ReuseStop("no_baseline", "")


async def claim(run_window: RunWindow) -> Reuse | ReuseStop:
    ticket = run_window.admit_completion("done")
    run_window.see(DONE)
    return await run_window.find_reuse(ticket, LOCAL_ENVIRONMENT)


async def test_a_claim_in_a_turn_without_a_scanner_has_no_baseline() -> None:
    run_window = RunWindow()
    run_window.start_turn(None)
    await run_window.see_orbit_call()

    assert await claim(run_window) == ReuseStop("no_baseline", "")


async def test_a_claim_in_a_turn_opened_with_a_foreign_tool_names_it() -> None:
    run_window = in_turn(FakeLiveProcesses(RUNTIME, RUNTIME))
    run_window.see(started("bash", "Bash"))
    run_window.see(started("edit", "Edit"))
    await run_window.see_orbit_call()

    assert await claim(run_window) == ReuseStop("no_baseline", "Bash")


async def test_a_claim_whose_baseline_is_refused_while_it_waits_names_the_foreign_tool() -> None:
    run_window = in_turn(FakeLiveProcesses(RUNTIME, RUNTIME))
    await run_window.see_orbit_call()
    ticket = run_window.admit_completion("done")
    finding = asyncio.create_task(run_window.find_reuse(ticket, LOCAL_ENVIRONMENT))
    await pause_for(0, why="one turn of the loop, for the finding to start waiting")

    run_window.see(started("bash", "Bash"))
    run_window.see(DONE)
    await eventually(finding.done)

    assert finding.result() == ReuseStop("no_baseline", "Bash")


async def test_a_claim_whose_final_scan_fails_has_no_baseline() -> None:
    run_window = await baselined(RUNTIME, UNSCANNED)

    assert await claim(run_window) == ReuseStop("no_baseline", SCAN_FAILED)


async def test_a_claim_with_a_stray_names_its_command() -> None:
    sleep = ProcessIdentity(pid=12, start_ticks=3, command="sleep 100")
    run_window = await baselined(RUNTIME, RUNTIME | {sleep})

    assert await claim(run_window) == ReuseStop("strays", "sleep 100", 1)


async def test_a_claim_with_many_strays_lists_five_and_counts_the_rest() -> None:
    strays = frozenset(
        ProcessIdentity(pid=20 + number, start_ticks=3, command=f"sleep {number}")
        for number in range(7)
    )
    run_window = await baselined(RUNTIME, RUNTIME | strays)

    assert await claim(run_window) == ReuseStop(
        "strays", "sleep 0, sleep 1, sleep 2, sleep 3, sleep 4 and 2 more", 7
    )
