from collections.abc import Sequence

import pytest

from orbit.agent.domain.commits import (
    MAX_PROMPT_CHARACTERS,
    MAX_SUBJECT_CHARACTERS,
    commit_message,
    has_commit_of_any,
)
from orbit.agent.domain.verification import VerificationStep, fix_prompt
from orbit.protocol import TaskSpec


def has_commit(messages: Sequence[str], task: TaskSpec, fixes: str | None = None) -> bool:
    return has_commit_of_any(messages, ((task, fixes),))


def test_the_first_summary_is_the_subject_and_the_task_the_body() -> None:
    message = commit_message(TaskSpec(prompt="Make it faster.\nMuch faster."), ["Add --fast\nmore"])
    assert message == "Add --fast\n\nOrbit task:\n\nMake it faster.\nMuch faster."


def test_later_summaries_are_listed_as_fixes() -> None:
    message = commit_message(TaskSpec(prompt="Go"), ["Add --fast", "Fix the test", "Format"])
    assert message == (
        "Add --fast\n\nOrbit task:\n\nGo\n\nFixed after verification:\n- Fix the test\n- Format"
    )


def test_without_a_summary_the_task_titles_the_commit() -> None:
    assert commit_message(TaskSpec(prompt="Make it faster.\nMore."), []).startswith(
        "Make it faster.\n\n"
    )
    assert commit_message(TaskSpec(prompt="Tidy up"), ["  "]).startswith("Tidy up\n\n")


def test_long_subjects_and_prompts_are_trimmed() -> None:
    message = commit_message(TaskSpec(prompt="p" * 3000), ["s" * 100])
    subject, _, body = message.partition("\n\n")
    assert subject == "s" * 71 + "…"
    assert body.endswith("p" * 1999 + "…")


def test_a_subject_that_fits_its_limit_stays_whole() -> None:
    message = commit_message(TaskSpec(prompt="Go"), ["s" * MAX_SUBJECT_CHARACTERS])
    assert message.partition("\n\n")[0] == "s" * MAX_SUBJECT_CHARACTERS


def test_a_subject_one_past_its_limit_is_cut_with_its_marker_inside() -> None:
    message = commit_message(TaskSpec(prompt="Go"), ["s" * (MAX_SUBJECT_CHARACTERS + 1)])
    assert message.partition("\n\n")[0] == "s" * (MAX_SUBJECT_CHARACTERS - 1) + "…"


def test_a_task_title_one_past_the_subject_limit_is_cut_with_its_marker_inside() -> None:
    message = commit_message(TaskSpec(prompt="t" * (MAX_SUBJECT_CHARACTERS + 1)), [])
    assert message.partition("\n\n")[0] == "t" * (MAX_SUBJECT_CHARACTERS - 1) + "…"


def test_a_prompt_that_fits_its_limit_stays_whole() -> None:
    prompt = "p" * MAX_PROMPT_CHARACTERS
    message = commit_message(TaskSpec(prompt=prompt), ["Go"])
    assert message == f"Go\n\nOrbit task:\n\n{prompt}"


def test_a_prompt_one_past_its_limit_is_cut_to_the_limit_with_its_marker_inside() -> None:
    message = commit_message(TaskSpec(prompt="p" * (MAX_PROMPT_CHARACTERS + 1)), ["Go"])
    quoted = message.removeprefix("Go\n\nOrbit task:\n\n")
    assert quoted == "p" * (MAX_PROMPT_CHARACTERS - 1) + "…"
    assert len(quoted) == MAX_PROMPT_CHARACTERS


def test_a_fix_tasks_body_is_the_step_and_command_without_the_output() -> None:
    prompt = fix_prompt(VerificationStep("Lint", ("ruff", "check")), "E501 line too long\n")
    message = commit_message(TaskSpec(prompt=prompt), ["Wrap the line"], fixes="3")
    assert message == (
        "Wrap the line\n\nOrbit task:\n\nFix the failed verification step: Lint\n\n"
        "This command failed and must pass:\n    ruff check\n\nFixes task 3."
    )


OWN = TaskSpec(prompt="Add C.\n\nWith a test.\n\nAnd its docs.")
OTHER = TaskSpec(prompt="Add A.")
OWN_MESSAGE = commit_message(OWN, ["Add C"])
OTHERS = (commit_message(OTHER, ["Add A"]), commit_message(TaskSpec(prompt="Add B."), ["Add B"]))


@pytest.mark.parametrize(
    ("messages", "found"),
    [
        ((), False),
        (OTHERS, False),
        ((*OTHERS, OWN_MESSAGE), True),
        ((OTHERS[0], OWN_MESSAGE, OTHERS[1]), True),
        ((commit_message(OTHER, ["Add C"]),), False),
        ((commit_message(OTHER, ["Add C"]), commit_message(OWN, ["Add C"])), True),
        ((commit_message(OWN, ["Add C", "Fix the test"]),), True),
        ((commit_message(OWN, ["Add C"], fixes="1"),), False),
        (("Add C\n\nOrbit task:\n\nAdd C.\n\nWith a test.\n\nAnd its docs, too.",), False),
    ],
    ids=[
        "no commits",
        "only others",
        "own on top of others",
        "own among others",
        "another's under its subject",
        "repeated subjects",
        "own with fixes",
        "as a fix's",
        "a longer prompt",
    ],
)
def test_a_tasks_commit_is_found_by_its_body_whatever_its_subject(
    messages: tuple[str, ...], found: bool
) -> None:
    assert has_commit(messages, OWN) == found


def test_a_fix_tasks_commit_is_found_by_its_lead() -> None:
    prompt = fix_prompt(VerificationStep("Lint", ("ruff", "check")), "E501 line too long\n")
    fix = TaskSpec(prompt=prompt)
    assert has_commit([commit_message(fix, ["Wrap the line"], fixes="3")], fix, fixes="3")


def test_a_tasks_commit_is_found_after_git_cleaned_its_whitespace() -> None:
    task = TaskSpec(prompt="Add C.  \n\n\n\nWith a test.\t")
    cleaned = "Add C\n\nOrbit task:\n\nAdd C.\n\nWith a test."
    assert has_commit([cleaned], task)


CHANGE_ID = "Change-Id: I8473b95934b5732ac55d26311a706c9c2bde9940"


@pytest.mark.parametrize(
    "message",
    [
        f"{OWN_MESSAGE}\n\n{CHANGE_ID}",
        f"{commit_message(OWN, ['Add C', 'Fix the test'])}\n\n{CHANGE_ID}",
        f"{OWN_MESSAGE}\n\n{CHANGE_ID}\nSigned-off-by: A U Thor <author@example.com>",
        f"{OWN_MESSAGE}\n\nSigned-off-by: A\n  U Thor",
    ],
    ids=[
        "a Change-Id",
        "a Change-Id after fixes",
        "a Change-Id and a sign-off",
        "a trailer continued on an indented line",
    ],
)
def test_a_tasks_commit_is_found_with_trailers_a_hook_appended(message: str) -> None:
    assert has_commit([message], OWN)


@pytest.mark.parametrize(
    "message",
    [
        f"{OWN_MESSAGE}\n{CHANGE_ID}",
        f"{OWN_MESSAGE}\n\nAnd a changelog.",
        f"{OWN_MESSAGE}\n\n{CHANGE_ID}\n\n{CHANGE_ID}",
    ],
    ids=["a trailer without a paragraph break", "a prose paragraph", "two trailer paragraphs"],
)
def test_a_tasks_commit_isnt_found_with_more_than_trailers_after_its_body(message: str) -> None:
    assert not has_commit([message], OWN)


TRAILER_SHAPED = TaskSpec(prompt="Fix: the login button")


@pytest.mark.parametrize(
    ("message", "found"),
    [
        (f"{commit_message(TRAILER_SHAPED, ['Fix it'])}\n{CHANGE_ID}", True),
        (f"{commit_message(TRAILER_SHAPED, ['Fix it'])}\n{CHANGE_ID}\nSigned-off-by: A", True),
        (f"{commit_message(TRAILER_SHAPED, ['Fix it'])}\n\n{CHANGE_ID}", True),
        (f"{commit_message(TRAILER_SHAPED, ['Fix it'])}\nand more prose", False),
        (f"{commit_message(TRAILER_SHAPED, ['Fix it'])}\n{CHANGE_ID}\n\n{CHANGE_ID}", False),
    ],
    ids=[
        "a Change-Id",
        "two trailers",
        "a Change-Id in a paragraph of its own",
        "prose",
        "a trailer paragraph after the joined trailer",
    ],
)
def test_a_trailer_shaped_prompts_commit_is_found_with_trailers_joined_onto_it(
    message: str, found: bool
) -> None:
    assert has_commit([message], TRAILER_SHAPED) == found


FIX = TaskSpec(prompt=fix_prompt(VerificationStep("Lint", ("ruff", "check")), "E501 too long\n"))


@pytest.mark.parametrize(
    ("messages", "found"),
    [
        ((), False),
        (("Add B\n\nOrbit task:\n\nAdd B.",), False),
        (("Add B\n\nOrbit task:\n\nAdd B.", OWN_MESSAGE), True),
        ((commit_message(FIX, ["Wrap the line"], fixes="3"),), True),
        ((commit_message(FIX, ["Wrap the line"]),), False),
    ],
    ids=["no commits", "only others", "the root's", "a fix's, by its lead", "a fix's, whole"],
)
def test_a_commit_of_any_task_in_a_chain_is_found_by_its_own_body(
    messages: tuple[str, ...], found: bool
) -> None:
    assert has_commit_of_any(messages, ((FIX, "3"), (OWN, None))) == found


def test_fixes_of_the_same_step_for_different_tasks_have_different_bodies() -> None:
    prompt = fix_prompt(VerificationStep("Lint", ("ruff", "check")), "E501 line too long\n")
    fix = TaskSpec(prompt=prompt)
    ours, theirs = (commit_message(fix, ["Wrap the line"], fixes=fixed) for fixed in ("3", "7"))
    assert ours.partition("\n\n")[2] != theirs.partition("\n\n")[2]
    assert has_commit_of_any([ours], ((fix, "3"), (OWN, None)))
    assert not has_commit_of_any([theirs], ((fix, "3"), (OWN, None)))
    assert has_commit_of_any([theirs], ((fix, "7"),))


def test_a_subject_is_the_summarys_first_line_that_isnt_a_concern() -> None:
    message = commit_message(
        TaskSpec(prompt="Go"), ("Concern: retries aren't bounded\nAdd the widget",)
    )
    assert message.partition("\n\n")[0] == "Add the widget"
    assert "Concern:" not in message


def test_a_later_summarys_fix_line_is_its_first_line_that_isnt_a_concern() -> None:
    message = commit_message(
        TaskSpec(prompt="Go"),
        ["Add --fast", "  Concern: the flag is undocumented\nFix the test", "Concern: only this"],
    )
    assert message == "Add --fast\n\nOrbit task:\n\nGo\n\nFixed after verification:\n- Fix the test"


def test_a_summary_of_concerns_alone_leaves_the_task_to_title_the_commit() -> None:
    message = commit_message(TaskSpec(prompt="Tidy up"), ["Concern: nothing was asked"])
    assert message == "Tidy up\n\nOrbit task:\n\nTidy up"
