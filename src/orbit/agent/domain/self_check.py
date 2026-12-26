from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.domain.knowledge import Concept, parse_bundle, touched_concepts
from orbit.agent.domain.skills import SkillLibrary
from orbit.agent.domain.trees import GitFailed, Tree
from orbit.protocol import has_bundle

LESSONS_SKILL = "lessons"

LESSONS_HEADING = "The project's lessons; go through each against your diff:"

CONCEPTS_HEADING = (
    "Concepts covering files you changed that your change leaves as they were; check each is"
    " still true, and update it if not:"
)

NO_UNCHANGED_CONCEPTS = "No concept covers a file you changed without being changed too."

NOTHING_TO_CHECK = (
    "This project has no lessons skill and no docs bundle; reread your whole diff against the"
    " task's Done."
)

TREE_UNWRITTEN = "git couldn't write a tree of your work"

NO_START = "orbit has no tree of the task's start to compare your work with"

DIFF_FAILED = "git couldn't compare your work with the task's start"

NO_LISTING = "this orbit doesn't read a task's changes"


@dataclass(frozen=True)
class WorkListed:
    concepts: tuple[Concept, ...]
    changed: tuple[str, ...]


@dataclass(frozen=True)
class NoBundle:
    pass


@dataclass(frozen=True)
class WorkUnlisted:
    reason: str


TaskWork = WorkListed | NoBundle | WorkUnlisted


def find_lessons(library: SkillLibrary) -> str | None:
    skill = library.skills.get(LESSONS_SKILL)
    return None if skill is None else skill.body.strip()


def compare_trees(start: Tree, now: Tree) -> tuple[str, str] | WorkUnlisted:
    match start, now:
        case _, GitFailed():
            return WorkUnlisted(TREE_UNWRITTEN)
        case str(), str():
            return start, now
        case _:
            return WorkUnlisted(NO_START)


def list_task_work(texts: Mapping[str, str], changed: Sequence[str] | GitFailed) -> TaskWork:
    if not has_bundle(texts):
        return NoBundle()
    if isinstance(changed, GitFailed):
        return WorkUnlisted(DIFF_FAILED)
    return WorkListed(parse_bundle(texts).concepts, tuple(changed))


def find_unchanged_concepts(
    concepts: Collection[Concept], changed: Collection[str]
) -> tuple[Concept, ...]:
    changed_paths = frozenset(changed)
    return tuple(
        concept
        for concept in touched_concepts(concepts, changed)
        if concept.path not in changed_paths
    )


def word_self_check(lessons: str | None, work: TaskWork) -> str:
    parts = [part for part in (_word_lessons(lessons), _word_work(work)) if part is not None]
    return "\n\n".join(parts) if parts else NOTHING_TO_CHECK


def _word_lessons(lessons: str | None) -> str | None:
    return None if lessons is None else f"{LESSONS_HEADING}\n\n{lessons}"


def _word_work(work: TaskWork) -> str | None:
    match work:
        case WorkListed(concepts=concepts, changed=changed):
            return _word_concepts(find_unchanged_concepts(concepts, changed))
        case NoBundle():
            return None
        case WorkUnlisted(reason=reason):
            return f"Orbit couldn't list your changes: {reason}"
        case _:
            assert_never(work)


def _word_concepts(concepts: Sequence[Concept]) -> str:
    if not concepts:
        return NO_UNCHANGED_CONCEPTS
    lines = "\n".join(_word_concept(concept) for concept in concepts)
    return f"{CONCEPTS_HEADING}\n{lines}"


def _word_concept(concept: Concept) -> str:
    return f"- {concept.path} ({concept.title})" if concept.title else f"- {concept.path}"
