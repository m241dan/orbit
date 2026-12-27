import asyncio
import errno
import os
import shutil
import stat
from collections.abc import Collection, Mapping
from pathlib import Path

from orbit.agent.application.ports import SpecCopyFailed, TreeFailed
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.domain.proofs import HiddenVariant
from orbit.agent.domain.spec_folder import (
    SpecExclusion,
    TrackedFile,
    build_spec_exclude,
    select_folder_files,
    strip_spec_folder,
)
from orbit.agent.external.checkout_tree import drop_ignores_in, ignore_in
from orbit.agent.external.whole_files import create_whole, create_whole_bytes, write_whole
from orbit.protocol.privacy import EXECUTABLE_FILE, PRIVATE_DIRECTORY, READABLE_FILE
from orbit.wording import word_os_error


class SpecCopyFiles:
    """Writes Orbit's copies of a spec folder, and seats the folders in checkouts they're mounted
    over."""

    async def write(self, directory: str, spec: SpecMount) -> None:
        await asyncio.to_thread(_write, Path(directory), spec)

    async def seat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        await asyncio.to_thread(_seat, Path(checkout), folder, exclusion)

    async def unseat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        await asyncio.to_thread(_unseat, Path(checkout), folder, exclusion)

    async def clear(self, checkout: str, excludes: Collection[str]) -> None:
        await asyncio.to_thread(_drop_ignores, Path(checkout), excludes)

    async def put(self, checkout: str, folder: str, files: Mapping[str, str | None]) -> None:
        await asyncio.to_thread(_put, Path(checkout), folder, files)

    async def write_variant(self, directory: str, source: str, variant: HiddenVariant) -> None:
        await asyncio.to_thread(_write_variant, Path(directory), Path(source), variant)

    async def write_hidden(self, directory: str, files: Mapping[str, str]) -> None:
        await asyncio.to_thread(_write_hidden, Path(directory), files)


def _write_hidden(directory: Path, files: Mapping[str, str]) -> None:
    try:
        for path, text in files.items():
            write_whole(_make_parent(directory, path), text, READABLE_FILE)
    except OSError as error:
        message = f"Couldn't write the hidden files in {directory}: {word_os_error(error)}"
        raise SpecCopyFailed(message) from error


def _write_variant(directory: Path, source: Path, variant: HiddenVariant) -> None:
    try:
        if _is_real_directory(source):
            shutil.copytree(source, directory, symlinks=True, dirs_exist_ok=True)
        for path in variant.replaced:
            _make_parent(directory, strip_spec_folder(variant.folder, path)).unlink(missing_ok=True)
        for path, text in select_folder_files(variant.folder, variant.files).items():
            write_whole(_make_parent(directory, path), text, READABLE_FILE)
    except OSError as error:
        message = (
            f"Couldn't write the copy of {variant.folder} for {variant.finding}'s hidden variant:"
            f" {word_os_error(error)}"
        )
        raise SpecCopyFailed(message) from error


def _is_real_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except FileNotFoundError:
        return False


def _write(directory: Path, spec: SpecMount) -> None:
    try:
        for tracked in spec.base:
            _write_tracked(directory, strip_spec_folder(spec.folder, tracked.path), tracked)
        for path, text in select_folder_files(spec.folder, spec.files).items():
            if text is not None:
                create_whole(_make_parent(directory, path), text)
    except OSError as error:
        message = f"Couldn't write the copy of {spec.folder} in {directory}: {word_os_error(error)}"
        raise SpecCopyFailed(message) from error


def _put(checkout: Path, folder: str, files: Mapping[str, str | None]) -> None:
    _drop_ignore(checkout, folder)
    directory = checkout / folder
    try:
        if directory.is_symlink():
            raise OSError(errno.ELOOP, f"{folder!r} is a symlink")
        for path, text in select_folder_files(folder, files).items():
            _put_file(_make_parent(directory, path), text)
    except OSError as error:
        message = f"Couldn't write Orbit's copy into {directory}: {word_os_error(error)}"
        raise SpecCopyFailed(message) from error


def _put_file(target: Path, text: str | None) -> None:
    if text is None:
        target.unlink(missing_ok=True)
        return
    write_whole(target, text, READABLE_FILE)


def _write_tracked(directory: Path, path: str, tracked: TrackedFile) -> None:
    target = _make_parent(directory, path)
    if tracked.kind == "symlink":
        target.symlink_to(os.fsdecode(tracked.data))
        return
    mode = EXECUTABLE_FILE if tracked.kind == "executable" else READABLE_FILE
    create_whole_bytes(target, tracked.data, mode)


def _make_parent(directory: Path, path: str) -> Path:
    target = Path(os.path.normpath(directory / path))
    if not target.is_relative_to(directory) or target == directory:
        raise OSError(errno.EXDEV, f"{path!r} would leave the copy's directory")
    linked = next(
        (parent for parent in _find_parents(directory, target) if parent.is_symlink()), None
    )
    if linked is not None:
        raise OSError(errno.ELOOP, f"{path!r} would pass through the symlink {linked.name!r}")
    target.parent.mkdir(mode=PRIVATE_DIRECTORY, parents=True, exist_ok=True)
    return target


def _find_parents(directory: Path, target: Path) -> list[Path]:
    return [parent for parent in target.parents if parent.is_relative_to(directory)][:-1]


def _seat(checkout: Path, folder: str, exclusion: SpecExclusion) -> None:
    target = checkout / folder
    try:
        target.mkdir(exist_ok=True)
        if not stat.S_ISDIR(target.lstat().st_mode):
            raise OSError(errno.ENOTDIR, "it isn't a directory")
    except OSError as error:
        message = f"Couldn't make {target} for the spec folder: {word_os_error(error)}"
        raise SpecCopyFailed(message) from error
    if exclusion == "excluded":
        _ignore(checkout, folder)


def _ignore(checkout: Path, folder: str) -> None:
    try:
        ignore_in(checkout, [build_spec_exclude(folder)])
    except TreeFailed as error:
        raise SpecCopyFailed(str(error)) from error


def _unseat(checkout: Path, folder: str, exclusion: SpecExclusion) -> None:
    if exclusion == "excluded":
        _drop_ignore(checkout, folder)


def _drop_ignore(checkout: Path, folder: str) -> None:
    _drop_ignores(checkout, [build_spec_exclude(folder)])


def _drop_ignores(checkout: Path, excludes: Collection[str]) -> None:
    try:
        drop_ignores_in(checkout, excludes)
    except TreeFailed as error:
        raise SpecCopyFailed(str(error)) from error
