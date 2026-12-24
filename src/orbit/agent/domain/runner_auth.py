import stat
from collections.abc import Sequence

from orbit.protocol.privacy import PathEntry, SecretFile, check_private_path


def has_logins(mode: int, size: int) -> bool:
    return stat.S_ISREG(mode) and size > 0


def find_auth_file_refusal(given: str, entries: Sequence[PathEntry], runner_uid: int) -> str | None:
    secret = SecretFile(f"--auth-file {given}", "registry logins", "the runner")
    return check_private_path(secret, entries, runner_uid)


def word_unreadable_auth_file(path: str, reason: str) -> str:
    return (
        f"--auth-file {path} can't be stat'd ({reason}), so Podman would pull without its"
        " registry logins: let the runner reach it, or leave --auth-file out."
    )
