from orbit.agent.external.built_in_roles import read_built_in_roles


def read_reviewer_text() -> str:
    return " ".join(read_built_in_roles()["reviewer"].instructions.split())


def find_small_finding_paragraph(text: str) -> str:
    start = text.index("A small finding is one")
    return text[start : text.index("## File", start)]


def find_repeat_rule(text: str) -> str:
    start = text.index("A suggestion is refused when its title matches")
    return text[start : text.index("## Dismiss", start)]


def test_the_small_fix_task_is_not_dismissed_as_covered_by_an_earlier_reviews_same_title() -> None:
    text = read_reviewer_text()
    small = find_small_finding_paragraph(text)
    repeat = find_repeat_rule(text)
    assert "dismiss the finding as covered" in repeat
    names_its_title = "title" in small
    carves_out_small_fix = "small-fix" in repeat or "small finding" in repeat
    assert names_its_title or carves_out_small_fix, (
        "Every review files one small-fix task, yet neither its title nor the repeat rule keeps a"
        " later review's small-fix task from being refused as a repeat and its findings"
        f" dismissed as covered:\n{small}\n{repeat}"
    )
