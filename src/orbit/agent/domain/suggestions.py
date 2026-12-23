from collections.abc import Mapping
from typing import Any

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import Role, disabled_note, disabled_roles, role_task
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.protocol import CODER, TaskSpec


def suggested_task(coder: Role, title: str, prompt: str, skills: tuple[str, ...] = ()) -> TaskSpec:
    title, prompt = title.strip(), prompt.strip()
    return role_task(CODER, coder, f"{title}\n\n{prompt}" if prompt else title, skills)


def suggestion_refusal(roles: Mapping[str, Role]) -> str | None:
    return disabled_note(CODER) if CODER in disabled_roles(roles) else None


def read_task_suggestion(arguments: Mapping[str, Any]) -> tuple[str, str] | ArgumentsRefused:
    title = read_words(arguments, "title")
    if not title:
        return ArgumentsRefused("A task needs a title.")
    return title, read_text(arguments, "prompt").strip()
