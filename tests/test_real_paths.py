"""A file stated at its real path with every directory up it, and the errors of one that can't
be stated."""

import os
import stat
from pathlib import Path

import pytest

from orbit.agent.external.real_paths import PathUnreadable, read_real_path


def test_a_file_is_stated_with_every_directory_from_the_root_down(tmp_path: Path) -> None:
    path = tmp_path / "auth.json"
    path.write_text("{}")
    path.chmod(0o600)

    real_path = read_real_path(path)

    assert real_path is not None
    resolved = os.path.realpath(path)
    expected = [*reversed(Path(resolved).parents), Path(resolved)]
    assert [entry.path for entry in real_path.entries] == [str(step) for step in expected]
    assert real_path.entries[0].path == "/"
    assert (real_path.path, real_path.size) == (resolved, 2)
    assert stat.S_IMODE(real_path.file.mode) == 0o600
    assert stat.S_ISREG(real_path.file.mode)
    assert real_path.file.owner == os.getuid()
    assert all(stat.S_ISDIR(entry.mode) for entry in real_path.entries[:-1])


def test_a_symlink_is_stated_at_its_target(tmp_path: Path) -> None:
    target = tmp_path / "private" / "auth.json"
    target.parent.mkdir()
    target.write_text("")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    real_path = read_real_path(link)

    assert real_path is not None
    assert real_path.path == os.path.realpath(target)
    assert real_path.file.path == os.path.realpath(target)
    assert real_path.size == 0


def test_a_missing_file_is_none(tmp_path: Path) -> None:
    assert read_real_path(tmp_path / "missing.json") is None


def test_a_dangling_symlink_is_none(tmp_path: Path) -> None:
    link = tmp_path / "link.json"
    link.symlink_to(tmp_path / "gone.json")

    assert read_real_path(link) is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root can search any directory")
def test_a_file_in_a_directory_it_cannot_search_is_unreadable_with_the_reason(
    tmp_path: Path,
) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "auth.json").write_text("{}")
    locked.chmod(0o000)
    try:
        with pytest.raises(PathUnreadable) as raised:
            read_real_path(locked / "auth.json")
    finally:
        locked.chmod(0o700)

    assert raised.value.reason == "Permission denied"
    assert str(raised.value) == "Permission denied"
