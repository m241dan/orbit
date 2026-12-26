from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum

from orbit.wording import counted


class FailedWrite(StrEnum):
    EVENT_LOG = "the event log"
    SESSION_RECORD = "the session record"
    REVIEW_COUNT = "the review count"
    USAGE = "the turns' usage"
    RECORD_MOVES = "the record moves"
    MERGE_HOLDS = "the merge holds"
    FIRED_TIMES = "the schedules' last-fired times"
    PROOFS = "the finding proofs"


class StorageErrorKind(StrEnum):
    DISK_FULL = "disk full"
    READ_ONLY = "read-only or permission denied"
    LOCKED = "locked beyond the busy timeout"
    MISSING = "file missing"
    UNKNOWN = "not recognised"


@dataclass(frozen=True)
class StorageFault:
    write: FailedWrite
    database: str
    error: str
    kind: StorageErrorKind


SeqSpan = tuple[int, int]

_CAUSES = {
    StorageErrorKind.DISK_FULL: "The disk is full: free space on the disk holding {database}.",
    StorageErrorKind.READ_ONLY: (
        "{database} can't be written: check the owner and mode of the state directory holding"
        " it, and of the files in it."
    ),
    StorageErrorKind.LOCKED: (
        "The database stayed locked beyond the busy timeout: another process holds the"
        " database; close it, or wait for it to finish."
    ),
    StorageErrorKind.MISSING: (
        "{database} is missing: the state directory holding it was moved or removed; put it back."
    ),
    StorageErrorKind.UNKNOWN: "Orbit doesn't recognise this error, so it can't say what caused it.",
}

NEITHER_PLACE = (
    "neither the state directory's fallback/ nor the repository's .git/orbit/fallback/ could be"
    " written"
)
RESUME = 'Choose "Try again" to resume saving once that\'s fixed, or restart orbit.'


def seq_span(seqs: Iterable[int]) -> SeqSpan | None:
    ordered = sorted(seqs)
    return (ordered[0], ordered[-1]) if ordered else None


def halting_message(write: FailedWrite) -> str:
    return f"Saving {write} failed, so orbit is stopping the session."


def _unsaved(unsaved: SeqSpan | None, written_to: str | None) -> str:
    if unsaved is None and written_to is None:
        return f"No events were left unsaved, but {NEITHER_PLACE}, so later events aren't kept."
    if unsaved is None:
        return f"No events were left unsaved; later events are written to {written_to}."
    first, last = unsaved
    events = f"The unsaved events, seq {first} to {last},"
    if written_to is None:
        return f"{events} weren't written anywhere: {NEITHER_PLACE}."
    return f"{events} were written to {written_to}, as are later events."


def storage_halt_explanation(
    fault: StorageFault, unsaved: SeqSpan | None, written_to: str | None
) -> str:
    return "\n".join(
        (
            f"Orbit stopped this session: saving {fault.write} to {fault.database} failed.",
            f"The error ({fault.kind}): {fault.error}",
            _CAUSES[fault.kind].format(database=fault.database),
            _unsaved(unsaved, written_to),
            "What was saved is intact, up to the last saved event.",
            RESUME,
        )
    )


def lost_spans(lost: Collection[int], seqs: Iterable[int]) -> list[SeqSpan]:
    spans: list[SeqSpan] = []
    run: list[int] = []
    for seq in sorted({*seqs, *lost}):
        if seq in lost:
            run.append(seq)
        elif run:
            spans.append((run[0], run[-1]))
            run = []
    if run:
        spans.append((run[0], run[-1]))
    return spans


def recovered_note(count: int, path: str) -> str:
    return f"Recovered {counted(count, 'event')} from {path} into the session's log."
