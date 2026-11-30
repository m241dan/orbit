"""The list of workspaces a control plane serves, to pick one from, add one or remove one."""

import posixpath
from collections import Counter
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Literal

from rich.text import Text

from orbit.protocol import (
    CODER,
    PLANNER,
    REVIEWER,
    Activity,
    AddWorkspace,
    AgentRef,
    RemoveWorkspace,
    SessionStateChanged,
    WorkspaceCloning,
    WorkspaceEntry,
    looks_like_url,
    with_state,
)
from orbit.protocol.batches import BatchFileError, BatchSummary, RepoState, word_problems
from orbit.tui.view.common import (
    ListHints,
    active_session,
    coder_place,
    coder_wait_note,
    find_wait,
)
from orbit.wording import counted, strip_controls

WORKSPACES_TITLE = "Workspaces"
SEPARATOR = " · "
BATCH_PREFIX = "Batch "
ADD_PATH: Literal["add_path"] = "add_path"
ADD_PATH_LABEL = "Add a path or URL…"
START_BATCH: Literal["start_batch"] = "start_batch"
START_BATCH_LABEL = "Start a batch from a file…"
PATH_PLACEHOLDER = "Absolute path on the server's host, or a repository's URL to clone"
BATCH_FILE_PLACEHOLDER = "Path of a batch file on this machine"
READ_ONLY_NOTE = "read-only"
REMOVE_MESSAGE = "Its sessions can be kept, for when it's added again, or deleted with it."
KEEP_CHOICE = "Keep its sessions"
PURGE_CHOICE = "Delete its sessions too"
CANCEL_CHOICE = "Cancel"
CANCEL_INDEX = 2
LIST_HINT = "j/k move · enter open · x remove · esc close"
STARTUP_HINT = "j/k move · enter open · x remove · esc quit"
PATH_HINT = "enter add · esc back"
BATCH_FILE_HINT = "enter start · esc back"
WORKSPACES_HINTS = ListHints(closing=LIST_HINT, quitting=STARTUP_HINT)
ROLE_ORDER = (CODER, REVIEWER, PLANNER)
"""The order the agents summary counts the built-in roles in, before any others."""

_COUNTED: tuple[tuple[str, tuple[RepoState, ...]], ...] = (
    ("running", ("running", "cloning")),
    ("waiting", ("waiting",)),
    ("stuck", ("stuck",)),
    ("failed", ("failed",)),
)
"""What a batch's row counts besides those done, each with the states it counts, in order."""

WorkspaceRow = (
    WorkspaceEntry
    | AddWorkspace
    | WorkspaceCloning
    | BatchSummary
    | Literal["start_batch"]
    | Literal["add_path"]
)
"""A row of the picker: a workspace served, adding the repository the frontend runs in, a clone
under way, a batch, starting a batch from a file, or adding a path or URL typed in."""


def workspace_rows(
    workspaces: Sequence[WorkspaceEntry],
    repository: str | None,
    cloning: Sequence[WorkspaceCloning] = (),
    batches: Sequence[BatchSummary] = (),
) -> tuple[WorkspaceRow, ...]:
    """The rows the picker lists: adding the ``repository`` the frontend runs in first, if
    there's one and none of ``workspaces`` is at it, then ``workspaces`` but those ``batches``
    hold, then the clones ``cloning``, then ``batches``, then starting a batch from a file, then
    adding a path or URL."""
    served = workspace_at(workspaces, repository) is not None
    first = [] if repository is None or served else [AddWorkspace(path=repository)]
    held = find_batched_workspaces(batches, workspaces)
    plain = [entry for entry in workspaces if entry.id not in held]
    return (*first, *plain, *cloning, *batches, START_BATCH, ADD_PATH)


def find_batched_workspaces(
    batches: Sequence[BatchSummary], workspaces: Sequence[WorkspaceEntry]
) -> frozenset[str]:
    """The ids of the workspaces among ``workspaces`` that ``batches`` hold: each repository's,
    once served, and each hub's, the workspace at its path."""
    repos = (progress.workspace_id for batch in batches for progress in batch.repos)
    hubs = (_find_hub_workspace(batch, workspaces) for batch in batches)
    return frozenset(workspace for workspace in (*repos, *hubs) if workspace is not None)


def _find_hub_workspace(batch: BatchSummary, workspaces: Sequence[WorkspaceEntry]) -> str | None:
    """The id of the workspace among ``workspaces`` at ``batch``'s hub, if it has one served."""
    hub = batch.spec.hub
    entry = None if hub is None else added_workspace(workspaces, hub)
    return None if entry is None else entry.id


def find_batch(batches: Sequence[BatchSummary], name: str) -> BatchSummary | None:
    """The batch among ``batches`` named ``name``, if there is one."""
    return next((batch for batch in batches if batch.name == name), None)


def word_batch(batch: BatchSummary) -> Text:
    """The row saying ``batch``, as plain text: its name, its state, how many of its
    repositories are done, then how many are running, waiting, stuck and failed, each only if
    any are, such as ``Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck``."""
    states = Counter(progress.state for progress in batch.repos)
    counts = ((label, sum(states[state] for state in counted)) for label, counted in _COUNTED)
    parts = (
        BATCH_PREFIX + strip_controls(batch.name),
        batch.state,
        f"{states['done']}/{len(batch.repos)} done",
        *(f"{count} {label}" for label, count in counts if count),
    )
    return Text(SEPARATOR.join(parts))


def word_file_error(error: BatchFileError) -> str:
    """Why a batch file was refused, as ``error`` says, as ``orbit batch check`` words it: a line
    per problem, its severity first, without control characters."""
    return word_problems(
        problem.model_copy(update={"message": strip_controls(problem.message)})
        for problem in error.problems
    )


def add_command(text: str) -> AddWorkspace:
    """Adding what the user typed, ``text``: by its ``url`` if it's a repository's URL, as the
    server takes one (:func:`looks_like_url`), else by its ``path``."""
    if looks_like_url(text):
        return AddWorkspace(url=text)
    return AddWorkspace(path=text)


def workspace_at(
    workspaces: Sequence[WorkspaceEntry], repository: str | None
) -> WorkspaceEntry | None:
    """The workspace among ``workspaces`` at the ``repository`` the frontend runs in; none
    without a repository, even for a workspace without a path."""
    if repository is None:
        return None
    return next((entry for entry in workspaces if entry.path == repository), None)


def preselected(rows: Sequence[WorkspaceRow], repository: str | None) -> int:
    """The index of the row of the workspace at the ``repository`` the frontend runs in among
    ``rows``, else the first's."""
    entries = [row for row in rows if isinstance(row, WorkspaceEntry)]
    entry = workspace_at(entries, repository)
    return 0 if entry is None else rows.index(entry)


def row_key(row: WorkspaceRow) -> str | None:
    """What tells ``row`` apart from the picker's other rows, as its workspace's sessions
    change; None for the trailing row adding a path or URL, which the highlight isn't kept
    on when the row it was on goes."""
    if isinstance(row, AddWorkspace):
        return f"add {row.path}"
    if isinstance(row, WorkspaceCloning):
        return f"cloning {row.url}"
    if isinstance(row, BatchSummary):
        return f"batch {row.name}"
    if row == START_BATCH:
        return "start batch"
    return row.id if isinstance(row, WorkspaceEntry) else None


def row_label(row: WorkspaceRow, agents: Sequence[AgentRef] = ()) -> str | Text:
    """What the picker shows for ``row``, with the ``agents`` running in its workspace."""
    if isinstance(row, AddWorkspace):
        return f"Add {row.path}"
    if isinstance(row, WorkspaceEntry):
        return workspace_label(row, agents)
    if isinstance(row, WorkspaceCloning):
        return clone_label(row)
    if isinstance(row, BatchSummary):
        return word_batch(row)
    return START_BATCH_LABEL if row == START_BATCH else ADD_PATH_LABEL


def workspace_label(entry: WorkspaceEntry, agents: Sequence[AgentRef] = ()) -> str:
    """A workspace's row: its label, its path, its active session's name and state, the agents
    among ``agents`` running in it by role, where its active session waits for a coder, and
    ``read-only`` while another orbit owns it: ``orbit · /src/orbit · today, running · 2 coders
    · waiting: 2nd``."""
    details = [entry.label] if entry.path is None else [entry.label, entry.path]
    details.extend(activity_notes(entry, agents))
    if entry.read_only:
        details.append(READ_ONLY_NOTE)
    return " · ".join(details)


def activity_notes(entry: WorkspaceEntry, agents: Sequence[AgentRef]) -> list[str]:
    """What's going on in ``entry``'s workspace: its active session's name and state, the
    agents among ``agents`` running in it by role, and where its active session waits for a
    coder, each only while there's one."""
    active = active_session(entry.sessions)
    state = None if active is None else f"{active.name}, {active.state}"
    running = agents_summary(roles_in(agents, entry.id))
    wait = None if active is None else wait_note(active.activity)
    return [note for note in (state, running, wait) if note]


def roles_in(agents: Sequence[AgentRef], workspace: str) -> list[str]:
    """The roles of the ``agents`` running in the workspace ``workspace``, one per agent."""
    return [agent.role for agent in agents if agent.workspace == workspace]


def agents_summary(roles: Sequence[str]) -> str:
    """How many agents run in each of ``roles``, one per agent: the built-in roles in
    :data:`ROLE_ORDER`, then others as first named: ``2 coders · 1 reviewer``; empty for
    none."""
    order = {role: index for index, role in enumerate(ROLE_ORDER)}
    named = sorted(dict.fromkeys(roles), key=lambda role: order.get(role, len(order)))
    return " · ".join(counted(roles.count(role), role.replace("-", " ")) for role in named)


def wait_note(activity: Sequence[Activity]) -> str | None:
    """Where a session running ``activity`` waits in line for a coder, or for a check run's
    slot: ``waiting: 2nd``, ``waiting: next`` at 1, and just ``waiting`` without a position;
    ``waiting: memory`` while a run waits for free memory; none while it doesn't wait."""
    wait = find_wait(activity)
    if wait is None:
        return None
    if wait.kind == "waiting_for_memory":
        return coder_wait_note("memory")
    place = coder_place(wait.position)
    return "waiting" if place is None else coder_wait_note(place)


def clone_label(cloning: WorkspaceCloning) -> str:
    """A clone's row: the name the server gives it, else its URL, and how far through its phase
    git is, or the phase while git doesn't say: ``Cloning proj… 42%``."""
    progress = cloning.phase if cloning.percent is None else f"{cloning.percent}%"
    return f"Cloning {cloning.name or cloning.url}… {progress}"


def with_clone(
    cloning: Sequence[WorkspaceCloning], progress: WorkspaceCloning
) -> tuple[WorkspaceCloning, ...]:
    """The clones ``cloning``, with ``progress`` in place of the last of its URL's, or after
    them for a clone new since; without its URL's once ``progress`` says it's served, as the
    workspace listed takes its place."""
    if progress.workspace is not None:
        return without_clone(cloning, progress.url)
    if all(clone.url != progress.url for clone in cloning):
        return (*cloning, progress)
    return tuple(progress if clone.url == progress.url else clone for clone in cloning)


def without_clone(cloning: Sequence[WorkspaceCloning], url: str) -> tuple[WorkspaceCloning, ...]:
    """The clones ``cloning`` but that of ``url``."""
    return tuple(clone for clone in cloning if clone.url != url)


def remove_title(entry: WorkspaceEntry) -> str:
    """What removing ``entry``'s workspace asks."""
    return f"Stop serving {entry.label}"


def remove_choices(entry: WorkspaceEntry) -> tuple[str, str, str]:
    """What removing ``entry``'s workspace offers: keeping its sessions, deleting them, naming
    its directory if it's a clone orbit made, as that goes too, or cancelling."""
    purge = PURGE_CHOICE
    if entry.managed:
        purge = f"{PURGE_CHOICE}, and its clone directory {entry.path}"
    return KEEP_CHOICE, purge, CANCEL_CHOICE


def removal(entry: WorkspaceEntry, index: int) -> RemoveWorkspace | None:
    """Removing ``entry``'s workspace as the choice at ``index`` of :func:`remove_choices`
    says: keeping its sessions, deleting them too, or nothing on cancelling."""
    if index == CANCEL_INDEX:
        return None
    return RemoveWorkspace(workspace=entry.id, purge=index == 1)


def added_workspace(workspaces: Sequence[WorkspaceEntry], path: str) -> WorkspaceEntry | None:
    """The workspace among ``workspaces`` that adding ``path`` added: the deepest whose path is
    ``path`` or contains it, as a server takes a path inside a repository for its top level;
    none if it isn't listed yet. A workspace new since then elsewhere, as another frontend
    adds, isn't it. ``..`` and ``.`` in ``path`` are collapsed as the server resolves them, but
    symlinks can't be resolved here."""
    path = posixpath.normpath(path)
    deepest = max(workspaces, key=lambda entry: _depth_in(entry.path, path), default=None)
    if deepest is not None and _depth_in(deepest.path, path):
        return deepest
    return None


def _depth_in(workspace: str | None, path: str) -> int:
    """How many components the ``workspace`` path has if it's ``path`` or contains it,
    compared component by component, so ``/src/repoA/`` and ``/src/repoA/sub`` are in
    ``/src/repoA`` but ``/src/repoAB`` isn't; else 0."""
    if workspace is None:
        return 0
    parts = PurePosixPath(workspace).parts
    return len(parts) if PurePosixPath(path).parts[: len(parts)] == parts else 0


def with_states(
    workspaces: Sequence[WorkspaceEntry], changed: SessionStateChanged
) -> tuple[WorkspaceEntry, ...]:
    """``workspaces``, their sessions as ``changed`` says."""
    return tuple(
        entry.model_copy(
            update={"sessions": tuple(with_state(summary, changed) for summary in entry.sessions)}
        )
        for entry in workspaces
    )
