from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.fingerprints import fingerprints_match
from orbit.protocol.batches import BatchProblem, BatchSpec, classify_entry

PathKind = Literal["missing", "not_repository", "repository"]


@dataclass(frozen=True)
class PathFacts:
    kind: PathKind
    resolved: str
    fingerprint: str | None = None


def list_named_paths(spec: BatchSpec) -> tuple[str, ...]:
    return (*_list_paths(spec), *([spec.hub] if spec.hub is not None else []))


def check_batch(spec: BatchSpec, facts: Mapping[str, PathFacts]) -> tuple[BatchProblem, ...]:
    """What's wrong with ``spec``, given the ``facts`` of every path :func:`list_named_paths`
    names, keyed by the path as ``spec`` names it."""
    paths = _list_paths(spec)
    return (
        *(problem for entry in paths for problem in _find_kind_problems(entry, facts[entry])),
        *_find_repeat_problems(paths, facts),
        *(_find_hub_problems(spec.hub, paths, facts) if spec.hub is not None else ()),
    )


def drop_repeats(spec: BatchSpec, facts: Mapping[str, PathFacts]) -> BatchSpec:
    repos = tuple(
        entry
        for index, entry in enumerate(spec.repos)
        if not _repeats(entry, spec.repos[:index], facts)
    )
    return spec.model_copy(update={"repos": repos})


def is_same_entry(entry: str, other: str, facts: Mapping[str, PathFacts]) -> bool:
    if entry == other:
        return True
    return (
        _is_repository(entry, facts)
        and _is_repository(other, facts)
        and _is_same(facts[entry], facts[other])
    )


def _repeats(entry: str, earlier: Sequence[str], facts: Mapping[str, PathFacts]) -> bool:
    return any(is_same_entry(entry, other, facts) for other in earlier)


def _is_repository(entry: str, facts: Mapping[str, PathFacts]) -> bool:
    return classify_entry(entry) == "path" and facts[entry].kind == "repository"


def _list_paths(spec: BatchSpec) -> tuple[str, ...]:
    return tuple(entry for entry in spec.repos if classify_entry(entry) == "path")


def _find_kind_problems(entry: str, facts: PathFacts) -> tuple[BatchProblem, ...]:
    if facts.kind == "repository":
        return ()
    reason = "doesn't exist" if facts.kind == "missing" else "isn't a git repository"
    return (_make_warning(f"{entry} {reason}; it will fail and the others run.", entry),)


def _find_repeat_problems(
    paths: Sequence[str], facts: Mapping[str, PathFacts]
) -> tuple[BatchProblem, ...]:
    repositories = [entry for entry in paths if facts[entry].kind == "repository"]
    return tuple(
        _make_warning(f"{entry} is the same repository as {first}; it's ignored.", entry)
        for index, entry in enumerate(repositories)
        if (first := _find_first_same(facts[entry], repositories[:index], facts)) is not None
    )


def _find_first_same(
    target: PathFacts, earlier: Sequence[str], facts: Mapping[str, PathFacts]
) -> str | None:
    return next((entry for entry in earlier if _is_same(target, facts[entry])), None)


def _is_same(a: PathFacts, b: PathFacts) -> bool:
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
    return BatchProblem(severity="warning", concerns=concerns, message=message)
