from pathlib import Path

import pytest

from orbit.agent.application.ports import SpecCopyFailed
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.external.spec_copy_files import SpecCopyFiles
from tests.git_repo import git

pytestmark = pytest.mark.usefixtures("git_identity")


async def test_a_copys_files_are_written_by_their_paths_inside_the_folder(tmp_path: Path) -> None:
    spec = SpecMount("spec", {"spec/lint/flag.py": "x = []\n", "spec/orbit.toml": "[lint]\n"})

    await SpecCopyFiles().write(str(tmp_path), spec)

    assert (tmp_path / "lint" / "flag.py").read_text() == "x = []\n"
    assert (tmp_path / "orbit.toml").read_text() == "[lint]\n"


@pytest.mark.parametrize("path", ["spec/../../escape.py", "spec/."])
async def test_a_file_that_would_leave_the_copy_fails_it(tmp_path: Path, path: str) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    with pytest.raises(SpecCopyFailed, match="would leave the copy's directory"):
        await SpecCopyFiles().write(str(copy), SpecMount("spec", {path: "x\n"}))
    assert not (tmp_path / "escape.py").exists()


async def test_a_copy_that_cant_be_written_fails_naming_the_folder(tmp_path: Path) -> None:
    (tmp_path / "lint").write_text("in the way\n")
    with pytest.raises(SpecCopyFailed, match="Couldn't write the copy of spec in"):
        await SpecCopyFiles().write(str(tmp_path), SpecMount("spec", {"spec/lint/flag.py": "x\n"}))


async def test_seating_a_folder_with_files_leaves_it_and_gits_exclude_alone(repo: Path) -> None:
    (repo / "spec").mkdir()
    (repo / "spec" / "orbit.toml").write_text("[lint]\n")
    exclude = repo / ".git" / "info" / "exclude"
    before = exclude.read_text() if exclude.exists() else ""

    await SpecCopyFiles().seat(str(repo), "spec")

    assert (repo / "spec" / "orbit.toml").read_text() == "[lint]\n"
    assert (exclude.read_text() if exclude.exists() else "") == before


async def test_seating_a_missing_folder_makes_it_empty_and_ignored(repo: Path) -> None:
    await SpecCopyFiles().seat(str(repo), "orbit-spec")

    assert list((repo / "orbit-spec").iterdir()) == []
    (repo / "orbit-spec" / "a.py").write_text("x\n")
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == ""


@pytest.mark.parametrize("make", ["symlink", "file"])
async def test_a_folder_that_isnt_a_real_directory_cant_be_seated(
    repo: Path, tmp_path: Path, make: str
) -> None:
    target = repo / "spec"
    if make == "symlink":
        (tmp_path / "elsewhere").mkdir()
        target.symlink_to(tmp_path / "elsewhere")
    else:
        target.write_text("not a folder\n")
    with pytest.raises(SpecCopyFailed, match=f"Couldn't make {target} for the spec folder"):
        await SpecCopyFiles().seat(str(repo), "spec")


async def test_a_checkout_whose_exclude_cant_be_written_fails_the_seating(repo: Path) -> None:
    info = repo / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "exclude").unlink(missing_ok=True)
    (info / "exclude").mkdir()
    with pytest.raises(SpecCopyFailed, match="exclude"):
        await SpecCopyFiles().seat(str(repo), "spec")
