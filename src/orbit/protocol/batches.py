"""A batch: one staged goal run across many repositories, as a batch file says it, and the rules
about the batch alone that the CLI, the server and the frontends all check it by.

A batch file is TOML naming the batch, its repository list (a file of one path or URL per line),
how many repositories run at once, an optional hub, and its ordered stages. The CLI reads both
files and sends their contents, so a server on another host gets the entries themselves."""

import posixpath
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from string import Formatter
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field, ValidationError

from orbit.protocol.clones import looks_like_url
from orbit.protocol.models import SessionSummary, WireTolerant
from orbit.wording import strip_controls

if TYPE_CHECKING:  # Events carry batches, so what events hold is imported where it is used.
    from orbit.protocol.events import WorkspaceEntry

DEFAULT_PARALLEL = 4
SEPARATOR = " · "
HANDOFF_PLACEHOLDERS = frozenset({"repo", "path", "summary"})
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")

Severity = Literal["error", "warning"]
"""The severity of a problem with a batch: an ``error`` refuses it, a ``warning`` doesn't."""

EntryKind = Literal["clone_url", "other_scheme", "path"]
"""The kind of a repository-list entry: a URL orbit can clone (``clone_url``), something else with a
scheme, which orbit refuses (``other_scheme``), or a path."""

BatchFileErrorKind = Literal["unreadable", "not_toml", "invalid"]
"""The reason a batch file was refused: it can't be read, it isn't TOML, or it's TOML that isn't a
valid batch, as when its repository list can't be read."""

ExpandUser = Callable[[str], str]
"""Expands a leading ``~`` in a path to a home directory, which only the side reading the
batch file knows, so it's given to the rules here rather than read by them."""

ReadText = Callable[[str], str]
"""Reads the text of the file at an absolute path, raising ``OSError`` if it can't be read and
``UnicodeDecodeError`` if it isn't text; given by the side reading the batch file."""


class StageSpec(WireTolerant):
    """One stage of a batch: its ``title``, the ``goal`` each repository's planner is given, the
    ``done`` that says when it's met, and the optional ``handoff`` text for the hub, which may
    use ``{repo}``, ``{path}`` and ``{summary}``."""

    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    done: str = ""
    handoff: str | None = None


class BatchSpec(WireTolerant):
    """A batch as its file says it: its ``name``, the entries of its repository list (absolute
    paths on the server's host or URLs), how many repositories run at once (``parallel``), the
    hub's absolute path if any, and its ordered ``stages``."""

    name: str = Field(min_length=1)
    repos: tuple[str, ...] = ()
    parallel: int = Field(default=DEFAULT_PARALLEL, ge=1)
    hub: str | None = None
    stages: tuple[StageSpec, ...] = ()


class BatchProblem(WireTolerant):
    """A problem with a batch: its ``severity``, the stage title or repository entry it
    ``concerns`` (none for the batch as a whole), and its ``message``."""

    severity: Severity
    concerns: str | None = None
    message: str


RepoState = Literal["queued", "waiting", "cloning", "running", "stuck", "done", "failed"]
"""The state of a repository of a batch: waiting in line (``queued``), waiting for another
session there to be idle (``waiting``), being cloned, running a stage, stopped short of a stage's
goal (``stuck``), through its last stage (``done``), or unable to run (``failed``)."""

BatchState = Literal["running", "stopped", "finished"]
"""The state of a batch: running, stopped by the user, or finished, every repository ``done``,
``stuck`` or ``failed``."""


_COUNTED: tuple[tuple[str, tuple[RepoState, ...]], ...] = (
    ("running", ("running", "cloning")),
    ("waiting", ("waiting",)),
    ("stuck", ("stuck",)),
    ("failed", ("failed",)),
)
"""The counts a batch's line gives besides those done, each with the states it counts, in order."""

_REASONED: frozenset[RepoState] = frozenset({"stuck", "failed", "waiting"})
"""The repository states a repository's line gives the reason for."""


class RepoProgress(WireTolerant):
    """The progress of a batch in one repository: its ``repo`` entry, the ``workspace_id`` it's
    served as once it is, the index of the ``stage`` it's at, from 0, its ``state`` and the
    ``reason`` for it, if any, the ``phase`` of the stage's run, and whether the batch's own
    ``AddWorkspace`` served the workspace (``added``), so deleting the batch stops serving it."""

    repo: str
    workspace_id: str | None
    stage: int = Field(ge=0)
    state: RepoState
    reason: str
    phase: int = Field(ge=0)
    added: bool = False


class HandoffCounts(WireTolerant):
    """The counts of a batch's handoffs to its hub: ``queued``, waiting to be added to the hub's
    batch session, and of those added, ``landed`` and ``failed``, which gave up, failed
    verification, failed or didn't land."""

    queued: int = Field(default=0, ge=0)
    landed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)


class BatchSummary(WireTolerant):
    """A batch the server keeps: its ``name``, the ``spec`` it was started with, its ``state``,
    how far it has got in each of its ``repos``, in the order the spec lists them, how its
    ``handoffs`` to its hub stand, the ``handoff_queue`` of those still to be added to the hub's
    batch session, each its prompt, in order, and the ``handoff_tasks``, by id, added there and
    not yet landed or failed."""

    name: str
    spec: BatchSpec
    state: BatchState
    repos: tuple[RepoProgress, ...]
    handoffs: HandoffCounts = HandoffCounts()
    handoff_queue: tuple[str, ...] = ()
    handoff_tasks: tuple[str, ...] = ()


class BatchUpdate(WireTolerant):
    """The changes starting a batch kept already made to it: ``added`` repositories appended,
    ``dropped`` ones dropped, and ``kept`` ones kept though the new list no longer names them,
    as they had started."""

    added: int = Field(ge=0)
    dropped: int = Field(ge=0)
    kept: int = Field(ge=0)


class BatchFileError(WireTolerant):
    """The reason a batch file was refused (``kind``), and the ``problems`` that say so."""

    kind: BatchFileErrorKind
    problems: tuple[BatchProblem, ...]


def name_batch_session(name: str) -> str:
    """The name of the session the batch ``name`` runs in, in each of its repositories."""
    return f"batch: {name}"


def find_batch_session(
    workspaces: Sequence[WorkspaceEntry], progress: RepoProgress, batch: str
) -> SessionSummary | None:
    """The session the batch ``batch`` runs in, in the workspace among ``workspaces`` that serves
    the repository of ``progress``; none until it's served and keeps one."""
    from orbit.protocol.events import find_session_named, find_workspace

    workspace = find_workspace(workspaces, progress.workspace_id)
    if workspace is None:
        return None
    return find_session_named(workspace, name_batch_session(batch))


def parse_repository_entries(repos_text: str) -> tuple[str, ...]:
    """The entries of the repository list ``repos_text``: its lines, stripped, without blank
    lines and lines starting with ``#``."""
    lines = (line.strip() for line in repos_text.splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def classify_entry(entry: str) -> EntryKind:
    """The kind of the repository-list ``entry``: a URL orbit can clone, another entry starting with
    a scheme, or a path."""
    if looks_like_url(entry):
        return "clone_url"
    return "other_scheme" if _SCHEME.match(entry) else "path"


def anchor_path(path: str, base: str, expand_user: ExpandUser) -> str:
    """The path ``path``, with ``~`` expanded by ``expand_user``, made absolute from the absolute
    ``base`` if it's relative, without ``.`` parts or doubled and trailing slashes, as a path
    joined on its host reads; ``..`` parts stay, for the host to resolve."""
    joined = posixpath.join(base, expand_user(path))
    return "/" + "/".join(part for part in joined.split("/") if part not in ("", "."))


def anchor_spec_paths(
    spec: BatchSpec, batch_dir: str, list_dir: str, expand_user: ExpandUser
) -> BatchSpec:
    """The batch ``spec`` with its relative path entries made absolute from the absolute
    ``list_dir``, where its repository list is, and a relative hub from the absolute ``batch_dir``,
    where its batch file is, ``~`` expanded in each by ``expand_user``; URLs, and entries with a
    scheme, stay as they are."""
    hub = None if spec.hub is None else anchor_path(spec.hub, batch_dir, expand_user)
    repos = tuple(
        anchor_path(entry, list_dir, expand_user) if classify_entry(entry) == "path" else entry
        for entry in spec.repos
    )
    return spec.model_copy(update={"repos": repos, "hub": hub})


def read_batch(
    path: str, base: str, read_text: ReadText, expand_user: ExpandUser
) -> BatchSpec | BatchFileError:
    """The batch the batch file at ``path``, anchored at the absolute ``base``, describes, with
    its repository list's entries, each file read by ``read_text``, or why it's refused: the
    batch file can't be read (``unreadable``), isn't TOML, or the list can't be read or the
    batch is invalid. The list is anchored at the batch file's directory, relative entries at
    the list's and a relative hub at the batch file's, ``~`` expanded in each by
    ``expand_user``."""
    file = anchor_path(path, base, expand_user)
    text = _read_file(read_text, file, "batch file", "unreadable")
    if isinstance(text, BatchFileError):
        return text
    repos_path = parse_repos_path(text)
    if isinstance(repos_path, BatchFileError):
        return repos_path
    batch_dir = posixpath.dirname(file)
    list_file = anchor_path(repos_path, batch_dir, expand_user)
    repos_text = _read_file(read_text, list_file, "repository list", "invalid")
    if isinstance(repos_text, BatchFileError):
        return repos_text
    spec = parse_batch_file(text, repos_text)
    if isinstance(spec, BatchFileError):
        return spec
    return anchor_spec_paths(spec, batch_dir, posixpath.dirname(list_file), expand_user)


def _read_file(
    read_text: ReadText, file: str, what: str, kind: BatchFileErrorKind
) -> str | BatchFileError:
    """The text ``read_text`` reads of ``file``, or the error of ``kind`` saying the ``what``
    there can't be read."""
    try:
        return read_text(file)
    except (OSError, UnicodeDecodeError) as exc:
        return refuse_unreadable(what, file, str(exc)).model_copy(update={"kind": kind})


def refuse_unreadable(what: str, file: str, reason: str) -> BatchFileError:
    """The error refusing a batch whose ``what``, such as its ``repository list``, at ``file``
    can't be read, for ``reason``."""
    return _make_invalid(_make_error(f"Can't read the {what} {file}: {reason}"))


def word_problem(problem: BatchProblem) -> str:
    """The line saying ``problem``, its severity first, as ``orbit batch check`` prints it."""
    return f"{problem.severity}: {problem.message}"


def word_problems(problems: Iterable[BatchProblem]) -> str:
    """The lines saying ``problems``, in order, one per problem (:func:`word_problem`)."""
    return "\n".join(word_problem(problem) for problem in problems)


def find_batch(batches: Sequence[BatchSummary], name: str) -> BatchSummary | None:
    """The batch among ``batches`` named ``name``, if there is one."""
    return next((batch for batch in batches if batch.name == name), None)


def put_batch(kept: Sequence[BatchSummary], batch: BatchSummary) -> tuple[BatchSummary, ...]:
    """The batches ``kept`` once ``batch`` is kept too: in place of the batch of its name, where
    that one is, or after them all if there's none, as the store keeps them and every side
    lists them."""
    if not any(other.name == batch.name for other in kept):
        return (*kept, batch)
    return tuple(batch if other.name == batch.name else other for other in kept)


def drop_batch(kept: Sequence[BatchSummary], name: str) -> tuple[BatchSummary, ...]:
    """The batches ``kept`` once the batch ``name`` is deleted, the others in their order."""
    return tuple(batch for batch in kept if batch.name != name)


def word_batch_parts(batch: BatchSummary) -> tuple[str, ...]:
    """The parts of ``batch``'s line after its name, as ``orbit batch status`` and a frontend
    say them: its state, how many of its repositories are done, then how many are running, waiting,
    stuck and failed, each only if any are, such as ``running``, ``37/100 done``,
    ``4 running``, ``2 stuck``."""
    states = Counter(progress.state for progress in batch.repos)
    counts = ((label, sum(states[state] for state in counted)) for label, counted in _COUNTED)
    return (
        batch.state,
        f"{states['done']}/{len(batch.repos)} done",
        *(f"{count} {label}" for label, count in counts if count),
    )


def word_repo_parts(progress: RepoProgress, stages: Sequence[StageSpec]) -> tuple[str, ...]:
    """The parts of a repository's line after its name, as ``orbit batch status`` and a frontend
    say them for a batch with ``stages``, as ``progress`` says: its stage, its state with its
    reason, and its run's phase once it has one, such as ``stage 2/4 Find bugs``, ``running``,
    ``phase 3``."""
    phase = (f"phase {progress.phase}",) if progress.phase else ()
    return (word_stage(progress.stage, stages), word_repo_state(progress), *phase)


def word_stage(stage: int, stages: Sequence[StageSpec]) -> str:
    """The stage at index ``stage`` of ``stages``, counted from 1 with its title, such as
    ``stage 2/4 Find bugs``; the last for an index past them, as a repository done is."""
    shown = min(stage, len(stages) - 1)
    title = strip_controls(stages[shown].title) if stages else ""
    return f"stage {shown + 1}/{len(stages)} {title}".rstrip()


def word_repo_state(progress: RepoProgress) -> str:
    """The state ``progress`` gives, with its reason for one stuck, failed or waiting, such as
    ``stuck: no tests``."""
    if progress.state in _REASONED and progress.reason:
        return f"{progress.state}: {strip_controls(progress.reason)}"
    return progress.state


def parse_repos_path(text: str) -> str | BatchFileError:
    """The repository list's path the batch file ``text`` names in ``repos``, or why it can't
    be read from it."""
    data = _parse_toml(text)
    if isinstance(data, BatchFileError):
        return data
    repos = data.get("repos")
    if isinstance(repos, str) and repos:
        return repos
    return _make_invalid(
        _make_error("repos must name the repository list file, such as repos.txt.")
    )


def parse_batch_file(text: str, repos_text: str) -> BatchSpec | BatchFileError:
    """The batch the batch file ``text`` describes, with the entries of the repository list
    ``repos_text``, or why it's refused: it isn't TOML, isn't a valid batch, or breaks one of
    :func:`find_spec_problems`' rules."""
    data = _parse_toml(text)
    if isinstance(data, BatchFileError):
        return data
    try:
        spec = BatchSpec.model_validate({**data, "repos": parse_repository_entries(repos_text)})
    except ValidationError as exc:
        return _make_invalid(
            *(_make_error(_describe_validation_error(error)) for error in exc.errors())
        )
    problems = find_spec_problems(spec)
    return _make_invalid(*problems) if problems else spec


def find_spec_problems(spec: BatchSpec) -> tuple[BatchProblem, ...]:
    """The problems with ``spec`` by itself, every one an error: no repositories or stages, a
    stage without ``done``, a ``handoff`` without a hub or with an unknown placeholder, the hub
    in the repository list, or an entry that looks like a URL but isn't one orbit can clone."""
    return (
        *_find_shape_problems(spec),
        *(problem for stage in spec.stages for problem in _find_stage_problems(stage, spec.hub)),
        *_find_entry_problems(spec),
    )


def _find_shape_problems(spec: BatchSpec) -> tuple[BatchProblem, ...]:
    """The errors for a ``spec`` with no repositories or no stages."""
    empty_list = _make_error("The repository list is empty; add a path or URL per line.")
    no_stages = _make_error("The batch has no stages; add at least one [[stages]] table.")
    return (*([empty_list] if not spec.repos else []), *([no_stages] if not spec.stages else []))


def _find_stage_problems(stage: StageSpec, hub: str | None) -> tuple[BatchProblem, ...]:
    """The errors for ``stage`` in a batch whose hub is ``hub``."""
    no_done = _make_error(
        f"Stage {stage.title} has no done; say when its goal is met.", concerns=stage.title
    )
    return (
        *([no_done] if not stage.done.strip() else []),
        *(_find_handoff_problems(stage, hub) if stage.handoff is not None else ()),
    )


def _find_handoff_problems(stage: StageSpec, hub: str | None) -> tuple[BatchProblem, ...]:
    """The errors for ``stage``'s handoff, in a batch whose hub is ``hub``."""
    no_hub = _make_error(
        f"Stage {stage.title} has a handoff, but the batch has no hub to hand it to.",
        concerns=stage.title,
    )
    return (*([no_hub] if hub is None else []), *_find_placeholder_problems(stage))


def _find_placeholder_problems(stage: StageSpec) -> tuple[BatchProblem, ...]:
    """The errors for placeholders in ``stage``'s handoff other than ``{repo}``, ``{path}`` and
    ``{summary}``, or for braces that don't pair."""
    try:
        fields = _list_placeholders(stage.handoff or "")
    except ValueError:
        unpaired = (
            f"Stage {stage.title}'s handoff has a brace that doesn't pair; write {{{{ or }}}}"
            " for a brace itself."
        )
        return (_make_error(unpaired, concerns=stage.title),)
    unknown = dict.fromkeys(field for field in fields if field not in HANDOFF_PLACEHOLDERS)
    return tuple(_describe_unknown_placeholder(stage, field) for field in unknown)


def _list_placeholders(text: str) -> tuple[str, ...]:
    """The names of the ``{…}`` placeholders in ``text``, in order. Raises :class:`ValueError`
    for a brace that doesn't pair."""
    return tuple(field for _, field, _, _ in Formatter().parse(text) if field)


def _describe_unknown_placeholder(stage: StageSpec, field: str) -> BatchProblem:
    """The error for ``stage``'s handoff using the unknown placeholder ``field``."""
    return _make_error(
        f"Stage {stage.title}'s handoff uses {{{field}}}; it may use {{repo}}, {{path}} and"
        " {summary}.",
        concerns=stage.title,
    )


def _find_entry_problems(spec: BatchSpec) -> tuple[BatchProblem, ...]:
    """The errors for the hub in ``spec``'s repository list, and for entries that look like
    URLs orbit can't clone.

    Only absolute paths are compared: a relative hub is anchored at the batch file and a
    relative entry at the repository list, so ``check_batch`` compares them once resolved."""
    in_list = tuple(
        _make_error(f"The hub {entry} is in the repository list.", concerns=entry)
        for entry in spec.repos
        if _is_hub(entry, spec.hub)
    )
    return (*in_list, *(_describe_bad_url(entry) for entry in spec.repos if _is_bad_url(entry)))


def _is_hub(entry: str, hub: str | None) -> bool:
    """Whether ``entry`` and ``hub`` are the same absolute path."""
    entry_path = _normalise_absolute(entry)
    return entry_path is not None and hub is not None and entry_path == _normalise_absolute(hub)


def _is_bad_url(entry: str) -> bool:
    """Whether ``entry`` has a scheme but isn't a URL orbit can clone."""
    return classify_entry(entry) == "other_scheme"


def _describe_bad_url(entry: str) -> BatchProblem:
    """The error for ``entry``, which looks like a URL orbit can't clone."""
    return _make_error(
        f"{entry} isn't a URL orbit can clone; use https://, ssh://, file:// or user@host:path.",
        concerns=entry,
    )


def _normalise_absolute(path: str) -> str | None:
    """The path ``path`` without ``.`` and ``..`` parts or doubled and trailing slashes if it's
    absolute, else none."""
    return posixpath.normpath(path) if posixpath.isabs(path) else None


def _parse_toml(text: str) -> dict[str, Any] | BatchFileError:
    """The table the TOML ``text`` holds, or the error saying it isn't TOML."""
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return BatchFileError(
            kind="not_toml", problems=(_make_error(f"The batch file isn't TOML: {exc}"),)
        )


def _describe_validation_error(error: Any) -> str:
    """The problem pydantic's validation ``error`` gives: where it is, and its message."""
    where = ".".join(str(part) for part in error["loc"])
    return f"{where}: {error['msg']}" if where else str(error["msg"])


def _make_invalid(*problems: BatchProblem) -> BatchFileError:
    """The error refusing a batch file that's TOML for ``problems``."""
    return BatchFileError(kind="invalid", problems=problems)


def _make_error(message: str, concerns: str | None = None) -> BatchProblem:
    """An error saying ``message``, about the stage or entry ``concerns`` if any."""
    return BatchProblem(severity="error", concerns=concerns, message=message)
