import os
from pathlib import Path

import pytest

from orbit.agent.external.confined_files import (
    NotOwnFile,
    is_confined_dir,
    open_dir,
    read_confined,
    read_text_at,
    update_confined,
    write_confined,
    write_whole_at,
)

FILE = Path(".git") / "info" / "exclude"


def test_a_missing_file_reads_as_none_and_its_directories_are_made(tmp_path: Path) -> None:
    assert read_confined(tmp_path, FILE) is None
    assert (tmp_path / ".git" / "info").is_dir()


def test_a_written_file_reads_back_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    write_confined(tmp_path, FILE, "build/\n")
    assert read_confined(tmp_path, FILE) == "build/\n"
    assert os.listdir(tmp_path / ".git" / "info") == ["exclude"]


def test_a_written_file_keeps_the_mode_of_the_one_it_replaces(tmp_path: Path) -> None:
    write_confined(tmp_path, FILE, "old\n")
    (tmp_path / FILE).chmod(0o640)
    write_confined(tmp_path, FILE, "new\n")
    assert (tmp_path / FILE).stat().st_mode & 0o777 == 0o640


def test_a_new_file_gets_the_umasks_mode(tmp_path: Path) -> None:
    umask = os.umask(0o022)
    try:
        write_confined(tmp_path, FILE, "new\n")
    finally:
        os.umask(umask)
    assert (tmp_path / FILE).stat().st_mode & 0o777 == 0o644


def test_a_symlinked_file_is_refused_and_what_it_points_at_untouched(tmp_path: Path) -> None:
    secret = tmp_path / "id_ed25519"
    secret.write_text("PRIVATE KEY\n")
    tree = tmp_path / "tree"
    (tree / ".git" / "info").mkdir(parents=True)
    (tree / FILE).symlink_to(secret)

    with pytest.raises(NotOwnFile):
        read_confined(tree, FILE)
    with pytest.raises(NotOwnFile):
        write_confined(tree, FILE, "build/\n")

    assert secret.read_text() == "PRIVATE KEY\n"
    assert (tree / FILE).is_symlink()


def test_a_symlinked_directory_is_refused_and_nothing_made_in_it(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    tree = tmp_path / "tree"
    (tree / ".git").mkdir(parents=True)
    (tree / ".git" / "info").symlink_to(outside, target_is_directory=True)

    with pytest.raises(NotOwnFile):
        write_confined(tree, FILE, "build/\n")

    assert list(outside.iterdir()) == []


def test_a_file_where_a_directory_should_be_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "info").write_text("")
    with pytest.raises(NotOwnFile):
        read_confined(tmp_path, FILE)


def test_a_directory_where_the_file_should_be_is_refused(tmp_path: Path) -> None:
    (tmp_path / FILE).mkdir(parents=True)
    with pytest.raises(NotOwnFile):
        read_confined(tmp_path, FILE)
    with pytest.raises(NotOwnFile):
        write_confined(tmp_path, FILE, "build/\n")


def test_a_fifo_where_the_file_should_be_is_refused_without_waiting(tmp_path: Path) -> None:
    (tmp_path / ".git" / "info").mkdir(parents=True)
    os.mkfifo(tmp_path / FILE)
    with pytest.raises(NotOwnFile):
        read_confined(tmp_path, FILE)


def test_a_name_that_cant_be_opened_raises_its_os_error(tmp_path: Path) -> None:
    with open_dir(tmp_path, ()) as directory, pytest.raises(OSError, match="too long"):
        read_text_at(directory, "x" * 5000)


def test_a_directory_swapped_for_a_symlink_once_open_is_never_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "exclude").write_text("PRIVATE KEY\n")
    tree = tmp_path / "tree"
    info = tree / ".git" / "info"
    info.mkdir(parents=True)
    (info / "exclude").write_text("mine/\n")

    with open_dir(tree, (".git", "info")) as directory:
        info.rename(tree / ".git" / "info.old")
        info.symlink_to(outside, target_is_directory=True)
        text = read_text_at(directory, "exclude")
        write_whole_at(directory, "exclude", "mine/\nbuild/\n")

    assert text == "mine/\n"
    assert (tree / ".git" / "info.old" / "exclude").read_text() == "mine/\nbuild/\n"
    assert sorted(os.listdir(outside)) == ["exclude"]
    assert (outside / "exclude").read_text() == "PRIVATE KEY\n"


def test_a_write_that_cant_replace_the_file_leaves_it_and_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_confined(tmp_path, FILE, "old\n")

    def full(*_: object, **__: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(OSError, match="No space"):
        write_confined(tmp_path, FILE, "new\n")

    assert os.listdir(tmp_path / ".git" / "info") == ["exclude"]
    assert (tmp_path / FILE).read_text() == "old\n"


def test_an_update_replaces_the_text_with_what_it_makes_of_it(tmp_path: Path) -> None:
    write_confined(tmp_path, FILE, "a/\n")
    update_confined(tmp_path, FILE, lambda text: f"{text}b/\n")
    assert read_confined(tmp_path, FILE) == "a/\nb/\n"


def test_an_update_that_makes_nothing_writes_nothing(tmp_path: Path) -> None:
    seen: list[str | None] = []

    def update(text: str | None) -> None:
        seen.append(text)

    update_confined(tmp_path, FILE, update)

    assert seen == [None]
    assert not (tmp_path / FILE).exists()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a/deps", True),
        ("a/file.txt", False),
        ("a/link", False),
        ("a/missing", False),
        ("a/missing/deeper", False),
        ("a/file.txt/deps", False),
        ("linked/deps", False),
    ],
)
def test_only_a_real_directory_on_a_path_of_real_directories_is_one(
    tmp_path: Path, name: str, expected: bool
) -> None:
    (tmp_path / "a" / "deps").mkdir(parents=True)
    (tmp_path / "a" / "file.txt").write_text("x")
    (tmp_path / "a" / "link").symlink_to(tmp_path / "a" / "deps")
    (tmp_path / "linked").symlink_to(tmp_path / "a")

    assert is_confined_dir(tmp_path, Path(name)) is expected
    assert not (tmp_path / "a" / "missing").exists()
