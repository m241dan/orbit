"""The rules of the runner's registry logins, ``--auth-file``: whether the file and every
directory up its path keep other users out, and the wording of their refusals."""

import stat
from collections.abc import Sequence
from dataclasses import dataclass

from orbit.protocol.transport import too_open

_OTHERS_WRITE = 0o022  # Writable by the group or others.
_ROOT = 0


@dataclass(frozen=True)
class PathEntry:
    """One step of the auth file's real path, as the runner stated it.

    ``path`` is the real path of a directory or of the file, ``mode`` its ``st_mode`` and
    ``owner`` its owner's uid.
    """

    path: str
    mode: int
    owner: int


def check_auth_file(given: str, entries: Sequence[PathEntry], runner_uid: int) -> str | None:
    """Why the auth file at ``given`` is refused, from ``entries``, each directory of its real
    path from ``/`` down and then the file, as the runner of ``runner_uid`` sees them: one is
    owned by someone but the runner or root, a directory its group or others can write to
    without the sticky bit lets them swap what's below, or the file lets them read or write it;
    ``None`` when the whole path is private."""
    return next(
        (
            reason
            for entry in entries
            if (reason := _check_entry(given, entry, runner_uid)) is not None
        ),
        None,
    )


def word_unreadable_auth_file(path: str, reason: str) -> str:
    """Why the auth file at ``path`` is refused when the runner can't stat it, for ``reason``."""
    return (
        f"--auth-file {path} can't be read ({reason}), so Podman would pull without its"
        " registry logins: let the runner read it, or leave --auth-file out."
    )


def _check_entry(given: str, entry: PathEntry, runner_uid: int) -> str | None:
    """Why ``entry`` of the auth file ``given`` is refused for the runner of ``runner_uid``;
    ``None`` when it keeps others out."""
    if entry.owner not in (runner_uid, _ROOT):
        return (
            f"--auth-file {given} lies at or under {entry.path}, owned by uid {entry.owner},"
            f" not the runner's uid {runner_uid} or root, so that user could swap its registry"
            " logins: chown it to the runner or root."
        )
    if stat.S_ISDIR(entry.mode):
        return _check_directory(given, entry)
    if too_open(entry.mode):
        return (
            f"--auth-file {given} is {entry.path}, mode {_word_mode(entry.mode)}, so others can"
            " read or write its registry logins: chmod 600 it."
        )
    return None


def _check_directory(given: str, entry: PathEntry) -> str | None:
    """Why the directory ``entry`` above the auth file ``given`` is refused: its group or
    others can write to it, and without the sticky bit they could rename what's in it; ``None``
    otherwise."""
    if stat.S_IMODE(entry.mode) & _OTHERS_WRITE and not entry.mode & stat.S_ISVTX:
        return (
            f"--auth-file {given} is in {entry.path}, mode {_word_mode(entry.mode)}, which others"
            " can write to, so they could swap its registry logins: chmod go-w it, or chmod +t"
            " it."
        )
    return None


def _word_mode(mode: int) -> str:
    """The permission bits of ``mode`` in octal, as chmod takes them."""
    return f"{stat.S_IMODE(mode):04o}"
