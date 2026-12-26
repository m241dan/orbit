import asyncio
import os
import shutil
import stat
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from orbit.agent.application.ports import StoredUpload, Upload, UploadFailed
from orbit.agent.domain.uploads import UPLOADS_DIR, UPLOADS_EXCLUDE, name_pdf_text, name_upload
from orbit.agent.external.checkout_tree import add_excludes
from orbit.agent.external.confined_files import NotOwnFile
from orbit.agent.external.repository import find_git_common_dir
from orbit.agent.external.whole_files import create_whole_bytes
from orbit.wording import word_error, word_os_error

EXCLUDE_COMMENT = "# Files sent to orbit's planner:"
INFO_EXCLUDE = Path("info") / "exclude"

Write = Callable[[Path, bytes], None]
"""Create a file whole, only if there's none there yet. Raises :class:`FileExistsError` if
there is one and :class:`OSError` when it can't."""


class FileUploads:
    """Stores uploads in the uploads directory of the workspace at ``root``, creating each file
    with ``write`` so that concurrent stores never overwrite each other's files."""

    def __init__(self, root: str, write: Write = create_whole_bytes) -> None:
        self._root = root
        self._write = write

    async def store(self, uploads: Sequence[Upload], day: date) -> tuple[StoredUpload, ...]:
        common = await find_git_common_dir(self._root)
        git_dir = None if common is None else Path(common)
        return await asyncio.to_thread(self._store, uploads, day, git_dir)

    async def remove(self, stored: Sequence[StoredUpload]) -> None:
        await asyncio.to_thread(self._remove, stored)

    def _remove(self, stored: Sequence[StoredUpload]) -> None:
        directory = Path(self._root) / UPLOADS_DIR
        names = [name for each in stored for name in (each.name, each.text) if name is not None]
        try:
            _check_confined(Path(self._root))
            for name in names:
                (directory / name).unlink(missing_ok=True)
        except OSError as error:
            raise UploadFailed(
                f"Couldn't remove the attachments in {directory}: {word_os_error(error)}"
            ) from error

    def _store(
        self, uploads: Sequence[Upload], day: date, git_dir: Path | None
    ) -> tuple[StoredUpload, ...]:
        directory = Path(self._root) / UPLOADS_DIR
        try:
            _check_confined(Path(self._root))
            if git_dir is not None:
                _exclude_uploads(git_dir)
            directory.mkdir(parents=True, exist_ok=True)
            taken = set(os.listdir(directory))
        except (OSError, UnicodeDecodeError) as error:
            raise UploadFailed(_word_unstorable(directory, word_error(error))) from error
        written: list[Path] = []
        try:
            return tuple(self._store_one(directory, each, day, taken, written) for each in uploads)
        except OSError as error:
            for path in written:
                path.unlink(missing_ok=True)
            raise UploadFailed(_word_unstorable(directory, word_os_error(error))) from error

    def _store_one(
        self, directory: Path, upload: Upload, day: date, taken: set[str], written: list[Path]
    ) -> StoredUpload:
        name = name_upload(upload.name, day, taken)
        files = _name_files(name, upload)
        taken.update(each for each, _ in files)
        if self._create_all([(directory / each, data) for each, data in files], written):
            return StoredUpload(name, None if upload.text is None else name_pdf_text(name))
        return self._store_one(directory, upload, day, taken, written)

    def _create_all(self, files: Sequence[tuple[Path, bytes]], written: list[Path]) -> bool:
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
    text = [] if upload.text is None else [(name_pdf_text(name), upload.text.encode())]
    return [(name, upload.data), *text]


def _word_unstorable(directory: Path, reason: str) -> str:
    return f"Couldn't store the attachments in {directory}: {reason}"


def _exclude_uploads(git_dir: Path) -> None:
    try:
        add_excludes(git_dir, INFO_EXCLUDE, EXCLUDE_COMMENT, [UPLOADS_EXCLUDE])
    except NotOwnFile as error:
        raise NotADirectoryError(
            f"{git_dir / INFO_EXCLUDE} or a directory above it "
            "is a symlink or isn't what it should be"
        ) from error


async def make_uploads(root: str) -> str | None:
    """The path of the uploads directory of the workspace at ``root``, made if it's missing;
    none when it can't be made or looked at, or isn't confined, as :func:`is_confined` says."""
    return await asyncio.to_thread(_make_uploads, Path(root))


def _make_uploads(root: Path) -> str | None:
    try:
        if is_confined(root):
            (root / UPLOADS_DIR).mkdir(parents=True, exist_ok=True)
        return _find_uploads(root)
    except OSError:
        return None


def _find_uploads(root: Path) -> str | None:
    directory = root / UPLOADS_DIR
    return str(directory) if is_confined(root) and directory.is_dir() else None


def remove_uploads(root: Path) -> int:
    """How many files the uploads directory of the workspace at ``root`` held, having deleted
    it; 0, deleting nothing, when it isn't confined, as :func:`is_confined` says. Raises
    :class:`OSError` if it can't be deleted."""
    directory = root / UPLOADS_DIR
    if not is_confined(root) or not directory.exists():
        return 0
    files = sum(1 for each in directory.rglob("*") if not each.is_dir())
    shutil.rmtree(directory)
    return files


def is_confined(root: Path) -> bool:
    """Whether the uploads directory of the workspace at ``root`` lies inside it, with no
    symlink on the way. Raises :class:`OSError` if one can't be looked at."""
    steps = Path(UPLOADS_DIR).parts
    paths = [root.joinpath(*steps[: index + 1]) for index in range(len(steps))]
    return all(_is_directory_or_absent(path) for path in paths) and (
        (root / UPLOADS_DIR).resolve().is_relative_to(root.resolve())
    )


def _check_confined(root: Path) -> None:
    if not is_confined(root):
        raise NotADirectoryError(
            f"{root / UPLOADS_DIR} or the directory above it is a symlink or not a directory"
        )


def _is_directory_or_absent(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except FileNotFoundError:
        return True
