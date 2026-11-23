"""What's said as a landing changes the project's config, and the checks a proposal makes over
those configured, as the config reads them once it's written."""

import pytest

from orbit.agent.domain.checks import (
    ChecksProposal,
    ConfiguredChecks,
    Setup,
    merge_proposal,
    steps_changed_note,
    unchecked_note,
    unreadable_note,
)
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.protocol import TASK_CHECKS

LINT = VerificationStep("Lint", ("ruff", "check"))
ODD = VerificationStep("Lint `fast`", ("ruff",))
SOAK = CheckSet("soak", (VerificationStep("Soak", ("soak",), "soak"),))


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
    assert steps_changed_note(steps) == note


def test_the_note_on_an_unreadable_config_says_why_and_that_the_checks_stay() -> None:
    assert unreadable_note("bad key") == (
        ".orbit/config.toml changed but couldn't be read: bad key."
        " Still using the checks from before."
    )


def test_the_note_on_git_not_telling_says_the_checks_stay_and_why() -> None:
    assert unchecked_note("git failed") == (
        "Couldn't tell whether .orbit/config.toml changed, so the checks stay as they were:"
        " git failed"
    )


def test_a_proposal_gives_its_task_checks_and_setup_over_the_configured_sets_and_triggers() -> None:
    startup = Trigger(on="session_started", checks=TASK_CHECKS)
    configured = ConfiguredChecks((), (SOAK,), None, {"startup-check": startup})
    proposal = ChecksProposal.model_validate(
        {
            "steps": [{"name": "Lint", "command": ["ruff", "check"]}],
            "setup": {"command": ["uv", "sync"]},
            "triggers": {"soak-often": {"on": "commits", "checks": "soak"}},
        }
    )
    assert merge_proposal(configured, {}, proposal) == ConfiguredChecks(
        (LINT,),
        (SOAK,),
        Setup(command=("uv", "sync")),
        {"startup-check": startup, "soak-often": Trigger(on="commits", checks="soak")},
    )
