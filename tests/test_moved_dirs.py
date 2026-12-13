"""Tests for making directories under a hidden name beside them, and deleting them moved aside."""

import asyncio
import shutil
from pathlib import Path

import pytest

from orbit.agent.external.moved_dirs import (
    BuildingDirFailed,
    build_in_place,
    find_tombstone,
    make_building_dir,
    remove_moved_aside,
)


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


async def write_file(building: Path) -> None:
    """Build a directory holding one file."""
    (building / "a.txt").write_text("a")


async def test_building_in_place_leaves_what_was_built_at_the_target_and_nothing_hidden(
    tmp_path: Path,
) -> None:
    target = tmp_path / "thing"

    await build_in_place(target, write_file)

    assert (target / "a.txt").read_text() == "a"
    assert [path.name for path in tmp_path.iterdir()] == ["thing"]


async def test_a_build_that_raises_passes_its_error_through_leaving_nothing(
    tmp_path: Path,
) -> None:
    refusal = ValueError("refused")

    async def refuse(building: Path) -> None:
        await write_file(building)
        raise refusal

    with pytest.raises(ValueError) as raised:
        await build_in_place(tmp_path / "thing", refuse)

    assert raised.value is refusal
    assert list(tmp_path.iterdir()) == []


async def test_a_build_cancelled_partway_leaves_nothing(tmp_path: Path) -> None:
    started = asyncio.Event()
    gate = asyncio.Event()

    async def held(building: Path) -> None:
        await write_file(building)
        started.set()
        await gate.wait()

    task = asyncio.create_task(build_in_place(tmp_path / "thing", held))
    await asyncio.wait_for(started.wait(), timeout=5)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert list(tmp_path.iterdir()) == []


async def test_a_build_whose_rename_fails_raises_os_error_leaving_no_building_dir(
    tmp_path: Path,
) -> None:
    target = tmp_path / "thing"
    (target / "in-the-way").mkdir(parents=True)

    with pytest.raises(OSError):
        await build_in_place(target, write_file)

    assert [path.name for path in tmp_path.iterdir()] == ["thing"]
    assert [path.name for path in target.iterdir()] == ["in-the-way"]


async def test_a_build_with_nowhere_to_go_raises_building_dir_failed_without_building(
    tmp_path: Path,
) -> None:
    (tmp_path / "file").write_text("")
    built: list[Path] = []

    async def note(building: Path) -> None:
        built.append(building)

    with pytest.raises(BuildingDirFailed) as raised:
        await build_in_place(tmp_path / "file" / "thing", note)

    assert isinstance(raised.value.error, OSError) and str(raised.value) == str(raised.value.error)
    assert built == []
