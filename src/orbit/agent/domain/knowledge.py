from collections.abc import Collection, Mapping
from dataclasses import dataclass

import yaml

from orbit.agent.domain.path_globs import is_any_matched, matches_path, sort_paths
from orbit.agent.domain.review_sample import Draw, draw_in_rotation
from orbit.protocol import BUNDLE_FILES

PLAN = "plan"

_FENCE = "---"


@dataclass(frozen=True)
class Concept:
    path: str
    type: str
    title: str
    status: str | None
    covers: tuple[str, ...]


@dataclass(frozen=True)
class UnreadableConcept:
    path: str
    reason: str


@dataclass(frozen=True)
class Bundle:
    concepts: tuple[Concept, ...]
    unreadable: tuple[UnreadableConcept, ...]


def is_bundle_file(path: str) -> bool:
    return matches_path(BUNDLE_FILES, path)


def parse_bundle(texts: Mapping[str, str]) -> Bundle:
    parsed = [parse_front_matter(path, texts[path]) for path in sorted(texts)]
    return Bundle(
        tuple(concept for concept in parsed if isinstance(concept, Concept)),
        tuple(concept for concept in parsed if isinstance(concept, UnreadableConcept)),
    )


def list_concepts(bundle: Bundle) -> tuple[str, ...]:
    return word_concepts(bundle.concepts, bundle.unreadable)


def word_concepts(
    readable: Collection[Concept], unreadable: Collection[UnreadableConcept]
) -> tuple[str, ...]:
    paths = {concept.path: concept.path for concept in readable}
    reasons = {concept.path: word_unreadable(concept) for concept in unreadable}
    worded = paths | reasons
    return tuple(worded[path] for path in sorted(worded))


def parse_front_matter(path: str, text: str) -> Concept | UnreadableConcept | None:
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != _FENCE:
        return None
    closing = _closing_fence(lines)
    if closing is None:
        return UnreadableConcept(path, f"its front matter has no closing {_FENCE}")
    return _load_concept(path, "\n".join(lines[1:closing]))


def _closing_fence(lines: list[str]) -> int | None:
    return next((n for n, line in enumerate(lines[1:], 1) if line.rstrip() == _FENCE), None)


def _load_concept(path: str, front_matter: str) -> Concept | UnreadableConcept:
    try:
        data = yaml.safe_load(front_matter)
    except yaml.YAMLError as error:
        return UnreadableConcept(path, f"its front matter isn't valid YAML: {_problem(error)}")
    return _concept(path, data)


def _concept(path: str, data: object) -> Concept | UnreadableConcept:
    if not isinstance(data, dict):
        return UnreadableConcept(path, "its front matter isn't a mapping")
    kind, covers = data.get("type"), _globs(data.get("covers", ()))
    if not isinstance(kind, str):
        return UnreadableConcept(path, "its front matter has no type")
    if covers is None:
        return UnreadableConcept(path, "its covers aren't a list of globs")
    return Concept(path, kind, _text(data.get("title")) or "", _text(data.get("status")), covers)


def _globs(covers: object) -> tuple[str, ...] | None:
    if isinstance(covers, str):
        return (covers,)
    if isinstance(covers, list | tuple) and all(isinstance(glob, str) for glob in covers):
        return tuple(covers)
    return None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _problem(error: yaml.YAMLError) -> str:
    if not isinstance(error, yaml.MarkedYAMLError) or error.problem_mark is None:
        return " ".join(str(error).split())
    return f"{error.problem} on line {error.problem_mark.line + 2}"


def word_unreadable(concept: UnreadableConcept) -> str:
    return f"{concept.path} (unreadable: {concept.reason})"


def touched_concepts(
    concepts: Collection[Concept], changed: Collection[str]
) -> tuple[Concept, ...]:
    paths = sort_paths(changed)
    touched = (concept for concept in concepts if is_any_matched(concept.covers, paths))
    return tuple(sorted(touched, key=lambda concept: concept.path))


def sample_concepts(
    concepts: Collection[Concept],
    touched: Collection[Concept],
    sampled: Mapping[str, int],
    draw: Draw,
) -> tuple[Concept, ...]:
    left_out = {concept.path for concept in touched}
    eligible = {
        concept.path: concept
        for concept in concepts
        if concept.type != PLAN and concept.path not in left_out
    }
    drawn = draw_in_rotation(sorted(eligible), sampled, draw)
    return tuple(eligible[path] for path in sorted(drawn))
