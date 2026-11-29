"""The rules of the batches the server keeps: what starting one keeps, and when it's refused."""

from collections.abc import Sequence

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


def start_batch(spec: BatchSpec, kept: Sequence[BatchSummary]) -> BatchSummary:
    """The batch ``spec`` starts, beside the batches ``kept``: running, with each repository
    queued at its first stage, but for one a batch among ``kept`` not finished lists already,
    which fails ``in batch <name>``.

    Raises :class:`Refused`, coded ``invalid`` with the first error's message, if ``spec``
    breaks a batch file's rules, and ``busy`` if a batch among ``kept`` has its name.
    """
    _check_new_batch(spec, kept)
    taken = _list_taken_repos(kept)
    repos = tuple(_queue(entry, taken.get(entry)) for entry in spec.repos)
    return BatchSummary(name=spec.name, spec=spec, state="running", repos=repos)


def _check_new_batch(spec: BatchSpec, kept: Sequence[BatchSummary]) -> None:
    """Refuse ``spec`` as :func:`start_batch` says, if it breaks a rule or names one of
    ``kept``."""
    errors = [problem for problem in find_spec_problems(spec) if problem.severity == "error"]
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
