from dataclasses import replace

import pytest

from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    SCAN_FAILED,
    CallKind,
    CheckCall,
    CheckEntry,
    CheckResult,
    CheckRun,
    CheckTicket,
    CheckWindow,
    CompletionCall,
    CompletionTicket,
    ForeignCall,
    Reuse,
    ReuseOutcome,
    ReuseStop,
    SafeCall,
    admit_check_call,
    admit_completion_call,
    classify_call,
    count_reusable_steps,
    decide_reuse,
    is_completion_reported,
    record_call_finish,
    record_call_start,
    record_check_run,
    record_check_runs,
    retire_check_call,
    stop_for_proofs,
    stop_reuse,
    word_reuse,
)
from orbit.agent.domain.stray_processes import (
    UNSCANNED,
    ProcessIdentity,
    ProcessScan,
    Unscanned,
)
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree
from orbit.agent.domain.verification import VerificationStep

LINT_0 = CheckTicket("Lint", 0)


LOCAL_ENVIRONMENT = "digest:local"


def _run(step: str, result: CheckResult = "passed") -> CheckRun:
    return CheckRun(
        step=step,
        command=("uv", "run", "pytest"),
        result=result,
        tree_before="tree",
        tree_after="tree",
        environment=LOCAL_ENVIRONMENT,
    )


@pytest.mark.parametrize(
    ("orbit_tool", "arguments", "kind"),
    [
        ("run_check", {"step": "Unit tests"}, CheckCall("Unit tests")),
        ("run_check", {}, CheckCall("")),
        ("run_check", {"step": 3}, CheckCall("")),
        ("get_task", {}, SafeCall()),
        ("report_progress", {"note": "tests"}, SafeCall()),
        ("complete_task", {"summary": "Done"}, CompletionCall("Done")),
        ("complete_task", {}, CompletionCall(None)),
        ("complete_task", {"summary": 3}, CompletionCall(None)),
        ("suggest_task", {}, ForeignCall("mcp__orbit__x")),
        ("give_up", {"reason": "stuck"}, ForeignCall("mcp__orbit__x")),
        ("run_command", {"command": "make"}, ForeignCall("mcp__orbit__x")),
        (None, {"file_path": "a.py"}, ForeignCall("mcp__orbit__x")),
        (None, {"step": "Unit tests"}, ForeignCall("mcp__orbit__x")),
    ],
)
def test_classify_call_names_each_call_by_orbits_name_for_its_tool(
    orbit_tool: str | None, arguments: dict[str, object], kind: CallKind
) -> None:
    assert classify_call(orbit_tool, "mcp__orbit__x", arguments, ()) == kind


READ_ONLY = ("Read", "Grep")


@pytest.mark.parametrize("tool", READ_ONLY)
def test_classify_call_makes_a_read_only_runtime_tool_safe(tool: str) -> None:
    assert classify_call(None, tool, {"file_path": "a.py"}, READ_ONLY) == SafeCall()


@pytest.mark.parametrize("tool", ["Bash", "Edit", "Write", "Task", "Agent", "Frobnicate"])
def test_classify_call_keeps_a_tool_outside_the_read_only_ones_foreign(tool: str) -> None:
    assert classify_call(None, tool, {}, READ_ONLY) == ForeignCall(tool)


def test_classify_call_judges_orbits_tools_by_orbits_name_not_the_read_only_list() -> None:
    assert classify_call("give_up", "Read", {}, READ_ONLY) == ForeignCall("Read")


def test_empty_window_has_no_position_calls_or_entries() -> None:
    assert CheckWindow(position=0, in_flight=frozenset(), entries=()) == EMPTY_WINDOW


def test_a_check_start_appends_a_pending_entry_at_its_position() -> None:
    window = record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint"))

    assert window == CheckWindow(
        position=1,
        in_flight=frozenset(),
        entries=(
            CheckEntry(call_id="c1", step="Lint", number=0, position=0, started="clear", run=None),
        ),
        starts={"Lint": 1},
    )


def test_a_foreign_start_after_a_check_run_clears_it() -> None:
    checked = record_check_run(
        record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), LINT_0, _run("Lint")
    )

    window = record_call_start(checked, "f1", ForeignCall("Bash"))

    assert window.entries == ()
    assert window.in_flight == frozenset({"f1"})
    assert window.position == 2


def test_a_foreign_start_keeps_calls_already_in_flight() -> None:
    first = record_call_start(EMPTY_WINDOW, "f1", ForeignCall("Bash"))

    window = record_call_start(first, "f2", ForeignCall("Bash"))

    assert window.in_flight == frozenset({"f1", "f2"})


def test_a_check_started_with_a_foreign_call_in_flight_is_noted() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall("Bash"))

    window = record_call_start(foreign, "c1", CheckCall("Lint"))

    assert [entry.started for entry in window.entries] == ["foreign_in_flight"]


def test_a_check_started_after_the_foreign_call_finished_is_clear() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall("Bash"))
    early = record_call_start(foreign, "c1", CheckCall("Lint"))
    finished = record_call_finish(early, "f1")

    window = record_call_start(finished, "c2", CheckCall("Tests"))

    assert finished.in_flight == frozenset()
    assert [entry.started for entry in window.entries] == ["foreign_in_flight", "clear"]


@pytest.mark.parametrize("kind", [SafeCall(), CompletionCall("Done")])
def test_safe_and_completion_starts_leave_the_entries_in_place(kind: CallKind) -> None:
    checked = record_check_run(
        record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), LINT_0, _run("Lint")
    )

    window = record_call_start(checked, "s1", kind)

    assert window.entries == checked.entries
    assert window.in_flight == frozenset()
    assert window.position == 2


def test_completion_starts_are_counted_by_summary() -> None:
    window = _starts(
        EMPTY_WINDOW, CompletionCall("Done"), CompletionCall(None), CompletionCall("Done")
    )

    assert window.completions == {"Done": 2, None: 1}


def test_a_foreign_start_after_a_completion_keeps_its_count() -> None:
    completed = record_call_start(EMPTY_WINDOW, "done", CompletionCall("Done"))

    window = record_call_start(completed, "f1", ForeignCall("Bash"))

    assert window.completions == {"Done": 1}


@pytest.mark.parametrize("kind", [SafeCall(), CheckCall("Lint"), ForeignCall("Bash")])
def test_other_starts_count_no_completion(kind: CallKind) -> None:
    assert record_call_start(EMPTY_WINDOW, "c1", kind).completions == {}


def test_a_check_run_fills_the_entry_of_its_ticket() -> None:
    started = record_call_start(
        record_call_start(
            record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), "c2", CheckCall("Tests")
        ),
        "c3",
        CheckCall("Lint"),
    )
    run = _run("Lint", "failed")

    window = record_check_run(started, CheckTicket("Lint", 1), run)

    assert [entry.run for entry in window.entries] == [None, None, run]


def test_runs_of_a_step_fill_their_own_entries_in_any_order() -> None:
    started = record_call_start(
        record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), "c2", CheckCall("Lint")
    )
    first = _run("Lint", "failed")
    second = _run("Lint")

    window = record_check_run(
        record_check_run(started, CheckTicket("Lint", 1), second), LINT_0, first
    )

    assert [entry.run for entry in window.entries] == [first, second]


def test_a_check_run_whose_entry_a_foreign_call_cleared_leaves_the_window() -> None:
    started = record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint"))
    cleared = record_call_start(started, "read", ForeignCall("Bash"))

    assert record_check_run(cleared, LINT_0, _run("Lint")) == cleared


def test_a_check_run_before_its_start_is_held_until_the_start_adds_its_entry() -> None:
    run = _run("Lint")
    holding = record_check_run(EMPTY_WINDOW, LINT_0, run)

    window = record_call_start(holding, "c1", CheckCall("Lint"))

    assert holding.held == {LINT_0: (run,)}
    assert holding.entries == ()
    assert window.held == {}
    assert [(entry.call_id, entry.position, entry.run) for entry in window.entries] == [
        ("c1", 0, run)
    ]


def test_a_held_run_lands_on_its_own_entry_not_an_earlier_late_start() -> None:
    build = VerificationStep(name="build", command=("make",))
    test = VerificationStep(name="test", command=("pytest",))
    early = CheckRun(
        step="build",
        command=build.command,
        result="failed",
        tree_before="t1",
        tree_after="t1",
        environment=LOCAL_ENVIRONMENT,
    )
    tested = CheckRun(
        step="test",
        command=test.command,
        result="passed",
        tree_before="t1",
        tree_after="t1",
        environment=LOCAL_ENVIRONMENT,
    )
    holding = record_check_run(EMPTY_WINDOW, CheckTicket("build", 0), early)
    started = _starts(holding, CheckCall("build"), CheckCall("test"))
    ran_tests = _starts(
        record_check_run(started, CheckTicket("test", 0), tested), CheckCall("build")
    )

    rebuilt = replace(early, result="passed")

    window = record_check_run(ran_tests, CheckTicket("build", 1), rebuilt)

    assert [(entry.step, entry.position, entry.run) for entry in window.entries] == [
        ("build", 0, early),
        ("test", 1, tested),
        ("build", 2, rebuilt),
    ]
    assert count_reusable_steps(window, (build, test), "t1", LOCAL_ENVIRONMENT).reused == 0


def test_a_held_run_outlasts_a_foreign_call_and_lands_on_the_new_entry() -> None:
    run = _run("Lint")
    holding = record_check_run(EMPTY_WINDOW, LINT_0, run)
    cleared = record_call_start(holding, "read", ForeignCall("Bash"))

    window = record_call_start(cleared, "c1", CheckCall("Lint"))

    assert [(entry.position, entry.started, entry.run) for entry in window.entries] == [
        (1, "foreign_in_flight", run)
    ]
    assert window.held == {}


def test_a_held_run_of_another_ticket_stays_held_past_a_start() -> None:
    later = CheckTicket("Lint", 1)
    run = _run("Lint")
    holding = record_check_run(EMPTY_WINDOW, later, run)

    window = record_call_start(holding, "c1", CheckCall("Lint"))

    assert window.held == {later: (run,)}
    assert [entry.run for entry in window.entries] == [None]


def test_finishing_an_unknown_call_leaves_the_window() -> None:
    window = record_call_start(EMPTY_WINDOW, "f1", ForeignCall("Bash"))

    assert record_call_finish(window, "f2") == window


def test_windows_are_unchanged_by_every_function() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall("Bash"))
    started = record_call_start(foreign, "c1", CheckCall("Lint"))
    snapshot = CheckWindow(
        started.position,
        started.in_flight,
        started.entries,
        {"Lint": 1},
        in_flight_tools={"f1": "Bash"},
    )

    record_call_start(started, "f2", ForeignCall("Bash"))
    record_call_start(started, "c2", CheckCall("Lint"))
    record_call_start(started, "done", CompletionCall("Done"))
    record_call_finish(started, "f1")
    record_check_run(started, LINT_0, _run("Lint"))
    record_check_run(started, CheckTicket("Lint", 1), _run("Lint"))
    record_check_runs(started, LINT_0, (_run("Lint"), _run("Lint")))
    admit_check_call(started, "Lint")
    admit_completion_call(started, "Done")
    retire_check_call(started, CheckTicket("Lint", 0))
    retire_check_call(started, CheckTicket("Lint", 1))

    assert started == snapshot
    assert CheckWindow(position=0, in_flight=frozenset(), entries=()) == EMPTY_WINDOW


STEPS = (
    VerificationStep(name="A", command=("make", "a")),
    VerificationStep(name="B", command=("make", "b")),
    VerificationStep(name="C", command=("make", "c")),
)
COMMANDS = {step.name: step.command for step in STEPS}


def _step_run(
    step: str,
    result: CheckResult = "passed",
    trees: tuple[Tree, Tree] = ("t1", "t1"),
    command: tuple[str, ...] | None = None,
    environment: str = LOCAL_ENVIRONMENT,
) -> CheckRun:
    return CheckRun(
        step=step,
        command=COMMANDS.get(step, ("other",)) if command is None else command,
        result=result,
        tree_before=trees[0],
        tree_after=trees[1],
        environment=environment,
    )


def _checked(window: CheckWindow, run: CheckRun) -> CheckWindow:
    ticket = CheckTicket(run.step, window.starts.get(run.step, 0))
    started = record_call_start(window, f"c{window.position}", CheckCall(run.step))
    return record_check_run(started, ticket, run)


def _window(*runs: CheckRun) -> CheckWindow:
    return _ran(EMPTY_WINDOW, *runs)


def _ran(window: CheckWindow, *runs: CheckRun) -> CheckWindow:
    return _ran(_checked(window, runs[0]), *runs[1:]) if runs else window


def _reusable(window: CheckWindow, tree_now: Tree = "t1") -> int:
    return count_reusable_steps(window, STEPS, tree_now, LOCAL_ENVIRONMENT).reused


def test_every_step_run_in_order_and_passing_is_reused() -> None:
    assert _reusable(_window(_step_run("A"), _step_run("B"), _step_run("C"))) == 3


def test_nothing_is_reused_from_an_empty_window() -> None:
    assert _reusable(EMPTY_WINDOW) == 0


def test_nothing_is_reused_when_no_steps_are_picked() -> None:
    window = _window(_step_run("A"))

    assert count_reusable_steps(window, (), "t1", LOCAL_ENVIRONMENT).reused == 0


def test_steps_after_a_missing_first_step_are_not_reused() -> None:
    assert _reusable(_window(_step_run("B"), _step_run("C"))) == 0


def test_reuse_stops_at_the_first_step_without_a_run() -> None:
    assert _reusable(_window(_step_run("A"), _step_run("C"))) == 1


def test_a_step_run_before_an_earlier_step_is_not_reused() -> None:
    assert _reusable(_window(_step_run("B"), _step_run("A"), _step_run("C"))) == 1


def test_a_step_that_failed_then_passed_is_not_reused() -> None:
    window = _window(_step_run("A", "failed"), _step_run("A"), _step_run("B"), _step_run("C"))

    assert _reusable(window) == 0


def test_a_step_that_passed_then_failed_is_not_reused() -> None:
    window = _window(_step_run("A"), _step_run("B"), _step_run("B", "failed"), _step_run("C"))

    assert _reusable(window) == 1


def test_a_step_that_changed_the_tree_is_not_reused() -> None:
    window = _window(_step_run("A", trees=("t0", "t1")), _step_run("B"), _step_run("C"))

    assert _reusable(window) == 0


def test_runs_on_another_tree_than_now_are_not_reused() -> None:
    assert _reusable(_window(_step_run("A"), _step_run("B"), _step_run("C")), "t2") == 0


@pytest.mark.parametrize(
    ("trees", "tree_now"),
    [
        ((GitFailed(), "t1"), "t1"),
        (("t1", GitFailed()), "t1"),
        ((GitFailed(), GitFailed()), GitFailed()),
        (("t1", "t1"), GitFailed()),
        ((NotTaken(), "t1"), "t1"),
        (("t1", NotTaken()), "t1"),
        ((NotTaken(), NotTaken()), NotTaken()),
        (("t1", "t1"), NotTaken()),
    ],
)
def test_a_tree_that_could_not_be_fingerprinted_is_not_reused(
    trees: tuple[Tree, Tree], tree_now: Tree
) -> None:
    window = _window(_step_run("A", trees=trees), _step_run("B", trees=trees))

    assert _reusable(window, tree_now) == 0


def test_a_run_of_another_command_is_not_reused() -> None:
    assert _reusable(_window(_step_run("A", command=("make", "old")), _step_run("B"))) == 0


def test_a_run_in_another_environment_is_not_reused() -> None:
    assert _reusable(_window(_step_run("A", environment="sha256:abc"), _step_run("B"))) == 0


def test_a_first_run_started_with_a_foreign_call_in_flight_is_not_reused() -> None:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))
    first = _checked(bash, _step_run("A"))
    window = _ran(record_call_finish(first, "bash"), _step_run("B"), _step_run("C"))

    assert window.in_flight == frozenset()
    assert _reusable(window) == 0


def test_a_foreign_call_after_the_runs_clears_them() -> None:
    ran = _window(_step_run("A"), _step_run("B"), _step_run("C"))
    window = record_call_finish(record_call_start(ran, "read", ForeignCall("Bash")), "read")

    assert _reusable(window) == 0


def test_nothing_is_reused_with_a_foreign_call_in_flight_now() -> None:
    ran = _window(_step_run("A"), _step_run("B"), _step_run("C"))
    window = CheckWindow(ran.position + 1, frozenset({"bash"}), ran.entries)

    assert _reusable(window) == 0


def test_runs_of_steps_not_picked_do_not_block_reuse() -> None:
    window = _window(_step_run("A"), _step_run("Docs"), _step_run("B"), _step_run("C"))

    assert _reusable(window) == 3


def _window_after_a_foreign_started_run() -> CheckWindow:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))
    first = _checked(bash, _step_run("A"))
    return _ran(record_call_finish(first, "bash"), _step_run("A"), _step_run("B"), _step_run("C"))


@pytest.mark.parametrize(
    "window",
    [
        _window(_step_run("A"), _step_run("A"), _step_run("B"), _step_run("C")),
        _window(_step_run("A"), _step_run("B"), _step_run("A"), _step_run("C")),
        _window(_step_run("A", trees=("t0", "t0")), _step_run("A"), _step_run("B"), _step_run("C")),
        _window_after_a_foreign_started_run(),
        _window(_step_run("B"), _step_run("A"), _step_run("B"), _step_run("C")),
    ],
    ids=["repeated", "latest-after-next", "first-unsound", "first-not-clear", "next-repeated"],
)
def test_the_earliest_qualifying_run_of_a_step_after_the_previous_is_taken(
    window: CheckWindow,
) -> None:
    assert _reusable(window) == 3


def test_safe_and_completion_calls_after_the_runs_keep_them() -> None:
    ran = _window(_step_run("A"), _step_run("B"), _step_run("C"))
    task = record_call_finish(record_call_start(ran, "task", SafeCall()), "task")
    window = record_call_start(task, "done", CompletionCall("Done"))

    assert _reusable(window) == 3


def test_a_pending_run_does_not_count() -> None:
    ran = _window(_step_run("A"), _step_run("B"))
    window = record_call_start(ran, "c", CheckCall("C"))

    assert _reusable(window) == 2


def test_a_retired_check_call_takes_no_later_run_of_its_step() -> None:
    started = record_call_start(EMPTY_WINDOW, "c0", CheckCall("A"))
    window = _ran(retire_check_call(started, CheckTicket("A", 0)), _step_run("B"), _step_run("A"))

    assert [(entry.step, entry.position) for entry in window.entries] == [("B", 1), ("A", 2)]
    assert count_reusable_steps(window, STEPS[:2], "t1", LOCAL_ENVIRONMENT).reused == 1


def test_admitting_check_calls_numbers_them_by_step() -> None:
    first_a, a0 = admit_check_call(EMPTY_WINDOW, "A")
    first_b, b0 = admit_check_call(first_a, "B")
    window, a1 = admit_check_call(first_b, "A")

    assert (a0, b0, a1) == (CheckTicket("A", 0), CheckTicket("B", 0), CheckTicket("A", 1))
    assert window.calls == {"A": 2, "B": 1}
    assert window.entries == ()


def test_retiring_a_later_call_of_a_step_leaves_the_earlier_ones_entry() -> None:
    started = _starts(EMPTY_WINDOW, CheckCall("A"), CheckCall("B"), CheckCall("A"))

    window = record_check_run(
        retire_check_call(started, CheckTicket("A", 1)), CheckTicket("A", 0), _step_run("A")
    )

    assert [(entry.step, entry.position, entry.run is not None) for entry in window.entries] == [
        ("A", 0, True),
        ("B", 1, False),
    ]


def test_retiring_removes_only_the_entry_of_its_call() -> None:
    ran = _window(_step_run("A"))
    started = _starts(ran, CheckCall("B"), CheckCall("A"), CheckCall("A"))

    window = retire_check_call(started, CheckTicket("A", 1))

    assert [(entry.step, entry.position) for entry in window.entries] == [
        ("A", 0),
        ("B", 1),
        ("A", 3),
    ]
    assert window.entries[0] == started.entries[0]
    assert window.position == started.position


def test_a_call_retired_before_its_start_adds_no_entry_when_its_start_arrives() -> None:
    owing = retire_check_call(EMPTY_WINDOW, CheckTicket("build", 0))

    window = record_call_start(owing, "c0", CheckCall("build"))

    assert window.entries == ()
    assert window.owed == frozenset()
    assert window.position == 1


def test_a_start_after_the_retired_one_adds_its_entry_and_takes_the_run() -> None:
    owing = retire_check_call(EMPTY_WINDOW, CheckTicket("build", 0))
    started = _starts(owing, CheckCall("build"), CheckCall("build"))

    window = record_check_run(started, CheckTicket("build", 1), _step_run("build"))

    assert [(entry.number, entry.position, entry.run is not None) for entry in window.entries] == [
        (1, 1, True)
    ]


def test_an_owed_retirement_outlasts_a_foreign_call() -> None:
    owing = retire_check_call(EMPTY_WINDOW, CheckTicket("A", 0))
    cleared = record_call_start(owing, "read", ForeignCall("Bash"))

    window = record_call_start(cleared, "c1", CheckCall("A"))

    assert window.entries == ()
    assert window.owed == frozenset()


def test_retiring_a_call_whose_entry_a_foreign_call_cleared_owes_nothing() -> None:
    started = record_call_start(EMPTY_WINDOW, "c0", CheckCall("A"))
    cleared = record_call_start(started, "read", ForeignCall("Bash"))

    window = record_call_start(
        retire_check_call(cleared, CheckTicket("A", 0)), "c2", CheckCall("A")
    )

    assert window.owed == frozenset()
    assert [(entry.number, entry.position) for entry in window.entries] == [(1, 2)]


def _starts(window: CheckWindow, *kinds: CallKind) -> CheckWindow:
    return (
        _starts(record_call_start(window, f"c{window.position}", kinds[0]), *kinds[1:])
        if kinds
        else window
    )


def test_admitting_completion_calls_numbers_them_by_summary() -> None:
    first, done_0 = admit_completion_call(EMPTY_WINDOW, "Done")
    second, again_0 = admit_completion_call(first, "Again")
    window, done_1 = admit_completion_call(second, "Done")

    assert (done_0, again_0, done_1) == (
        CompletionTicket("Done", 0),
        CompletionTicket("Again", 0),
        CompletionTicket("Done", 1),
    )
    assert window.claims == {"Done": 2, "Again": 1}
    assert window.completions == {}


def test_a_completion_is_reported_once_its_own_start_arrives() -> None:
    window = _starts(EMPTY_WINDOW, CompletionCall("Done"))

    assert is_completion_reported(window, CompletionTicket("Done", 0))
    assert not is_completion_reported(window, CompletionTicket("Done", 1))


def test_a_rejected_completion_start_reports_no_call_orbit_received() -> None:
    window = _starts(EMPTY_WINDOW, CompletionCall(None))

    assert not is_completion_reported(window, CompletionTicket("Done", 0))


@pytest.mark.parametrize(
    ("number", "held", "ran"),
    [(2, {CheckTicket("Lint", 2)}, []), (1, set(), [1])],
)
def test_a_run_is_held_until_the_start_of_its_number_is_reported(
    number: int, held: set[CheckTicket], ran: list[int]
) -> None:
    started = _starts(EMPTY_WINDOW, CheckCall("Lint"), CheckCall("Lint"))

    window = record_check_run(started, CheckTicket("Lint", number), _step_run("Lint"))

    assert set(window.held) == held
    assert [entry.number for entry in window.entries if entry.run is not None] == ran


@pytest.mark.parametrize(
    ("number", "owed", "left"),
    [(2, {CheckTicket("Lint", 2)}, [0, 1]), (1, set(), [0])],
)
def test_a_retirement_is_owed_until_the_start_of_its_number_is_reported(
    number: int, owed: set[CheckTicket], left: list[int]
) -> None:

    started = _starts(EMPTY_WINDOW, CheckCall("Lint"), CheckCall("Lint"))

    window = retire_check_call(started, CheckTicket("Lint", number))

    assert window.owed == owed
    assert [entry.number for entry in window.entries] == left


QUICK = VerificationStep(name="Quick", command=("make", "quick"))
UNIT = VerificationStep(name="Unit", command=("make", "unit"))
QUICK_AND_UNIT = (QUICK, UNIT)


def _quick_or_unit_run(
    step: VerificationStep,
    result: CheckResult = "passed",
    trees: tuple[Tree, Tree] = ("t1", "t1"),
    command: tuple[str, ...] | None = None,
    environment: str = LOCAL_ENVIRONMENT,
) -> CheckRun:
    return CheckRun(
        step=step.name,
        command=step.command if command is None else command,
        result=result,
        tree_before=trees[0],
        tree_after=trees[1],
        environment=environment,
    )


def _outcome(window: CheckWindow, tree_now: Tree = "t1") -> ReuseOutcome:
    return count_reusable_steps(window, QUICK_AND_UNIT, tree_now, LOCAL_ENVIRONMENT)


def test_every_picked_step_reused_stops_for_no_reason() -> None:
    window = _window(_quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT))

    assert _outcome(window) == ReuseOutcome(2, 2, None)


def test_no_picked_steps_stop_for_no_reason_even_with_a_foreign_call_in_flight() -> None:
    window = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))

    assert count_reusable_steps(window, (), "t1", LOCAL_ENVIRONMENT) == ReuseOutcome(0, 0, None)


def test_a_foreign_call_in_flight_stops_reuse_naming_its_tool() -> None:
    ran = _window(_quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT))
    window = record_call_start(ran, "bash", ForeignCall("Bash"))

    assert _outcome(window) == ReuseOutcome(0, 2, ReuseStop("foreign_in_flight", "Bash"))


def test_the_earliest_foreign_call_in_flight_is_named() -> None:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))
    window = record_call_start(bash, "edit", ForeignCall("Edit"))

    assert _outcome(window).stop == ReuseStop("foreign_in_flight", "Bash")


def test_a_finished_foreign_call_is_no_longer_named_as_in_flight() -> None:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))
    window = record_call_finish(record_call_start(bash, "edit", ForeignCall("Edit")), "bash")

    assert _outcome(window).stop == ReuseStop("foreign_in_flight", "Edit")


def test_a_foreign_call_in_flight_without_a_known_tool_is_named_blank() -> None:
    window = CheckWindow(1, frozenset({"bash"}), ())

    assert _outcome(window).stop == ReuseStop("foreign_in_flight", "")


def test_a_foreign_call_that_cleared_the_checks_empties_the_window() -> None:
    ran = _window(_quick_or_unit_run(QUICK))
    window = record_call_finish(record_call_start(ran, "read", ForeignCall("Bash")), "read")

    assert _outcome(window) == ReuseOutcome(0, 2, ReuseStop("window_empty", "Bash"))


def test_the_latest_foreign_call_after_a_clear_is_named() -> None:
    ran = _window(_quick_or_unit_run(QUICK))
    read = record_call_finish(record_call_start(ran, "read", ForeignCall("Bash")), "read")
    window = record_call_finish(record_call_start(read, "bash", ForeignCall("Bash")), "bash")

    assert _outcome(window).stop == ReuseStop("window_empty", "Bash")


def test_a_window_that_never_held_a_check_names_the_first_step_not_run() -> None:
    window = record_call_finish(
        record_call_start(EMPTY_WINDOW, "read", ForeignCall("Bash")), "read"
    )

    assert _outcome(window) == ReuseOutcome(0, 2, ReuseStop("no_run", "Quick"))


def test_a_check_after_a_clear_judges_the_steps_again() -> None:
    ran = _window(_quick_or_unit_run(QUICK))
    read = record_call_finish(record_call_start(ran, "read", ForeignCall("Bash")), "read")
    window = _ran(read, _quick_or_unit_run(QUICK))

    assert _outcome(window) == ReuseOutcome(1, 2, ReuseStop("no_run", "Unit"))


def test_no_check_run_stops_at_the_first_picked_step() -> None:
    assert _outcome(EMPTY_WINDOW) == ReuseOutcome(0, 2, ReuseStop("no_run", "Quick"))


def test_a_failed_run_stops_at_its_step() -> None:
    window = _window(_quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT, "failed"))

    assert _outcome(window) == ReuseOutcome(1, 2, ReuseStop("run_failed", "Unit"))


def test_a_run_of_another_command_stops_at_its_step() -> None:
    window = _window(_quick_or_unit_run(QUICK, command=("make", "old")))

    assert _outcome(window).stop == ReuseStop("command_changed", "Quick")


def test_a_run_in_another_environment_stops_at_its_step() -> None:
    window = _window(_quick_or_unit_run(QUICK, environment="sha256:abc"))

    assert _outcome(window).stop == ReuseStop("environment_changed", "Quick")


def test_a_command_change_is_named_before_an_environment_change() -> None:
    run = _quick_or_unit_run(QUICK, command=("make", "old"), environment="sha256:abc")

    assert _outcome(_window(run)).stop == ReuseStop("command_changed", "Quick")


@pytest.mark.parametrize(
    ("trees", "tree_now"),
    [(("t0", "t1"), "t1"), (("t1", "t1"), "t2"), (("t1", "t1"), GitFailed())],
    ids=["changed during", "changed since", "unknown now"],
)
def test_a_tree_changed_during_or_since_the_run_stops_at_its_step(
    trees: tuple[Tree, Tree], tree_now: Tree
) -> None:
    window = _window(_quick_or_unit_run(QUICK, trees=trees))

    assert _outcome(window, tree_now).stop == ReuseStop("tree_changed", "Quick")


def test_a_step_is_judged_on_its_latest_passed_run() -> None:
    window = _window(
        _quick_or_unit_run(QUICK, command=("make", "old")),
        _quick_or_unit_run(QUICK, environment="sha256:abc"),
    )

    assert _outcome(window).stop == ReuseStop("environment_changed", "Quick")


def test_a_step_run_before_the_step_before_it_is_out_of_order() -> None:
    window = _window(_quick_or_unit_run(UNIT), _quick_or_unit_run(QUICK))

    assert _outcome(window) == ReuseOutcome(1, 2, ReuseStop("out_of_order", "Unit"))


def test_a_first_step_started_with_a_foreign_call_in_flight_names_that_call() -> None:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))
    first = _checked(bash, _quick_or_unit_run(QUICK))
    window = _ran(record_call_finish(first, "bash"), _quick_or_unit_run(UNIT))

    assert _outcome(window) == ReuseOutcome(0, 2, ReuseStop("foreign_in_flight", "Bash"))


def test_a_check_started_with_a_foreign_call_in_flight_notes_its_tool() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall("Bash"))

    window = record_call_start(foreign, "c1", CheckCall("Lint"))

    assert [entry.started_during for entry in window.entries] == ["Bash"]


PASS_0 = CheckTicket("", 0)


def _passed(window: CheckWindow, *runs: CheckRun) -> CheckWindow:
    ticket = CheckTicket("", window.starts.get("", 0))
    started = record_call_start(window, f"c{window.position}", CheckCall(""))
    return record_check_runs(started, ticket, runs)


def _edited(window: CheckWindow) -> CheckWindow:
    return record_call_finish(record_call_start(window, "edit", ForeignCall("Edit")), "edit")


def test_a_pass_of_every_picked_step_reuses_each() -> None:
    window = _passed(EMPTY_WINDOW, _quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT))

    assert _outcome(window) == ReuseOutcome(2, 2, None)


def test_a_pass_after_a_failed_check_and_an_edit_reuses_each_step() -> None:
    failed = _window(_quick_or_unit_run(UNIT, "failed"))
    window = _passed(_edited(failed), _quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT))

    assert _outcome(window) == ReuseOutcome(2, 2, None)


def test_a_pass_started_with_a_foreign_call_in_flight_reuses_none() -> None:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall("Bash"))
    ran = _passed(bash, _quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT))
    window = record_call_finish(ran, "bash")

    assert _outcome(window) == ReuseOutcome(0, 2, ReuseStop("foreign_in_flight", "Bash"))


def test_a_pass_recorded_before_its_start_is_held_then_reused_alike() -> None:
    runs = (_quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT))
    held = record_check_runs(EMPTY_WINDOW, PASS_0, runs)
    window = record_call_start(held, "c0", CheckCall(""))

    assert window.held == {}
    assert window.entries == _passed(EMPTY_WINDOW, *runs).entries
    assert _outcome(window) == ReuseOutcome(2, 2, None)


def test_a_pass_stopped_at_a_failing_step_reuses_the_steps_before_it() -> None:
    window = _passed(EMPTY_WINDOW, _quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT, "failed"))

    assert _outcome(window) == ReuseOutcome(1, 2, ReuseStop("run_failed", "Unit"))


def test_a_foreign_call_after_a_pass_empties_the_window() -> None:
    window = _edited(_passed(EMPTY_WINDOW, _quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT)))

    assert _outcome(window) == ReuseOutcome(0, 2, ReuseStop("window_empty", "Edit"))


def test_a_pass_recorded_after_a_foreign_call_cleared_its_start_leaves_nothing() -> None:
    started = _edited(record_call_start(EMPTY_WINDOW, "c0", CheckCall("")))

    window = record_check_runs(started, PASS_0, (_quick_or_unit_run(QUICK),))

    assert (window.entries, window.held) == ((), {})


def test_a_pass_takes_its_calls_place_with_its_runs_in_order() -> None:
    started = record_call_start(EMPTY_WINDOW, "pass", CheckCall(""))
    later = _ran(started, _quick_or_unit_run(UNIT))

    window = record_check_runs(
        later, PASS_0, (_quick_or_unit_run(QUICK), _quick_or_unit_run(UNIT, "failed"))
    )

    assert [(entry.call_id, entry.position, entry.part) for entry in window.entries] == [
        ("pass", 0, 0),
        ("pass", 0, 1),
        ("c1", 1, 0),
    ]


def test_a_pass_step_counts_in_order_after_the_step_before_it_in_the_pass() -> None:
    quick = _window(_quick_or_unit_run(QUICK))
    window = _passed(quick, _quick_or_unit_run(UNIT), _quick_or_unit_run(QUICK))

    assert _outcome(window) == ReuseOutcome(2, 2, None)


def test_a_pass_step_run_before_the_step_before_it_is_out_of_order() -> None:
    window = _passed(EMPTY_WINDOW, _quick_or_unit_run(UNIT), _quick_or_unit_run(QUICK))

    assert _outcome(window) == ReuseOutcome(1, 2, ReuseStop("out_of_order", "Unit"))


_RUNTIME = frozenset({ProcessIdentity(pid=10, start_ticks=1)})

_SERVER = ProcessIdentity(pid=11, start_ticks=2, command="npm run dev")

_REUSE = Reuse(EMPTY_WINDOW, LOCAL_ENVIRONMENT)


@pytest.mark.parametrize(
    ("baseline", "strays", "opened_with", "decision"),
    [
        (None, frozenset(), None, ReuseStop("no_baseline", "")),
        (UNSCANNED, frozenset(), None, ReuseStop("no_baseline", "")),
        (UNSCANNED, frozenset(), "Bash", ReuseStop("no_baseline", "Bash")),
        (UNSCANNED, UNSCANNED, "Bash", ReuseStop("no_baseline", "Bash")),
        (_RUNTIME, UNSCANNED, None, ReuseStop("no_baseline", SCAN_FAILED)),
        (_RUNTIME, frozenset({_SERVER}), None, ReuseStop("strays", "npm run dev", 1)),
        (_RUNTIME, frozenset(), None, _REUSE),
    ],
)
def test_reuse_is_stopped_by_a_missing_baseline_then_a_failed_scan_then_strays(
    baseline: ProcessScan | None,
    strays: frozenset[ProcessIdentity] | Unscanned,
    opened_with: str | None,
    decision: Reuse | ReuseStop,
) -> None:
    assert decide_reuse(baseline, strays, opened_with, _REUSE) == decision


@pytest.mark.parametrize("picked", [(), (QUICK,), (QUICK, UNIT)])
def test_a_stopped_reuse_reuses_none_of_the_picked_steps(
    picked: tuple[VerificationStep, ...],
) -> None:
    stop = ReuseStop("completion_not_seen", "")

    assert stop_reuse(stop, picked) == ReuseOutcome(0, len(picked), stop)


@pytest.mark.parametrize(
    ("stop", "line"),
    [
        (
            ReuseStop("no_baseline", "Bash"),
            "the turn opened with Bash, before orbit noted its processes",
        ),
        (ReuseStop("no_baseline", ""), "orbit couldn't note the turn's processes"),
        (ReuseStop("no_baseline", SCAN_FAILED), "the process scan failed"),
        (
            ReuseStop("completion_not_seen", ""),
            "the complete_task call wasn't reported within 5 seconds",
        ),
        (ReuseStop("strays", "sleep 60, make"), "processes were left running: sleep 60, make"),
        (ReuseStop("foreign_in_flight", "Bash"), "Bash was still running"),
        (ReuseStop("window_empty", "Bash"), "Bash ran after the last check"),
        (ReuseStop("no_run", "Lint"), "Lint wasn't run with run_check"),
        (ReuseStop("run_failed", "Lint"), "Lint failed when last run"),
        (ReuseStop("command_changed", "Lint"), "Lint ran a command other than the configured one"),
        (ReuseStop("environment_changed", "Lint"), "Lint ran in another environment"),
        (ReuseStop("tree_changed", "Lint"), "the files changed since Lint ran"),
        (ReuseStop("out_of_order", "Lint"), "Lint ran before the step before it"),
        (ReuseStop("narrowed", "Lint"), "Lint ran only what the changes affect"),
    ],
)
def test_word_reuse_says_how_many_were_reused_and_why_no_more(stop: ReuseStop, line: str) -> None:
    assert word_reuse(ReuseOutcome(0, 3, stop)) == f"Reused 0 of 3 checks: {line}"


def test_word_reuse_says_every_check_runs_fresh_for_a_task_carrying_proofs() -> None:
    outcome = ReuseOutcome(0, 3, ReuseStop("proofs", ""))

    assert word_reuse(outcome) == "Every check runs fresh: this task carries proofs."


PROOF_STEP = VerificationStep("Proof F1 of batch-1", ("uv", "run", "pytest"))


AGREED = {"spec/test_parse.py": None}

PROOFS_STOP = ReuseStop("proofs", "")


@pytest.mark.parametrize(
    ("reuse", "proofs", "agreed", "decided"),
    [
        (_REUSE, (PROOF_STEP,), {}, PROOFS_STOP),
        (_REUSE, (), AGREED, PROOFS_STOP),
        (_REUSE, (PROOF_STEP,), AGREED, PROOFS_STOP),
        (_REUSE, (), {}, _REUSE),
        (ReuseStop("strays", "make", 1), (PROOF_STEP,), {}, PROOFS_STOP),
        (ReuseStop("strays", "make", 1), (), AGREED, PROOFS_STOP),
        (ReuseStop("strays", "make", 1), (), {}, ReuseStop("strays", "make", 1)),
        (None, (PROOF_STEP,), {}, None),
        (None, (), AGREED, None),
        (None, (PROOF_STEP,), AGREED, None),
        (None, (), {}, None),
    ],
)
def test_reuse_is_stopped_for_a_task_carrying_proofs_or_agreed_spec_changes(
    reuse: Reuse | ReuseStop | None,
    proofs: tuple[VerificationStep, ...],
    agreed: dict[str, str | None],
    decided: Reuse | ReuseStop | None,
) -> None:
    assert stop_for_proofs(reuse, proofs, agreed) == decided


def test_word_reuse_ends_with_a_full_stop_when_every_check_was_reused() -> None:
    assert word_reuse(ReuseOutcome(3, 3, None)) == "Reused 3 of 3 checks."


def test_word_reuse_counts_a_single_check_in_the_singular() -> None:
    assert word_reuse(ReuseOutcome(1, 1, None)) == "Reused 1 of 1 check."


def test_word_reuse_words_a_stop_after_some_checks_were_reused() -> None:
    outcome = ReuseOutcome(1, 2, ReuseStop("tree_changed", "Unit tests"))

    assert word_reuse(outcome) == "Reused 1 of 2 checks: the files changed since Unit tests ran"


def _narrowed(run: CheckRun) -> CheckRun:
    return replace(run, scope="narrowed")


def _steps_outcome(window: CheckWindow, tree_now: Tree = "t1") -> ReuseOutcome:
    return count_reusable_steps(window, STEPS, tree_now, LOCAL_ENVIRONMENT)


def test_a_narrowed_pass_stops_reuse_at_its_step() -> None:
    window = _window(_step_run("A"), _narrowed(_step_run("B")), _step_run("C"))

    outcome = _steps_outcome(window)

    assert outcome == ReuseOutcome(1, 3, ReuseStop("narrowed", "B"))
    assert word_reuse(outcome) == "Reused 1 of 3 checks: B ran only what the changes affect"


def test_full_passes_of_every_step_in_order_are_all_reused() -> None:
    window = _window(_step_run("A"), replace(_step_run("B"), scope="full"), _step_run("C"))

    assert _steps_outcome(window) == ReuseOutcome(3, 3, None)


def test_a_full_pass_after_a_narrowed_run_of_a_step_reuses_every_step() -> None:
    narrowed = _window(_step_run("A"), _narrowed(_step_run("B")), _step_run("C"))
    window = _passed(narrowed, _step_run("A"), _step_run("B"), _step_run("C"))

    assert _steps_outcome(window) == ReuseOutcome(3, 3, None)


def test_a_narrowed_failure_before_a_full_pass_stops_reuse_as_a_failed_run() -> None:
    window = _window(
        _step_run("A"),
        _narrowed(_step_run("B", "failed")),
        _step_run("B"),
        _step_run("C"),
    )

    assert _steps_outcome(window) == ReuseOutcome(1, 3, ReuseStop("run_failed", "B"))


def test_a_narrowed_pass_after_a_full_one_on_another_tree_judges_the_full_one() -> None:
    window = _window(
        _step_run("A"),
        _step_run("B", trees=("t0", "t0")),
        _narrowed(_step_run("B")),
        _step_run("C"),
    )

    assert _steps_outcome(window) == ReuseOutcome(1, 3, ReuseStop("tree_changed", "B"))
