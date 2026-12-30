import stat
from collections.abc import Sequence
from dataclasses import dataclass

GROUP_OR_OTHERS = 0o077

GROUP_OR_OTHERS_WRITE = 0o022

ROOT = 0

PRIVATE_FILE = 0o600

PRIVATE_DIRECTORY = 0o700

READABLE_FILE = 0o644

EXECUTABLE_FILE = 0o755

SHARED_FILE = 0o666

SHARED_DIRECTORY = 0o777

TMP_DIRECTORY = 0o1777


@dataclass(frozen=True)
class PathEntry:
    path: str
    mode: int
    owner: int


@dataclass(frozen=True)
class SecretFile:
    noun: str
    contents: str
    reader: str


def is_too_open(mode: int) -> bool:
    return bool(mode & GROUP_OR_OTHERS)


def can_others_write(mode: int) -> bool:
    return bool(mode & GROUP_OR_OTHERS_WRITE)


def can_others_swap(mode: int) -> bool:
    return can_others_write(mode) and not mode & stat.S_ISVTX


def is_foreign(owner: int, reader_uid: int) -> bool:
    return owner not in (reader_uid, ROOT)


def check_private_path(
    secret: SecretFile, entries: Sequence[PathEntry], reader_uid: int
) -> str | None:
    return next(
        (
            reason
            for entry in entries
            if (reason := _check_entry(secret, entry, reader_uid)) is not None
        ),
        None,
    )


def _check_entry(secret: SecretFile, entry: PathEntry, reader_uid: int) -> str | None:
    if is_foreign(entry.owner, reader_uid):
        return (
            f"{secret.noun} lies at or under {entry.path}, owned by uid {entry.owner}, not"
            f" {secret.reader}'s uid {reader_uid} or root, so that user could swap its"
            f" {secret.contents}: chown it to {secret.reader} or root."
        )
    if stat.S_ISDIR(entry.mode):
        return _check_directory(secret, entry)
    if is_too_open(entry.mode):
        return (
            f"{secret.noun} is {entry.path}, mode {_word_mode(entry.mode)}, so its group or"
            f" others have some permission on its {secret.contents}: chmod 600 it."
        )
    return None


def _check_directory(secret: SecretFile, entry: PathEntry) -> str | None:
    if can_others_swap(entry.mode):
        return (
            f"{secret.noun} is in {entry.path}, mode {_word_mode(entry.mode)}, which others can"
            f" write to, so they could swap its {secret.contents}: chmod go-w it, or chmod +t it."
        )
    return None


def _word_mode(mode: int) -> str:
    return f"{stat.S_IMODE(mode):04o}"
