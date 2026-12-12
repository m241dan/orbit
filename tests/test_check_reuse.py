"""The check window: which tool calls clear it, how check runs are matched to their starts, and
how many leading steps may be reused."""

from dataclasses import replace

import pytest

from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    HOST_ENVIRONMENT,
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
    OrbitToolNames,
    SafeCall,
    admit_check_call,
    admit_completion_call,
    classify_call,
    count_reusable_steps,
    is_completion_reported,
    mark_orbit_tool,
    name_orbit_tools,
    record_call_finish,
    record_call_start,
    record_check_run,
    retire_check_call,
)
from orbit.agent.domain.tools import ORBIT_TOOLS
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import ToolCallFinished, ToolCallStarted

CLAUDE_NAMES = OrbitToolNames(
    run_check="mcp__orbit__run_check",
    get_task="mcp__orbit__get_task",
    report_progress="mcp__orbit__report_progress",
    complete_task="mcp__orbit__complete_task",
    tools={f"mcp__orbit__{tool}": tool for tool in ORBIT_TOOLS},
)


LINT_0 = CheckTicket("Lint", 0)


def _run(step: str, result: CheckResult = "passed") -> CheckRun:
    """A run of ``step`` on the host with ``result``, on an unchanged tree."""
    return CheckRun(
        step=step,
        command=("uv", "run", "pytest"),
        result=result,
        tree_before="tree",
        tree_after="tree",
        environment=HOST_ENVIRONMENT,
    )


@pytest.mark.parametrize(
    ("name", "arguments", "kind"),
    [
        ("mcp__orbit__run_check", {"step": "Unit tests"}, CheckCall("Unit tests")),
        ("mcp__orbit__run_check", {}, CheckCall("")),
        ("mcp__orbit__run_check", {"step": 3}, CheckCall("")),
        ("mcp__orbit__get_task", {}, SafeCall()),
        ("mcp__orbit__report_progress", {"note": "tests"}, SafeCall()),
        ("mcp__orbit__complete_task", {"summary": "Done"}, CompletionCall("Done")),
        ("mcp__orbit__complete_task", {}, CompletionCall(None)),
        ("mcp__orbit__complete_task", {"summary": 3}, CompletionCall(None)),
        ("Read", {"file_path": "a.py"}, ForeignCall()),
        ("Bash", {"command": "ls"}, ForeignCall()),
        ("Edit", {}, ForeignCall()),
        ("Task", {"prompt": "look"}, ForeignCall()),
        ("mcp__orbit__suggest_task", {}, ForeignCall()),
        ("mcp__orbit__give_up", {"reason": "stuck"}, ForeignCall()),
    ],
)
def test_classify_call_names_each_call_by_its_runtime_name(
    name: str, arguments: dict[str, object], kind: CallKind
) -> None:
    assert classify_call(name, arguments, CLAUDE_NAMES) == kind


def test_name_orbit_tools_names_each_of_orbits_tools_as_the_runtime_does() -> None:
    assert name_orbit_tools(lambda tool: f"mcp__orbit__{tool}") == CLAUDE_NAMES


def _started(name: str) -> ToolCallStarted:
    """A start of the call ``c1`` to the tool ``name``, with no arguments."""
    return ToolCallStarted(turn_id="t", call_id="c1", name=name, arguments={})


def test_mark_orbit_tool_names_a_start_of_one_of_orbits_tools_by_orbits_name() -> None:
    marked = mark_orbit_tool(_started("mcp__orbit__give_up"), CLAUDE_NAMES)

    assert marked == _started("mcp__orbit__give_up").model_copy(update={"orbit_tool": "give_up"})


def test_mark_orbit_tool_leaves_a_start_of_a_foreign_tool_unmarked() -> None:
    assert mark_orbit_tool(_started("Bash"), CLAUDE_NAMES) == _started("Bash")


def test_mark_orbit_tool_leaves_an_event_other_than_a_start_as_it_is() -> None:
    finished = ToolCallFinished(turn_id="t", call_id="c1", output="")

    assert mark_orbit_tool(finished, CLAUDE_NAMES) is finished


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

    window = record_call_start(checked, "f1", ForeignCall())

    assert window.entries == ()
    assert window.in_flight == frozenset({"f1"})
    assert window.position == 2


def test_a_foreign_start_keeps_calls_already_in_flight() -> None:
    first = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())

    window = record_call_start(first, "f2", ForeignCall())

    assert window.in_flight == frozenset({"f1", "f2"})


def test_a_check_started_with_a_foreign_call_in_flight_is_noted() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())

    window = record_call_start(foreign, "c1", CheckCall("Lint"))

    assert [entry.started for entry in window.entries] == ["foreign_in_flight"]


def test_a_check_started_after_the_foreign_call_finished_is_clear() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())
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

    window = record_call_start(completed, "f1", ForeignCall())

    assert window.completions == {"Done": 1}


@pytest.mark.parametrize("kind", [SafeCall(), CheckCall("Lint"), ForeignCall()])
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
    cleared = record_call_start(started, "read", ForeignCall())

    assert record_check_run(cleared, LINT_0, _run("Lint")) == cleared


def test_a_check_run_before_its_start_is_held_until_the_start_adds_its_entry() -> None:
    run = _run("Lint")
    holding = record_check_run(EMPTY_WINDOW, LINT_0, run)

    window = record_call_start(holding, "c1", CheckCall("Lint"))

    assert holding.held == {LINT_0: run}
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
        environment=HOST_ENVIRONMENT,
    )
    tested = CheckRun(
        step="test",
        command=test.command,
        result="passed",
        tree_before="t1",
        tree_after="t1",
        environment=HOST_ENVIRONMENT,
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
    assert count_reusable_steps(window, (build, test), "t1", HOST_ENVIRONMENT) == 0


def test_a_held_run_outlasts_a_foreign_call_and_lands_on_the_new_entry() -> None:
    run = _run("Lint")
    holding = record_check_run(EMPTY_WINDOW, LINT_0, run)
    cleared = record_call_start(holding, "read", ForeignCall())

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

    assert window.held == {later: run}
    assert [entry.run for entry in window.entries] == [None]


def test_finishing_an_unknown_call_leaves_the_window() -> None:
    window = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())

    assert record_call_finish(window, "f2") == window


def test_windows_are_unchanged_by_every_function() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())
    started = record_call_start(foreign, "c1", CheckCall("Lint"))
    snapshot = CheckWindow(started.position, started.in_flight, started.entries, {"Lint": 1})

    record_call_start(started, "f2", ForeignCall())
    record_call_start(started, "c2", CheckCall("Lint"))
    record_call_start(started, "done", CompletionCall("Done"))
    record_call_finish(started, "f1")
    record_check_run(started, LINT_0, _run("Lint"))
    record_check_run(started, CheckTicket("Lint", 1), _run("Lint"))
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
    trees: tuple[object, object] = ("t1", "t1"),
    command: tuple[str, ...] | None = None,
    environment: str = HOST_ENVIRONMENT,
) -> CheckRun:
    """A run of the picked ``step`` with ``result`` on ``trees``, before and after, with its
    configured command unless ``command`` is given, in ``environment``."""
    return CheckRun(
        step=step,
        command=COMMANDS.get(step, ("other",)) if command is None else command,
        result=result,
        tree_before=trees[0],
        tree_after=trees[1],
        environment=environment,
    )


def _checked(window: CheckWindow, run: CheckRun) -> CheckWindow:
    """The ``window`` after a ``run_check`` of ``run``'s step started and its ``run`` came back."""
    ticket = CheckTicket(run.step, window.starts.get(run.step, 0))
    started = record_call_start(window, f"c{window.position}", CheckCall(run.step))
    return record_check_run(started, ticket, run)


def _window(*runs: CheckRun) -> CheckWindow:
    """The window after each of ``runs`` ran in turn, from an empty one."""
    return _ran(EMPTY_WINDOW, *runs)


def _ran(window: CheckWindow, *runs: CheckRun) -> CheckWindow:
    """The ``window`` after each of ``runs`` ran in turn."""
    return _ran(_checked(window, runs[0]), *runs[1:]) if runs else window


def _reusable(window: CheckWindow, tree_now: object = "t1") -> int:
    """How many of A, B and C may be reused from ``window`` on ``tree_now`` on the host."""
    return count_reusable_steps(window, STEPS, tree_now, HOST_ENVIRONMENT)


def test_every_step_run_in_order_and_passing_is_reused() -> None:
    assert _reusable(_window(_step_run("A"), _step_run("B"), _step_run("C"))) == 3


def test_nothing_is_reused_from_an_empty_window() -> None:
    assert _reusable(EMPTY_WINDOW) == 0


def test_nothing_is_reused_when_no_steps_are_picked() -> None:
    window = _window(_step_run("A"))

    assert count_reusable_steps(window, (), "t1", HOST_ENVIRONMENT) == 0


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
    [((None, "t1"), "t1"), (("t1", None), "t1"), ((None, None), None), (("t1", "t1"), None)],
)
def test_a_tree_that_could_not_be_fingerprinted_is_not_reused(
    trees: tuple[object, object], tree_now: object
) -> None:
    window = _window(_step_run("A", trees=trees), _step_run("B", trees=trees))

    assert _reusable(window, tree_now) == 0


def test_a_run_of_another_command_is_not_reused() -> None:
    assert _reusable(_window(_step_run("A", command=("make", "old")), _step_run("B"))) == 0


def test_a_run_in_another_environment_is_not_reused() -> None:
    assert _reusable(_window(_step_run("A", environment="sha256:abc"), _step_run("B"))) == 0


def test_a_first_run_started_with_a_foreign_call_in_flight_is_not_reused() -> None:
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall())
    first = _checked(bash, _step_run("A"))
    window = _ran(record_call_finish(first, "bash"), _step_run("B"), _step_run("C"))

    assert window.in_flight == frozenset()
    assert _reusable(window) == 0


def test_a_foreign_call_after_the_runs_clears_them() -> None:
    ran = _window(_step_run("A"), _step_run("B"), _step_run("C"))
    window = record_call_finish(record_call_start(ran, "read", ForeignCall()), "read")

    assert _reusable(window) == 0


def test_nothing_is_reused_with_a_foreign_call_in_flight_now() -> None:
    ran = _window(_step_run("A"), _step_run("B"), _step_run("C"))
    window = CheckWindow(ran.position + 1, frozenset({"bash"}), ran.entries)

    assert _reusable(window) == 0


def test_runs_of_steps_not_picked_do_not_block_reuse() -> None:
    window = _window(_step_run("A"), _step_run("Docs"), _step_run("B"), _step_run("C"))

    assert _reusable(window) == 3


def _window_after_a_foreign_started_run() -> CheckWindow:
    """The window after A ran while a ``bash`` call was in flight, ``bash`` finished, and A, B
    and C ran clear."""
    bash = record_call_start(EMPTY_WINDOW, "bash", ForeignCall())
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
    assert count_reusable_steps(window, STEPS[:2], "t1", HOST_ENVIRONMENT) == 1  # A, not B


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
    cleared = record_call_start(owing, "read", ForeignCall())

    window = record_call_start(cleared, "c1", CheckCall("A"))

    assert window.entries == ()
    assert window.owed == frozenset()


def test_retiring_a_call_whose_entry_a_foreign_call_cleared_owes_nothing() -> None:
    started = record_call_start(EMPTY_WINDOW, "c0", CheckCall("A"))
    cleared = record_call_start(started, "read", ForeignCall())

    window = record_call_start(
        retire_check_call(cleared, CheckTicket("A", 0)), "c2", CheckCall("A")
    )

    assert window.owed == frozenset()
    assert [(entry.number, entry.position) for entry in window.entries] == [(1, 2)]


def _starts(window: CheckWindow, *kinds: CallKind) -> CheckWindow:
    """The ``window`` after a call of each of ``kinds`` started in turn."""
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
