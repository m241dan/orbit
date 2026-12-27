import pytest

from orbit.agent.domain.checks import (
    ConfiguredChecks,
    find_new_warnings,
    is_keeping_checks,
    word_checks_kept,
    word_steps_changed,
    word_unchecked,
    word_unreadable,
)
from orbit.agent.domain.skipped_settings import word_skipped
from orbit.agent.domain.verification import VerificationStep

LINT = VerificationStep("Lint", ("ruff", "check"))
ODD = VerificationStep("Lint `fast`", ("ruff",))


@pytest.mark.parametrize(
    ("steps", "note"),
    [
        ((), "Verification steps removed: tasks land unverified."),
        ((LINT,), "Verification steps updated: `Lint`."),
        ((LINT, ODD), "Verification steps updated: `Lint`, `` Lint `fast` ``."),
    ],
)
def test_the_note_on_changed_task_checks_names_them_or_says_tasks_land_unverified(
    steps: tuple[VerificationStep, ...], note: str
) -> None:
    assert word_steps_changed(steps) == note


def test_the_note_on_an_unreadable_config_says_why_and_that_the_checks_stay() -> None:
    assert word_unreadable("bad key") == (
        ".orbit/config.toml changed but couldn't be read: bad key."
        " Still using the checks from before."
    )


def test_the_note_on_git_not_telling_says_the_checks_stay_and_why() -> None:
    assert word_unchecked("git failed") == (
        "Couldn't tell whether .orbit/config.toml changed, so the checks stay as they were:"
        " git failed"
    )


def test_the_error_on_checks_kept_says_so_then_lists_each_skipped_warning() -> None:
    assert word_checks_kept(("first", "second")) == (
        ".orbit/config.toml changed and now has no task checks, but Orbit skipped what it"
        " doesn't know, so it's still using the checks from before:\nfirst\nsecond"
    )


WARNING = word_skipped("colour")
OTHER = word_skipped("verificaton")


@pytest.mark.parametrize(
    ("in_use", "checks", "keeping"),
    [
        (ConfiguredChecks((LINT,)), ConfiguredChecks(skipped=(WARNING,)), True),
        (ConfiguredChecks((LINT,)), ConfiguredChecks(), False),
        (ConfiguredChecks(), ConfiguredChecks(skipped=(WARNING,)), False),
        (ConfiguredChecks((LINT,)), ConfiguredChecks((LINT,), skipped=(WARNING,)), False),
        (
            ConfiguredChecks((LINT,), skipped=(WARNING,)),
            ConfiguredChecks(skipped=(WARNING,)),
            True,
        ),
    ],
)
def test_the_checks_in_use_are_kept_only_when_skipping_left_none_of_their_task_checks(
    in_use: ConfiguredChecks, checks: ConfiguredChecks, keeping: bool
) -> None:
    assert is_keeping_checks(in_use, checks) is keeping


@pytest.mark.parametrize(
    ("in_use", "checks", "warnings"),
    [
        (ConfiguredChecks(), ConfiguredChecks(skipped=(WARNING,)), (WARNING,)),
        (ConfiguredChecks(skipped=(WARNING,)), ConfiguredChecks(skipped=(WARNING,)), ()),
        (
            ConfiguredChecks(skipped=(WARNING,)),
            ConfiguredChecks(skipped=(OTHER, WARNING)),
            (OTHER,),
        ),
        (ConfiguredChecks(skipped=(WARNING,)), ConfiguredChecks(), ()),
        (ConfiguredChecks(), ConfiguredChecks(skipped=(OTHER, WARNING)), (OTHER, WARNING)),
    ],
)
def test_the_new_warnings_are_those_the_checks_in_use_lack_in_order(
    in_use: ConfiguredChecks, checks: ConfiguredChecks, warnings: tuple[str, ...]
) -> None:
    assert find_new_warnings(in_use, checks) == warnings
