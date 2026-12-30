from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, tzinfo
from enum import IntEnum

from orbit.headless.exchange_progress import INTERRUPTED_EXIT, Failed, pick_answer, pick_refusal
from orbit.protocol import (
    ConfirmHabitat,
    Event,
    HabitatAwaiting,
    HabitatChanged,
    HabitatProgress,
    HabitatStep,
    MemoryUse,
    RoleMemoryUse,
    Snapshot,
    WorkspaceEntry,
)
from orbit.wording import strip_controls

HELLO_ID = "habitat-hello"
ATTACH_ID = "habitat-attach"
BUILD_ID = "habitat-build"
CONFIRM_ID = "habitat-confirm"
MEMORY_ID = "habitat-memory"

NOT_SERVED = "No workspace {name} is served by the orbit serve running here."

NO_HABITAT = "no habitat"

DETACHED = "Detached; the habitat's build carries on."

FAILURE_LINES = 10

DIGEST_LENGTH = 12

CONFIRM_HINT = "  confirm it with orbit habitat confirm"

CONFIRMED = "Confirmed; the habitat's build has started."

NO_TURNS = "no turns recorded"

NO_LIMIT = "no limit"

MEMORY_HEADINGS = ("role", "turns", "typical", "highest", "held", "kills")

COLUMN_GAP = "  "


class ExitCode(IntEnum):
    PROVEN = 0
    FAILED = 1
    INTERRUPTED = INTERRUPTED_EXIT


@dataclass(frozen=True)
class Proven:
    pass


@dataclass(frozen=True)
class Broken:
    pass


type BuildOutcome = Proven | Broken | Failed


@dataclass(frozen=True)
class Confirmed:
    pass


@dataclass(frozen=True)
class Followed:
    lines: tuple[str, ...] = ()
    outcome: BuildOutcome | None = None


@dataclass(frozen=True)
class WorkspaceHabitat:
    entry: WorkspaceEntry
    habitat: HabitatChanged | None


@dataclass(frozen=True)
class WorkspaceMemory:
    entry: WorkspaceEntry
    use: MemoryUse


def pick_snapshot(event: Event) -> Snapshot | Failed | None:
    if isinstance(event, Snapshot):
        return event
    return pick_refusal(event, ATTACH_ID)


def pick_memory_use(event: Event, workspace_id: str) -> MemoryUse | Failed | None:
    if isinstance(event, MemoryUse) and event.workspace_id == workspace_id:
        return event
    return pick_refusal(event, MEMORY_ID)


def find_named_workspaces(
    workspaces: Sequence[WorkspaceEntry], name: str | None
) -> tuple[WorkspaceEntry, ...] | Failed:
    if name is None:
        return tuple(workspaces)
    named = tuple(entry for entry in workspaces if name in (entry.id, entry.path))
    return named or Failed(NOT_SERVED.format(name=strip_controls(name)))


def find_viewed_session(entry: WorkspaceEntry) -> str | None:
    active = next((summary for summary in entry.sessions if summary.active), None)
    first = active or next(iter(entry.sessions), None)
    return None if first is None else first.id


def follow_build(event: Event, workspace_id: str) -> Followed:
    match event:
        case HabitatProgress() | HabitatChanged():
            return _follow_habitat(event, workspace_id)
        case _:
            refusal = pick_refusal(event, BUILD_ID)
            return Followed(outcome=refusal)


def _follow_habitat(event: HabitatProgress | HabitatChanged, workspace_id: str) -> Followed:
    if event.workspace_id != workspace_id:
        return Followed()
    if isinstance(event, HabitatProgress):
        return Followed((word_progress(event),))
    return word_change(event)


def word_progress(progress: HabitatProgress) -> str:
    return f"{progress.phase}: {strip_controls(progress.line)}"


def word_change(habitat: HabitatChanged) -> Followed:
    if habitat.state == "proven":
        return Followed((word_state_line(habitat),), Proven())
    if habitat.state == "broken":
        return Followed((word_state_line(habitat), *word_failure(habitat.failure)), Broken())
    return Followed((word_state_line(habitat),))


def word_state_line(habitat: HabitatChanged) -> str:
    digest = "" if habitat.digest is None else f": {shorten_digest(habitat.digest)}"
    return f"Habitat {habitat.state}{digest}."


def word_failure(failure: str | None, last: int | None = None) -> tuple[str, ...]:
    lines = [] if failure is None else failure.splitlines()
    kept = lines if last is None else lines[-last:]
    return tuple(f"  {strip_controls(line)}" for line in kept)


def shorten_digest(digest: str) -> str:
    return strip_controls(digest.rpartition(":")[2][:DIGEST_LENGTH])


def word_habitats(habitats: Sequence[WorkspaceHabitat], zone: tzinfo | None) -> tuple[str, ...]:
    return tuple(line for each in habitats for line in word_workspace_habitat(each, zone))


def word_workspace_habitat(shown: WorkspaceHabitat, zone: tzinfo | None) -> tuple[str, ...]:
    habitat = shown.habitat
    details = (NO_HABITAT,) if habitat is None else word_habitat(habitat, zone)
    return (word_heading(shown.entry), *(f"  {line}" for line in details))


def word_heading(entry: WorkspaceEntry) -> str:
    return strip_controls(entry.label if entry.path is None else entry.path)


def word_memory_uses(memories: Sequence[WorkspaceMemory]) -> tuple[str, ...]:
    return tuple(line for each in memories for line in word_workspace_memory(each))


def word_workspace_memory(shown: WorkspaceMemory) -> tuple[str, ...]:
    roles = shown.use.roles
    details = word_memory_table(roles) if roles else (NO_TURNS,)
    return (word_heading(shown.entry), *(f"  {line}" for line in details))


def word_memory_table(roles: Sequence[RoleMemoryUse]) -> tuple[str, ...]:
    rows = (MEMORY_HEADINGS, *(word_role_cells(role) for role in roles))
    widths = tuple(max(len(row[column]) for row in rows) for column in range(len(MEMORY_HEADINGS)))
    return tuple(word_aligned_row(row, widths) for row in rows)


def word_role_cells(role: RoleMemoryUse) -> tuple[str, ...]:
    held = NO_LIMIT if role.held_mb is None else word_megabytes(role.held_mb)
    return (
        strip_controls(role.role),
        str(role.turns),
        word_megabytes(role.typical_mb),
        word_megabytes(role.highest_mb),
        held,
        str(role.kills),
    )


def word_megabytes(megabytes: int) -> str:
    return f"{megabytes} MB"


def word_aligned_row(row: Sequence[str], widths: Sequence[int]) -> str:
    first = row[0].ljust(widths[0])
    rest = (cell.rjust(width) for cell, width in zip(row[1:], widths[1:], strict=True))
    return COLUMN_GAP.join((first, *rest))


def word_habitat(habitat: HabitatChanged, zone: tzinfo | None) -> tuple[str, ...]:
    optional = (
        ("digest", None if habitat.digest is None else shorten_digest(habitat.digest)),
        ("proven", None if habitat.proven_at is None else word_time(habitat.proven_at, zone)),
    )
    failure = word_failure(habitat.failure, FAILURE_LINES)
    return (
        f"state: {habitat.state}",
        f"source: {habitat.source}",
        f"dockerfile: {word_dockerfile(habitat)}",
        *(f"{name}: {value}" for name, value in optional if value is not None),
        *(("failure:", *failure) if failure else ()),
        *word_awaiting_lines(habitat.awaiting),
    )


def word_awaiting_lines(awaiting: HabitatAwaiting | None) -> tuple[str, ...]:
    return () if awaiting is None else (word_awaiting_line(awaiting), CONFIRM_HINT)


def word_awaiting_line(awaiting: HabitatAwaiting) -> str:
    return f"awaiting confirmation: {word_awaiting(awaiting)}"


def word_awaiting(awaiting: HabitatAwaiting) -> str:
    hosts = ", ".join(awaiting.allowed_hosts) or "none"
    steps = ", ".join(word_step(step) for step in awaiting.verify) or "none"
    return strip_controls(f"new hosts {hosts}; verify steps {steps}")


def word_step(step: HabitatStep) -> str:
    return f"{step.name} ({' '.join(step.command)})"


def word_confirming(awaiting: HabitatAwaiting) -> tuple[str, ...]:
    notes = tuple(f"  {strip_controls(line)}" for line in awaiting.notes.splitlines())
    dockerfile = word_dockerfile_of(awaiting.dockerfile_path, awaiting.target)
    return (
        f"Confirming the waiting habitat change to {dockerfile}:",
        f"  {word_awaiting(awaiting)}",
        *(("notes:", *notes) if notes else ()),
    )


def make_confirmation(workspace_id: str, awaiting: HabitatAwaiting | None) -> ConfirmHabitat:
    if awaiting is None:
        return ConfirmHabitat(workspace_id=workspace_id)
    return ConfirmHabitat(
        workspace_id=workspace_id,
        verify=awaiting.verify or None,
        allowed_hosts=awaiting.allowed_hosts or None,
    )


def pick_confirmation(event: Event) -> Confirmed | Failed | None:
    return pick_answer(event, CONFIRM_ID, lambda _: Confirmed())


def word_dockerfile(habitat: HabitatChanged) -> str:
    if habitat.dockerfile_path is None:
        return "none"
    return word_dockerfile_of(habitat.dockerfile_path, habitat.target)


def word_dockerfile_of(dockerfile_path: str, target: str | None) -> str:
    stage = "last stage" if target is None else f"target {target}"
    return strip_controls(f"{dockerfile_path}, {stage}")


def word_time(time: datetime, zone: tzinfo | None) -> str:
    return time.astimezone(zone).strftime("%Y-%m-%d %H:%M")


def exit_code(outcome: BuildOutcome) -> ExitCode:
    return ExitCode.PROVEN if isinstance(outcome, Proven) else ExitCode.FAILED
