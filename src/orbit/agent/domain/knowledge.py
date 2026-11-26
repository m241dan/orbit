"""The docs bundle's concepts as a knowledge review reads them: each file's front matter, the
concepts whose ``covers`` match the files the commits since the last review changed, and a
sample of the others that rotates, as the super review's sample of code files does, so every
concept comes up for review before any comes up again; or, for a knowledge sweep, every one.

Front matter is the YAML between a file's opening ``---`` line and the next, read with
:func:`yaml.safe_load`, which builds only plain data."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass

import yaml

from orbit.agent.domain.path_globs import matches_any_path, matches_path, sort_paths
from orbit.agent.domain.review_sample import Draw, draw_in_rotation

PLAN = "plan"
"""The type of a plan, kept as history: never sampled, as its decisions are checked against the
code only when a concept or the code points at it."""

_FENCE = "---"
"""The line that opens front matter, and closes it."""

BUNDLE_ROOT = "docs"
"""The directory of the docs bundle, from the repository's root."""

BUNDLE_FILES = f"{BUNDLE_ROOT}/**/*.md"
"""The glob of the docs bundle's files, from the repository's root."""

BUNDLE_INDEX = f"{BUNDLE_ROOT}/index.md"
"""The root of a project's docs bundle, whose presence ``bundle-present`` asks after."""


@dataclass(frozen=True)
class Concept:
    """A file of the bundle with front matter: its ``path``, its ``type``, such as ``concept``
    or ``plan``, its ``title`` (empty without one), a plan's ``status``, if it gives one, and
    the globs of the code it ``covers``, relative to the repository's root."""

    path: str
    type: str
    title: str
    status: str | None
    covers: tuple[str, ...]


@dataclass(frozen=True)
class UnreadableConcept:
    """A file of the bundle at ``path`` whose front matter can't be read, for ``reason``."""

    path: str
    reason: str


@dataclass(frozen=True)
class Bundle:
    """The docs bundle as a commit has it: its ``concepts`` and the files whose front matter is
    ``unreadable``, each sorted by path."""

    concepts: tuple[Concept, ...]
    unreadable: tuple[UnreadableConcept, ...]


def is_bundle_file(path: str) -> bool:
    """Whether ``path``, from the repository's root, is a file of the docs bundle: Markdown
    under ``docs/``."""
    return matches_path(BUNDLE_FILES, path)


def parse_bundle(texts: Mapping[str, str]) -> Bundle:
    """The bundle whose files hold ``texts``, by path: each file's front matter parsed, those
    without any left out."""
    parsed = [parse_front_matter(path, texts[path]) for path in sorted(texts)]
    return Bundle(
        tuple(concept for concept in parsed if isinstance(concept, Concept)),
        tuple(concept for concept in parsed if isinstance(concept, UnreadableConcept)),
    )


def list_touched(
    touched: Collection[Concept], unreadable: Collection[UnreadableConcept]
) -> tuple[str, ...]:
    """What a knowledge review lists as the concepts the changes touched, sorted by path: the
    path of each concept ``touched``, as :func:`touched_concepts` finds them, and every
    ``unreadable`` one, worded with why, as no one can tell what it covers."""
    return word_concepts(touched, unreadable)


def list_concepts(bundle: Bundle) -> tuple[str, ...]:
    """What a knowledge sweep lists as every concept of ``bundle``, plans included, sorted by
    path: the path of each, and each unreadable one worded with why."""
    return word_concepts(bundle.concepts, bundle.unreadable)


def word_concepts(
    readable: Collection[Concept], unreadable: Collection[UnreadableConcept]
) -> tuple[str, ...]:
    """The ``readable`` concepts and the ``unreadable`` ones as a knowledge review lists them,
    sorted by path: each readable one its path, each unreadable one worded with why, in place of
    a readable one at the same path."""
    paths = {concept.path: concept.path for concept in readable}
    reasons = {concept.path: word_unreadable(concept) for concept in unreadable}
    worded = paths | reasons
    return tuple(worded[path] for path in sorted(worded))


def parse_front_matter(path: str, text: str) -> Concept | UnreadableConcept | None:
    """The concept the file at ``path``, holding ``text``, describes; an
    :class:`UnreadableConcept` saying why when its front matter isn't valid YAML, never closes,
    isn't a mapping with a string ``type``, or has ``covers`` that aren't a glob or a list of
    them; none when it has no front matter, as an ``index.md`` or ``log.md`` has none."""
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != _FENCE:
        return None
    closing = _closing_fence(lines)
    if closing is None:
        return UnreadableConcept(path, f"its front matter has no closing {_FENCE}")
    return _load_concept(path, "\n".join(lines[1:closing]))


def _closing_fence(lines: list[str]) -> int | None:
    """The index of the line among ``lines`` that closes the front matter the first opens; none
    when no line does."""
    return next((n for n, line in enumerate(lines[1:], 1) if line.rstrip() == _FENCE), None)


def _load_concept(path: str, front_matter: str) -> Concept | UnreadableConcept:
    """The concept at ``path`` whose YAML ``front_matter`` describes it, or why it's
    unreadable."""
    try:
        data = yaml.safe_load(front_matter)
    except yaml.YAMLError as error:
        return UnreadableConcept(path, f"its front matter isn't valid YAML: {_problem(error)}")
    return _concept(path, data)


def _concept(path: str, data: object) -> Concept | UnreadableConcept:
    """The concept at ``path`` whose front matter loaded as ``data``, or why it's unreadable."""
    if not isinstance(data, dict):
        return UnreadableConcept(path, "its front matter isn't a mapping")
    kind, covers = data.get("type"), _globs(data.get("covers", ()))
    if not isinstance(kind, str):
        return UnreadableConcept(path, "its front matter has no type")
    if covers is None:
        return UnreadableConcept(path, "its covers aren't a list of globs")
    return Concept(path, kind, _text(data.get("title")) or "", _text(data.get("status")), covers)


def _globs(covers: object) -> tuple[str, ...] | None:
    """The globs ``covers`` gives: itself, if it's one, or those of its list; none when it's
    neither, or the list holds something else."""
    if isinstance(covers, str):
        return (covers,)
    if isinstance(covers, list | tuple) and all(isinstance(glob, str) for glob in covers):
        return tuple(covers)
    return None


def _text(value: object) -> str | None:
    """``value``, if it's text; none otherwise."""
    return value if isinstance(value, str) else None


def _problem(error: yaml.YAMLError) -> str:
    """What ``error`` says is wrong with the YAML, and on which line of the front matter, from
    the line after the opening fence, without quoting it."""
    if not isinstance(error, yaml.MarkedYAMLError) or error.problem_mark is None:
        return " ".join(str(error).split())
    return f"{error.problem} on line {error.problem_mark.line + 2}"


def word_unreadable(concept: UnreadableConcept) -> str:
    """``concept``, unreadable, as a knowledge review lists it: its path and why."""
    return f"{concept.path} (unreadable: {concept.reason})"


def touched_concepts(
    concepts: Collection[Concept], changed: Collection[str]
) -> tuple[Concept, ...]:
    """The ``concepts`` one of whose ``covers`` globs matches one of the paths ``changed``,
    sorted by path."""
    paths = sort_paths(changed)
    touched = (
        concept
        for concept in concepts
        if any(matches_any_path(glob, paths) for glob in concept.covers)
    )
    return tuple(sorted(touched, key=lambda concept: concept.path))


def sample_concepts(
    concepts: Collection[Concept],
    touched: Collection[Concept],
    sampled: Mapping[str, int],
    draw: Draw,
) -> tuple[Concept, ...]:
    """Up to ``draw.size`` of the ``concepts``, sorted by path, that are neither plans nor among
    those ``touched``: those never sampled first, then those ``sampled`` longest ago (by the
    number of the knowledge review that last sampled each, by path), ``draw.choose`` picking
    among those of the standing that doesn't fit whole. None for a size of 0."""
    left_out = {concept.path for concept in touched}
    eligible = {
        concept.path: concept
        for concept in concepts
        if concept.type != PLAN and concept.path not in left_out
    }
    drawn = draw_in_rotation(sorted(eligible), sampled, draw)
    return tuple(eligible[path] for path in sorted(drawn))
