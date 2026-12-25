import posixpath
import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import takewhile
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import Layer
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import UNKNOWN
from orbit.protocol import given_skills as combined_skills
from orbit.wording import noun

SKILL_FILE = "SKILL.md"

FRONT_MATTER_LINE = "---"

NEEDS_FRONT_MATTER = "needs front matter between --- lines, with name and description."

SKILL_NAME = re.compile(r"[a-z0-9-]{1,64}")

MAX_DESCRIPTION_CHARACTERS = 1024

NO_SKILLS = "You weren't given any skills."

SKILLS_HEADING = "## Skills"

READING_LINE = (
    'A line such as "Read `code-style`\'s `testing.md`." means: call read_skill with skill'
    " `code-style` and file `testing.md`."
)

CATALOGUE_HEADING = "## Skills you can give tasks"

TASK_SKILLS = "Task skills"

OUTSIDE_PROJECT = "paths are relative to the project root and stay inside it."

_BYTE_ORDER_MARK = "\ufeff"

_BLOCK_SCALAR = re.compile(r"[>|][-+]?")

_BLOCK_JOINERS = {">": " ", "|": "\n"}

_QUOTED = re.compile(r"\"(?P<double>.*)\"|'(?P<single>.*)'")

_ESCAPED = re.compile(r'\\(["\\])')


class _Skills(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SkillFile(_Skills):
    text: str
    layer: Layer
    location: str


class Skill(_Skills):
    name: str
    description: str
    body: str
    files: dict[str, SkillFile]


class SkillLibrary(_Skills):
    skills: dict[str, Skill] = {}

    @field_validator("skills")
    @classmethod
    def _in_name_order(cls, skills: dict[str, Skill]) -> dict[str, Skill]:
        return dict(sorted(skills.items()))


class SkillMapping(_Skills):
    paths: tuple[str, ...] = Field(
        min_length=1,
        description="Files or folders in the project, relative to its root; each must exist.",
    )
    use: tuple[str, ...] = Field(min_length=1, description="The skills that apply there, by name.")


@dataclass(frozen=True)
class SkillFolder:
    location: str
    files: Mapping[str, SkillFile]


@dataclass(frozen=True)
class FrontMatter:
    name: str
    description: str
    body: str


def parse_front_matter(text: str) -> FrontMatter:
    """Raises :class:`ConfigError` if ``text`` doesn't open with front matter, or it lacks a name or
    a description."""
    lines = text.removeprefix(_BYTE_ORDER_MARK).splitlines(keepends=True)
    end = _closing_line(lines)
    keys = _keys(lines[1:end])
    if "name" not in keys or "description" not in keys:
        raise ConfigError(NEEDS_FRONT_MATTER)
    body = "".join(lines[end + 1 :]).lstrip("\r\n")
    return FrontMatter(keys["name"], keys["description"], body)


def _closing_line(lines: list[str]) -> int:
    if not lines or lines[0].rstrip() != FRONT_MATTER_LINE:
        raise ConfigError(NEEDS_FRONT_MATTER)
    for index, line in enumerate(lines[1:], start=1):
        if line.rstrip() == FRONT_MATTER_LINE:
            return index
    raise ConfigError(NEEDS_FRONT_MATTER)


def _keys(lines: list[str]) -> dict[str, str]:
    keys: dict[str, str] = {}
    for index, line in enumerate(lines):
        key, colon, value = line.partition(":")
        if colon and not line[:1].isspace():
            keys[key.strip()] = _value(value.strip(), lines[index + 1 :])
    return keys


def _value(written: str, below: list[str]) -> str:
    if _BLOCK_SCALAR.fullmatch(written):
        return _block_scalar(_BLOCK_JOINERS[written[0]], below)
    return _unquoted(written)


def _block_scalar(joiner: str, below: list[str]) -> str:
    block = takewhile(lambda line: line[:1].isspace(), below)
    return joiner.join(line.strip() for line in block).strip()


def _unquoted(written: str) -> str:
    quoted = _QUOTED.fullmatch(written)
    if quoted is None:
        return written
    if quoted["single"] is not None:
        return quoted["single"].replace("''", "'")
    return _ESCAPED.sub(r"\1", quoted["double"])


def load_skill(folder: str, location: str, files: Mapping[str, SkillFile]) -> Skill:
    """Raises :class:`ConfigError` if ``files`` have no ``SKILL.md``, or its front matter is missing
    or gives a name or description Claude Code doesn't take."""
    skill_md = files.get(SKILL_FILE)
    if skill_md is None:
        raise ConfigError(f"{location}: a skill needs a {SKILL_FILE}.")
    try:
        front = parse_front_matter(skill_md.text)
    except ConfigError as exc:
        raise ConfigError(f"{skill_md.location}: {exc}") from None
    problem = _front_matter_problem(front, folder)
    if problem is not None:
        raise ConfigError(f"{skill_md.location}: {problem}")
    return Skill(
        name=front.name,
        description=front.description,
        body=front.body,
        files=dict(sorted(files.items())),
    )


def _front_matter_problem(front: FrontMatter, folder: str) -> str | None:
    if front.name != folder:
        return f"its name is {front.name} but its folder is {folder}."
    if not SKILL_NAME.fullmatch(front.name):
        return "a skill's name is at most 64 lowercase letters, digits and hyphens."
    if not 1 <= len(front.description) <= MAX_DESCRIPTION_CHARACTERS:
        return "a skill's description is 1 to 1,024 characters."
    return None


def load_skill_library(
    package: Mapping[str, SkillFolder], project: Mapping[str, SkillFolder]
) -> SkillLibrary:
    """Raises :class:`ConfigError` as :func:`load_skill` does."""
    folders = dict(package)
    for name, folder in project.items():
        shipped = package.get(name)
        folders[name] = folder if shipped is None else _laid_over(shipped, folder)
    skills = (load_skill(name, folder.location, folder.files) for name, folder in folders.items())
    return SkillLibrary(skills={skill.name: skill for skill in skills})


def _laid_over(shipped: SkillFolder, folder: SkillFolder) -> SkillFolder:
    return SkillFolder(shipped.location, {**shipped.files, **folder.files})


def inside_project(path: str) -> bool:
    normal = posixpath.normpath(path)
    outside = posixpath.isabs(normal) or normal == ".." or normal.startswith("../")
    return path != "" and "\x00" not in path and not outside


def unknown_skill(key: str, name: str, library: SkillLibrary) -> str:
    return f"{key} names {name}, which isn't a skill; the skills are {', '.join(library.skills)}."


def given_skills(
    role_skills: Sequence[str], task_skills: Sequence[str], mappings: Sequence[SkillMapping]
) -> tuple[str, ...]:
    """The skills in order: ``role_skills``, then ``task_skills``, then those ``mappings`` use, each
    once, where it's first named."""
    mapped = [name for mapping in mappings for name in mapping.use]
    return combined_skills(role_skills, task_skills, mapped)


def delivered_skills(
    role_skills: Sequence[str],
    task_skills: Sequence[str],
    mappings: Sequence[SkillMapping],
    library: SkillLibrary,
) -> tuple[str, ...]:
    given = given_skills(role_skills, task_skills, mappings)
    return tuple(name for name in given if name in library.skills)


def skill_instructions(
    role_skills: Sequence[str],
    task_skills: Sequence[str],
    mappings: Sequence[SkillMapping],
    library: SkillLibrary,
) -> str:
    delivered = delivered_skills(role_skills, task_skills, mappings, library)
    if not delivered:
        return ""
    sections = (_skill_section(library.skills[name]) for name in delivered)
    return "\n\n".join((SKILLS_HEADING, READING_LINE, *sections, *_where_mapped(mappings)))


def _skill_section(skill: Skill) -> str:
    return f"### {skill.name}\n\n{skill.body}".rstrip()


def skill_catalogue(library: SkillLibrary) -> str:
    if not library.skills:
        return ""
    lines = (
        f"{name}: {' '.join(skill.description.split())}" for name, skill in library.skills.items()
    )
    return f"{CATALOGUE_HEADING}\n\n" + "\n".join(lines)


def read_proposed_skills(
    arguments: Mapping[str, Any], library: SkillLibrary
) -> tuple[str, ...] | ArgumentsRefused:
    names = [str(name) for name in arguments.get("skills") or ()]
    refusal = _task_skills_refusal(names, library)
    return tuple(dict.fromkeys(names)) if refusal is None else ArgumentsRefused(refusal)


def read_skill_file_request(arguments: Mapping[str, Any]) -> tuple[str, str]:
    return read_text(arguments, "skill"), read_text(arguments, "file")


def check_task_skills(skills: Sequence[str], library: SkillLibrary) -> None:
    """Raises :class:`Refused`, coded ``unknown``, unless each of ``skills`` is in ``library``."""
    refusal = _task_skills_refusal(skills, library)
    if refusal is not None:
        raise Refused(UNKNOWN, refusal)


def _task_skills_refusal(skills: Sequence[str], library: SkillLibrary) -> str | None:
    unknown = next((name for name in skills if name not in library.skills), None)
    return None if unknown is None else unknown_skill(TASK_SKILLS, unknown, library)


def _where_mapped(mappings: Sequence[SkillMapping]) -> tuple[str, ...]:
    return ("\n".join(_mapping_line(mapping) for mapping in mappings),) if mappings else ()


def _mapping_line(mapping: SkillMapping) -> str:
    skills = ", ".join(f"`{name}`" for name in mapping.use)
    paths = ", ".join(f"`{path}`" for path in mapping.paths)
    return f"{skills} {noun(len(mapping.use), 'applies', 'apply')} under {paths}."


def given_skill_file(
    given: Sequence[str], library: SkillLibrary, skill: str, path: str
) -> SkillFile | str:
    readable = [name for name in given if name in library.skills]
    if not readable:
        return NO_SKILLS
    if skill not in readable:
        return f"You weren't given the skill {skill}; your skills are {', '.join(readable)}."
    files = library.skills[skill].files
    if path not in files:
        return f"{skill} has no file {path}; its files are {', '.join(sorted(files))}."
    return files[path]


def check_role_skills(name: str, skills: Sequence[str], library: SkillLibrary) -> None:
    """Raises :class:`ConfigError` naming the first of ``skills`` that isn't in ``library``."""
    unknown = [skill for skill in skills if skill not in library.skills]
    if unknown:
        raise ConfigError(unknown_skill(f"roles.{name}.skills", unknown[0], library))


def check_skill_mappings(
    mappings: Sequence[SkillMapping],
    library: SkillLibrary,
    present: Collection[str],
    escaping: Collection[str],
) -> None:
    """Raises :class:`ConfigError` naming the first problem with ``mappings``."""
    problem = next(_mapping_problems(mappings, library, present, escaping), None)
    if problem is not None:
        raise ConfigError(problem)


def _mapping_problems(
    mappings: Sequence[SkillMapping],
    library: SkillLibrary,
    present: Collection[str],
    escaping: Collection[str],
) -> Iterator[str]:
    for number, mapping in enumerate(mappings, start=1):
        yield from _path_problems(f"skills.{number}.paths", mapping.paths, present, escaping)
        key = f"skills.{number}.use"
        yield from (
            unknown_skill(key, name, library) for name in mapping.use if name not in library.skills
        )


def _path_problems(
    key: str, paths: Sequence[str], present: Collection[str], escaping: Collection[str]
) -> Iterator[str]:
    for path in paths:
        if not inside_project(path) or path in escaping:
            yield f"{key}: {OUTSIDE_PROJECT}"
        elif path not in present:
            yield f"{key} names {path}, which isn't in the project."
