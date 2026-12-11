"""The files messages to the planner carry, stored in the workspace's uploads directory, which
the repository's git exclude file keeps out of git."""

import asyncio
import os
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from orbit.agent.application.ports import StoredUpload, Upload, UploadFailed
from orbit.agent.domain.uploads import PDF_TEXT_SUFFIX, UPLOADS_DIR, UPLOADS_EXCLUDE, name_upload
from orbit.agent.external.repository import find_git_common_dir
from orbit.agent.external.whole_files import write_whole, write_whole_bytes

EXCLUDE_COMMENT = "# Files sent to orbit's planner:"
"""The line above the uploads line orbit adds to the repository's git exclude file."""

Write = Callable[[Path, bytes], None]
"""Writes a file whole, raising ``OSError`` when it can't."""


class FileUploads:
    """Stores uploads in the uploads directory of the workspace at ``root``, writing each file
    with ``write``, and has the repository the workspace is in, if any, ignore that directory
    through its git exclude file."""

    def __init__(self, root: str, write: Write = write_whole_bytes) -> None:
        self._root = root
        self._write = write

    async def store(self, uploads: Sequence[Upload], day: date) -> tuple[StoredUpload, ...]:
        common = await find_git_common_dir(self._root)
        exclude = None if common is None else Path(common) / "info" / "exclude"
        return await asyncio.to_thread(self._store, uploads, day, exclude)

    async def remove(self, stored: Sequence[StoredUpload]) -> None:
        await asyncio.to_thread(self._remove, stored)

    def _remove(self, stored: Sequence[StoredUpload]) -> None:
        """Remove ``stored`` as :meth:`remove` does."""
        directory = Path(self._root) / UPLOADS_DIR
        names = [name for each in stored for name in (each.name, each.text) if name is not None]
        try:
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
        if there's a repository."""
        directory = Path(self._root) / UPLOADS_DIR
        try:
            if exclude is not None:
                _exclude_uploads(exclude)
            directory.mkdir(parents=True, exist_ok=True)
            taken = set(os.listdir(directory))
        except (OSError, UnicodeDecodeError) as error:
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
        """Store ``upload`` in ``directory`` under a name not in ``taken``, and its text beside
        it, if any, adding the names to ``taken`` and the paths to ``written``."""
        name = name_upload(upload.name, day, taken)
        taken.add(name)
        self._write_one(directory / name, upload.data, written)
        if upload.text is None:
            return StoredUpload(name)
        text = f"{name}{PDF_TEXT_SUFFIX}"
        taken.add(text)
        self._write_one(directory / text, upload.text.encode(), written)
        return StoredUpload(name, text)

    def _write_one(self, path: Path, data: bytes, written: list[Path]) -> None:
        """Write ``data`` to ``path``, adding it to ``written`` first, so a write that fails
        partway is removed with the rest."""
        written.append(path)
        self._write(path, data)


def _exclude_uploads(exclude: Path) -> None:
    """Add the uploads line to the git exclude file ``exclude``, under orbit's comment, unless
    it's there."""
    exclude.parent.mkdir(exist_ok=True)
    lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    if UPLOADS_EXCLUDE not in lines:
        write_whole(exclude, "\n".join([*lines, EXCLUDE_COMMENT, UPLOADS_EXCLUDE]) + "\n")
