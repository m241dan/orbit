import posixpath
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from string import Formatter
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field, ValidationError

from orbit.protocol.clones import looks_like_url
from orbit.protocol.models import SessionSummary, WireTolerant, describe_validation_error
from orbit.wording import strip_controls, word_os_error

if TYPE_CHECKING:
    from orbit.protocol.events import WorkspaceEntry

DEFAULT_PARALLEL = 4
SEPARATOR = " · "
HANDOFF_PLACEHOLDERS = frozenset({"repo", "path", "summary"})
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")

Severity = Literal["error", "warning"]

EntryKind = Literal["clone_url", "other_scheme", "path"]

BatchFileErrorKind = Literal["unreadable", "not_toml", "invalid"]

ExpandUser = Callable[[str], str]

ReadText = Callable[[str], str]
"""Reads the text of the file at an absolute path. Raises ``OSError`` when it can't be read and
``UnicodeDecodeError`` when it isn't text."""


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
    severity: Severity
    concerns: str | None = None
    message: str


RepoState = Literal["queued", "waiting", "cloning", "running", "stuck", "done", "failed"]

BatchState = Literal["running", "stopped", "finished"]


_COUNTED: tuple[tuple[str, tuple[RepoState, ...]], ...] = (
    ("running", ("running", "cloning")),
    ("waiting", ("waiting",)),
    ("stuck", ("stuck",)),
    ("failed", ("failed",)),
)

_REASONED: frozenset[RepoState] = frozenset({"stuck", "failed", "waiting"})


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
    kind: BatchFileErrorKind
    problems: tuple[BatchProblem, ...]


def name_batch_session(name: str) -> str:
    return f"batch: {name}"


def find_batch_session(
    workspaces: Sequence[WorkspaceEntry], progress: RepoProgress, batch: str
) -> SessionSummary | None:
    from orbit.protocol.events import find_session_named, find_workspace

    workspace = find_workspace(workspaces, progress.workspace_id)
    if workspace is None:
        return None
    return find_session_named(workspace, name_batch_session(batch))


def parse_repository_entries(repos_text: str) -> tuple[str, ...]:
    lines = (line.strip() for line in repos_text.splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def classify_entry(entry: str) -> EntryKind:
    if looks_like_url(entry):
        return "clone_url"
    return "other_scheme" if _SCHEME.match(entry) else "path"


def anchor_path(path: str, base: str, expand_user: ExpandUser) -> str:
    joined = posixpath.join(base, expand_user(path))
    return "/" + "/".join(part for part in joined.split("/") if part not in ("", "."))


def anchor_spec_paths(
    spec: BatchSpec, batch_dir: str, list_dir: str, expand_user: ExpandUser
) -> BatchSpec:
    hub = None if spec.hub is None else anchor_path(spec.hub, batch_dir, expand_user)
    repos = tuple(
        anchor_path(entry, list_dir, expand_user) if classify_entry(entry) == "path" else entry
        for entry in spec.repos
    )
    return spec.model_copy(update={"repos": repos, "hub": hub})


def read_batch(
    path: str, base: str, read_text: ReadText, expand_user: ExpandUser
) -> BatchSpec | BatchFileError:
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
    try:
        return read_text(file)
    except OSError as exc:
        return refuse_unreadable(what, file, word_os_error(exc)).model_copy(update={"kind": kind})
    except UnicodeDecodeError:
        return refuse_unreadable(what, file, "it isn't UTF-8").model_copy(update={"kind": kind})


def refuse_unreadable(what: str, file: str, reason: str) -> BatchFileError:
    return _make_invalid(_make_error(f"Can't read the {what} {file}: {reason}"))


def word_problem(problem: BatchProblem) -> str:
    return f"{problem.severity}: {problem.message}"


def word_problems(problems: Iterable[BatchProblem]) -> str:
    return "\n".join(word_problem(problem) for problem in problems)


def find_batch(batches: Sequence[BatchSummary], name: str) -> BatchSummary | None:
    return next((batch for batch in batches if batch.name == name), None)


def put_batch(kept: Sequence[BatchSummary], batch: BatchSummary) -> tuple[BatchSummary, ...]:
    if not any(other.name == batch.name for other in kept):
        return (*kept, batch)
    return tuple(batch if other.name == batch.name else other for other in kept)


def drop_batch(kept: Sequence[BatchSummary], name: str) -> tuple[BatchSummary, ...]:
    return tuple(batch for batch in kept if batch.name != name)


def word_batch_parts(batch: BatchSummary) -> tuple[str, ...]:
    states = Counter(progress.state for progress in batch.repos)
    counts = ((label, sum(states[state] for state in counted)) for label, counted in _COUNTED)
    return (
        batch.state,
        f"{states['done']}/{len(batch.repos)} done",
        *(f"{count} {label}" for label, count in counts if count),
    )


def word_repo_parts(progress: RepoProgress, stages: Sequence[StageSpec]) -> tuple[str, ...]:
    phase = (f"phase {progress.phase}",) if progress.phase else ()
    return (word_stage(progress.stage, stages), word_repo_state(progress), *phase)


def word_stage(stage: int, stages: Sequence[StageSpec]) -> str:
    shown = min(stage, len(stages) - 1)
    title = strip_controls(stages[shown].title) if stages else ""
    return f"stage {shown + 1}/{len(stages)} {title}".rstrip()


def word_repo_state(progress: RepoProgress) -> str:
    if progress.state in _REASONED and progress.reason:
        return f"{progress.state}: {strip_controls(progress.reason)}"
    return progress.state


def parse_repos_path(text: str) -> str | BatchFileError:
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
    data = _parse_toml(text)
    if isinstance(data, BatchFileError):
        return data
    try:
        spec = BatchSpec.model_validate({**data, "repos": parse_repository_entries(repos_text)})
    except ValidationError as exc:
        return _make_invalid(
            *(
                _make_error(describe_validation_error(error["loc"], error["msg"]))
                for error in exc.errors()
            )
        )
    problems = find_spec_problems(spec)
    return _make_invalid(*problems) if problems else spec


def find_spec_problems(spec: BatchSpec) -> tuple[BatchProblem, ...]:
    return (
        *_find_shape_problems(spec),
        *(problem for stage in spec.stages for problem in _find_stage_problems(stage, spec.hub)),
        *_find_entry_problems(spec),
    )


def _find_shape_problems(spec: BatchSpec) -> tuple[BatchProblem, ...]:
    empty_list = _make_error("The repository list is empty; add a path or URL per line.")
    no_stages = _make_error("The batch has no stages; add at least one [[stages]] table.")
    return (*([empty_list] if not spec.repos else []), *([no_stages] if not spec.stages else []))


def _find_stage_problems(stage: StageSpec, hub: str | None) -> tuple[BatchProblem, ...]:
    no_done = _make_error(
        f"Stage {stage.title} has no done; say when its goal is met.", concerns=stage.title
    )
    return (
        *([no_done] if not stage.done.strip() else []),
        *(_find_handoff_problems(stage, hub) if stage.handoff is not None else ()),
    )


def _find_handoff_problems(stage: StageSpec, hub: str | None) -> tuple[BatchProblem, ...]:
    no_hub = _make_error(
        f"Stage {stage.title} has a handoff, but the batch has no hub to hand it to.",
        concerns=stage.title,
    )
    return (*([no_hub] if hub is None else []), *_find_placeholder_problems(stage))


def _find_placeholder_problems(stage: StageSpec) -> tuple[BatchProblem, ...]:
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
    return tuple(field for _, field, _, _ in Formatter().parse(text) if field)


def _describe_unknown_placeholder(stage: StageSpec, field: str) -> BatchProblem:
    return _make_error(
        f"Stage {stage.title}'s handoff uses {{{field}}}; it may use {{repo}}, {{path}} and"
        " {summary}.",
        concerns=stage.title,
    )


def _find_entry_problems(spec: BatchSpec) -> tuple[BatchProblem, ...]:
    in_list = tuple(
        _make_error(f"The hub {entry} is in the repository list.", concerns=entry)
        for entry in spec.repos
        if _is_hub(entry, spec.hub)
    )
    return (*in_list, *(_describe_bad_url(entry) for entry in spec.repos if _is_bad_url(entry)))


def _is_hub(entry: str, hub: str | None) -> bool:
    entry_path = _normalise_absolute(entry)
    return entry_path is not None and hub is not None and entry_path == _normalise_absolute(hub)


def _is_bad_url(entry: str) -> bool:
    return classify_entry(entry) == "other_scheme"


def _describe_bad_url(entry: str) -> BatchProblem:
    return _make_error(
        f"{entry} isn't a URL orbit can clone; use https://, ssh://, file:// or user@host:path.",
        concerns=entry,
    )


def _normalise_absolute(path: str) -> str | None:
    return posixpath.normpath(path) if posixpath.isabs(path) else None


def _parse_toml(text: str) -> dict[str, Any] | BatchFileError:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return BatchFileError(
            kind="not_toml", problems=(_make_error(f"The batch file isn't TOML: {exc}"),)
        )


def _make_invalid(*problems: BatchProblem) -> BatchFileError:
    return BatchFileError(kind="invalid", problems=problems)


def _make_error(message: str, concerns: str | None = None) -> BatchProblem:
    return BatchProblem(severity="error", concerns=concerns, message=message)
