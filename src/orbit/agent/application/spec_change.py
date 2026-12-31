from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import CoderTree, TreeFiles
from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.proofs import (
    OfferedCommand,
    ProofsUnread,
    StoredProof,
    find_marker_path,
    find_spec_folder,
    list_spec_candidates,
)
from orbit.agent.domain.spec_folder import (
    SpecChange,
    SpecExclusion,
    SpecMarker,
    TrackedFile,
    build_spec_folder_copy,
    choose_spec_exclusion,
    find_marker_folders,
    find_spec_changes,
    find_tracked_marker,
    refuse_spec_change,
)


async def find_copy_start(tree: CoderTree, work_start: str | None) -> str:
    """The commit Orbit's copy for a task starts from: ``work_start``, the commit its running work
    starts on, held work beneath it included, or else the base's tip."""
    return work_start or await tree.base_commit()


@dataclass(frozen=True)
class SpecFolderAt:
    """The spec ``folder`` at a commit, and the paths ``listed`` under its candidates there."""

    folder: str
    listed: tuple[str, ...]


async def read_spec_folder(tree: TreeFiles, configured: str | None, commit: str) -> SpecFolderAt:
    """The spec folder at ``commit``, ``configured`` or else the default git holds there. Raises
    :class:`TreeFailed` when git can't list it."""
    listed = tuple(await tree.list_tracked_under(commit, list_spec_candidates(configured)))
    return SpecFolderAt(find_spec_folder(listed, configured), listed)


async def read_folder_marker(tree: TreeFiles, folder: str, commit: str) -> SpecMarker:
    """The marker of the spec ``folder`` at ``commit``, with its text only when git holds it as a
    file whose bytes are UTF-8, as Orbit's copy reads it. Raises :class:`TreeFailed` when git
    can't read it."""
    marker = find_marker_path(folder)
    tracked = await tree.read_tracked(commit, [marker])
    return SpecMarker(marker, find_tracked_marker(folder, tracked))


async def read_commit_marker(tree: TreeFiles, configured: str | None, commit: str) -> SpecMarker:
    """The marker, as :func:`read_folder_marker` reads it, of the spec folder ``configured`` or
    else the default git holds at ``commit``. Raises :class:`TreeFailed` when git can't list or
    read it."""
    at = await read_spec_folder(tree, configured, commit)
    return await read_folder_marker(tree, at.folder, commit)


async def read_marker_texts(tree: TreeFiles, folders: Sequence[str], commit: str) -> dict[str, str]:
    """The text of the marker of each of ``folders`` that :func:`read_folder_marker` reads at
    ``commit``, by its path. Raises :class:`TreeFailed` when git can't read them."""
    markers = [await read_folder_marker(tree, folder, commit) for folder in folders]
    return {marker.path: marker.text for marker in markers if marker.text is not None}


@dataclass(frozen=True)
class CarriedSpec:
    """What Orbit's copy of the spec folder carries: the task's ``proofs``, the commands the
    session's offer, ``session``, and the ``agreed`` changes of its appeals."""

    proofs: Sequence[StoredProof]
    session: Sequence[OfferedCommand]
    agreed: Mapping[str, str | None]


@dataclass(frozen=True)
class BaseSpecCopy:
    """Orbit's copy's ``files`` of the spec ``folder`` at a commit, with whether git is to ignore
    the folder, ``exclusion``, the commit's files of it, ``base``, when it tracks any, the paths
    listed under the folder's candidates there, ``listed``, and the command known to run each
    subfolder, ``commands``."""

    folder: str
    files: dict[str, str | None]
    exclusion: SpecExclusion
    base: tuple[TrackedFile, ...]
    listed: tuple[str, ...]
    commands: dict[str, tuple[str, ...]]


async def read_base_spec_copy(
    tree: CoderTree, configured: str | None, commit: str, carried: CarriedSpec
) -> BaseSpecCopy:
    """Orbit's copy of the spec folder at ``commit`` carrying ``carried``, over the commit's
    marker when git holds it as a file. Raises :class:`TreeFailed` when git can't list or read
    the folder."""
    at = await read_spec_folder(tree, configured, commit)
    exclusion = choose_spec_exclusion(at.listed, at.folder)
    base = tuple(await tree.read_tracked_under(commit, at.folder)) if exclusion == "tracked" else ()
    marker = find_tracked_marker(at.folder, base)
    copy = build_spec_folder_copy(
        at.folder, marker, carried.proofs, carried.session, carried.agreed
    )
    return BaseSpecCopy(at.folder, copy.files, exclusion, base, at.listed, copy.commands)


type SpecWork = str | Mapping[str, str | None]
"""The work a spec change is read of: the tree or commit it's at, or the texts of the paths it
changed, ``None`` for one it deleted."""


@dataclass(frozen=True)
class ComparedWork:
    """The ``base`` tree a spec change is read from, and the ``work`` it's compared with."""

    base: str
    work: SpecWork


async def read_spec_change(
    tree: TreeFiles,
    configured: str | None,
    listed_at: str,
    compared: ComparedWork,
    changed: Sequence[str],
) -> SpecChange:
    """The :class:`SpecChange` of work that ``changed`` those paths, with the spec folder
    ``configured``: the folder's candidates listed at the ``listed_at`` tree, and the changed paths
    under them and the config read at the base and the work ``compared``, each only when changed,
    a marker at the base as :func:`read_folder_marker` reads it. Raises :class:`TreeFailed` when
    git can't list or read them."""
    under = find_spec_changes(changed, configured)
    configs = await _read_configs(tree, compared) if CONFIG_PATH in changed else (None, None)
    files = ChangedFiles(tuple(changed), *configs)
    if not under:
        return SpecChange(files)
    folder = await read_spec_folder(tree, configured, listed_at)
    texts = await _read_work(tree, compared.work, under)
    return SpecChange(
        files, folder.listed, texts, await _read_base(tree, configured, compared.base, under)
    )


ReadSession = Callable[[], Awaitable[Sequence[OfferedCommand] | ProofsUnread]]
"""The session's proofs, or why they can't be read, in the caller's own words."""


async def judge_spec_change(
    change: SpecChange,
    configured: str | None,
    proofs: Sequence[StoredProof],
    read_session: ReadSession,
    agreed: Mapping[str, str | None],
) -> str | None:
    """Why work that made ``change`` is refused, as :func:`refuse_spec_change` judges it, reading
    the session's proofs through ``read_session`` only when the change has spec work and
    ``proofs`` are carried; when they can't be read, the reason ``read_session`` gives."""
    session = await read_session() if proofs and change.work else ()
    if isinstance(session, ProofsUnread):
        return session.reason
    return refuse_spec_change(change, configured, proofs, session, agreed)


async def _read_base(
    tree: TreeFiles, configured: str | None, base: str, under: Sequence[str]
) -> dict[str, str]:
    folders = find_marker_folders(under, configured)
    markers = {find_marker_path(folder) for folder in folders}
    others = await tree.read_blobs(base, [path for path in under if path not in markers])
    return {**others, **await read_marker_texts(tree, folders, base)}


async def _read_configs(tree: TreeFiles, compared: ComparedWork) -> tuple[str | None, str | None]:
    before = await tree.read_blobs(compared.base, [CONFIG_PATH])
    after = await _read_work(tree, compared.work, [CONFIG_PATH])
    return before.get(CONFIG_PATH), after[CONFIG_PATH]


async def _read_work(
    tree: TreeFiles, work: SpecWork, paths: Sequence[str]
) -> dict[str, str | None]:
    found = await tree.read_blobs(work, paths) if isinstance(work, str) else work
    return {path: found.get(path) for path in paths}
