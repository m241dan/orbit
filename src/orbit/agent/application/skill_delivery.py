from collections.abc import Callable, Sequence
from typing import Any

from orbit.agent.application.agent_trace import AgentProcess, skill_attributes
from orbit.agent.application.ports import Reply, Tool
from orbit.agent.domain.roles import Role
from orbit.agent.domain.skills import (
    SkillLibrary,
    SkillMapping,
    delivered_skills,
    given_skill_file,
    given_skills,
    read_skill_file_request,
    skill_catalogue,
    skill_instructions,
)
from orbit.tracing import current_span


class SkillDelivery:
    def __init__(
        self,
        library: SkillLibrary,
        mappings: Sequence[SkillMapping],
        process_of: Callable[[str], AgentProcess | None],
    ) -> None:
        self._library = library
        self._mappings = tuple(mappings)
        self._process_of = process_of
        self._task_skills: dict[str, tuple[str, ...]] = {}

    def open(self, agent_id: str, skills: Sequence[str]) -> None:
        self._task_skills[agent_id] = tuple(skills)

    def close(self, agent_id: str) -> None:
        self._task_skills.pop(agent_id, None)

    def instructions(self, role: Role, agent_id: str | None) -> str:
        skills = skill_instructions(
            role.skills, self._skills_of_task(agent_id), self._mappings, self._library
        )
        catalogue = skill_catalogue(self._library) if role.proposes_tasks else ""
        return "\n\n".join((role.instructions, *(part for part in (skills, catalogue) if part)))

    def delivered(self, role: Role, agent_id: str | None) -> tuple[str, ...]:
        return delivered_skills(
            role.skills, self._skills_of_task(agent_id), self._mappings, self._library
        )

    def tool(self, role: Callable[[], Role], agent_id: str | None) -> Tool:

        async def read_skill(arguments: dict[str, Any]) -> Reply:
            return self._read_skill(role().skills, agent_id, arguments)

        return read_skill

    def _read_skill(
        self, role_skills: Sequence[str], agent_id: str | None, arguments: dict[str, Any]
    ) -> Reply:
        skill, path = read_skill_file_request(arguments)
        current_span().set_attributes(skill_attributes(skill, path))
        given = given_skills(role_skills, self._skills_of_task(agent_id), self._mappings)
        found = given_skill_file(given, self._library, skill, path)
        if isinstance(found, str):
            return Reply(found, is_error=True)
        self._note_read(agent_id, skill, path)
        return Reply(found.text)

    def _note_read(self, agent_id: str | None, skill: str, path: str) -> None:
        process = None if agent_id is None else self._process_of(agent_id)
        if process is not None:
            process.read_skill(skill, path)

    def _skills_of_task(self, agent_id: str | None) -> tuple[str, ...]:
        return () if agent_id is None else self._task_skills.get(agent_id, ())
