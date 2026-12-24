import asyncio
import os
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from orbit.agent.application.ports import ParkedFile, ReadFailed, StoreFailed
from orbit.protocol import EventEnvelope, ProtocolError, decode_event, encode
from orbit.wording import word_os_error

FALLBACK = "fallback"
SUFFIX = ".jsonl"
SEPARATOR = "-"


def _append(path: Path, lines: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        size = os.fstat(descriptor).st_size
        data = lines.encode("utf-8")
        if size and os.pread(descriptor, 1, size - 1) != b"\n":
            data = b"\n" + data
        try:
            _write_all(descriptor, data)
        except OSError:
            with suppress(OSError):
                os.ftruncate(descriptor, size)
            raise
    finally:
        os.close(descriptor)


def _write_all(descriptor: int, data: bytes) -> None:
    while data:
        data = data[os.write(descriptor, data) :]


def _read(path: Path) -> list[EventEnvelope]:
    """The envelopes in the file at ``path``, skipping unknown types and any line torn by a
    failed write, which is any but the last whole line. Raises :class:`ReadFailed` when it can't
    be read or that last whole line isn't an envelope."""
    try:
        *lines, last = path.read_bytes().split(b"\n")
    except OSError as error:
        raise ReadFailed(word_os_error(error)) from error
    return [envelope for envelope in _decode_lines(lines, last) if envelope is not None]


def _decode_lines(lines: list[bytes], last: bytes) -> list[EventEnvelope | None]:
    *earlier, whole = [line for line in lines if line.strip()] or [b""]
    return [*map(_decode_torn, earlier), _decode(whole) if whole else None, _decode_torn(last)]


def _decode(line: bytes) -> EventEnvelope | None:
    try:
        return decode_event(line.decode("utf-8"))
    except (UnicodeDecodeError, ProtocolError) as error:
        raise ReadFailed(str(error)) from error


def _decode_torn(line: bytes) -> EventEnvelope | None:
    with suppress(ReadFailed):
        return _decode(line)
    return None


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        raise StoreFailed(word_os_error(error)) from error


def _repository_file(path: Path, prefix: str) -> ParkedFile | None:
    if path.stem.startswith(prefix):
        return ParkedFile(str(path), path.stem.removeprefix(prefix))
    if SEPARATOR in path.stem:
        return None
    return ParkedFile(str(path), path.stem, legacy=True)


def remove_fallback_files(directories: Sequence[Path], workspace_id: str) -> int:
    """How many fallback files of the workspace ``workspace_id`` it deleted. Raises
    :class:`OSError` when one can't be."""
    files = [
        path
        for directory in directories
        for path in sorted((directory / FALLBACK).glob(f"{workspace_id}{SEPARATOR}*{SUFFIX}"))
    ]
    for path in files:
        path.unlink(missing_ok=True)
    return len(files)


class FallbackFiles:
    """The fallback files of the workspace ``workspace_id``, in ``state_dir`` or else in
    ``repository_dir``; a session's events go on to the file they last went to while it can be
    written."""

    def __init__(self, state_dir: Path, workspace_id: str, repository_dir: Path) -> None:
        self._state_dir = state_dir
        self._workspace_id = workspace_id
        self._repository_dir = repository_dir
        self._last_file_by_session: dict[str, Path] = {}

    def places(self, session_id: str) -> list[Path]:
        name = f"{self._workspace_id}{SEPARATOR}{session_id}{SUFFIX}"
        return [self._state_dir / FALLBACK / name, self._repository_dir / FALLBACK / name]

    async def write(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> str | None:
        lines = "".join(f"{encode(envelope)}\n" for envelope in envelopes)
        return await asyncio.to_thread(self._write, session_id, lines)

    def _write(self, session_id: str, lines: str) -> str | None:
        places = self.places(session_id)
        used = self._last_file_by_session.get(session_id)
        if used is not None:
            places = [used, *(place for place in places if place != used)]
        for place in places:
            try:
                _append(place, lines)
            except OSError:
                continue
            self._last_file_by_session[session_id] = place
            return str(place)
        return None

    async def remove(self, session_id: str) -> None:
        await asyncio.to_thread(self._remove, session_id)

    def _remove(self, session_id: str) -> None:
        self._last_file_by_session.pop(session_id, None)
        for place in self.places(session_id):
            with suppress(OSError):
                place.unlink(missing_ok=True)

    async def parked(self) -> list[ParkedFile]:
        return await asyncio.to_thread(self._parked)

    def _parked(self) -> list[ParkedFile]:
        prefix = f"{self._workspace_id}{SEPARATOR}"
        state = sorted((self._state_dir / FALLBACK).glob(f"{prefix}*{SUFFIX}"))
        repository = sorted((self._repository_dir / FALLBACK).glob(f"*{SUFFIX}"))
        found = (_repository_file(path, prefix) for path in repository)
        return [
            *(ParkedFile(str(path), path.stem.removeprefix(prefix)) for path in state),
            *(file for file in found if file is not None),
        ]

    async def read(self, file: ParkedFile) -> list[EventEnvelope]:
        return await asyncio.to_thread(_read, Path(file.path))

    async def delete(self, file: ParkedFile) -> None:
        await asyncio.to_thread(_delete, Path(file.path))
