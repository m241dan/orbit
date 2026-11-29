"""What ``orbit batch status`` says of the batches a server keeps: a line for each batch, and a
line for each repository of one, without the control characters the server's text may hold."""

from collections import Counter
from collections.abc import Sequence

from orbit.protocol.batches import BatchSummary, RepoProgress, RepoState, StageSpec
from orbit.wording import strip_controls

SEPARATOR = " · "
NO_BATCHES = "No batches."

_COUNTED: tuple[tuple[str, tuple[RepoState, ...]], ...] = (
    ("running", ("running", "cloning")),
    ("waiting", ("waiting",)),
    ("stuck", ("stuck",)),
    ("failed", ("failed",)),
)
"""What a batch's line counts besides those done, each with the states it counts, in order."""

_REASONED: frozenset[RepoState] = frozenset({"stuck", "failed", "waiting"})
"""The repository states a line gives the reason for."""


def word_batches(batches: Sequence[BatchSummary]) -> tuple[str, ...]:
    """The lines saying each of ``batches``, or that there are none."""
    return tuple(word_batch(batch) for batch in batches) or (NO_BATCHES,)


def word_batch(batch: BatchSummary) -> str:
    """The line saying ``batch``: its name, its state, how many of its repositories are done,
    then how many are running, waiting, stuck and failed, each only if any are, such as
    ``bug-sweep · running · 37/100 done · 4 running · 2 stuck · 1 failed``."""
    states = Counter(progress.state for progress in batch.repos)
    counts = ((label, sum(states[state] for state in counted)) for label, counted in _COUNTED)
    return SEPARATOR.join(
        (
            strip_controls(batch.name),
            batch.state,
            f"{states['done']}/{len(batch.repos)} done",
            *(f"{count} {label}" for label, count in counts if count),
        )
    )


def word_batch_detail(batch: BatchSummary) -> tuple[str, ...]:
    """The lines saying ``batch``: its own line, then one for each of its repositories."""
    stages = batch.spec.stages
    return (word_batch(batch), *(word_repo(progress, stages) for progress in batch.repos))


def word_repo(progress: RepoProgress, stages: Sequence[StageSpec]) -> str:
    """The line saying how far a batch with ``stages`` has got in a repository, as
    ``progress`` says: its entry, its stage, its state, with the reason for one stuck, failed or
    waiting, and its run's phase, once it has one, such as
    ``/code/one · stage 2/4 Find bugs · running · phase 3``."""
    phase = (f"phase {progress.phase}",) if progress.phase else ()
    return SEPARATOR.join(
        (
            strip_controls(progress.repo),
            _word_stage(progress.stage, stages),
            _word_state(progress),
            *phase,
        )
    )


def find_batch(batches: Sequence[BatchSummary], name: str) -> BatchSummary | None:
    """The batch among ``batches`` named ``name``, if there is one."""
    return next((batch for batch in batches if batch.name == name), None)


def word_unknown_batch(name: str) -> str:
    """That there's no batch named ``name``."""
    return f"No batch named {strip_controls(name)}."


def _word_stage(stage: int, stages: Sequence[StageSpec]) -> str:
    """The stage at index ``stage`` of ``stages``, counted from 1 with its title, such as
    ``stage 2/4 Find bugs``; the last for an index past them, as a repository done is."""
    shown = min(stage, len(stages) - 1)
    title = strip_controls(stages[shown].title) if stages else ""
    return f"stage {shown + 1}/{len(stages)} {title}".rstrip()


def _word_state(progress: RepoProgress) -> str:
    """The state ``progress`` gives, with its reason for one stuck, failed or waiting."""
    if progress.state in _REASONED and progress.reason:
        return f"{progress.state}: {strip_controls(progress.reason)}"
    return progress.state
