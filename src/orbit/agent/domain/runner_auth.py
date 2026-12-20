"""The rules of the runner's registry logins, ``--auth-file``: whether the file holds logins,
whether it and every directory up its path keep other users out, and the wording of their
refusals."""

import stat
from collections.abc import Sequence

from orbit.protocol.privacy import PathEntry, SecretFile, check_private_path


def has_logins(mode: int, size: int) -> bool:
    """Whether a file of ``mode`` and ``size`` bytes holds registry logins for Podman: it's a
    regular file with something in it, unlike compose's default, ``/dev/null``, or an empty
    file."""
    return stat.S_ISREG(mode) and size > 0


def check_auth_file(given: str, entries: Sequence[PathEntry], runner_uid: int) -> str | None:
    """Why the auth file at ``given`` is refused, from ``entries``, each directory of its real
    path from ``/`` down and then the file, as the runner of ``runner_uid`` sees them, by
    :func:`~orbit.protocol.privacy.check_private_path`; ``None`` when the whole path is
    private."""
    secret = SecretFile(f"--auth-file {given}", "registry logins", "the runner")
    return check_private_path(secret, entries, runner_uid)


def word_unreadable_auth_file(path: str, reason: str) -> str:
    """Why the auth file at ``path`` is refused when the runner can't stat it, for ``reason``."""
    return (
        f"--auth-file {path} can't be stat'd ({reason}), so Podman would pull without its"
        " registry logins: let the runner reach it, or leave --auth-file out."
    )
