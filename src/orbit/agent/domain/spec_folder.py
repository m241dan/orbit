import re
import shlex
import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitat_settings import ConfigNotToml
from orbit.agent.domain.proofs import (
    BUG_REGRESSION_FOLDER,
    CARRIED_STATES,
    LINT_FOLDER,
    SPEC_MARKER,
    OfferedCommand,
    StoredProof,
    find_kind_subfolder,
    find_marker_path,
    find_spec_folder,
    is_spec_path,
    list_offered_commands,
    list_spec_candidates,
)
from orbit.agent.domain.trees import ComparedTrees, Tree
from orbit.agent.domain.verification import FixTarget, VerificationStep, choose_compared_trees
from orbit.wording import join_in_words, noun

TrackedKind = Literal["file", "executable", "symlink"]

SpecExclusion = Literal["excluded", "tracked"]


@dataclass(frozen=True)
class TrackedFile:
    """A file git tracks, by its ``path`` from the project's top level, with its ``kind`` and its
    bytes, ``data``: a symlink's are its target."""

    path: str
    kind: TrackedKind
    data: bytes


REFUSED_FOLDER_NAMES = frozenset({"", ".", "..", ".git"})


def check_spec_folder(folder: str) -> str:
    """Return ``folder``, or raise :class:`ValueError` when it isn't one folder name at the
    project's top level."""
    if "/" in folder or folder in REFUSED_FOLDER_NAMES:
        raise ValueError(f"{folder!r} isn't one folder name, without a slash, other than .git")
    return folder


def collect_carried_files(proofs: Sequence[StoredProof]) -> dict[str, str]:
    return {path: text for stored in proofs for path, text in stored.proof.files.items()}


def select_carried_files[T](folder: str, files: Mapping[str, T]) -> dict[str, T]:
    return {path: text for path, text in files.items() if is_spec_path(path, folder)}


def find_base_files(
    folder: str, base: Sequence[TrackedFile], carried: Collection[str]
) -> tuple[TrackedFile, ...]:
    return tuple(
        tracked
        for tracked in base
        if is_spec_path(tracked.path, folder) and tracked.path not in carried
    )


def strip_spec_folder(folder: str, path: str) -> str:
    return path.removeprefix(f"{folder}/")


def select_folder_files[T](folder: str, files: Mapping[str, T]) -> dict[str, T]:
    return {
        strip_spec_folder(folder, path): text
        for path, text in files.items()
        if is_spec_path(path, folder)
    }


def choose_spec_exclusion(tracked: Collection[str], folder: str) -> SpecExclusion:
    return "tracked" if any(is_spec_path(path, folder) for path in tracked) else "excluded"


def choose_guarded_folder(
    listed: Collection[str], configured: str | None, proof_count: int
) -> str | None:
    folder = find_spec_folder(listed, configured)
    is_tracked = any(is_spec_path(path, folder) for path in listed)
    return folder if is_tracked or proof_count > 0 else None


@dataclass(frozen=True)
class SpecTrees:
    """The tree the spec folder is listed at to decide whether it's guarded, ``base``, and the
    trees its changes are compared between, ``since``, every path changed between them judged."""

    base: str
    since: ComparedTrees


@dataclass(frozen=True)
class SpecFixTrees:
    """A fix's trees: its changes are compared between ``since`` only for the paths also changed
    between ``chain``, so what a rebase brought in isn't taken for the fix's own."""

    base: str
    since: ComparedTrees
    chain: ComparedTrees


@dataclass(frozen=True)
class SpecUnstarted:
    """A fix whose fixed task's start is lost and whose work's base commit is unknown: its spec
    folder is listed at its own start, ``base``, and its changes can't be compared."""

    base: str


type SpecTreesChosen = SpecTrees | SpecFixTrees | SpecUnstarted


def choose_spec_trees(
    fixes: str | None,
    fixing: FixTarget | None,
    comparable: ComparedTrees,
    work_base: str | None,
) -> SpecTreesChosen:
    """The trees a claim's spec folder is decided at and compared between; ``work_base`` is
    ``None`` when there's no coder tree to ask."""
    own_start, now = comparable.before, comparable.after
    if fixes is None:
        return SpecTrees(own_start, comparable)
    start, _ = choose_compared_trees(fixes, fixing, (own_start, now))
    if work_base is None:
        return _choose_unrebased_trees(own_start, start, now)
    if isinstance(start, str):
        return SpecFixTrees(start, ComparedTrees(work_base, now), ComparedTrees(start, now))
    return SpecTrees(own_start, ComparedTrees(work_base, now))


def _choose_unrebased_trees(own_start: str, start: Tree, now: str) -> SpecTreesChosen:
    if isinstance(start, str):
        return SpecTrees(start, ComparedTrees(start, now))
    return SpecUnstarted(own_start)


def find_chain_changes(since_start: Collection[str], since_base: Sequence[str]) -> list[str]:
    return [path for path in since_base if path in since_start]


def build_spec_exclude(folder: str) -> str:
    return f"/{folder}/"


def build_spec_excludes(configured: str | None) -> tuple[str, ...]:
    return tuple(build_spec_exclude(folder) for folder in list_spec_candidates(configured))


SPEC_FOLDER_STEP = VerificationStep("Spec folder", ())

SPEC_SETTING_REFUSAL = (
    "The [spec] setting in .orbit/config.toml is Orbit's; undo your change to it."
)


def word_spec_refusal(path: str) -> str:
    return (
        f"{path} is in the spec folder, which only Orbit changes; undo your change to it. If a"
        " spec test stands in your way, appeal it with appeal_spec."
    )


def find_spec_refusal(
    folder: str,
    work: Mapping[str, str | None],
    base: Mapping[str, str],
    allowed: Mapping[str, str | None],
    at_base: Collection[str],
) -> str | None:
    """Why the ``work``'s changes under ``folder`` are refused, ``None`` in ``work`` marking a
    deleted path and in ``allowed`` a path Orbit's copy deletes, and ``at_base`` naming the paths
    the base's tree has."""
    return next(
        (
            word_spec_refusal(path)
            for path, text in sorted(work.items())
            if is_spec_path(path, folder)
            and (_is_missing(path, text, at_base) or not _is_kept(path, text, base, allowed))
        ),
        None,
    )


def find_spec_changes(changed: Sequence[str], configured: str | None) -> tuple[str, ...]:
    candidates = list_spec_candidates(configured)
    return tuple(
        path for path in changed if any(is_spec_path(path, folder) for folder in candidates)
    )


@dataclass(frozen=True)
class SpecChange:
    """The ``files`` a piece of work changed, and, when it changed a path under a folder the spec
    folder may be, the paths tracked under those folders at the tree the folder is guarded at,
    ``listed``, each such changed path's text in the work, ``work``, ``None`` for one deleted, and
    at the base it's compared with, ``base``, for those the base has."""

    files: ChangedFiles
    listed: tuple[str, ...] = ()
    work: Mapping[str, str | None] = field(default_factory=dict)
    base: Mapping[str, str] = field(default_factory=dict)


def refuse_spec_change(
    change: SpecChange,
    configured: str | None,
    proofs: Sequence[StoredProof],
    session: Sequence[OfferedCommand],
    agreed: Mapping[str, str | None],
) -> str | None:
    """Why work that made ``change`` is refused, for changing the spec folder or else, whether or
    not that folder is guarded, the ``[spec]`` setting; the ``agreed`` changes of the task's
    appeals are Orbit's."""
    copy = (proofs, session, agreed)
    return _refuse_folder_change(change, configured, copy) or _refuse_setting_change(change.files)


def _refuse_folder_change(
    change: SpecChange,
    configured: str | None,
    copy: tuple[Sequence[StoredProof], Sequence[OfferedCommand], Mapping[str, str | None]],
) -> str | None:
    proofs, session, agreed = copy
    folder = choose_guarded_folder(change.listed, configured, len(proofs))
    if folder is None:
        return None
    base = change.base
    allowed = build_spec_copy(folder, base.get(find_marker_path(folder)), proofs, session, agreed)
    return find_spec_refusal(folder, change.work, base, allowed, base.keys())


def _refuse_setting_change(files: ChangedFiles) -> str | None:
    if CONFIG_PATH not in files.changed:
        return None
    return find_spec_setting_refusal(files.config_before, files.config_after)


def _is_missing(path: str, text: str | None, at_base: Collection[str]) -> bool:
    return text is None and path not in at_base


def _is_kept(
    path: str, text: str | None, base: Mapping[str, str], allowed: Mapping[str, str | None]
) -> bool:
    if path in allowed and allowed[path] is None:
        return text is None or _is_same(text, base.get(path))
    return _is_kept_text(text, base.get(path), allowed.get(path))


def _is_kept_text(text: str | None, base: str | None, allowed: str | None) -> bool:
    if text is None:
        return base is None and allowed is None
    return _is_same(text, base) or _is_same(text, allowed)


def _is_same(text: str, other: str | None) -> bool:
    return other is not None and text.strip() == other.strip()


@dataclass(frozen=True)
class SpecTable:
    """The ``[spec]`` table a config that parses holds, its ``value``, or ``None`` without one."""

    value: object


type SpecTableRead = SpecTable | ConfigNotToml


def word_config_syntax_refusal(error: str) -> str:
    return f"{CONFIG_PATH} isn't valid TOML: {error}. Fix its syntax."


def find_spec_setting_refusal(config_before: str | None, config_after: str | None) -> str | None:
    """Why the change from ``config_before`` to ``config_after`` is refused: a config after that
    doesn't parse is refused naming its TOML error, and one whose ``[spec]`` table differs from
    the base's, or that adds one to a base that doesn't parse, with :data:`SPEC_SETTING_REFUSAL`."""
    after = _read_spec_table(config_after)
    if isinstance(after, ConfigNotToml):
        return word_config_syntax_refusal(after.error)
    kept = _is_spec_kept(_read_spec_table(config_before), after.value)
    return None if kept else SPEC_SETTING_REFUSAL


def _is_spec_kept(before: SpecTableRead, after: object) -> bool:
    if isinstance(before, ConfigNotToml):
        return after is None
    return before.value == after


def _read_spec_table(config: str | None) -> SpecTableRead:
    try:
        document = tomllib.loads(config or "")
    except tomllib.TOMLDecodeError as exc:
        return ConfigNotToml(str(exc))
    return SpecTable(document.get("spec"))


SPEC_MARKER_HEADER = (
    "# This folder is Orbit's: it holds the proofs of review findings, and only Orbit changes it."
)

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class SpecCommands:
    """The command that runs every proof in each subfolder of the spec folder, by the subfolder's
    name, as Orbit's marker holds them."""

    commands: Mapping[str, tuple[str, ...]]


NO_SPEC_COMMANDS = SpecCommands({})


def read_spec_commands(text: str) -> SpecCommands | str:
    """The commands Orbit's marker ``text`` holds, a table per subfolder whose ``command`` is a
    non-empty list of strings, and nothing else; or why it can't be read."""
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return f"{SPEC_MARKER} isn't valid TOML: {exc}."
    return _read_tables(document)


def _read_tables(document: Mapping[str, object]) -> SpecCommands | str:
    commands = {name: _read_table_command(table) for name, table in document.items()}
    unread = next((name for name, command in commands.items() if command is None), None)
    if unread is not None:
        return f"[{unread}] in {SPEC_MARKER} must hold only command, a non-empty list of strings."
    return SpecCommands(_drop_unread(commands))


def _drop_unread(
    commands: Mapping[str, tuple[str, ...] | None],
) -> dict[str, tuple[str, ...]]:
    return {name: command for name, command in commands.items() if command is not None}


def _read_table_command(table: object) -> tuple[str, ...] | None:
    if not isinstance(table, dict) or table.keys() != {"command"}:
        return None
    return _read_words(table["command"])


def _read_words(command: object) -> tuple[str, ...] | None:
    if not isinstance(command, list) or not command:
        return None
    words = tuple(word for word in command if isinstance(word, str))
    return words if len(words) == len(command) else None


def write_spec_marker(commands: SpecCommands) -> str:
    return "\n\n".join([SPEC_MARKER_HEADER, _write_tables(commands.commands)]) + "\n"


def _write_tables(commands: Mapping[str, tuple[str, ...]]) -> str:
    return "\n\n".join(_write_table(name, command) for name, command in commands.items())


def _write_table(name: str, command: Sequence[str]) -> str:
    words = ", ".join(_write_string(word) for word in command)
    return f"[{_write_key(name)}]\ncommand = [{words}]"


def _write_key(name: str) -> str:
    return name if _BARE_KEY.fullmatch(name) else _write_string(name)


def _write_string(text: str) -> str:
    return '"' + "".join(_escape(character) for character in text) + '"'


def _escape(character: str) -> str:
    if character in ('"', "\\"):
        return f"\\{character}"
    code = ord(character)
    if character == "\t" or (code >= 0x20 and code != 0x7F):
        return character
    return f"\\u{code:04X}"


def find_spec_commands(
    base_marker: str | None, offered: Sequence[OfferedCommand]
) -> dict[str, tuple[str, ...]]:
    """The command known to run each subfolder: the base's marker's, ``base_marker``, when it
    reads, and else the oldest folder command of the ``offered`` ones, of a proof confirmed or
    landed, that gives one for it."""
    base = _read_base_commands(base_marker)
    found = _find_offered_commands(base, offered)
    return {**base.commands, **found}


def _read_base_commands(base_marker: str | None) -> SpecCommands:
    read = read_base_marker(base_marker)
    return NO_SPEC_COMMANDS if isinstance(read, str) else read


def read_base_marker(base_marker: str | None) -> SpecCommands | str:
    """The commands the base's marker, ``base_marker``, holds, none without one; or why it can't
    be read."""
    return NO_SPEC_COMMANDS if base_marker is None else read_spec_commands(base_marker)


def _find_offered_commands(
    known: SpecCommands, commands: Sequence[OfferedCommand]
) -> dict[str, tuple[str, ...]]:
    offered = _list_offered_commands(commands)
    names = dict.fromkeys(name for name, _ in offered if name not in known.commands)
    return {name: _find_first_command(offered, name) for name in names}


def _list_offered_commands(
    commands: Sequence[OfferedCommand],
) -> list[tuple[str, tuple[str, ...]]]:
    kept = (offered for offered in commands if offered.state in CARRIED_STATES)
    return [
        (find_kind_subfolder(offered.kind), offered.folder_command)
        for offered in kept
        if offered.folder_command is not None
    ]


def _find_first_command(
    offered: Sequence[tuple[str, tuple[str, ...]]], name: str
) -> tuple[str, ...]:
    return next(command for each, command in offered if each == name)


def build_spec_copy(
    folder: str,
    base_marker: str | None,
    proofs: Sequence[StoredProof],
    session: Sequence[OfferedCommand],
    agreed: Mapping[str, str | None],
) -> dict[str, str | None]:
    """Orbit's copy's files of the spec ``folder`` that lie over the base's, by their paths from
    the project's top level, ``None`` for one it deletes: the carried ``proofs``' files, Orbit's
    marker when a proof brings a subfolder the base's marker, ``base_marker``, lacks, the base's
    text with a table added for each holding the command :func:`find_spec_commands` knows for it
    from the ``session``'s proofs and the carried ones, and last the ``agreed`` changes of the
    task's appeals. A base marker that doesn't read is kept as it is."""
    files = select_carried_files(folder, collect_carried_files(proofs))
    marker = _build_marker(base_marker, proofs, session)
    built: dict[str, str | None] = (
        dict(files) if marker is None else {**files, find_marker_path(folder): marker}
    )
    return built | {path: text for path, text in agreed.items() if is_spec_path(path, folder)}


@dataclass(frozen=True)
class SpecFolderCopy:
    """Orbit's copy of the spec folder: its ``files`` over the base's, as :func:`build_spec_copy`
    lays them, and the command known to run each subfolder, ``commands``."""

    files: dict[str, str | None]
    commands: dict[str, tuple[str, ...]]


def select_copy_session_commands(
    proofs: Sequence[StoredProof], session: Sequence[OfferedCommand]
) -> Sequence[OfferedCommand]:
    """The commands the ``session``'s proofs offer that Orbit's copy for a task carrying
    ``proofs`` builds its marker from: none when it carries none."""
    return session if proofs else ()


def build_spec_folder_copy(
    folder: str,
    base_marker: str | None,
    proofs: Sequence[StoredProof],
    session: Sequence[OfferedCommand],
    agreed: Mapping[str, str | None],
) -> SpecFolderCopy:
    """Orbit's copy of the spec ``folder`` for a task carrying ``proofs``: the files
    :func:`build_spec_copy` lays over the base's from the base's marker, ``base_marker``, the
    ``session``'s proofs and the ``agreed`` changes, and the commands :func:`find_spec_commands`
    knows from that marker and the session's proofs and the carried ones, oldest first."""
    return SpecFolderCopy(
        build_spec_copy(folder, base_marker, proofs, session, agreed),
        find_spec_commands(base_marker, _join_proofs(session, proofs)),
    )


def _build_marker(
    base_marker: str | None, proofs: Sequence[StoredProof], session: Sequence[OfferedCommand]
) -> str | None:
    known = read_base_marker(base_marker)
    if isinstance(known, str):
        return None
    commands = find_copy_commands(known, proofs, session)
    added = {name: command for name, command in commands.items() if name not in known.commands}
    if not added:
        return None
    if base_marker is None:
        return write_spec_marker(SpecCommands(added))
    return f"{base_marker.rstrip()}\n\n{_write_tables(added)}\n"


def find_copy_commands(
    known: SpecCommands, proofs: Sequence[StoredProof], session: Sequence[OfferedCommand]
) -> dict[str, tuple[str, ...]]:
    """The commands Orbit's copy's marker holds for a task carrying ``proofs``: the base's
    marker's, ``known``, and for each subfolder a carried proof brings that it lacks, the command
    :func:`find_spec_commands` knows for it from the ``session``'s proofs and the carried ones."""
    offered = _find_offered_commands(known, _join_proofs(session, proofs))
    return {**known.commands, **_find_brought_commands(known, offered, proofs)}


def _join_proofs(
    session: Sequence[OfferedCommand], proofs: Sequence[StoredProof]
) -> list[OfferedCommand]:
    by_id = {offered.id: offered for offered in (*session, *list_offered_commands(proofs))}
    return sorted(by_id.values(), key=lambda offered: offered.id)


def _find_brought_commands(
    known: SpecCommands, offered: Mapping[str, tuple[str, ...]], proofs: Sequence[StoredProof]
) -> dict[str, tuple[str, ...]]:
    brought = dict.fromkeys(find_kind_subfolder(stored.proof.kind) for stored in proofs)
    return {
        name: offered[name] for name in brought if name in offered and name not in known.commands
    }


SPEC_LINT = "Spec lint"
SPEC_TESTS = "Spec tests"
SPEC_STEP_FOLDERS = ((SPEC_LINT, LINT_FOLDER), (SPEC_TESTS, BUG_REGRESSION_FOLDER))


def list_spec_steps(commands: Mapping[str, tuple[str, ...]]) -> tuple[VerificationStep, ...]:
    """A step running each subfolder's command of ``commands``, ``Spec lint`` then ``Spec
    tests``, for those it gives; neither narrows nor picks by paths."""
    return tuple(
        VerificationStep(name, commands[folder])
        for name, folder in SPEC_STEP_FOLDERS
        if folder in commands
    )


def list_task_spec_steps(
    base: SpecCommands | str, proofs: Sequence[StoredProof], session: Sequence[OfferedCommand]
) -> tuple[VerificationStep, ...]:
    """The spec steps of Orbit's copy for a task carrying ``proofs``: those of the commands its
    marker holds, :func:`find_copy_commands` of the base's marker's, ``base``, and the
    ``session``'s proofs; none when the base's marker doesn't read."""
    if isinstance(base, str):
        return ()
    return list_spec_steps(find_copy_commands(base, proofs, session))


def word_marker_unread(marker: str, error: str) -> str:
    return (
        f"{marker} can't be read, so tasks run neither {SPEC_LINT} nor {SPEC_TESTS} until it"
        f" changes: {error}"
    )


@dataclass(frozen=True)
class BaseMarker:
    """The marker at ``path`` of a base commit, with its ``text``, none when it's absent."""

    path: str
    text: str | None


@dataclass(frozen=True)
class MarkerUnread:
    pass


@dataclass(frozen=True)
class MarkerRead:
    """The ``commands`` of the marker at the ``base`` commit, or why it can't be read."""

    base: str
    commands: SpecCommands | str


type MarkerCache = MarkerUnread | MarkerRead

MARKER_UNREAD = MarkerUnread()


@dataclass(frozen=True)
class MarkerState:
    """The last ``read`` of the base's marker, and the unreadable marker last ``noticed``, none
    since one read."""

    read: MarkerCache
    noticed: BaseMarker | None


NO_MARKER_STATE = MarkerState(MARKER_UNREAD, None)


@dataclass(frozen=True)
class MarkerReading:
    """The ``state`` after a read of the marker, the ``commands`` it holds or why it can't be read,
    and the ``notice`` to publish of it, if any."""

    state: MarkerState
    commands: SpecCommands | str
    notice: str | None


def find_cached_commands(state: MarkerState, base: str) -> SpecCommands | str | None:
    """The commands, or why they can't be read, of the marker ``state`` last read, when it read
    it at the ``base`` commit."""
    match state.read:
        case MarkerRead(base=read_base, commands=commands) if read_base == base:
            return commands
        case _:
            return None


def take_marker_read(state: MarkerState, base: str, marker: BaseMarker) -> MarkerReading:
    """The state after reading ``marker`` at the ``base`` commit: a marker that doesn't read is
    noticed when its text differs from the last one noticed, again after one read since."""
    commands = read_base_marker(marker.text)
    read = MarkerRead(base, commands)
    if not isinstance(commands, str):
        return MarkerReading(MarkerState(read, None), commands, None)
    notice = None if marker == state.noticed else word_marker_unread(marker.path, commands)
    return MarkerReading(MarkerState(read, marker), commands, notice)


def find_tracked_marker(folder: str, base: Sequence[TrackedFile]) -> str | None:
    """The text of the marker among ``base``'s files of ``folder``, when it's a file whose bytes
    are UTF-8."""
    marker = find_marker_path(folder)
    found = next((tracked for tracked in base if tracked.path == marker), None)
    if found is None or found.kind == "symlink":
        return None
    try:
        return found.data.decode()
    except UnicodeDecodeError:
        return None


def find_marker_paths(configured: str | None) -> tuple[str, ...]:
    return tuple(find_marker_path(folder) for folder in list_spec_candidates(configured))


def find_marker_folders(paths: Collection[str], configured: str | None) -> tuple[str, ...]:
    """The folders the spec folder ``configured`` may be whose marker is among ``paths``."""
    return tuple(
        folder for folder in list_spec_candidates(configured) if find_marker_path(folder) in paths
    )


type MarkerGrowth = Literal["created", "added"]


@dataclass(frozen=True)
class AddedSpecCommands:
    """The commands a landing added to the marker at ``marker``, ``commands``, and whether it
    created the marker or added them to one it had, ``growth``."""

    marker: str
    growth: MarkerGrowth
    commands: SpecCommands


def find_added_commands(
    candidates: Sequence[str], before: Mapping[str, str], after: Mapping[str, str]
) -> AddedSpecCommands | None:
    """The commands a landing added to the first marker among ``candidates`` that reads
    ``after`` it and holds a command it didn't ``before``, a marker absent or unreadable before
    holding none; none when no marker gained one."""
    found = (
        _find_marker_growth(path, before.get(path), after[path])
        for path in candidates
        if path in after
    )
    return next((added for added in found if added is not None), None)


def _find_marker_growth(marker: str, before: str | None, after: str) -> AddedSpecCommands | None:
    commands = read_spec_commands(after)
    if isinstance(commands, str):
        return None
    known = _read_base_commands(before).commands
    added = {
        name: command for name, command in commands.commands.items() if known.get(name) != command
    }
    if not added:
        return None
    growth: MarkerGrowth = "created" if before is None else "added"
    return AddedSpecCommands(marker, growth, SpecCommands(added))


def word_added_commands(added: AddedSpecCommands) -> str:
    word = word_spec_created if added.growth == "created" else word_spec_added
    return word(added.marker, added.commands)


def word_spec_created(marker: str, commands: SpecCommands) -> str:
    folder = marker.removesuffix(SPEC_MARKER)
    return (
        f"Orbit created {folder} with the first proof of a review finding. Add its commands to"
        f" your CI: {_join_commands(commands)}."
    )


def word_spec_added(marker: str, commands: SpecCommands) -> str:
    folder = marker.removesuffix(SPEC_MARKER)
    names = join_in_words(list(commands.commands))
    owner = noun(len(commands.commands), "its command", "their commands")
    return f"Orbit added {names} to {folder}. Add {owner} to your CI: {_join_commands(commands)}."


def _join_commands(commands: SpecCommands) -> str:
    return "; ".join(shlex.join(command) for command in commands.commands.values())


def word_session_proofs_unread(error: str) -> str:
    return (
        "Orbit couldn't read the session's proofs to write the spec folder's marker, so the task"
        f" didn't land: {error}"
    )


def word_claim_proofs_unread(error: str) -> str:
    return (
        "Orbit couldn't read the session's proofs to check the spec folder against the marker it"
        f" writes, so it couldn't judge the work; claim again: {error}"
    )


def word_spec_copy_proofs_unread(error: str) -> str:
    return (
        "Orbit couldn't read the session's proofs, so its copy of the spec folder shows the"
        f" marker's commands from the task's own proofs alone: {error}"
    )


def word_spec_unwritten(error: str) -> str:
    return (
        f"Orbit couldn't write the task's proofs into the spec folder, so it didn't land: {error}"
    )
