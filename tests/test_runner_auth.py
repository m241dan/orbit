"""The runner's registry logins: refused when others can read, write or swap them."""

import stat

import pytest

from orbit.agent.domain.runner_auth import check_auth_file, has_logins, word_unreadable_auth_file
from orbit.protocol.privacy import PathEntry

RUNNER = 1000
OTHER = 1001


def build_path(
    shared_mode: int = 0o755,
    shared_owner: int = 0,
    file_mode: int = 0o600,
    file_owner: int = RUNNER,
) -> list[PathEntry]:
    """The entries of ``/srv/shared/private/auth.json``, ``/srv/shared`` of ``shared_mode``
    owned by ``shared_owner``, and the file of ``file_mode`` owned by ``file_owner``."""
    return [
        PathEntry("/", stat.S_IFDIR | 0o755, 0),
        PathEntry("/srv", stat.S_IFDIR | 0o755, 0),
        PathEntry("/srv/shared", stat.S_IFDIR | shared_mode, shared_owner),
        PathEntry("/srv/shared/private", stat.S_IFDIR | 0o700, RUNNER),
        PathEntry("/srv/shared/private/auth.json", stat.S_IFREG | file_mode, file_owner),
    ]


GIVEN = "/etc/auth.json"


@pytest.mark.parametrize(
    "entries",
    [
        build_path(),
        build_path(shared_mode=0o1777),
        build_path(shared_mode=0o1770),
        build_path(shared_owner=RUNNER),
        build_path(file_owner=0),
        build_path(file_mode=0o400),
        build_path(file_mode=0o700),
    ],
    ids=["private", "sticky", "sticky-group", "runner-owned", "root-owned", "0400", "0700"],
)
def test_a_private_path_from_the_root_is_accepted(entries: list[PathEntry]) -> None:
    assert check_auth_file(GIVEN, entries, RUNNER) is None


@pytest.mark.parametrize(("mode", "worded"), [(0o777, "0777"), (0o775, "0775"), (0o757, "0757")])
def test_an_ancestor_others_can_write_without_the_sticky_bit_is_refused_by_name(
    mode: int, worded: str
) -> None:
    reason = check_auth_file(GIVEN, build_path(shared_mode=mode), RUNNER)

    assert reason == (
        f"--auth-file {GIVEN} is in /srv/shared, mode {worded}, which others can write to, so"
        " they could swap its registry logins: chmod go-w it, or chmod +t it."
    )


def test_the_immediate_directory_others_can_write_is_refused() -> None:
    entries = [
        PathEntry("/", stat.S_IFDIR | 0o755, 0),
        PathEntry("/a", stat.S_IFDIR | 0o777, RUNNER),
        PathEntry("/a/auth.json", stat.S_IFREG | 0o600, RUNNER),
    ]

    reason = check_auth_file("/a/auth.json", entries, RUNNER)

    assert reason is not None
    assert reason.startswith("--auth-file /a/auth.json is in /a, mode 0777")


@pytest.mark.parametrize(
    ("entries", "named"),
    [
        (build_path(shared_owner=OTHER), "/srv/shared"),
        (build_path(file_owner=OTHER), "/srv/shared/private/auth.json"),
    ],
    ids=["directory", "file"],
)
def test_a_path_owned_by_another_uid_is_refused_by_name(
    entries: list[PathEntry], named: str
) -> None:
    reason = check_auth_file(GIVEN, entries, RUNNER)

    assert reason == (
        f"--auth-file {GIVEN} lies at or under {named}, owned by uid {OTHER}, not the runner's"
        f" uid {RUNNER} or root, so that user could swap its registry logins: chown it to the"
        " runner or root."
    )


def test_a_root_runner_refuses_a_file_another_user_owns() -> None:
    entries = [
        PathEntry("/run", stat.S_IFDIR | 0o755, 0),
        PathEntry("/run/auth.json", stat.S_IFREG | 0o600, OTHER),
    ]

    reason = check_auth_file("/run/auth.json", entries, 0)

    assert reason is not None
    assert f"/run/auth.json, owned by uid {OTHER}, not the runner's uid 0" in reason


@pytest.mark.parametrize(("mode", "worded"), [(0o644, "0644"), (0o640, "0640"), (0o602, "0602")])
def test_an_auth_file_its_group_or_others_reach_is_refused_by_path_and_mode(
    mode: int, worded: str
) -> None:
    reason = check_auth_file(GIVEN, build_path(file_mode=mode), RUNNER)

    assert reason == (
        f"--auth-file {GIVEN} is /srv/shared/private/auth.json, mode {worded}, so its group or"
        " others have some permission on its registry logins: chmod 600 it."
    )


def test_an_auth_file_the_runner_cannot_stat_is_refused_by_path_and_reason() -> None:
    reason = word_unreadable_auth_file("/root/auth.json", "Permission denied")

    assert reason == (
        "--auth-file /root/auth.json can't be stat'd (Permission denied), so Podman would pull"
        " without its registry logins: let the runner reach it, or leave --auth-file out."
    )


@pytest.mark.parametrize(
    ("mode", "size", "expected"),
    [
        (stat.S_IFREG | 0o600, 2, True),
        (stat.S_IFREG | 0o600, 0, False),
        (stat.S_IFCHR | 0o666, 0, False),
        (stat.S_IFDIR | 0o700, 4096, False),
    ],
    ids=["regular", "empty", "dev-null", "directory"],
)
def test_only_a_regular_file_holding_something_has_logins(
    mode: int, size: int, expected: bool
) -> None:
    assert has_logins(mode, size) is expected
