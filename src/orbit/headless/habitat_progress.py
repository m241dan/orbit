"""The rules for what ``orbit habitat`` makes of the control plane's events: the workspaces it
shows the habitats of, the session it views each through, the lines it says of each habitat,
and, following a build it asked for, the line it says of each line of progress and change of
state, and when the build has ended, proven or broken, or failed as its workspace stopped
being served; all without the control characters the server's text may hold."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, tzinfo
from enum import IntEnum

from orbit.headless.batch_progress import Failed, pick_refusal
from orbit.protocol import (
    Catalog,
    Event,
    HabitatChanged,
    HabitatProgress,
    Snapshot,
    WorkspaceEntry,
)
from orbit.wording import strip_controls

HELLO_ID = "habitat-hello"
ATTACH_ID = "habitat-attach"
BUILD_ID = "habitat-build"
"""The ids ``orbit habitat`` sends its ``Hello``, each ``Attach`` and its ``BuildHabitat``
with."""

NOT_SERVED = "No workspace {name} is served by the orbit serve running here."
"""What ``orbit habitat`` says when the workspace it's asked about isn't served."""

NO_HABITAT = "no habitat"
"""What ``orbit habitat status`` says of a workspace whose snapshot carries no habitat, as when
habitats are off."""

NO_LONGER_SERVED = (
    "The workspace {workspace_id} is no longer served, so its habitat's build was stopped."
)
"""What ``orbit habitat build`` says when the workspace it follows the build of leaves the
catalog, as when it's closed or removed."""

DETACHED = "Detached; the habitat's build carries on."
"""The line ``orbit habitat build`` says when Ctrl+C stops it following the build."""

FAILURE_LINES = 10
"""How many of a failure's last lines ``orbit habitat status`` says."""

DIGEST_LENGTH = 12
"""How many characters of a digest, past its algorithm, ``orbit habitat`` says."""


class ExitCode(IntEnum):
    """How ``orbit habitat build`` exits: once the habitat is proven, once it's broken or the
    build couldn't be asked for or followed, and when Ctrl+C stops it following."""

    PROVEN = 0
    FAILED = 1
    INTERRUPTED = 130


@dataclass(frozen=True)
class Proven:
    """The habitat followed was proven."""


@dataclass(frozen=True)
class Broken:
    """The habitat followed broke."""


type BuildOutcome = Proven | Broken | Failed
"""How following a habitat's build ended: proven, broken, or failed as its message says."""


@dataclass(frozen=True)
class Followed:
    """What ``orbit habitat build`` makes of an event: the ``lines`` it says, and how the build
    ended, its ``outcome``, none while it runs on."""

    lines: tuple[str, ...] = ()
    outcome: BuildOutcome | None = None


@dataclass(frozen=True)
class WorkspaceHabitat:
    """The workspace ``entry`` lists and its ``habitat``, none when it has none."""

    entry: WorkspaceEntry
    habitat: HabitatChanged | None


def pick_catalog(event: Event) -> Catalog | Failed | None:
    """The catalog ``event`` is, or why ``event`` refused the greeting."""
    if isinstance(event, Catalog):
        return event
    return pick_refusal(event, HELLO_ID)


def pick_snapshot(event: Event) -> Snapshot | Failed | None:
    """The snapshot ``event`` is, or why ``event`` refused the ``Attach``."""
    if isinstance(event, Snapshot):
        return event
    return pick_refusal(event, ATTACH_ID)


def find_named_workspaces(
    workspaces: Sequence[WorkspaceEntry], name: str | None
) -> tuple[WorkspaceEntry, ...] | Failed:
    """The workspaces among ``workspaces`` whose id or path is ``name``, or all of them for
    none; or why there's none of that ``name``."""
    if name is None:
        return tuple(workspaces)
    named = tuple(entry for entry in workspaces if name in (entry.id, entry.path))
    return named or Failed(NOT_SERVED.format(name=strip_controls(name)))


def find_viewed_session(entry: WorkspaceEntry) -> str | None:
    """The id of the session of the workspace ``entry`` that ``orbit habitat`` views it through:
    its open one, or else the first it lists; none if it lists none."""
    active = next((summary for summary in entry.sessions if summary.active), None)
    first = active or next(iter(entry.sessions), None)
    return None if first is None else first.id


def follow_build(event: Event, workspace_id: str) -> Followed:
    """What ``orbit habitat build``, following the build of the workspace ``workspace_id``'s
    habitat, makes of ``event``: a line for each line of its progress and each change of its
    state, ended once it's proven or broken, or failed by the refusal of the build or by a
    catalog that no longer lists the workspace."""
    match event:
        case HabitatProgress() | HabitatChanged():
            return _follow_habitat(event, workspace_id)
        case Catalog():
            return _follow_catalog(event, workspace_id)
        case _:
            refusal = pick_refusal(event, BUILD_ID)
            return Followed(outcome=refusal)


def _follow_habitat(event: HabitatProgress | HabitatChanged, workspace_id: str) -> Followed:
    """What following the build of the workspace ``workspace_id``'s habitat makes of
    ``event``, a habitat's progress or change: nothing for another workspace's."""
    if event.workspace_id != workspace_id:
        return Followed()
    if isinstance(event, HabitatProgress):
        return Followed((word_progress(event),))
    return word_change(event)


def _follow_catalog(catalog: Catalog, workspace_id: str) -> Followed:
    """What following the build of the workspace ``workspace_id``'s habitat makes of
    ``catalog``: failed once it no longer lists the workspace."""
    if any(entry.id == workspace_id for entry in catalog.workspaces):
        return Followed()
    return Followed(outcome=Failed(word_no_longer_served(workspace_id)))


def word_no_longer_served(workspace_id: str) -> str:
    """Why following the build of the workspace ``workspace_id``'s habitat failed once the
    workspace left the catalog."""
    return NO_LONGER_SERVED.format(workspace_id=strip_controls(workspace_id))


def word_progress(progress: HabitatProgress) -> str:
    """The line saying ``progress``, its phase first: ``build: STEP 1/4: FROM debian``."""
    return f"{progress.phase}: {strip_controls(progress.line)}"


def word_change(habitat: HabitatChanged) -> Followed:
    """The lines saying ``habitat`` moved to its state, ending the build once it's proven, or
    once it's broken, saying its failure."""
    if habitat.state == "proven":
        return Followed((word_state_line(habitat),), Proven())
    if habitat.state == "broken":
        return Followed((word_state_line(habitat), *word_failure(habitat.failure)), Broken())
    return Followed((word_state_line(habitat),))


def word_state_line(habitat: HabitatChanged) -> str:
    """The line saying ``habitat``'s state: ``Habitat proven: 0123456789ab.``, its digest
    shortened when it has one."""
    digest = "" if habitat.digest is None else f": {shorten_digest(habitat.digest)}"
    return f"Habitat {habitat.state}{digest}."


def word_failure(failure: str | None, last: int | None = None) -> tuple[str, ...]:
    """The lines of ``failure``, indented, the ``last`` of them only if given; none without
    one."""
    lines = [] if failure is None else failure.splitlines()
    kept = lines if last is None else lines[-last:]
    return tuple(f"  {strip_controls(line)}" for line in kept)


def shorten_digest(digest: str) -> str:
    """``digest`` without its algorithm, cut to :data:`DIGEST_LENGTH` characters:
    ``sha256:0123456789abcdef`` is ``0123456789ab``."""
    return strip_controls(digest.rpartition(":")[2][:DIGEST_LENGTH])


def word_habitats(habitats: Sequence[WorkspaceHabitat], zone: tzinfo | None) -> tuple[str, ...]:
    """The lines saying each of ``habitats``, with times in ``zone`` (the local one for none)."""
    return tuple(line for each in habitats for line in word_workspace_habitat(each, zone))


def word_workspace_habitat(shown: WorkspaceHabitat, zone: tzinfo | None) -> tuple[str, ...]:
    """The lines saying the workspace of ``shown``, by its path, else its label, then its
    habitat, with times in ``zone``, or that it has none."""
    entry = shown.entry
    heading = strip_controls(entry.label if entry.path is None else entry.path)
    habitat = shown.habitat
    details = (NO_HABITAT,) if habitat is None else word_habitat(habitat, zone)
    return (heading, *(f"  {line}" for line in details))


def word_habitat(habitat: HabitatChanged, zone: tzinfo | None) -> tuple[str, ...]:
    """The lines saying ``habitat``: its state, where its Dockerfile came from, the Dockerfile
    and its target, its digest, when it was proven and why it last failed, each only once it
    has one, with times in ``zone``."""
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
    )


def word_dockerfile(habitat: HabitatChanged) -> str:
    """``habitat``'s Dockerfile and build stage: ``Containerfile, target dev``, the last stage
    when it names none, or ``none`` without one."""
    if habitat.dockerfile_path is None:
        return "none"
    target = "last stage" if habitat.target is None else f"target {habitat.target}"
    return strip_controls(f"{habitat.dockerfile_path}, {target}")


def word_time(time: datetime, zone: tzinfo | None) -> str:
    """``time`` in ``zone``: ``2026-12-13 12:00``."""
    return time.astimezone(zone).strftime("%Y-%m-%d %H:%M")


def exit_code(outcome: BuildOutcome) -> ExitCode:
    """How ``orbit habitat build`` exits once following the build ended as ``outcome``."""
    return ExitCode.PROVEN if isinstance(outcome, Proven) else ExitCode.FAILED
