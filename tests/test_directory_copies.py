"""Copies outside git an earlier orbit left: those in the state directory's copies folder for the
workspace are listed, and each is removed with everything in it."""

from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.external.directory_copies import DirectoryCopies, copies_folder


def leave_copy(folder: Path, name: str) -> str:
    """A copy named ``name`` left in ``folder``, holding a file; returns its path."""
    path = folder / name
    path.mkdir(parents=True)
    (path / "main.py").write_text("print('hi')\n")
    return str(path)


def test_the_copies_folder_is_the_workspaces_in_the_state_directory(tmp_path: Path) -> None:
    assert copies_folder(tmp_path, "w-1") == tmp_path / "copies" / "w-1"


async def test_the_copies_left_are_the_folders_directories_named_as_copies(tmp_path: Path) -> None:
    folder = tmp_path / "copies"
    left = [leave_copy(folder, "copy-a"), leave_copy(folder, "copy-b")]
    leave_copy(folder, "other")
    (folder / "copy-file").write_text("")

    assert await DirectoryCopies(folder).leftovers() == left


async def test_a_copy_is_removed_with_its_contents(tmp_path: Path) -> None:
    folder = tmp_path / "copies"
    left = leave_copy(folder, "copy-a")
    copies = DirectoryCopies(folder)

    await copies.remove(left)

    assert not Path(left).exists()
    assert await copies.leftovers() == []


async def test_no_folder_leaves_no_copies(tmp_path: Path) -> None:
    assert await DirectoryCopies(tmp_path / "copies").leftovers() == []


async def test_copies_that_cant_be_listed_raise(tmp_path: Path) -> None:
    folder = tmp_path / "copies"
    folder.mkdir()
    folder.chmod(0o000)
    try:
        with pytest.raises(TreeFailed, match=r"^Couldn't list the copies in "):
            await DirectoryCopies(folder).leftovers()
    finally:
        folder.chmod(0o755)
