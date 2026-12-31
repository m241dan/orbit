from collections.abc import Collection, Iterator, Sequence

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import LayerName
from orbit.agent.domain.skills import SkillLibrary, SkillMapping, inside_project, unknown_skill
from orbit.agent.domain.skipped_settings import (
    Kept,
    find_unknown_names,
    join_skipped,
    word_dropped_names,
)

OUTSIDE_PROJECT = "paths are relative to the project root and stay inside it."


def keep_role_skills(
    name: str, skills: Sequence[str], layer: LayerName, library: SkillLibrary
) -> Kept[tuple[str, ...]]:
    """The role ``name``'s ``skills`` that are in ``library``, with a warning for each other one.

    Raises :class:`ConfigError` naming the first unknown skill unless ``layer`` is the project's.
    """
    unknown = find_unknown_names(skills, library.skills)
    key = f"roles.{name}.skills"
    if unknown and layer != "project":
        raise ConfigError(unknown_skill(key, unknown[0], library))
    known = tuple(skill for skill in skills if skill not in unknown)
    return Kept(known, word_dropped_names(unknown, key))


def keep_skill_mappings(
    mappings: Sequence[SkillMapping],
    library: SkillLibrary,
    present: Collection[str],
    escaping: Collection[str],
) -> Kept[tuple[SkillMapping, ...]]:
    """The ``mappings`` without the skills ``library`` lacks, an entry left with none dropped, and a
    warning for each skill dropped, entries numbered as written.

    Raises :class:`ConfigError` naming the first path problem of any entry, before any skill."""
    check_skill_paths(mappings, present, escaping)
    return _join_kept(
        [
            _keep_mapping(number, mapping, library)
            for number, mapping in enumerate(mappings, start=1)
        ]
    )


def check_skill_paths(
    mappings: Sequence[SkillMapping], present: Collection[str], escaping: Collection[str]
) -> None:
    """Raises :class:`ConfigError` naming the first path of the ``mappings`` that is outside the
    project, or in ``escaping``, or not in ``present``, entries numbered as written."""
    problem = next(_find_mapping_problems(mappings, present, escaping), None)
    if problem is not None:
        raise ConfigError(problem)


def _join_kept(kept: Sequence[Kept[SkillMapping]]) -> Kept[tuple[SkillMapping, ...]]:
    return Kept(
        tuple(mapping.value for mapping in kept if mapping.value.use),
        join_skipped(kept),
    )


def _keep_mapping(number: int, mapping: SkillMapping, library: SkillLibrary) -> Kept[SkillMapping]:
    unknown = find_unknown_names(mapping.use, library.skills)
    known = tuple(name for name in mapping.use if name not in unknown)
    return Kept(
        mapping.model_copy(update={"use": known}),
        word_dropped_names(unknown, f"skills.{number}.use"),
    )


def _find_mapping_problems(
    mappings: Sequence[SkillMapping], present: Collection[str], escaping: Collection[str]
) -> Iterator[str]:
    for number, mapping in enumerate(mappings, start=1):
        yield from _find_path_problems(f"skills.{number}.paths", mapping.paths, present, escaping)


def _find_path_problems(
    key: str, paths: Sequence[str], present: Collection[str], escaping: Collection[str]
) -> Iterator[str]:
    for path in paths:
        if not inside_project(path) or path in escaping:
            yield f"{key}: {OUTSIDE_PROJECT}"
        elif path not in present:
            yield f"{key} names {path}, which isn't in the project."
