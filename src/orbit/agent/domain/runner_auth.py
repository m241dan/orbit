"""The rules of the runner's registry logins, ``--auth-file``: whether the file and its
directory keep other users out, and the wording of their refusals."""

import stat

from orbit.protocol.transport import too_open

_OTHERS_WRITE = 0o022  # Writable by the group or others.


def check_auth_file(path: str, file_mode: int, directory: str, directory_mode: int) -> str | None:
    """Why the auth file at ``path``, of ``file_mode``, in ``directory``, of ``directory_mode``,
    is refused: others could replace it through its directory, or read or write it; ``None``
    when it's private."""
    if stat.S_IMODE(directory_mode) & _OTHERS_WRITE:
        return (
            f"--auth-file {path} is in {directory}, mode {_word_mode(directory_mode)}, which"
            " others can write to, so they could swap its registry logins: chmod go-w it."
        )
    if too_open(file_mode):
        return (
            f"--auth-file {path} is mode {_word_mode(file_mode)}, so others can read or write"
            " its registry logins: chmod 600 it."
        )
    return None


def word_unreadable_auth_file(path: str, reason: str) -> str:
    """Why the auth file at ``path`` is refused when the runner can't stat it, for ``reason``."""
    return (
        f"--auth-file {path} can't be read ({reason}), so Podman would pull without its"
        " registry logins: let the runner read it, or leave --auth-file out."
    )


def _word_mode(mode: int) -> str:
    """The permission bits of ``mode`` in octal, as chmod takes them."""
    return f"{stat.S_IMODE(mode):04o}"
