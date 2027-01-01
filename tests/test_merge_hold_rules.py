import pytest

from orbit.agent.domain.commits import Commit
from orbit.agent.domain.fix_chains import find_root_on_board
from orbit.agent.domain.merge_holds import (
    NONE_LIFTED,
    Beneath,
    FindingHold,
    HeldPiece,
    Hold,
    HoldDecision,
    add_lift,
    choose_rechecked,
    decide_failure,
    decide_unlanded_fix,
    find_fixed_set,
    find_held_tip,
    find_hold,
    find_own_start,
    find_piece_span,
    find_stacked_commits,
    fold_holds,
    held_step,
    holding_sets,
    keep_holds,
    lift_hold,
    merge_holds,
    set_fix_prompt,
    title_fix,
    view_hold,
    word_finding_held,
    word_held,
    word_resumed,
    word_step_in,
)
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.protocol import MergeHold, TaskSpec, TaskState
from orbit.wording import shorten_commit

STRESS = Hold("stress", "1a2b3c4d5e", "Stress tests", "2 failed")
SOAK = Hold("soak", "9f8e7d6c", "Soak", "timed out")
FULL_COMMIT = "0123456789abcdef0123456789abcdef01234567"


def test_the_hold_wordings_show_the_commit_as_shorten_commit_shows_it() -> None:
    short = shorten_commit(FULL_COMMIT)
    finding = FindingHold("security", FULL_COMMIT, "Leak", "t1", None)
    assert f" on {short}. " in word_held("stress", FULL_COMMIT)
    assert f" in {short}: " in word_finding_held(finding, "queued")
    assert f" on {short} at " in set_fix_prompt(Hold("stress", FULL_COMMIT, "S", "R"), [], "R")


def test_the_notices_name_the_set_its_short_commit_and_the_fixes_tried() -> None:
    assert word_held("stress", "1a2b3c4d5e") == (
        "Merges held: stress failed on 1a2b3c4. A fix is queued first."
    )
    assert word_resumed("stress") == "Merges resumed: stress passed."
    assert word_step_in("stress", 3) == (
        "stress still fails after 3 fixes; merges stay held. Release with ctrl+f or fix it"
        " yourself."
    )
    assert word_step_in("stress", 1).startswith("stress still fails after 1 fix;")


def test_a_first_failure_holds_merges_with_its_notice_and_queues_the_first_fix() -> None:
    assert decide_failure((), STRESS, 3, fixing=False) == HoldDecision(
        (Hold("stress", "1a2b3c4d5e", "Stress tests", "2 failed", 1),),
        (word_held("stress", "1a2b3c4d5e"),),
        fix=True,
    )


def test_a_failure_again_keeps_the_hold_with_it_and_queues_another_fix() -> None:
    held = (Hold("stress", "old", "Stress tests", "1 failed", 1),)
    again = Hold("stress", "new", "Stress tests", "3 failed")
    assert decide_failure(held, again, 3, fixing=False) == HoldDecision(
        (Hold("stress", "new", "Stress tests", "3 failed", 2),), fix=True
    )


def test_a_failure_once_the_fixes_ran_out_asks_the_user_to_step_in() -> None:
    held = (Hold("stress", "old", "Stress tests", "1 failed", 3),)
    again = Hold("stress", "new", "Stress tests", "3 failed")
    assert decide_failure(held, again, 3, fixing=False) == HoldDecision(
        (Hold("stress", "new", "Stress tests", "3 failed", 3),), (word_step_in("stress", 3),)
    )


def test_a_failure_while_a_fix_is_still_to_land_queues_no_other() -> None:
    held = (Hold("stress", "old", "Stress tests", "1 failed", 1),)
    again = Hold("stress", "new", "Soak", "3 failed")
    assert decide_failure(held, again, 3, fixing=True) == HoldDecision(
        (Hold("stress", "new", "Soak", "3 failed", 1),)
    )


def test_a_first_failure_while_its_fix_is_queued_already_holds_without_another() -> None:
    assert decide_failure((), STRESS, 3, fixing=True) == HoldDecision(
        (STRESS,), (word_held("stress", "1a2b3c4d5e"),)
    )


def test_with_no_fixes_allowed_a_first_failure_holds_and_asks_the_user_to_step_in() -> None:
    assert decide_failure((), STRESS, 0, fixing=False).notes == (
        word_held("stress", "1a2b3c4d5e"),
        word_step_in("stress", 0),
    )


def test_a_fix_ending_unlanded_is_its_holds_failure_again_queuing_another_fix() -> None:
    held = (Hold("stress", "c4", "Stress tests", "2 failed", 1), SOAK)
    assert decide_unlanded_fix(held, "stress", 3, fixing=False) == HoldDecision(
        (SOAK, Hold("stress", "c4", "Stress tests", "2 failed", 2)), fix=True
    )


def test_a_fix_ending_unlanded_once_the_fixes_ran_out_asks_the_user_to_step_in() -> None:
    held = (Hold("stress", "c4", "Stress tests", "2 failed", 3),)
    assert decide_unlanded_fix(held, "stress", 3, fixing=False) == HoldDecision(
        held, (word_step_in("stress", 3),)
    )


def test_a_fix_ending_unlanded_while_another_carries_on_changes_nothing() -> None:
    held = (Hold("stress", "c4", "Stress tests", "2 failed", 1), SOAK)
    assert decide_unlanded_fix(held, "stress", 3, fixing=True) == HoldDecision(held)


def test_a_fix_ending_unlanded_for_a_set_holding_none_changes_nothing() -> None:
    assert decide_unlanded_fix((SOAK,), "stress", 3, fixing=False) == HoldDecision((SOAK,))


def test_each_set_holds_on_its_own() -> None:
    decision = decide_failure((SOAK,), STRESS, 3, fixing=False)
    assert decision.holds == (SOAK, Hold("stress", "1a2b3c4d5e", "Stress tests", "2 failed", 1))
    assert find_hold(decision.holds, "soak") == SOAK
    assert find_hold(decision.holds, "lint") is None
    assert lift_hold(decision.holds, "stress") == (SOAK,)


def test_restored_holds_keep_only_the_sets_still_holding_merges() -> None:
    assert keep_holds((STRESS, SOAK), {"soak", "lint"}) == (SOAK,)


def test_holds_started_before_the_kept_ones_were_read_replace_their_sets() -> None:
    newer = Hold("stress", "new", "Stress tests", "3 failed")
    assert merge_holds((STRESS, SOAK), (newer,)) == (SOAK, newer)


def test_holds_read_drop_the_sets_lifted_since_and_take_on_those_started() -> None:
    newer = Hold("stress", "new", "Stress tests", "3 failed")
    lifted = add_lift(add_lift(NONE_LIFTED, "stress"), "soak")
    assert fold_holds((STRESS, SOAK), {"stress", "soak"}, lifted, (newer,)) == (newer,)
    soaked = add_lift(NONE_LIFTED, "soak")
    assert fold_holds((STRESS, SOAK), {"stress", "soak"}, soaked, ()) == (STRESS,)


def test_holds_read_drop_every_kept_one_once_every_hold_was_released() -> None:
    newer = Hold("stress", "new", "Stress tests", "3 failed")
    assert add_lift("every", "stress") == "every"
    assert fold_holds((STRESS, SOAK), {"stress", "soak"}, "every", (newer,)) == (newer,)


def test_holds_read_with_none_lifted_keep_the_sets_still_holding_merges() -> None:
    assert fold_holds((STRESS, SOAK), {"soak"}, NONE_LIFTED, ()) == (SOAK,)


def test_the_sets_holding_merges_are_those_whose_failure_does() -> None:
    stress = CheckSet("stress", (), "holds_merges")
    assert holding_sets((stress, CheckSet("nightly", ()))) == (stress,)


def test_a_holds_step_is_found_in_its_set_by_name() -> None:
    step = VerificationStep("Stress tests", ("stress",), "stress")
    sets = (
        CheckSet("soak", (VerificationStep("Stress tests", ("soak",), "soak"),), "holds_merges"),
        CheckSet("stress", (VerificationStep("Lint", ("lint",), "stress"), step), "holds_merges"),
    )
    assert held_step(sets, STRESS) == step


def test_a_holds_step_gone_from_its_set_is_found_nowhere() -> None:
    sets = (CheckSet("stress", (VerificationStep("Lint", ("lint",), "stress"),), "holds_merges"),)
    assert held_step(sets, STRESS) is None
    assert held_step((), STRESS) is None


def test_a_hold_shows_its_set_commit_and_failed_step() -> None:
    assert view_hold(STRESS) == MergeHold(
        set="stress", commit="1a2b3c4d5e", reason="Stress tests failed"
    )


def test_the_fix_prompt_lists_the_commits_since_the_set_passed_and_its_output() -> None:
    prompt = set_fix_prompt(STRESS, ["Add A", "Add B"], "REPORT")
    assert prompt.partition("\n")[0] == title_fix("stress") == "Fix the failing set: stress"
    assert "The set stress failed on 1a2b3c4 at its step Stress tests." in prompt
    assert "The commits since it last passed:\n\n- Add A\n- Add B\n\nREPORT\n\n" in prompt


def test_the_fix_prompt_says_when_nothing_landed_or_it_never_passed() -> None:
    assert "No commit landed since it last passed." in set_fix_prompt(STRESS, [], "R")
    assert "Orbit hasn't seen it pass since it started" in set_fix_prompt(STRESS, None, "R")


def test_the_set_a_task_fixes_is_named_in_its_title() -> None:
    assert find_fixed_set(set_fix_prompt(STRESS, None, "R")) == "stress"
    assert find_fixed_set("Add a flag.\n\nFix the failing set: stress") is None


def task(task_id: str, fixes: str | None = None) -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=task_id), fixes=fixes)


def test_a_chain_of_fixes_starts_from_the_first_task_found() -> None:
    tasks = {state.id: state for state in (task("1"), task("2", "1"), task("3", "2"))}
    assert find_root_on_board(tasks["3"], tasks.get).id == "1"
    assert find_root_on_board(task("4", "gone"), tasks.get).id == "4"


def history(*subjects: str) -> tuple[Commit, ...]:
    return tuple(Commit(subject.lower(), subject) for subject in subjects)


def piece(*subjects: str) -> HeldPiece:
    return HeldPiece(len(subjects), subjects)


STACKED_CASES = [
    (
        history("A1", "A2", "B1", "F1"),
        (piece("A1", "A2"), piece("B1"), piece("F1")),
        ("a2", "b1", "f1"),
    ),
    (history("U1", "A1", "B1", "F1"), (piece("A1"), piece("B1"), piece("F1")), ("a1", "b1", "f1")),
    ((*history("W1"), Commit("a1", "W1")), (piece("W1"),), ("w1",)),
    ((*history("A1", "B1"), Commit("a1", "A1")), (piece("A1"), piece("B1")), ("a1", "b1")),
    ((*history("A1", "A2"), Commit("a1", "A2")), (piece("A1", "A2"),), ("a2",)),
    (history("A1", "X1", "B1", "G1"), (piece("A1"), piece("B1"), piece("G1")), (None, "b1", "g1")),
    (history("A1", "B1"), (HeldPiece(2, ("A1", "A2")), piece("B1")), ("a1", "b1")),
    (history("A1", "A2"), (piece("A1", "A2"), piece("B1")), ("a2", None)),
    (history("B1", "F1"), (piece("A1", "A2"), piece("B1"), piece("F1")), (None, "b1", "f1")),
    (history("A1", "B1"), (HeldPiece(1, ()), piece("B1")), ("b1", "b1")),
    (history("A1", "F1"), (piece("A1"), HeldPiece(0, ())), ("a1", "f1")),
    ((), (piece("A1"), HeldPiece(0, ())), (None, None)),
]


@pytest.mark.parametrize(("commits", "pieces", "found"), STACKED_CASES)
def test_stacked_work_finds_each_piece_by_its_count_within_the_run_its_subjects_match(
    commits: tuple[Commit, ...], pieces: tuple[HeldPiece, ...], found: tuple[str | None, ...]
) -> None:
    assert find_stacked_commits(commits, pieces) == found


def test_stacked_work_whose_subjects_repeat_takes_as_many_commits_as_each_piece_made() -> None:
    commits = (Commit("a", "Tidy"), Commit("b", "Tidy"), Commit("c", "Tidy"))
    assert find_stacked_commits(commits, (piece("Tidy"), piece("Tidy", "Tidy"))) == ("a", "c")


def test_the_landings_own_piece_on_top_gets_its_last_commit() -> None:
    commits = (*history("W1", "F1"), Commit("f2", "W1"))
    found = find_stacked_commits(commits, (piece("W1"), piece("F1", "W1")))
    assert found == ("w1", "f2")


OWN_START_CASES = [
    (history("A1", "A2", "F1"), 1, "a2"),
    (history("A1", "F1", "F2"), 2, "a1"),
    (history("F1"), 1, "base"),
    (history("F1"), 3, "base"),
    ((), 0, "base"),
    (history("A1", "F1"), 0, "f1"),
]


@pytest.mark.parametrize(("commits", "own", "found"), OWN_START_CASES)
def test_a_tasks_own_commits_start_on_the_commit_just_beneath_them_or_the_base(
    commits: tuple[Commit, ...], own: int, found: str
) -> None:
    assert find_own_start(commits, "base", own) == found


HELD_TIP_CASES = [
    (history("W1", "W2", "A1"), (HeldPiece(2, ("W1", "W2")),), "w2"),
    (history("W1", "X1", "A1"), (HeldPiece(1, ("W1",)), HeldPiece(1, ("X1",))), "x1"),
    ((*history("W1"), Commit("a1", "W1")), (HeldPiece(1, ("W1",)),), "w1"),
    ((*history("W1", "W2"), Commit("a1", "W2")), (HeldPiece(2, ("W1", "W2")),), "w2"),
    (history("W1"), (HeldPiece(1, ("W1",)),), "w1"),
    (history("R1", "W1", "A1"), (HeldPiece(1, ("W1",)),), "w1"),
    ((*history("R1", "W1"), Commit("a1", "W1")), (HeldPiece(1, ("W1",)),), "w1"),
    (history("W2", "W1"), (HeldPiece(2, ("W1", "W2")),), "base"),
    (history("X1", "W1"), (HeldPiece(1, ("W1",)), HeldPiece(1, ("X1",))), "base"),
    (history("W1", "A1"), (HeldPiece(1, ("W1",)), HeldPiece(1, ())), "base"),
    (history("W1"), (HeldPiece(2, ("W1", "W2")),), "base"),
    (history("A1"), (), "base"),
    ((), (HeldPiece(1, ("W1",)),), "base"),
]


@pytest.mark.parametrize(("commits", "pieces", "found"), HELD_TIP_CASES)
def test_orbit_vouches_for_the_commits_its_waiting_work_counted_when_their_subjects_match(
    commits: tuple[Commit, ...], pieces: tuple[HeldPiece, ...], found: str
) -> None:
    assert find_held_tip(commits, "base", pieces) == found


PIECE_SPAN_CASES = [
    (
        history("A1", "A2", "B1", "F1"),
        (HeldPiece(2, ("A1", "A2")), HeldPiece(1, ("B1",))),
        0,
        ("base", "a2"),
    ),
    (
        history("A1", "A2", "B1", "F1"),
        (HeldPiece(2, ("A1", "A2")), HeldPiece(1, ("B1",))),
        1,
        ("a2", "b1"),
    ),
    (history("U1", "A1", "F1"), (HeldPiece(1, ("A1",)),), 0, ("u1", "a1")),
    (history("B1", "F1"), (HeldPiece(1, ("A1",)), HeldPiece(1, ("B1",))), 0, None),
    (history("A1", "F1"), (HeldPiece(1, ()), HeldPiece(1, ("A1",))), 0, None),
    (history("A1", "F1"), (HeldPiece(1, ()), HeldPiece(1, ("A1",))), 1, ("base", "a1")),
    (
        (Commit("w1", "S"), Commit("f1", "S")),
        (HeldPiece(1, ()), HeldPiece(1, ("S",))),
        1,
        ("base", "w1"),
    ),
    (
        (*history("S"), Commit("s2", "S"), Commit("f1", "S")),
        (HeldPiece(1, ("S",)), HeldPiece(1, ("S",))),
        1,
        ("s", "s2"),
    ),
    (history("X1", "A1", "F1"), (HeldPiece(1, ()), HeldPiece(1, ("A1",))), 1, ("x1", "a1")),
    (
        (Commit("x1", "X1"), Commit("w1", "S"), Commit("f1", "S")),
        (HeldPiece(1, ()), HeldPiece(1, ("S",))),
        1,
        ("x1", "w1"),
    ),
    ((), (HeldPiece(1, ("A1",)),), 0, None),
    ((Commit("w1", "S"), Commit("f1", "S")), (HeldPiece(1, ("S",)),), 0, ("base", "w1")),
    (
        (*history("A1", "B1", "B2"), Commit("f1", "F1"), Commit("f2", "B2")),
        (HeldPiece(1, ("A1",)), HeldPiece(2, ("B1", "B2"))),
        1,
        ("a1", "b2"),
    ),
    (
        (*history("A1", "B1"), Commit("f1", "B1"), Commit("f2", "F2")),
        (HeldPiece(1, ("A1",)), HeldPiece(1, ("B1",))),
        1,
        ("a1", "b1"),
    ),
]


@pytest.mark.parametrize(("commits", "pieces", "index", "found"), PIECE_SPAN_CASES)
def test_a_held_piece_spans_from_the_commit_it_sits_on_to_its_last_commit(
    commits: tuple[Commit, ...],
    pieces: tuple[HeldPiece, ...],
    index: int,
    found: tuple[str, str] | None,
) -> None:
    assert find_piece_span(commits, "base", pieces, index) == found


def test_a_held_piece_spans_only_its_own_commit_when_a_fix_commit_above_reuses_its_subject() -> (
    None
):
    commits = (Commit("w1", "S"), Commit("f1", "S"))

    assert find_piece_span(commits, "base", (HeldPiece(1, ("S",)),), 0) == ("base", "w1")


def test_a_lower_held_piece_spans_only_its_own_commit_when_a_fix_commit_reuses_its_subject() -> (
    None
):
    commits = (Commit("w1", "S"), Commit("w2", "T"), Commit("f1", "S"))
    pieces = (HeldPiece(1, ("S",)), HeldPiece(1, ("T",)))

    assert find_piece_span(commits, "base", pieces, 0) == ("base", "w1")


@pytest.mark.parametrize(
    ("landed", "beneath", "rechecked"),
    [
        (("1", "2", "fix"), "kept", ("1", "2", "fix")),
        (("1", "2", "fix"), "set_aside", ("fix",)),
        (("fix",), "kept", ("fix",)),
        (("fix",), "set_aside", ("fix",)),
    ],
)
def test_a_recheck_runs_the_proofs_of_the_work_beneath_only_while_its_kept(
    landed: tuple[str, ...], beneath: Beneath, rechecked: tuple[str, ...]
) -> None:
    assert choose_rechecked(landed, beneath) == rechecked
