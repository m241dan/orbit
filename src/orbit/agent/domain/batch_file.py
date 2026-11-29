"""The rules about a batch that need facts about the paths it names: which repositories it
repeats, which entries aren't repositories, and whether its hub is one. The facts come in as
values, read by External on the host the paths are on."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.fingerprints import fingerprints_match
from orbit.protocol.batches import BatchProblem, BatchSpec, classify_entry

PathKind = Literal["missing", "not_repository", "repository"]
"""What's at a path: nothing, something outside a git repository, or a git repository."""


@dataclass(frozen=True)
class PathFacts:
    """What's known of a path a batch names: its ``kind``, its ``resolved`` path (the
    repository's top level for a repository, else the path with symlinks resolved), and the
    repository's ``fingerprint``, none outside one or before its first commit."""

    kind: PathKind
    resolved: str
    fingerprint: str | None = None


def list_named_paths(spec: BatchSpec) -> tuple[str, ...]:
    """The paths in ``spec`` that :func:`check_batch` needs facts of: its entries that aren't
    URLs or other schemed entries, then its hub, if any."""
    return (*_list_paths(spec), *([spec.hub] if spec.hub is not None else []))


def check_batch(spec: BatchSpec, facts: Mapping[str, PathFacts]) -> tuple[BatchProblem, ...]:
    """What's wrong with ``spec`` given the ``facts`` of every path it names, keyed by the path
    as it names it: warnings for entries that aren't repositories or repeat one before them
    (which is ignored), and errors for a hub that isn't a repository or is one of the
    entries."""
    paths = _list_paths(spec)
    return (
        *(problem for entry in paths for problem in _find_kind_problems(entry, facts[entry])),
        *_find_repeat_problems(paths, facts),
        *(_find_hub_problems(spec.hub, paths, facts) if spec.hub is not None else ()),
    )


def drop_repeats(spec: BatchSpec, facts: Mapping[str, PathFacts]) -> BatchSpec:
    """``spec`` without the entries that repeat one before them, given the ``facts`` of every
    path it names: the same entry, or a repository that :func:`check_batch` warns repeats one by
    resolved path or fingerprint."""
    repos = tuple(
        entry
        for index, entry in enumerate(spec.repos)
        if not _repeats(entry, spec.repos[:index], facts)
    )
    return spec.model_copy(update={"repos": repos})


def is_same_entry(entry: str, other: str, facts: Mapping[str, PathFacts]) -> bool:
    """Whether the entries ``entry`` and ``other`` are the same repository, given the ``facts``
    of every path among them: the same entry, or paths to repositories with the same resolved
    path or fingerprints that match."""
    if entry == other:
        return True
    return (
        _is_repository(entry, facts)
        and _is_repository(other, facts)
        and _is_same(facts[entry], facts[other])
    )


def _repeats(entry: str, earlier: Sequence[str], facts: Mapping[str, PathFacts]) -> bool:
    """Whether ``entry`` repeats one of the ``earlier`` entries, as :func:`is_same_entry`
    tells."""
    return any(is_same_entry(entry, other, facts) for other in earlier)


def _is_repository(entry: str, facts: Mapping[str, PathFacts]) -> bool:
    """Whether ``entry`` is a path to a repository, as its ``facts`` say."""
    return classify_entry(entry) == "path" and facts[entry].kind == "repository"


def _list_paths(spec: BatchSpec) -> tuple[str, ...]:
    """The entries of ``spec``'s repository list that are paths, as :func:`classify_entry`
    tells them."""
    return tuple(entry for entry in spec.repos if classify_entry(entry) == "path")


def _find_kind_problems(entry: str, facts: PathFacts) -> tuple[BatchProblem, ...]:
    """The warning for ``entry``, as its ``facts`` say, if it isn't a repository."""
    if facts.kind == "repository":
        return ()
    reason = "doesn't exist" if facts.kind == "missing" else "isn't a git repository"
    return (_make_warning(f"{entry} {reason}; it will fail and the others run.", entry),)


def _find_repeat_problems(
    paths: Sequence[str], facts: Mapping[str, PathFacts]
) -> tuple[BatchProblem, ...]:
    """The warnings for the repository ``paths`` that repeat one listed before them, by
    resolved path or fingerprint."""
    repositories = [entry for entry in paths if facts[entry].kind == "repository"]
    return tuple(
        _make_warning(f"{entry} is the same repository as {first}; it's ignored.", entry)
        for index, entry in enumerate(repositories)
        if (first := _find_first_same(facts[entry], repositories[:index], facts)) is not None
    )


def _find_first_same(
    target: PathFacts, earlier: Sequence[str], facts: Mapping[str, PathFacts]
) -> str | None:
    """The first of the ``earlier`` entries that's the same repository as ``target``, if
    any."""
    return next((entry for entry in earlier if _is_same(target, facts[entry])), None)


def _is_same(a: PathFacts, b: PathFacts) -> bool:
    """Whether the repositories ``a`` and ``b`` are the same: the same resolved path, or
    fingerprints that match."""
    if a.resolved == b.resolved:
        return True
    return (
        a.fingerprint is not None
        and b.fingerprint is not None
        and fingerprints_match(a.fingerprint, b.fingerprint)
    )


def _find_hub_problems(
    hub: str, paths: Sequence[str], facts: Mapping[str, PathFacts]
) -> tuple[BatchProblem, ...]:
    """The errors for the ``hub``, given the repository ``paths``: it isn't a repository, or
    resolves to one of them."""
    hub_facts = facts[hub]
    not_repository = BatchProblem(
        severity="error", concerns=hub, message=f"The hub {hub} isn't a git repository."
    )
    if hub_facts.kind != "repository":
        return (not_repository,)
    return tuple(
        BatchProblem(
            severity="error", concerns=entry, message=f"The hub {hub} is in the repository list."
        )
        for entry in paths
        if facts[entry].resolved == hub_facts.resolved
    )


def _make_warning(message: str, concerns: str) -> BatchProblem:
    """A warning saying ``message`` about the entry ``concerns``."""
    return BatchProblem(severity="warning", concerns=concerns, message=message)
