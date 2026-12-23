from collections.abc import Sequence


def given_skills(
    role_skills: Sequence[str], task_skills: Sequence[str], mapped_skills: Sequence[str]
) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*role_skills, *task_skills, *mapped_skills)))
