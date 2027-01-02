from orbit.agent.external.built_in_roles import read_built_in_roles


def read_small_finding_paragraph() -> str:
    text = " ".join(read_built_in_roles()["reviewer"].instructions.split())
    start = text.index("A small finding is one")
    return text[start : text.index("## File", start)]


def test_the_merge_pass_titles_the_small_fix_task_by_the_reviewed_change_not_a_generic_label() -> (
    None
):
    assert (
        "Give the small-fix task a title naming the reviewed change or the places its fixes touch,"
        ' such as "Tidy tests and docs of <change>", never a generic label'
    ) in read_small_finding_paragraph()
