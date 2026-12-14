"""The files messages to the planner carry, stored in the workspace's uploads directory, which
the repository's git exclude file keeps out of git."""

import asyncio
import os
import shutil
import stat
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from orbit.agent.application.ports import StoredUpload, Upload, UploadFailed
from orbit.agent.domain.uploads import UPLOADS_DIR, UPLOADS_EXCLUDE, name_pdf_text, name_upload
from orbit.agent.external.git_excludes import ExcludeFailed, add_excludes
from orbit.agent.external.repository import find_git_common_dir
from orbit.agent.external.whole_files import create_whole_bytes

EXCLUDE_COMMENT = "# Files sent to orbit's planner:"
"""The line above the uploads line orbit adds to the repository's git exclude file."""

Write = Callable[[Path, bytes], None]
"""Creates a file whole, only if there's none there yet, raising ``FileExistsError`` if there
is one and ``OSError`` when it can't."""


class FileUploads:
    """Stores uploads in the uploads directory of the workspace at ``root``, creating each file
    with ``write``, so that concurrent stores never overwrite each other's files, and has the
    repository the workspace is in, if any, ignore that directory through its git exclude
    file."""

    def __init__(self, root: str, write: Write = create_whole_bytes) -> None:
        self._root = root
        self._write = write

    async def store(self, uploads: Sequence[Upload], day: date) -> tuple[StoredUpload, ...]:
        common = await find_git_common_dir(self._root)
        exclude = None if common is None else Path(common) / "info" / "exclude"
        return await asyncio.to_thread(self._store, uploads, day, exclude)

    async def remove(self, stored: Sequence[StoredUpload]) -> None:
        await asyncio.to_thread(self._remove, stored)

    def _remove(self, stored: Sequence[StoredUpload]) -> None:
        """Remove ``stored`` as :meth:`remove` does, refusing to remove anything through a
        symlinked ``.orbit`` or uploads directory."""
        directory = Path(self._root) / UPLOADS_DIR
        names = [name for each in stored for name in (each.name, each.text) if name is not None]
        try:
            _check_confined(Path(self._root))
            for name in names:
                (directory / name).unlink(missing_ok=True)
        except OSError as error:
            raise UploadFailed(
                f"Couldn't remove the attachments in {directory}: {error}"
            ) from error

    def _store(
        self, uploads: Sequence[Upload], day: date, exclude: Path | None
    ) -> tuple[StoredUpload, ...]:
        """Store ``uploads`` as :meth:`store` does, the uploads line added to ``exclude`` first,
        if there's a repository, refusing to write through a symlinked ``.orbit`` or uploads
        directory."""
        directory = Path(self._root) / UPLOADS_DIR
        try:
            _check_confined(Path(self._root))
            if exclude is not None:
                add_excludes(exclude, EXCLUDE_COMMENT, [UPLOADS_EXCLUDE])
            directory.mkdir(parents=True, exist_ok=True)
            taken = set(os.listdir(directory))
        except (OSError, ExcludeFailed) as error:
            raise UploadFailed(f"Couldn't store the attachments in {directory}: {error}") from error
        written: list[Path] = []
        try:
            return tuple(self._store_one(directory, each, day, taken, written) for each in uploads)
        except OSError as error:
            for path in written:
                path.unlink(missing_ok=True)
            raise UploadFailed(f"Couldn't store the attachments in {directory}: {error}") from error

    def _store_one(
        self, directory: Path, upload: Upload, day: date, taken: set[str], written: list[Path]
    ) -> StoredUpload:
        """Store ``upload`` in ``directory`` under a name not in ``taken``, nor already there,
        and its text beside it, if any, adding the names to ``taken`` and the paths created to
        ``written``."""
        name = name_upload(upload.name, day, taken)
        files = _name_files(name, upload)
        taken.update(each for each, _ in files)
        if self._create_all([(directory / each, data) for each, data in files], written):
            return StoredUpload(name, None if upload.text is None else name_pdf_text(name))
        return self._store_one(directory, upload, day, taken, written)

    def _create_all(self, files: Sequence[tuple[Path, bytes]], written: list[Path]) -> bool:
        """Whether each of ``files`` was created, with its content, adding its path to
        ``written``; when one is already there, those created before it are removed again."""
        for index, (path, data) in enumerate(files):
            try:
                self._write(path, data)
            except FileExistsError:
                for created, _ in files[:index]:
                    written.remove(created)
                    created.unlink(missing_ok=True)
                return False
            written.append(path)
        return True


def _name_files(name: str, upload: Upload) -> list[tuple[str, bytes]]:
    """The files ``upload`` is stored as under ``name``, each name with its content: the upload
    itself, and its text beside it, if any."""
    text = [] if upload.text is None else [(name_pdf_text(name), upload.text.encode())]
    return [(name, upload.data), *text]


async def find_uploads(root: str) -> str | None:
    """The path of the uploads directory of the workspace at ``root``, if it's there and
    confined to it, as :func:`is_confined` says; none when it's missing, when it or ``.orbit``
    is a symlink or not a directory, or when one can't be looked at."""
    return await asyncio.to_thread(_find_uploads, Path(root))


def _find_uploads(root: Path) -> str | None:
    """The path :func:`find_uploads` finds for the workspace at ``root``, looked at now."""
    directory = root / UPLOADS_DIR
    try:
        return str(directory) if is_confined(root) and directory.is_dir() else None
    except OSError:
        return None


async def make_uploads(root: str) -> str | None:
    """The path of the uploads directory of the workspace at ``root``, made now if it's missing
    and ``.orbit`` isn't a symlink, as :func:`find_uploads` then finds it; none when it can't be
    made there, or when it's a symlink or not a directory."""
    return await asyncio.to_thread(_make_uploads, Path(root))


def _make_uploads(root: Path) -> str | None:
    """The path :func:`make_uploads` makes for the workspace at ``root``."""
    try:
        if is_confined(root):
            (root / UPLOADS_DIR).mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return _find_uploads(root)


def remove_uploads(root: Path) -> int:
    """How many files the uploads directory of the workspace at ``root`` held, having deleted
    it and all it holds, if it's there, and nothing else of the workspace's ``.orbit``; raises
    ``OSError`` if it can't. When ``.orbit`` or the uploads directory is a symlink, or something
    else that isn't a directory, it deletes nothing, not even the link, and returns 0."""
    directory = root / UPLOADS_DIR
    if not is_confined(root) or not directory.exists():
        return 0
    files = sum(1 for each in directory.rglob("*") if not each.is_dir())
    shutil.rmtree(directory)
    return files


def is_confined(root: Path) -> bool:
    """Whether each directory on the way to the uploads directory of the workspace at
    ``root``, the uploads directory included, is a real directory or not there, so that the
    uploads directory lies inside ``root``; raises ``OSError`` if one can't be looked at."""
    steps = Path(UPLOADS_DIR).parts
    paths = [root.joinpath(*steps[: index + 1]) for index in range(len(steps))]
    return all(_is_directory_or_absent(path) for path in paths) and (
        (root / UPLOADS_DIR).resolve().is_relative_to(root.resolve())
    )


def _check_confined(root: Path) -> None:
    """Raise ``NotADirectoryError`` unless the uploads directory of the workspace at ``root``
    is confined to it, as :func:`is_confined` says."""
    if not is_confined(root):
        raise NotADirectoryError(
            f"{root / UPLOADS_DIR} or the directory above it is a symlink or not a directory"
        )


def _is_directory_or_absent(path: Path) -> bool:
    """Whether ``path`` is a real directory, not a symlink to one, or not there."""
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except FileNotFoundError:
        return True
