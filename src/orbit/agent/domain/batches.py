"""The rules of the batches the server keeps: what starting one keeps, when it's refused, and
where a batch kept again goes among the others."""

from collections.abc import Mapping, Sequence

from orbit.agent.domain.batch_file import PathFacts, check_batch, drop_repeats
from orbit.agent.domain.refusals import Refused
from orbit.protocol import BUSY, INVALID
from orbit.protocol.batches import (
    BatchSpec,
    BatchSummary,
    RepoProgress,
    RepoState,
    find_spec_problems,
)

LOCAL_BATCHES = "A local orbit works on one repository; run orbit serve to run batches."
"""Why a local orbit refuses batches."""


def check_batch_path(path: str, *, absolute: bool) -> None:
    """Refuse a batch naming the repository or hub at ``path`` as ``invalid`` unless it's
    ``absolute``."""
    if not absolute:
        raise Refused(INVALID, f"{path} isn't an absolute path; give the absolute path to it.")


def start_batch(
    spec: BatchSpec, kept: Sequence[BatchSummary], facts: Mapping[str, PathFacts]
) -> BatchSummary:
    """The batch ``spec`` starts, beside the batches ``kept``: running, with each repository
    queued at its first stage, but for one a batch among ``kept`` not finished (running or
    stopped) lists already, which fails ``in batch <name>``, naming the earliest such batch.
    An entry that repeats one before it, as :func:`drop_repeats` tells, is dropped, from the
    batch's spec too, as :func:`check_batch` warns it's ignored.

    Raises :class:`Refused`, coded ``invalid`` with the first error's message, if ``spec``
    breaks a batch file's rules, by itself or given the ``facts`` of every path it names, as
    :func:`check_batch` takes them, and ``busy`` if a batch among ``kept`` has its name.
    """
    _check_new_batch(spec, kept, facts)
    started = drop_repeats(spec, facts)
    taken = _list_taken_repos(kept)
    repos = tuple(_queue(entry, taken.get(entry)) for entry in started.repos)
    return BatchSummary(name=spec.name, spec=started, state="running", repos=repos)


def put_batch(kept: Sequence[BatchSummary], batch: BatchSummary) -> tuple[BatchSummary, ...]:
    """The batches ``kept`` once ``batch`` is kept too: in place of the batch of its name, where
    that one is, or after them all if there's none, as the store keeps them."""
    if not any(other.name == batch.name for other in kept):
        return (*kept, batch)
    return tuple(batch if other.name == batch.name else other for other in kept)


def _check_new_batch(
    spec: BatchSpec, kept: Sequence[BatchSummary], facts: Mapping[str, PathFacts]
) -> None:
    """Refuse ``spec`` as :func:`start_batch` says, if it breaks a rule, given the ``facts`` of
    its paths, or names one of ``kept``."""
    problems = (*find_spec_problems(spec), *check_batch(spec, facts))
    errors = [problem for problem in problems if problem.severity == "error"]
    if errors:
        raise Refused(INVALID, errors[0].message)
    if any(batch.name == spec.name for batch in kept):
        raise Refused(BUSY, f"A batch named {spec.name} exists.")


def _list_taken_repos(kept: Sequence[BatchSummary]) -> dict[str, str]:
    """The name of the batch among ``kept`` not finished that lists each repository entry, by
    entry, the first if there are several."""
    listed = (
        (progress.repo, batch.name)
        for batch in kept
        if batch.state != "finished"
        for progress in batch.repos
    )
    return dict(reversed(list(listed)))


def _queue(entry: str, other: str | None) -> RepoProgress:
    """The repository ``entry`` of a batch just started: queued at its first stage, or failed
    if the batch ``other`` has it already."""
    state: RepoState = "queued" if other is None else "failed"
    reason = "" if other is None else f"in batch {other}"
    return RepoProgress(repo=entry, workspace_id=None, stage=0, state=state, reason=reason, phase=0)
