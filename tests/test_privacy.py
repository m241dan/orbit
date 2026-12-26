import stat

import pytest

from orbit.protocol.privacy import (
    EXECUTABLE_FILE,
    PRIVATE_DIRECTORY,
    PRIVATE_FILE,
    READABLE_FILE,
    SHARED_DIRECTORY,
    SHARED_FILE,
    PathEntry,
    SecretFile,
    can_others_swap,
    can_others_write,
    check_private_path,
    is_foreign,
    is_too_open,
)

READER = 1000
OTHER = 1001
SECRET = SecretFile("The key /k", "signing key", "the signer")


@pytest.mark.parametrize("mode", [0o100600, 0o600, 0o400, 0o700, 0o000])
def test_a_mode_for_the_owner_alone_is_not_too_open(mode: int) -> None:
    assert not is_too_open(mode)


@pytest.mark.parametrize(
    "mode", [0o100640, 0o604, 0o620, 0o602, 0o610, 0o601, 0o644, 0o777, 0o100610]
)
def test_a_mode_letting_group_or_others_in_at_all_is_too_open(mode: int) -> None:
    assert is_too_open(mode)


@pytest.mark.parametrize(
    ("mode", "writable", "swappable"),
    [
        (stat.S_IFDIR | 0o700, False, False),
        (stat.S_IFDIR | 0o755, False, False),
        (stat.S_IFDIR | 0o775, True, True),
        (stat.S_IFDIR | 0o757, True, True),
        (stat.S_IFDIR | 0o777, True, True),
        (stat.S_IFDIR | 0o1777, True, False),
        (stat.S_IFDIR | 0o1770, True, False),
        (stat.S_IFDIR | 0o1755, False, False),
    ],
    ids=["0700", "0755", "0775", "0757", "0777", "1777", "1770", "1755"],
)
def test_a_directory_others_can_write_lets_them_swap_its_files_unless_sticky(
    mode: int, writable: bool, swappable: bool
) -> None:
    assert (can_others_write(mode), can_others_swap(mode)) == (writable, swappable)


@pytest.mark.parametrize(
    ("owner", "foreign"),
    [(READER, False), (0, False), (OTHER, True)],
    ids=["reader", "root", "other"],
)
def test_an_owner_but_the_reader_or_root_is_foreign(owner: int, foreign: bool) -> None:
    assert is_foreign(owner, READER) is foreign


def test_a_private_path_is_accepted() -> None:
    entries = [
        PathEntry("/", stat.S_IFDIR | 0o755, 0),
        PathEntry("/tmp", stat.S_IFDIR | 0o1777, 0),
        PathEntry("/tmp/k", stat.S_IFREG | 0o600, READER),
    ]

    assert check_private_path(SECRET, entries, READER) is None


def test_a_refusal_words_the_secret_by_its_noun_contents_and_reader() -> None:
    entries = [
        PathEntry("/", stat.S_IFDIR | 0o755, 0),
        PathEntry("/k", stat.S_IFREG | 0o600, OTHER),
    ]

    assert check_private_path(SECRET, entries, READER) == (
        f"The key /k lies at or under /k, owned by uid {OTHER}, not the signer's uid {READER} or"
        " root, so that user could swap its signing key: chown it to the signer or root."
    )


def test_the_first_entry_refused_from_the_root_down_is_the_one_worded() -> None:
    entries = [
        PathEntry("/", stat.S_IFDIR | 0o755, 0),
        PathEntry("/s", stat.S_IFDIR | 0o777, READER),
        PathEntry("/s/k", stat.S_IFREG | 0o644, READER),
    ]

    assert check_private_path(SECRET, entries, READER) == (
        "The key /k is in /s, mode 0777, which others can write to, so they could swap its"
        " signing key: chmod go-w it, or chmod +t it."
    )


def test_a_file_its_group_can_execute_is_refused_by_mode() -> None:
    entries = [PathEntry("/k", stat.S_IFREG | 0o610, READER)]

    assert check_private_path(SECRET, entries, READER) == (
        "The key /k is /k, mode 0610, so its group or others have some permission on its signing"
        " key: chmod 600 it."
    )


def test_the_creation_modes_are_owner_only_readable_or_left_to_the_umask() -> None:
    modes = (
        PRIVATE_FILE,
        PRIVATE_DIRECTORY,
        READABLE_FILE,
        EXECUTABLE_FILE,
        SHARED_FILE,
        SHARED_DIRECTORY,
    )

    assert modes == (
        0o600,
        0o700,
        0o644,
        0o755,
        0o666,
        0o777,
    )
