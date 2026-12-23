import pytest

from orbit.agent.domain.trees import ChangedFiles, GitFailed, NotTaken, Tree
from orbit.agent.domain.verification import (
    FixOfStep,
    FixOfUnknownStep,
    FixState,
    NotAFix,
    PickedSteps,
    StepsPicked,
    VerificationStep,
    find_comparable_trees,
    is_picking_by_changes,
    pick_steps,
)

A = VerificationStep("A", ("a",))
B = VerificationStep("B", ("b",), paths=("docs/**",))
C = VerificationStep("C", ("c",), paths=("src/**",))


@pytest.mark.parametrize(
    ("steps", "needed"),
    [
        ((), False),
        ((A,), False),
        ((A, B), True),
        ((C,), True),
    ],
)
def test_steps_are_picked_by_changes_only_when_one_has_paths(
    steps: tuple[VerificationStep, ...], needed: bool
) -> None:
    assert is_picking_by_changes(steps) is needed


@pytest.mark.parametrize(
    ("before", "after", "trees"),
    [
        ("t1", "t2", ("t1", "t2")),
        (GitFailed(), "t2", None),
        ("t1", GitFailed(), None),
        (NotTaken(), "t2", None),
        ("t1", NotTaken(), None),
        (GitFailed(), NotTaken(), None),
        (NotTaken(), NotTaken(), None),
    ],
)
def test_only_tree_ids_on_both_sides_can_be_compared(
    before: Tree, after: Tree, trees: tuple[str, str] | None
) -> None:
    assert find_comparable_trees(before, after) == trees


@pytest.mark.parametrize(
    ("steps", "changed", "fix", "names", "picked"),
    [
        ((A, B, C), ["docs/x.md"], NotAFix(), ["A", "B"], "some"),
        ((A, B, C), NotTaken(), NotAFix(), ["A", "B", "C"], "some"),
        ((A, B, C), GitFailed(), NotAFix(), ["A", "B", "C"], "some"),
        ((B, C), GitFailed(), FixOfStep("C"), ["B", "C"], "some"),
        ((A, B, C), ["docs/x.md"], FixOfStep("C"), ["A", "B", "C"], "some"),
        ((A, B, C), [], FixOfUnknownStep(), ["A", "B", "C"], "some"),
        ((B, C), ["README.md"], NotAFix(), [], "none_matched"),
        ((B, C), ["README.md"], FixOfStep("gone"), [], "none_matched"),
        ((), ["README.md"], NotAFix(), [], "none_configured"),
        ((), NotTaken(), FixOfUnknownStep(), [], "none_configured"),
    ],
)
def test_a_tasks_changes_and_fix_state_pick_its_steps(
    steps: tuple[VerificationStep, ...],
    changed: ChangedFiles,
    fix: FixState,
    names: list[str],
    picked: StepsPicked,
) -> None:
    result = pick_steps(steps, changed, fix)
    assert result == PickedSteps(tuple(s for s in steps if s.name in names), picked)
