from collections.abc import Collection, Iterator, Sequence

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import LayerName
from orbit.agent.domain.skills import SkillLibrary, SkillMapping, inside_project, unknown_skill
from orbit.agent.domain.skipped_settings import Kept, word_skipped

OUTSIDE_PROJECT = "paths are relative to the project root and stay inside it."


def keep_role_skills(
    name: str, skills: Sequence[str], layer: LayerName, library: SkillLibrary
) -> Kept[tuple[str, ...]]:
    """The role ``name``'s ``skills`` that are in ``library``, with a warning for each other one.

    Raises :class:`ConfigError` naming the first unknown skill unless ``layer`` is the project's.
    """
    unknown = _find_unknown(skills, library)
    key = f"roles.{name}.skills"
    if unknown and layer != "project":
        raise ConfigError(unknown_skill(key, unknown[0], library))
    known = tuple(skill for skill in skills if skill not in unknown)
    return Kept(known, _word_unknown(unknown, key))


def keep_skill_mappings(
    mappings: Sequence[SkillMapping],
    library: SkillLibrary,
    present: Collection[str],
    escaping: Collection[str],
) -> Kept[tuple[SkillMapping, ...]]:
    """The ``mappings`` without the skills ``library`` lacks, an entry left with none dropped, and a
    warning for each skill dropped, entries numbered as written.

    Raises :class:`ConfigError` naming the first path problem of any entry, before any skill."""
    problem = next(_find_mapping_problems(mappings, present, escaping), None)
    if problem is not None:
        raise ConfigError(problem)
    return _join_kept(
        [
            _keep_mapping(number, mapping, library)
            for number, mapping in enumerate(mappings, start=1)
        ]
    )


def _join_kept(kept: Sequence[Kept[SkillMapping]]) -> Kept[tuple[SkillMapping, ...]]:
    return Kept(
        tuple(mapping.value for mapping in kept if mapping.value.use),
        tuple(warning for mapping in kept for warning in mapping.skipped),
    )


def _keep_mapping(number: int, mapping: SkillMapping, library: SkillLibrary) -> Kept[SkillMapping]:
    unknown = _find_unknown(mapping.use, library)
    known = tuple(name for name in mapping.use if name not in unknown)
    return Kept(
        mapping.model_copy(update={"use": known}),
        _word_unknown(unknown, f"skills.{number}.use"),
    )


def _find_unknown(names: Sequence[str], library: SkillLibrary) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name for name in names if name not in library.skills))


def _word_unknown(names: Sequence[str], key: str) -> tuple[str, ...]:
    return tuple(word_skipped(f'"{name}" in {key}') for name in names)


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
