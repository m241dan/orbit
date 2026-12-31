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
    NOT_THE_REPAIRER,
    Appeal,
    AppealAnswer,
    AppealRequest,
    RepairScope,
    SpecBase,
    TreeChanges,
    add_answered_briefs,
    agree_repair,
    choose_removal,
    close_appeal,
    drop_appeal,
    find_agreed_changes,
    find_pending_appeal,
    find_repair,
    find_repair_scope,
    find_rerun_task,
    find_stale_work_refs,
    find_waiting_appeal,
    has_removal,
    has_repair_waiting,
    is_appealing_run_going,
    is_emptied_by_appeal,
    list_copy_paths,
    list_repair_files,
    list_test_proofs,
    open_appeal,
    read_appeal,
    read_appeal_answer,
    refuse_answer,
    refuse_referral,
    refuse_repair,
    reopen_appeal,
    start_repair,
    word_answered_already,
    word_answered_brief,
    word_appeal_refusal,
    word_appeal_reply,
    word_appeal_wait,
    word_appeal_waiting,
    word_appealed_again,
    word_change_asked,
    word_changed_notice,
    word_held_run,
    word_not_spec_test,
    word_planner_appeal,
    word_removal_failed,
    word_removed_notice,
    word_repair_ending,
    word_repair_prompt,
    word_repair_refusal,
    word_repair_unfinished,
    word_repair_waiting,
    word_repairing,
    word_spec_unread,
    word_takeback_unsaved,
    word_task_gone,
    word_test_unread,
    word_unknown_appeal,
)
from orbit.agent.domain.proofs import Proof, ProofKind, ProofRecordState, StoredProof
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


def proof(
    files: dict[str, str], state: ProofRecordState = "confirmed", kind: ProofKind = "test"
) -> StoredProof:
    made = Proof(
        session_id="s",
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind=kind,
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
        (appealing(kind="flaky"), NO_KIND),
        (appealing(test="src/parse.py"), word_not_spec_test("src/parse.py")),
        (appealing(test=""), word_not_spec_test("")),
    ],
    ids=["no-reason", "unknown-kind", "outside-the-copy", "no-test"],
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
        ({"appeal": "A1", "verdict": "drop", "note": "Why."}, NO_VERDICT),
    ],
    ids=["empty-note", "unknown-verdict"],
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
    assert refuse_answer(appeals, answer, find) == refusal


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
    assert find_pending_appeal((KEPT, OPEN), "5") == OPEN
    assert find_pending_appeal((OPEN,), "6") is None
    assert has_removal((REMOVED,), "5") and not has_removal((KEPT,), "5")


def test_the_copys_paths_are_the_bases_and_carried_files_but_those_deleted() -> None:
    base = ("spec/orbit.toml", OTHER, "src/a.py")
    copy = {TEST: "text", OTHER: None}
    assert list_copy_paths("spec", base, copy) == (TEST, "spec/orbit.toml")


def test_the_proofs_holding_a_test_are_found_whether_landed_or_not() -> None:
    holding, landed = proof({TEST: "a"}), proof({TEST: "a"}, "landed")
    held = list_test_proofs((holding, landed, proof({OTHER: "b"})), TEST)
    assert held == (holding, landed)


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


def test_a_removal_is_worded_for_the_notice() -> None:
    assert word_removed_notice(REMOVED) == (
        f"{TEST} was removed on appeal A1, agreed by the planner: The plan drops it."
    )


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
        ((OPEN,), {"5"}, None),
        ((), {"5"}, None),
    ],
    ids=["latest", "skips-finished", "skips-open", "skips-removed", "open", "none"],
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


REPAIRING = start_repair(replace(OPEN, kind="repair"), "9")
CHANGING = start_repair(OPEN, "9", AppealAnswer("A1", "change", "Assert the error instead."))


def test_a_repair_appeal_reads_as_its_request() -> None:
    assert read_appeal(appealing(kind="repair"), (TEST,), ()) == AppealRequest(
        TEST, "repair", REASON
    )


def test_a_test_may_be_appealed_once_per_kind() -> None:
    assert isinstance(read_appeal(appealing(kind="repair"), (TEST,), (KEPT,)), AppealRequest)
    assert read_appeal(appealing(kind="repair"), (TEST,), (REPAIRING,)) == ArgumentsRefused(
        word_appealed_again(TEST, "repair")
    )


def test_a_change_answer_reads_as_its_verdict() -> None:
    arguments = {"appeal": "A1", "verdict": "change", "note": "Assert the error."}
    assert read_appeal_answer(arguments) == AppealAnswer("A1", "change", "Assert the error.")


def test_an_appeal_opened_keeps_the_lens_of_its_proof() -> None:
    opened = open_appeal(AppealRequest(TEST, "repair", REASON), "5", 2, "bugs-reviewer")
    assert (opened.id, opened.kind, opened.lens) == ("A2", "repair", "bugs-reviewer")


def test_a_repair_started_waits_on_its_prover_and_a_change_keeps_the_planners_note() -> None:
    assert (REPAIRING.state, REPAIRING.repairer, REPAIRING.verdict) == ("repairing", "9", None)
    assert (CHANGING.state, CHANGING.repairer) == ("repairing", "9")
    assert (CHANGING.verdict, CHANGING.note) == ("change", "Assert the error instead.")


def test_an_agreed_repair_is_answered_by_the_prover_and_a_change_by_the_planner() -> None:
    repaired = agree_repair(REPAIRING, {TEST: "new"}, "Imported parse.")
    changed = agree_repair(CHANGING, {TEST: "new"}, "Asserted it.")

    assert (repaired.state, repaired.verdict, repaired.answered_by) == (
        "answered",
        "change",
        "prover",
    )
    assert (repaired.note, repaired.agreed) == ("Imported parse.", {TEST: "new"})
    assert (changed.answered_by, changed.note) == ("planner", "Assert the error instead.")


def test_a_reopened_appeal_is_open_for_the_planner_with_no_verdict_or_repairer() -> None:
    reopened = reopen_appeal(CHANGING)
    assert (reopened.state, reopened.repairer, reopened.verdict, reopened.note) == (
        "open",
        None,
        None,
        "",
    )


def test_a_repairing_appeal_holds_its_task_waiting_and_is_found_by_its_prover() -> None:
    assert find_pending_appeal((REPAIRING,), "5") == REPAIRING
    assert find_waiting_appeal((REPAIRING,), {"5"}) == REPAIRING
    assert find_repair((KEPT, REPAIRING), "9") == REPAIRING
    assert find_repair((REPAIRING,), "8") is None
    assert find_repair((reopen_appeal(REPAIRING),), "9") is None


def test_an_answer_to_a_repairing_appeal_is_refused_as_waiting_for_the_repair() -> None:
    answer = AppealAnswer("A1", "keep", "Why.")
    assert refuse_answer((REPAIRING,), answer, find_on_board) == word_repairing("A1")


@pytest.mark.parametrize(
    ("appeal", "appeal_id", "find", "refusal"),
    [
        (REPAIRING, "A1", find_on_board, None),
        (None, "A1", find_on_board, NOT_THE_REPAIRER),
        (REPAIRING, "A2", find_on_board, NOT_THE_REPAIRER),
        (REPAIRING, "A1", find_nothing, word_task_gone(REPAIRING)),
    ],
    ids=["its-own", "none", "another", "task-gone"],
)
def test_a_repair_answer_is_refused_unless_its_the_repairers_and_the_task_is_there(
    appeal: Appeal | None,
    appeal_id: str,
    find: Callable[[str], TaskState | None],
    refusal: str | None,
) -> None:
    assert refuse_repair(appeal, appeal_id, find) == refusal


def test_only_a_repairing_appeal_waits_on_a_repair_task() -> None:
    assert has_repair_waiting((KEPT, REPAIRING))
    assert not has_repair_waiting((KEPT, reopen_appeal(REPAIRING)))
    assert not has_repair_waiting(())


def find_running(task_id: str) -> TaskState | None:
    return TaskState(id=task_id, task=TaskSpec(prompt="Fix it."), status="running")


@pytest.mark.parametrize(
    ("appeal", "find", "going"),
    [
        (REPAIRING, find_running, True),
        (REPAIRING, find_on_board, False),
        (REPAIRING, find_nothing, False),
        (None, find_running, False),
    ],
    ids=["running", "stopped", "task-gone", "no-appeal"],
)
def test_a_repair_waits_only_while_its_appealing_tasks_run_is_going(
    appeal: Appeal | None, find: Callable[[str], TaskState | None], going: bool
) -> None:
    assert is_appealing_run_going(appeal, find) is going


def test_only_a_repair_the_planner_didnt_ask_for_may_be_referred() -> None:
    assert refuse_referral(REPAIRING) is None
    assert refuse_referral(CHANGING) == word_change_asked(CHANGING)


def test_a_repair_may_edit_a_test_alone_or_every_file_of_its_rule() -> None:
    lint = {"spec/lint/rule.py": "r", "spec/lint/flag.py": "f", "spec/lint/accept.py": "a"}
    rule = proof(lint, kind="rule")

    assert list_repair_files(TEST, (proof({TEST: "t"}),), SpecBase("spec", ())) == (TEST,)
    assert list_repair_files("spec/lint/flag.py", (rule,), SpecBase("spec", ())) == tuple(lint)
    assert list_repair_files(TEST, (), SpecBase("spec", (TEST,))) == (TEST,)


BASE_RULE = ("spec/lint/bare/ruff.toml", "spec/lint/bare/flag.py", "spec/lint/bare/accept.py")
OTHER_RULE = ("spec/lint/other/ruff.toml", "spec/lint/other/flag.py", "spec/lint/other/accept.py")


def test_a_repair_of_a_base_rule_no_proof_holds_may_edit_every_file_beside_it() -> None:
    listed = ("spec/orbit.toml", *BASE_RULE, *OTHER_RULE, "spec/lint/bare/sub/x.py")

    assert list_repair_files(BASE_RULE[0], (), SpecBase("spec", listed)) == BASE_RULE
    assert list_repair_files(BASE_RULE[1], (), SpecBase("spec", listed)) == BASE_RULE


@pytest.mark.parametrize(
    ("test", "listed"),
    [
        (BASE_RULE[0], BASE_RULE[:2]),
        (BASE_RULE[0], (BASE_RULE[0], BASE_RULE[2])),
        (BASE_RULE[0], BASE_RULE[1:]),
        (
            "spec/bug-regression/flag.py",
            ("spec/bug-regression/flag.py", "spec/bug-regression/accept.py"),
        ),
    ],
    ids=["no-accept", "no-flag", "test-untracked", "outside-lint"],
)
def test_a_folder_file_outside_a_whole_lint_rule_is_repaired_alone(
    test: str, listed: tuple[str, ...]
) -> None:
    assert list_repair_files(test, (), SpecBase("spec", listed)) == (test,)


def test_a_lint_file_a_test_proof_holds_is_repaired_alone() -> None:
    held = proof({BASE_RULE[0]: "t"})
    assert list_repair_files(BASE_RULE[0], (held,), SpecBase("spec", BASE_RULE)) == (BASE_RULE[0],)


def test_the_repair_prompt_names_the_appeal_test_text_reason_and_what_may_change() -> None:
    prompt = word_repair_prompt(REPAIRING, "def test_parse(): ...", RepairScope((TEST,), "none"))
    for said in ("A1", "task 5", TEST, "def test_parse(): ...", REASON, "repair_proof"):
        assert said in prompt
    assert f"You may edit only {TEST}." in prompt
    assert "refer_appeal" in prompt
    assert "hidden" not in prompt


def test_the_repair_prompt_asks_for_a_new_variant_when_the_tests_proof_has_one() -> None:
    plain = proof({TEST: "t"})
    hidden = {"spec/bug-regression/test_edge.py": "secret"}
    held = replace(plain, proof=replace(plain.proof, hidden=hidden))
    scope = find_repair_scope(TEST, (held,), SpecBase("spec", ()))
    prompt = word_repair_prompt(REPAIRING, "def test_parse(): ...", scope)
    assert scope == RepairScope((TEST,), "held")
    assert "give its files to repair_proof as hidden" in prompt
    assert "the old variant is dropped" in prompt
    assert "test_edge" not in prompt and "secret" not in prompt


def test_a_test_whose_proof_has_no_variant_has_no_variant_to_repair() -> None:
    assert find_repair_scope(TEST, (proof({TEST: "t"}),), SpecBase("spec", ())).variant == "none"


def test_a_change_prompt_carries_the_planners_note_and_offers_no_referral() -> None:
    scope = RepairScope(("spec/lint/rule.py", "spec/lint/flag.py"), "none")
    prompt = word_repair_prompt(CHANGING, "text", scope)
    assert "The planner answered change: Assert the error instead." in prompt
    assert "only this rule's files: spec/lint/rule.py, spec/lint/flag.py" in prompt
    assert "refer_appeal" not in prompt


def test_a_change_is_worded_for_the_notice_and_the_brief() -> None:
    repaired = agree_repair(REPAIRING, {TEST: "new"}, "Imported parse.")
    changed = agree_repair(CHANGING, {TEST: "new"}, "Asserted it.")

    assert word_changed_notice(repaired) == (
        f"{TEST} was changed on appeal A1, agreed by the prover: Imported parse."
    )
    assert word_changed_notice(changed) == (
        f"{TEST} was changed on appeal A1, agreed by the planner: Assert the error instead."
    )
    assert word_answered_brief(changed).startswith(
        f"Appeal A1 of {TEST} was answered change by the planner: Assert the error instead."
    )
    assert "The test is changed in your spec folder" in word_answered_brief(repaired)


def test_the_planners_message_names_the_provers_referral() -> None:
    message = word_planner_appeal(REPAIRING, "text", "It would assert another value.")
    assert "A prover passed it to you: It would assert another value." in message
    assert "change" in message


def test_a_repair_appeal_waits_for_the_prover_and_a_behaviour_one_for_the_planner() -> None:
    assert word_appeal_wait(REPAIRING) == word_repair_waiting("A1")
    assert word_appeal_wait(OPEN) == word_appeal_waiting("A1")
    assert word_held_run(REPAIRING) == word_repair_refusal("A1")
    assert word_held_run(OPEN) == word_appeal_refusal("A1")
    assert "to a prover" in word_appeal_reply(REPAIRING)
    assert "to the planner" in word_appeal_reply(OPEN)


def test_a_repair_ending_unanswered_is_worded_with_its_ending() -> None:
    assert word_repair_unfinished("It gave up.") == (
        "The prover's repair ended without an answer: It gave up."
    )
    assert word_repair_unfinished("") == "The prover's repair ended without an answer."


def test_a_repair_task_taken_off_the_board_ends_as_removed() -> None:
    assert word_repair_ending(None) == "The task was removed."


@pytest.mark.parametrize(
    ("reason", "detail", "ending"),
    [
        ("agent-4 exited", "", "agent-4 exited"),
        ("agent-4 exited", "It ran out of time\nTraceback follows.", "It ran out of time"),
        ("", "", ""),
    ],
)
def test_a_repair_task_ending_is_worded_by_its_detail_title_or_else_its_reason(
    reason: str, detail: str, ending: str
) -> None:
    state = TaskState(
        id="9",
        task=TaskSpec(prompt="Fix it."),
        status="error",
        reason=reason,
        reason_detail=detail,
    )
    assert word_repair_ending(state) == ending


def test_only_work_refs_of_appeals_waiting_on_a_repair_are_kept() -> None:
    repairing = replace(OPEN, id="A2", state="repairing", repairer="9")
    refs = (
        "refs/orbit/appeals/A1",
        "refs/orbit/appeals/A2",
        "refs/orbit/appeals/A7",
        "refs/orbit/checkouts/A1",
    )

    stale = find_stale_work_refs((OPEN, repairing), refs)

    assert stale == ("refs/orbit/appeals/A1", "refs/orbit/appeals/A7")
