"""Whether a secret file and the directories above it keep other users out: the masks and the
per-entry rules every secret orbit reads goes by, and the wording of a path that doesn't."""

import stat
from collections.abc import Sequence
from dataclasses import dataclass

GROUP_OR_OTHERS = 0o077
"""The permission bits that let a file's group or others in at all."""

GROUP_OR_OTHERS_WRITE = 0o022
"""The permission bits that let a directory's group or others write to it."""

ROOT = 0
"""The uid of root, whom every secret's path must trust anyway."""


@dataclass(frozen=True)
class PathEntry:
    """One step of a secret file's real path, as its reader stated it.

    ``path`` is the real path of a directory or of the file, ``mode`` its ``st_mode`` and
    ``owner`` its owner's uid.
    """

    path: str
    mode: int
    owner: int


@dataclass(frozen=True)
class SecretFile:
    """A secret file, as refusals word it.

    ``noun`` names the file as its reader was given it, such as ``--auth-file /etc/auth.json``;
    ``contents`` says what it holds, such as ``registry logins``; ``reader`` names who reads
    it, such as ``the runner``.
    """

    noun: str
    contents: str
    reader: str


def is_too_open(mode: int) -> bool:
    """Whether a file of ``mode`` lets its group or others in, as a secret file mustn't."""
    return bool(mode & GROUP_OR_OTHERS)


def can_others_write(mode: int) -> bool:
    """Whether a directory of ``mode`` lets its group or others write to it, and so replace the
    files in it."""
    return bool(mode & GROUP_OR_OTHERS_WRITE)


def can_others_swap(mode: int) -> bool:
    """Whether a directory of ``mode`` lets its group or others rename what's in it: they can
    write to it, and it lacks the sticky bit."""
    return can_others_write(mode) and not mode & stat.S_ISVTX


def is_foreign(owner: int, reader_uid: int) -> bool:
    """Whether ``owner`` is someone but the reader of ``reader_uid`` or root."""
    return owner not in (reader_uid, ROOT)


def check_private_path(
    secret: SecretFile, entries: Sequence[PathEntry], reader_uid: int
) -> str | None:
    """Why ``secret`` is refused, from ``entries``, each directory of its real path from ``/``
    down and then the file, as the reader of ``reader_uid`` sees them: one is owned by someone
    but the reader or root, a directory its group or others can write to without the sticky bit
    lets them swap what's below, or the file lets them in; ``None`` when the whole path is
    private."""
    return next(
        (
            reason
            for entry in entries
            if (reason := _check_entry(secret, entry, reader_uid)) is not None
        ),
        None,
    )


def _check_entry(secret: SecretFile, entry: PathEntry, reader_uid: int) -> str | None:
    """Why ``entry`` of ``secret``'s path is refused for the reader of ``reader_uid``; ``None``
    when it keeps others out."""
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
    """Why the directory ``entry`` above ``secret`` is refused: others could rename what's in
    it; ``None`` otherwise."""
    if can_others_swap(entry.mode):
        return (
            f"{secret.noun} is in {entry.path}, mode {_word_mode(entry.mode)}, which others can"
            f" write to, so they could swap its {secret.contents}: chmod go-w it, or chmod +t it."
        )
    return None


def _word_mode(mode: int) -> str:
    """The permission bits of ``mode`` in octal, as chmod takes them."""
    return f"{stat.S_IMODE(mode):04o}"
