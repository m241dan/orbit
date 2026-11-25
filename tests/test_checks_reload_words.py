"""What's said as a landing changes the project's config."""

import pytest

from orbit.agent.domain.checks import (
    word_steps_changed,
    word_unchecked,
    word_unreadable,
)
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
