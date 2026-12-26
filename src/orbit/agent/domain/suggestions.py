from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, assert_never

from orbit.agent.domain.merge_holds import FindingFiling
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import (
    Role,
    SuggestionMode,
    disabled_note,
    disabled_roles,
    role_task,
)
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.agent.domain.triggers import Place
from orbit.protocol import CODER, TaskSpec


def suggested_task(coder: Role, title: str, prompt: str, skills: tuple[str, ...] = ()) -> TaskSpec:
    title, prompt = title.strip(), prompt.strip()
    return role_task(CODER, coder, f"{title}\n\n{prompt}" if prompt else title, skills)


def suggestion_refusal(roles: Mapping[str, Role]) -> str | None:
    return disabled_note(CODER) if CODER in disabled_roles(roles) else None


def find_suggestion_mode(roles: Mapping[str, Role], role: str) -> SuggestionMode:
    found = roles.get(role)
    return "queued" if found is None else found.suggestions


type SuggestionPosition = Literal["first", "next", "last"]


@dataclass(frozen=True)
class SuggestionPlacement:
    mode: SuggestionMode
    position: SuggestionPosition


FIX_FIRST_FILINGS: frozenset[FindingFiling | None] = frozenset({"held", "fixed_again"})


def choose_suggestion_placement(
    mode: SuggestionMode, filing: FindingFiling | None, place: Place
) -> SuggestionPlacement:
    return SuggestionPlacement(mode, _choose_suggestion_position(mode, filing, place))


def _choose_suggestion_position(
    mode: SuggestionMode, filing: FindingFiling | None, place: Place
) -> SuggestionPosition:
    if filing in FIX_FIRST_FILINGS:
        return "first"
    return "next" if mode == "queued" and place == "next" else "last"


def word_suggestion_added(mode: SuggestionMode, task_id: str) -> str:
    match mode:
        case "queued":
            return f"Queued as task {task_id}."
        case "draft":
            return f"Added as draft task {task_id} for the user to accept."
        case _:
            assert_never(mode)


def read_task_suggestion(arguments: Mapping[str, Any]) -> tuple[str, str] | ArgumentsRefused:
    title = read_words(arguments, "title")
    if not title:
        return ArgumentsRefused("A task needs a title.")
    return title, read_text(arguments, "prompt").strip()
