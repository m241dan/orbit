import pytest

from orbit.agent.domain.added_checks import (
    CONFIG_STEP,
    NO_ADDED_CHECKS,
    AddedChecks,
    ChecksUnloadable,
    add_unloadable_note,
    add_unrun_note,
    find_added_checks,
    list_added_steps,
    list_configured_steps,
    list_unrun_set_steps,
    refuse_unloadable,
    word_checks_unloadable,
    word_unrun_set_steps,
)
from orbit.agent.domain.checks import ConfiguredChecks
from orbit.agent.domain.verification import CheckSet, StepFailure, VerificationStep

LINT = VerificationStep("Lint", ("ruff", "check"))
TESTS = VerificationStep("Tests", ("pytest",))
TYPES = VerificationStep("Types", ("mypy", "src"))
SOAK = VerificationStep("Soak", ("soak",), set="nightly")


@pytest.mark.parametrize(
    ("base", "work", "added"),
    [
        pytest.param((LINT,), (LINT, TYPES), AddedChecks((TYPES,)), id="added step"),
        pytest.param(
            (LINT,),
            (VerificationStep("Lint", ("ruff", "check", "src")),),
            AddedChecks((VerificationStep("Lint", ("ruff", "check", "src")),)),
            id="edited command",
        ),
        pytest.param(
            (LINT,),
            (VerificationStep("Lint", ("ruff", "check"), paths=("src/**",)),),
            AddedChecks((VerificationStep("Lint", ("ruff", "check"), paths=("src/**",)),)),
            id="edited paths",
        ),
        pytest.param(
            (LINT,),
            (VerificationStep("Lint", ("ruff", "check"), narrows=True),),
            AddedChecks((VerificationStep("Lint", ("ruff", "check"), narrows=True),)),
            id="edited narrows",
        ),
        pytest.param((LINT, TESTS), (LINT, TESTS), NO_ADDED_CHECKS, id="unchanged steps"),
        pytest.param((LINT, TESTS), (LINT,), NO_ADDED_CHECKS, id="removed step"),
        pytest.param((LINT,), (LINT, SOAK), AddedChecks(set_steps=(SOAK,)), id="set step"),
        pytest.param((LINT, SOAK), (LINT, SOAK), NO_ADDED_CHECKS, id="unchanged set step"),
    ],
)
def test_find_added_checks_lists_the_new_and_edited_steps_and_the_set_steps_apart(
    base: tuple[VerificationStep, ...],
    work: tuple[VerificationStep, ...],
    added: AddedChecks,
) -> None:
    assert find_added_checks(base, work) == added


def test_configured_steps_are_the_task_checks_then_each_sets_steps() -> None:
    checks = ConfiguredChecks((LINT,), (CheckSet("nightly", (SOAK,)),))

    assert list_configured_steps(checks) == (LINT, SOAK)


def test_a_config_that_doesnt_load_is_refused_as_a_failed_check_naming_the_file() -> None:
    refusal = refuse_unloadable(ChecksUnloadable("line 3: bad"))

    assert refusal == StepFailure(CONFIG_STEP, word_checks_unloadable("line 3: bad"))
    assert CONFIG_STEP.name == ".orbit/config.toml"
    assert "line 3: bad" in refusal.reason


def test_added_checks_that_load_are_not_refused() -> None:
    assert refuse_unloadable(AddedChecks((TYPES,))) is None


def test_a_config_that_doesnt_load_adds_no_steps_and_leaves_no_set_steps_unrun() -> None:
    unloadable = ChecksUnloadable("bad")

    assert list_added_steps(unloadable) == ()
    assert list_unrun_set_steps(unloadable) == ()


def test_the_reply_names_the_set_steps_that_werent_run() -> None:
    work = AddedChecks((TYPES,), (SOAK,))

    assert add_unrun_note("Done.", work) == f"Done.\n\n{word_unrun_set_steps(['Soak'])}"
    assert "`Soak`" in word_unrun_set_steps(["Soak"])


def test_the_reply_is_unchanged_without_set_steps() -> None:
    assert add_unrun_note("Done.", AddedChecks((TYPES,))) == "Done."


def test_the_reply_names_a_config_that_doesnt_load() -> None:
    reply = add_unloadable_note("Done.", ChecksUnloadable("bad"))

    assert reply == f"Done.\n\n{word_checks_unloadable('bad')}"


def test_the_reply_is_unchanged_when_the_config_loads() -> None:
    assert add_unloadable_note("Done.", AddedChecks((TYPES,))) == "Done."
