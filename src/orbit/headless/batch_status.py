from collections import Counter
from collections.abc import Sequence

from orbit.protocol import BatchStopMode
from orbit.protocol.batches import (
    SEPARATOR,
    BatchSummary,
    HandoffCounts,
    RepoProgress,
    StageSpec,
    word_batch_parts,
    word_repo_parts,
)
from orbit.wording import counted, strip_controls

NO_BATCHES = "No batches."


def word_batches(batches: Sequence[BatchSummary]) -> tuple[str, ...]:
    return tuple(word_batch(batch) for batch in batches) or (NO_BATCHES,)


def word_batch(batch: BatchSummary) -> str:
    return SEPARATOR.join((strip_controls(batch.name), *word_batch_parts(batch)))


def word_batch_detail(batch: BatchSummary) -> tuple[str, ...]:
    stages = batch.spec.stages
    handoffs = () if batch.spec.hub is None else (word_handoffs(batch.handoffs),)
    return (
        word_batch(batch),
        *handoffs,
        *(word_repo(progress, stages) for progress in batch.repos),
    )


def word_handoffs(counts: HandoffCounts) -> str:
    parts = (f"{counts.landed} landed", f"{counts.failed} failed", f"{counts.queued} queued")
    return f"handoffs: {SEPARATOR.join(parts)}"


def word_repo(progress: RepoProgress, stages: Sequence[StageSpec]) -> str:
    return SEPARATOR.join((strip_controls(progress.repo), *word_repo_parts(progress, stages)))


def word_checked(name: str, repos: int, stages: int) -> str:
    return (
        f"Batch {strip_controls(name)}: {counted(repos, 'repository', 'repositories')},"
        f" {counted(stages, 'stage')}."
    )


def word_started(name: str, repos: int) -> str:
    return f"Started batch {strip_controls(name)}: {counted(repos, 'repository', 'repositories')}."


def word_updated(name: str, added: int, dropped: int, kept: int) -> str:
    return (
        f"Updated batch {strip_controls(name)}: {added} added, {dropped} dropped, {kept} kept"
        " though removed (already started)."
    )


def word_stopped(name: str, mode: BatchStopMode) -> str:
    if mode == "now":
        return f"Stopped batch {strip_controls(name)}; its work was cancelled."
    return f"Stopped batch {strip_controls(name)}; running phases finish."


def word_resumed(name: str) -> str:
    return f"Resumed batch {strip_controls(name)}."


def word_deleted(name: str) -> str:
    return f"Deleted batch {strip_controls(name)}; its sessions are kept."


def word_changes(before: BatchSummary | None, after: BatchSummary) -> tuple[str, ...]:
    was = {} if before is None else {progress.repo: progress for progress in before.repos}
    stages = after.spec.stages
    return tuple(
        word_repo(progress, stages)
        for progress in after.repos
        if was.get(progress.repo) != progress
    )


def word_finished(batch: BatchSummary) -> str:
    states = Counter(progress.state for progress in batch.repos)
    counts = ", ".join(f"{states[state]} {state}" for state in ("done", "stuck", "failed"))
    return f"Batch {strip_controls(batch.name)} finished: {counts}."


def word_unknown_batch(name: str) -> str:
    return f"No batch named {strip_controls(name)}."
