"""Tests for making directories under a hidden name beside them, and deleting them moved aside."""

import shutil
from pathlib import Path

import pytest

from orbit.agent.external.moved_dirs import find_tombstone, make_building_dir, remove_moved_aside


def test_a_building_dir_is_a_new_empty_hidden_directory_beside_its_target(tmp_path: Path) -> None:
    target = tmp_path / "parent" / "thing"

    building = make_building_dir(target)

    assert building.parent == target.parent and building.is_dir()
    assert building.name.startswith(".thing.") and list(building.iterdir()) == []
    assert not target.exists()


def test_two_building_dirs_for_one_target_are_apart(tmp_path: Path) -> None:
    target = tmp_path / "thing"

    assert make_building_dir(target) != make_building_dir(target)


def test_a_building_dir_that_cant_be_made_raises_os_error(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("")

    with pytest.raises(OSError):
        make_building_dir(tmp_path / "file" / "thing")


def test_removing_a_directory_deletes_it_and_all_it_holds(tmp_path: Path) -> None:
    directory = tmp_path / "thing"
    (directory / "inner").mkdir(parents=True)
    (directory / "inner" / "a.txt").write_text("a")

    remove_moved_aside(directory)

    assert list(tmp_path.iterdir()) == []


def test_removing_a_directory_that_isnt_there_is_fine(tmp_path: Path) -> None:
    remove_moved_aside(tmp_path / "thing")

    assert list(tmp_path.iterdir()) == []


def test_removing_a_directory_deletes_a_tombstone_an_earlier_attempt_left(tmp_path: Path) -> None:
    directory = tmp_path / "thing"
    (find_tombstone(directory) / "left").mkdir(parents=True)

    remove_moved_aside(directory)

    assert list(tmp_path.iterdir()) == []


def test_removing_a_directory_beside_an_old_tombstone_deletes_both(tmp_path: Path) -> None:
    directory = tmp_path / "thing"
    (directory / "new").mkdir(parents=True)
    (find_tombstone(directory) / "old").mkdir(parents=True)

    remove_moved_aside(directory)

    assert list(tmp_path.iterdir()) == []


def test_a_removal_that_stops_partway_leaves_nothing_at_the_path_for_a_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "thing"
    directory.mkdir()
    (directory / "a.txt").write_text("a")

    def refused(path: str | Path) -> None:
        raise PermissionError(f"Can't delete {path}")

    with monkeypatch.context() as patched:
        patched.setattr(shutil, "rmtree", refused)
        with pytest.raises(PermissionError):
            remove_moved_aside(directory)
    assert not directory.exists() and find_tombstone(directory).is_dir()

    remove_moved_aside(directory)

    assert list(tmp_path.iterdir()) == []


def test_a_tombstone_is_hidden_beside_its_directory(tmp_path: Path) -> None:
    tombstone = find_tombstone(tmp_path / "thing")

    assert tombstone.parent == tmp_path and tombstone.name.startswith(".thing")
