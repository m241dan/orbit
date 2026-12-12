"""The check window: which tool calls clear it, and how check runs are matched to their starts."""

import pytest

from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    HOST_ENVIRONMENT,
    CallKind,
    CheckCall,
    CheckEntry,
    CheckResult,
    CheckRun,
    CheckWindow,
    CompletionCall,
    ForeignCall,
    OrbitToolNames,
    SafeCall,
    classify_call,
    record_call_finish,
    record_call_start,
    record_check_run,
)

CLAUDE_NAMES = OrbitToolNames(
    run_check="mcp__orbit__run_check",
    get_task="mcp__orbit__get_task",
    report_progress="mcp__orbit__report_progress",
    complete_task="mcp__orbit__complete_task",
)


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
        ("mcp__orbit__complete_task", {"summary": "Done"}, CompletionCall()),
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


def test_empty_window_has_no_position_calls_or_entries() -> None:
    assert CheckWindow(position=0, in_flight=frozenset(), entries=()) == EMPTY_WINDOW


def test_a_check_start_appends_a_pending_entry_at_its_position() -> None:
    window = record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint"))

    assert window == CheckWindow(
        position=1,
        in_flight=frozenset(),
        entries=(CheckEntry(call_id="c1", step="Lint", position=0, started="clear", run=None),),
    )


def test_a_foreign_start_after_a_check_run_clears_it() -> None:
    checked = record_check_run(
        record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), _run("Lint")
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


@pytest.mark.parametrize("kind", [SafeCall(), CompletionCall()])
def test_safe_and_completion_starts_leave_the_entries_in_place(kind: CallKind) -> None:
    checked = record_check_run(
        record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), _run("Lint")
    )

    window = record_call_start(checked, "s1", kind)

    assert window.entries == checked.entries
    assert window.in_flight == frozenset()
    assert window.position == 2


def test_a_check_run_fills_the_earliest_pending_entry_of_its_step() -> None:
    started = record_call_start(
        record_call_start(
            record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), "c2", CheckCall("Tests")
        ),
        "c3",
        CheckCall("Lint"),
    )
    run = _run("Lint", "failed")

    window = record_check_run(started, run)

    assert [entry.run for entry in window.entries] == [run, None, None]


def test_a_second_run_of_a_step_fills_its_next_pending_entry() -> None:
    started = record_call_start(
        record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint")), "c2", CheckCall("Lint")
    )
    first = _run("Lint", "failed")
    second = _run("Lint")

    window = record_check_run(record_check_run(started, first), second)

    assert [entry.run for entry in window.entries] == [first, second]


def test_a_check_run_with_no_pending_entry_of_its_step_leaves_the_window() -> None:
    started = record_call_start(EMPTY_WINDOW, "c1", CheckCall("Lint"))
    filled = record_check_run(started, _run("Lint"))

    assert record_check_run(started, _run("Tests")) == started
    assert record_check_run(filled, _run("Lint")) == filled
    assert record_check_run(EMPTY_WINDOW, _run("Lint")) == EMPTY_WINDOW


def test_finishing_an_unknown_call_leaves_the_window() -> None:
    window = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())

    assert record_call_finish(window, "f2") == window


def test_windows_are_unchanged_by_every_function() -> None:
    foreign = record_call_start(EMPTY_WINDOW, "f1", ForeignCall())
    started = record_call_start(foreign, "c1", CheckCall("Lint"))
    snapshot = CheckWindow(started.position, started.in_flight, started.entries)

    record_call_start(started, "f2", ForeignCall())
    record_call_start(started, "c2", CheckCall("Lint"))
    record_call_finish(started, "f1")
    record_check_run(started, _run("Lint"))

    assert started == snapshot
    assert CheckWindow(position=0, in_flight=frozenset(), entries=()) == EMPTY_WINDOW
