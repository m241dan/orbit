"""The runner's registry logins: refused when others can read, write or swap them."""

import stat

import pytest

from orbit.agent.domain.runner_auth import check_auth_file, word_unreadable_auth_file

PRIVATE_DIRECTORY = stat.S_IFDIR | 0o755


@pytest.mark.parametrize("mode", [0o600, 0o400, 0o700])
def test_an_auth_file_only_its_owner_reaches_is_accepted(mode: int) -> None:
    assert check_auth_file("/a/auth.json", stat.S_IFREG | mode, "/a", PRIVATE_DIRECTORY) is None


@pytest.mark.parametrize(("mode", "worded"), [(0o644, "0644"), (0o640, "0640"), (0o602, "0602")])
def test_an_auth_file_its_group_or_others_reach_is_refused_by_path_and_mode(
    mode: int, worded: str
) -> None:
    reason = check_auth_file("/a/auth.json", stat.S_IFREG | mode, "/a", PRIVATE_DIRECTORY)

    assert reason == (
        f"--auth-file /a/auth.json is mode {worded}, so others can read or write its registry"
        " logins: chmod 600 it."
    )


@pytest.mark.parametrize(("mode", "worded"), [(0o775, "0775"), (0o757, "0757"), (0o1777, "1777")])
def test_an_auth_file_in_a_directory_others_can_write_is_refused(mode: int, worded: str) -> None:
    reason = check_auth_file("/a/auth.json", stat.S_IFREG | 0o600, "/a", stat.S_IFDIR | mode)

    assert reason == (
        f"--auth-file /a/auth.json is in /a, mode {worded}, which others can write to, so they"
        " could swap its registry logins: chmod go-w it."
    )


def test_an_auth_file_the_runner_cannot_stat_is_refused_by_path_and_reason() -> None:
    reason = word_unreadable_auth_file("/root/auth.json", "Permission denied")

    assert reason == (
        "--auth-file /root/auth.json can't be read (Permission denied), so Podman would pull"
        " without its registry logins: let the runner read it, or leave --auth-file out."
    )
