import pytest

from orbit.agent.domain.merge_holds import FindingFiling
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import SuggestionMode, built_in_roles
from orbit.agent.domain.suggestions import (
    SuggestionPlacement,
    choose_suggestion_placement,
    find_placement_mode,
    find_suggestion_mode,
    is_fix_first,
    read_task_suggestion,
    suggested_task,
    suggestion_refusal,
    word_suggestion_added,
)
from orbit.agent.domain.triggers import Place
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.protocol import BUILT_IN_ROLE_NAMES, Settings, TaskSpec

INSTRUCTIONS = {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
BUILT_IN_ROLES = built_in_roles(read_built_in_roles(), INSTRUCTIONS)


def test_a_suggested_task_is_a_coders_titled_prompt() -> None:
    coder = BUILT_IN_ROLES["coder"]
    assert suggested_task(coder, " Add the flag \n", "\nAdd --fast. ") == TaskSpec(
        prompt="Add the flag\n\nAdd --fast.", settings=Settings(tool_access="full")
    )


def test_a_suggested_task_without_a_prompt_is_just_its_title() -> None:
    coder = BUILT_IN_ROLES["coder"]
    assert suggested_task(coder, "Add the flag", " \n").prompt == "Add the flag"


def test_a_suggested_task_names_no_skills_unless_given_them() -> None:
    coder = BUILT_IN_ROLES["coder"]
    assert suggested_task(coder, "Add the flag", "Add --fast.").skills == ()
    task = suggested_task(coder, "Add the flag", "Add --fast.", ("python", "application"))
    assert task.skills == ("python", "application")


def test_a_task_suggestion_is_its_stripped_title_and_prompt() -> None:
    arguments = {"title": " Add the flag ", "prompt": "\nAdd --fast. "}
    assert read_task_suggestion(arguments) == ("Add the flag", "Add --fast.")


def test_a_task_suggestions_title_is_flattened_to_one_line() -> None:
    arguments = {"title": "Fix A\n  and\tB\n", "prompt": "Both."}
    assert read_task_suggestion(arguments) == ("Fix A and B", "Both.")


@pytest.mark.parametrize("title", ["", " \n\t "])
def test_a_task_suggestion_with_a_blank_title_is_refused(title: str) -> None:
    assert read_task_suggestion({"title": title, "prompt": "Do X"}) == ArgumentsRefused(
        "A task needs a title."
    )


def test_a_task_suggestion_without_a_title_is_refused() -> None:
    assert read_task_suggestion({"prompt": "Do X"}) == ArgumentsRefused("A task needs a title.")


def test_a_task_suggestion_without_a_prompt_has_an_empty_one() -> None:
    assert read_task_suggestion({"title": "Tidy"}) == ("Tidy", "")


def test_a_suggested_task_is_refused_while_the_coder_is_disabled_naming_it() -> None:
    coder = BUILT_IN_ROLES["coder"].model_copy(update={"enabled": False})
    refusal = suggestion_refusal({**BUILT_IN_ROLES, "coder": coder})
    assert refusal == "coder is disabled in this project's configuration."


def test_a_suggested_task_is_not_refused_while_the_coder_is_enabled() -> None:
    assert suggestion_refusal(BUILT_IN_ROLES) is None


def test_a_roles_suggestions_are_queued_by_default() -> None:
    assert find_suggestion_mode(BUILT_IN_ROLES, "reviewer") == "queued"


def test_a_role_that_drafts_its_suggestions_has_them_added_as_drafts() -> None:
    reviewer = BUILT_IN_ROLES["reviewer"].model_copy(update={"suggestions": "draft"})
    assert find_suggestion_mode({**BUILT_IN_ROLES, "reviewer": reviewer}, "reviewer") == "draft"


def test_the_suggestions_of_a_role_no_longer_configured_are_queued() -> None:
    assert find_suggestion_mode(BUILT_IN_ROLES, "gone-reviewer") == "queued"


def test_a_queued_suggestion_is_told_its_task() -> None:
    assert word_suggestion_added("queued", "12") == "Queued as task 12."


def test_a_drafted_suggestion_is_told_the_user_accepts_it() -> None:
    assert word_suggestion_added("draft", "12") == "Added as draft task 12 for the user to accept."


@pytest.mark.parametrize(
    ("mode", "filing", "place", "placement"),
    [
        ("queued", None, "end", "last"),
        ("queued", None, "next", "next"),
        ("queued", "held", "end", "first"),
        ("queued", "held", "next", "first"),
        ("queued", "fixed_again", "end", "first"),
        ("queued", "fixed_again", "next", "first"),
        ("queued", "stepped_in", "end", "last"),
        ("queued", "stepped_in", "next", "next"),
        ("draft", None, "end", "draft"),
        ("draft", None, "next", "draft"),
        ("draft", "held", "end", "draft_first"),
        ("draft", "held", "next", "draft_first"),
        ("draft", "fixed_again", "end", "draft_first"),
        ("draft", "fixed_again", "next", "draft_first"),
        ("draft", "stepped_in", "end", "draft"),
        ("draft", "stepped_in", "next", "draft"),
    ],
)
def test_a_suggestion_is_placed_by_its_roles_mode_its_filing_and_its_triggers_place(
    mode: SuggestionMode,
    filing: FindingFiling | None,
    place: Place,
    placement: SuggestionPlacement,
) -> None:
    assert choose_suggestion_placement(mode, filing, place) == placement


@pytest.mark.parametrize(
    ("placement", "mode", "first"),
    [
        ("draft_first", "draft", True),
        ("draft", "draft", False),
        ("first", "queued", True),
        ("next", "queued", False),
        ("last", "queued", False),
    ],
)
def test_a_placement_tells_its_mode_and_whether_the_fix_goes_first(
    placement: SuggestionPlacement, mode: SuggestionMode, first: bool
) -> None:
    assert find_placement_mode(placement) == mode
    assert is_fix_first(placement) is first
