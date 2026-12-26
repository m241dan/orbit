import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, assert_never

from orbit.agent.domain.checks import TestPathEntry
from orbit.agent.domain.path_globs import matches_path
from orbit.agent.domain.proofs import ProofKind
from orbit.agent.domain.proving import (
    ImagesRefused,
    ProofRefused,
    ProofVerdict,
    RunsUnstarted,
    SetupFailed,
    check_test_runs,
)
from orbit.agent.domain.spec_folder import is_spec_path
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep, trim_output

FAILS_BEFORE_STEP = VerificationStep("New tests fail before the fix", ())

NO_TEST_PATHS = (
    "Skipped checking that the fix's new tests fail before it: set [[verification.test_paths]]."
)
NO_NEW_TEST = "Write a test of your own that shows the bug, in a file test_paths matches."

SkipsNoted = frozenset[str]

NO_SKIPS_NOTED: SkipsNoted = frozenset()


@dataclass(frozen=True)
class SkipNoting:
    """The ``noted`` tasks after a skip for want of ``test_paths``, and the ``notice`` to publish
    of it, if any."""

    noted: SkipsNoted
    notice: str | None


def take_skip(noted: SkipsNoted, task_id: str) -> SkipNoting:
    """The state after skipping the check for task ``task_id``, of the tasks already ``noted``:
    each task is noticed only at its first skip."""
    if task_id in noted:
        return SkipNoting(noted, None)
    return SkipNoting(noted | {task_id}, NO_TEST_PATHS)


@dataclass(frozen=True)
class TestRun:
    """The new test ``files`` one entry of ``test_paths`` matched first, run with its
    ``command``."""

    __test__: ClassVar[bool] = False

    files: tuple[str, ...]
    command: tuple[str, ...]


def list_added_paths(
    changed: Sequence[str], before: Collection[str], now: Collection[str]
) -> tuple[str, ...]:
    """The ``changed`` paths the work added: tracked ``now``, and not ``before`` it."""
    return tuple(path for path in changed if path in now and path not in before)


def list_new_tests(
    added: Collection[str], entries: Sequence[TestPathEntry], spec_folder: str
) -> tuple[TestRun, ...]:
    """The runs of the files the work ``added`` that match an entry's paths, outside
    ``spec_folder``, each file with the first entry it matches, in the entries' order."""
    candidates = sorted(path for path in added if not is_spec_path(path, spec_folder))
    matched = {path: _find_entry(path, entries) for path in candidates}
    return tuple(
        TestRun(_list_matched(matched, number), entry.command)
        for number, entry in enumerate(entries)
        if number in matched.values()
    )


def _list_matched(matched: Mapping[str, int | None], number: int) -> tuple[str, ...]:
    return tuple(path for path, found in matched.items() if found == number)


def _find_entry(path: str, entries: Sequence[TestPathEntry]) -> int | None:
    numbers = (number for number, entry in enumerate(entries) if _is_matched(entry, path))
    return next(numbers, None)


def _is_matched(entry: TestPathEntry, path: str) -> bool:
    return any(matches_path(glob, path) for glob in entry.paths)


def build_test_step(run: TestRun) -> VerificationStep:
    return VerificationStep(
        f"New tests before the fix: {shlex.join(run.command)}", (*run.command, *run.files)
    )


def check_fails_before(outcome: StepOutcome, command: Sequence[str]) -> ProofVerdict:
    """Confirmed only when ``outcome``, the new tests' one run before the fix with ``command``,
    failed on an assertion, as :func:`check_test_runs` judges a run."""
    if isinstance(outcome, StepPassed):
        return ProofRefused(f"They passed:\n\n{trim_output(outcome.output)}")
    return check_test_runs(command, (outcome,), "")


def find_fails_before_refusal(
    runs: Sequence[TestRun], outcomes: Sequence[StepOutcome]
) -> str | None:
    """What the first of ``runs`` whose outcome, of ``outcomes`` in the same order,
    :func:`check_fails_before` refuses sends back, or none when every run shows the bug."""
    verdicts = (
        (run, outcome, check_fails_before(outcome, run.command))
        for run, outcome in zip(runs, outcomes, strict=True)
    )
    refusals = (
        word_fails_before_refusal(run, outcome, verdict.reason)
        for run, outcome, verdict in verdicts
        if isinstance(verdict, ProofRefused)
    )
    return next(refusals, None)


def word_fails_before_refusal(run: TestRun, outcome: StepOutcome, reason: str) -> str:
    """What goes back when ``run``'s ``outcome`` before the fix is refused for ``reason``: only
    a run that passed is said to pass."""
    files = ", ".join(run.files)
    return f"{_choose_opening(outcome, files)}\n\n{reason}"


def _choose_opening(outcome: StepOutcome, files: str) -> str:
    if isinstance(outcome, StepPassed):
        return (
            "Your new tests pass on the code before your change, so they don't show the bug:"
            f" {files}. Make them fail there."
        )
    return (
        "Your new tests don't fail on an assertion on the code before your change, so they"
        f" don't show the bug: {files}. Make them fail there on an assertion."
    )


def choose_missing_test(kinds: Collection[ProofKind]) -> str | None:
    """Why a task carrying proofs of ``kinds`` that added no test ``test_paths`` matches goes
    back: only a test proof asks for one."""
    return NO_NEW_TEST if "test" in kinds else None


def word_fails_before_unrun(unstarted: RunsUnstarted) -> str:
    """The notice of a check of a fix's new tests skipped as their runs couldn't start, for
    ``unstarted``, which says nothing of the fix."""
    return (
        "Couldn't check that the fix's new tests fail before it, as they couldn't run:"
        f" {_word_unstarted(unstarted)}"
    )


def _word_unstarted(unstarted: RunsUnstarted) -> str:
    match unstarted:
        case ImagesRefused(message=message):
            return message
        case SetupFailed(output=output):
            return f"The project's setup failed:\n\n{trim_output(output)}"
        case unexpected:
            assert_never(unexpected)
