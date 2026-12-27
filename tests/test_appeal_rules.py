from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.appeals import (
    NO_KIND,
    NO_NOTE,
    NO_REASON,
    NO_VERDICT,
    Appeal,
    AppealAnswer,
    AppealRequest,
    TreeChanges,
    add_answered_briefs,
    choose_removal,
    close_appeal,
    drop_appeal,
    find_agreed_changes,
    find_answer_refusal,
    find_open_appeal,
    find_rerun_task,
    find_waiting_appeal,
    has_removal,
    is_emptied_by_appeal,
    list_copy_paths,
    list_test_proofs,
    list_unlanded_proofs,
    open_appeal,
    read_appeal,
    read_appeal_answer,
    word_answered_already,
    word_answered_brief,
    word_appealed_again,
    word_dismissal_reason,
    word_not_spec_test,
    word_planner_appeal,
    word_removal_failed,
    word_removed_notice,
    word_spec_unread,
    word_takeback_unsaved,
    word_task_gone,
    word_test_unread,
    word_unknown_appeal,
)
from orbit.agent.domain.proofs import Proof, ProofRecordState, StoredProof
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import TaskSpec, TaskState

TEST = "spec/bug-regression/test_parse.py"
OTHER = "spec/bug-regression/test_join.py"
REASON = "The task drops the empty-input rule."
OPEN = Appeal("A1", "5", TEST, "behaviour", REASON)
KEPT = close_appeal(OPEN, AppealAnswer("A1", "keep", "The rule stays."), {})
REMOVED = close_appeal(OPEN, AppealAnswer("A1", "remove", "The plan drops it."), {TEST: None})


def appealing(**changed: Any) -> dict[str, Any]:
    return {"test": TEST, "kind": "behaviour", "reason": REASON} | changed


def proof(files: dict[str, str], state: ProofRecordState = "confirmed") -> StoredProof:
    made = Proof(
        session_id="s",
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind="test",
        files=files,
        command=("pytest",),
        place=None,
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
        state=state,
    )
    return StoredProof(1, made)


def test_an_appeal_of_a_file_of_orbits_copy_reads_as_its_request() -> None:
    assert read_appeal(appealing(), (TEST,), ()) == AppealRequest(TEST, "behaviour", REASON)


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        (appealing(reason="  "), NO_REASON),
        (appealing(kind="repair"), NO_KIND),
        (appealing(test="src/parse.py"), word_not_spec_test("src/parse.py")),
        (appealing(test=""), word_not_spec_test("")),
    ],
    ids=["no-reason", "repair-kind", "outside-the-copy", "no-test"],
)
def test_an_appeal_is_refused_for_its_arguments(arguments: dict[str, Any], refusal: str) -> None:
    assert read_appeal(arguments, (TEST,), ()) == ArgumentsRefused(refusal)


def test_a_second_appeal_of_the_same_test_and_kind_is_refused() -> None:
    assert read_appeal(appealing(), (TEST,), (KEPT,)) == ArgumentsRefused(
        word_appealed_again(TEST, "behaviour")
    )


def test_an_earlier_appeal_of_another_test_leaves_the_appeal_open() -> None:
    earlier = Appeal("A1", "5", OTHER, "behaviour", REASON)
    assert isinstance(read_appeal(appealing(), (TEST, OTHER), (earlier,)), AppealRequest)


def test_an_answer_reads_its_appeal_verdict_and_note() -> None:
    arguments = {"appeal": "A1", "verdict": "remove", "note": " The plan drops it. "}
    assert read_appeal_answer(arguments) == AppealAnswer("A1", "remove", "The plan drops it.")


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        ({"appeal": "A1", "verdict": "keep", "note": " "}, NO_NOTE),
        ({"appeal": "A1", "verdict": "change", "note": "Why."}, NO_VERDICT),
    ],
    ids=["empty-note", "change-verdict"],
)
def test_an_answer_is_refused_for_its_arguments(arguments: dict[str, Any], refusal: str) -> None:
    assert read_appeal_answer(arguments) == ArgumentsRefused(refusal)


def find_on_board(task_id: str) -> TaskState | None:
    return TaskState(id=task_id, task=TaskSpec(prompt="Fix it."))


def find_nothing(task_id: str) -> TaskState | None:
    return None


@pytest.mark.parametrize(
    ("appeal_id", "appeals", "find", "refusal"),
    [
        ("A9", (OPEN,), find_on_board, word_unknown_appeal("A9")),
        ("", (OPEN,), find_on_board, word_unknown_appeal("")),
        ("A1", (KEPT,), find_on_board, word_answered_already("A1")),
        ("A1", (KEPT,), find_nothing, word_answered_already("A1")),
        ("A1", (OPEN,), find_nothing, word_task_gone(OPEN)),
        ("A1", (OPEN,), find_on_board, None),
    ],
    ids=["unknown", "no-id", "answered", "answered-task-gone", "task-gone", "open"],
)
def test_an_answer_is_refused_for_an_unknown_or_answered_appeal_or_a_gone_task(
    appeal_id: str,
    appeals: tuple[Appeal, ...],
    find: Callable[[str], TaskState | None],
    refusal: str | None,
) -> None:
    answer = AppealAnswer(appeal_id, "keep", "Why.")
    assert find_answer_refusal(appeals, answer, find) == refusal


def test_a_gone_tasks_refusal_names_the_task_the_appeal_and_the_test() -> None:
    assert word_task_gone(OPEN) == (
        f"Task 5 was removed, so appeal A1 has nothing left to answer and {TEST} stands."
    )


def test_an_appeal_opened_is_numbered_and_open() -> None:
    assert open_appeal(AppealRequest(TEST, "behaviour", REASON), "5", 3) == Appeal(
        "A3", "5", TEST, "behaviour", REASON
    )


def test_dropping_an_appeal_keeps_the_others_in_order() -> None:
    first, second, third = (Appeal(f"A{n}", "5", TEST, "behaviour", REASON) for n in (1, 2, 3))

    assert drop_appeal((first, second, third), "A2") == (first, third)


def test_an_answered_appeal_records_the_planners_verdict_note_and_agreed_change() -> None:
    assert (REMOVED.state, REMOVED.verdict, REMOVED.answered_by) == (
        "answered",
        "remove",
        "planner",
    )
    assert (REMOVED.note, REMOVED.agreed) == ("The plan drops it.", {TEST: None})


def test_the_agreed_changes_are_those_of_the_tasks_given() -> None:
    other = Appeal("A2", "7", OTHER, "behaviour", REASON, agreed={OTHER: None})
    assert find_agreed_changes((REMOVED, other), ("5",)) == {TEST: None}


def test_the_open_appeal_and_a_removal_are_found_by_task() -> None:
    assert find_open_appeal((KEPT, OPEN), "5") == OPEN
    assert find_open_appeal((OPEN,), "6") is None
    assert has_removal((REMOVED,), "5") and not has_removal((KEPT,), "5")


def test_the_copys_paths_are_the_bases_and_carried_files_but_those_deleted() -> None:
    base = ("spec/orbit.toml", OTHER, "src/a.py")
    copy = {TEST: "text", OTHER: None}
    assert list_copy_paths("spec", base, copy) == (TEST, "spec/orbit.toml")


def test_the_proofs_holding_a_test_and_those_unlanded_are_found() -> None:
    holding, landed = proof({TEST: "a"}), proof({TEST: "a"}, "landed")
    held = list_test_proofs((holding, landed, proof({OTHER: "b"})), TEST)
    assert held == (holding, landed)
    assert list_unlanded_proofs(held) == (holding,)


def test_a_removal_deletes_a_test_the_base_holds_and_nothing_else() -> None:
    assert choose_removal(OPEN, (TEST,)) == {TEST: None}
    assert choose_removal(OPEN, (OTHER,)) == {}


def test_a_kept_appeals_brief_says_the_code_must_meet_the_test() -> None:
    assert word_answered_brief(KEPT) == (
        f"Appeal A1 of {TEST} was answered keep by the planner: The rule stays. Your code must"
        " meet the test."
    )


def test_the_briefs_of_answered_appeals_follow_the_prompt() -> None:
    assert add_answered_briefs("Fix it.", (OPEN,)) == "Fix it."
    assert add_answered_briefs("Fix it.", (KEPT,)) == f"Fix it.\n\n{word_answered_brief(KEPT)}"
    assert "The test is removed" in word_answered_brief(REMOVED)


def test_a_removal_is_worded_for_the_notice_and_the_dismissal() -> None:
    assert word_removed_notice(REMOVED) == (
        f"{TEST} was removed on appeal A1, agreed by the planner: The plan drops it."
    )
    assert word_dismissal_reason("A1", "Why.") == "Removed on appeal A1: Why."


def test_the_planners_message_names_the_appeal_task_test_text_and_reason() -> None:
    message = word_planner_appeal(OPEN, "def test_parse(): ...")
    for said in ("A1", "Task 5", TEST, "def test_parse(): ...", REASON, "answer_appeal"):
        assert said in message


def answered_for(task_id: str, appeal_id: str) -> Appeal:
    return replace(KEPT, id=appeal_id, task=task_id)


@pytest.mark.parametrize(
    ("appeals", "pending", "task_id"),
    [
        ((answered_for("5", "A1"), answered_for("6", "A2")), {"5", "6"}, "6"),
        ((answered_for("5", "A1"), answered_for("6", "A2")), {"5"}, "5"),
        ((answered_for("5", "A1"), replace(OPEN, id="A2", task="6")), {"5", "6"}, "5"),
        ((answered_for("5", "A1"),), {"6"}, None),
        ((answered_for("5", "A1"),), set(), None),
        ((OPEN,), {"5"}, None),
        ((), {"5"}, None),
    ],
    ids=["latest", "skips-finished", "skips-open", "skips-removed", "none-pending", "open", "none"],
)
def test_the_rerun_task_is_the_latest_answered_appeals_pending_task(
    appeals: tuple[Appeal, ...], pending: set[str], task_id: str | None
) -> None:
    assert find_rerun_task(appeals, pending) == task_id


@pytest.mark.parametrize(
    ("appeals", "pending", "waiting"),
    [
        ((KEPT, replace(OPEN, id="A2")), {"5"}, replace(OPEN, id="A2")),
        ((OPEN,), {"6"}, None),
        ((KEPT,), {"5"}, None),
        ((replace(OPEN, task="6"), replace(OPEN, id="A2")), {"5"}, replace(OPEN, id="A2")),
        ((), {"5"}, None),
    ],
    ids=["open-pending", "task-not-pending", "answered", "first-pending", "none"],
)
def test_the_waiting_appeal_is_an_open_appeal_whose_task_is_pending(
    appeals: tuple[Appeal, ...], pending: set[str], waiting: Appeal | None
) -> None:
    assert find_waiting_appeal(appeals, pending) == waiting


@pytest.mark.parametrize(
    ("appeals", "proofs", "agreed", "changes", "emptied"),
    [
        ((REMOVED,), (), {}, "unchanged", True),
        ((REMOVED,), (), {}, "changed", False),
        ((REMOVED,), (proof({TEST: "assert 1"}),), {}, "unchanged", False),
        ((REMOVED,), (), {TEST: None}, "unchanged", False),
        ((KEPT,), (), {}, "unchanged", False),
        ((replace(REMOVED, task="6"),), (), {}, "unchanged", False),
        ((), (), {}, "unchanged", False),
    ],
    ids=["emptied", "tree-changed", "proofs-left", "agreed-left", "kept", "other-task", "none"],
)
def test_a_task_is_emptied_by_appeal_only_when_removed_with_nothing_left(
    appeals: tuple[Appeal, ...],
    proofs: tuple[StoredProof, ...],
    agreed: dict[str, str | None],
    changes: TreeChanges,
    emptied: bool,
) -> None:
    assert is_emptied_by_appeal(appeals, "5", proofs, agreed, changes) is emptied


def test_a_spec_folder_git_failed_reading_is_worded_with_its_error() -> None:
    assert word_spec_unread(OSError("no repo")) == "Git failed reading the spec folder: no repo"


def test_a_failed_removal_names_the_test_and_the_appeal_left_open() -> None:
    assert word_removal_failed(OPEN, OSError("disk full")) == (
        f"Orbit couldn't remove {TEST}, so appeal A1 stays open: disk full"
    )


def test_an_appeal_taken_back_but_unsaved_names_the_appeal_and_the_error() -> None:
    assert word_takeback_unsaved(OPEN, OSError("disk full")) == (
        "Orbit took appeal A1 back but couldn't save the session: disk full"
    )


def test_a_test_text_unread_is_worded_with_its_error() -> None:
    assert word_test_unread(OSError("bad blob")) == "(Orbit couldn't read it: bad blob)"
