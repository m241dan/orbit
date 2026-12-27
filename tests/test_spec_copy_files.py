import os
import stat
from pathlib import Path

import pytest

from orbit.agent.application.ports import SpecCopyFailed
from orbit.agent.domain.mounts import SpecMount
from orbit.agent.domain.proofs import HiddenVariant
from orbit.agent.domain.spec_folder import TrackedFile, build_spec_exclude
from orbit.agent.external.git_tree import IGNORE_HEADER
from orbit.agent.external.spec_copy_files import SpecCopyFiles
from orbit.protocol.privacy import EXECUTABLE_FILE, READABLE_FILE
from tests.git_repo import git

pytestmark = pytest.mark.usefixtures("git_identity")

BINARY = b"\x89PNG\r\n\x1a\n\xff\xfe\x00"


async def test_a_copys_files_are_written_by_their_paths_inside_the_folder(tmp_path: Path) -> None:
    spec = SpecMount(
        "spec", {"spec/lint/flag.py": "x = []\n", "spec/orbit.toml": "[lint]\n"}, "excluded"
    )

    await SpecCopyFiles().write(str(tmp_path), spec)

    assert (tmp_path / "lint" / "flag.py").read_text() == "x = []\n"
    assert (tmp_path / "orbit.toml").read_text() == "[lint]\n"


async def test_the_bases_files_are_written_as_git_tracks_them_beside_the_proofs(
    tmp_path: Path,
) -> None:
    base = (
        TrackedFile("spec/fixtures/image.png", "file", BINARY),
        TrackedFile("spec/run.sh", "executable", b"echo ran\n"),
        TrackedFile("spec/linked.png", "symlink", b"fixtures/image.png"),
    )
    spec = SpecMount("spec", {"spec/lint/flag.py": "x = []\n"}, "tracked", base)

    await SpecCopyFiles().write(str(tmp_path), spec)

    assert (tmp_path / "fixtures" / "image.png").read_bytes() == BINARY
    assert stat.S_IMODE((tmp_path / "fixtures" / "image.png").stat().st_mode) == READABLE_FILE
    assert stat.S_IMODE((tmp_path / "run.sh").stat().st_mode) == EXECUTABLE_FILE
    assert os.readlink(tmp_path / "linked.png") == "fixtures/image.png"
    assert (tmp_path / "lint" / "flag.py").read_text() == "x = []\n"


@pytest.mark.parametrize(
    "path", ["spec/linked/x.py", "spec/linked/deeper/x.py"], ids=["in", "below"]
)
async def test_a_file_that_would_pass_through_a_symlink_fails_the_copy(
    tmp_path: Path, path: str
) -> None:
    copy, outside = tmp_path / "copy", tmp_path / "outside"
    copy.mkdir()
    outside.mkdir()
    base = (TrackedFile("spec/linked", "symlink", str(outside).encode()),)
    with pytest.raises(SpecCopyFailed, match="would pass through the symlink 'linked'"):
        await SpecCopyFiles().write(str(copy), SpecMount("spec", {path: "x\n"}, "tracked", base))
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("path", ["spec/../../escape.py", "spec/."])
async def test_a_file_that_would_leave_the_copy_fails_it(tmp_path: Path, path: str) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    with pytest.raises(SpecCopyFailed, match="would leave the copy's directory"):
        await SpecCopyFiles().write(str(copy), SpecMount("spec", {path: "x\n"}, "excluded"))
    assert not (tmp_path / "escape.py").exists()


async def test_a_copy_that_cant_be_written_fails_naming_the_folder(tmp_path: Path) -> None:
    (tmp_path / "lint").write_text("in the way\n")
    with pytest.raises(SpecCopyFailed, match="Couldn't write the copy of spec in"):
        await SpecCopyFiles().write(
            str(tmp_path), SpecMount("spec", {"spec/lint/flag.py": "x\n"}, "excluded")
        )


def read_exclude(repo: Path) -> str:
    exclude = repo / ".git" / "info" / "exclude"
    return exclude.read_text() if exclude.exists() else ""


def fill_folder(folder: Path, holds: str) -> None:
    folder.mkdir()
    if holds == "files":
        (folder / "orbit.toml").write_text("[lint]\n")


@pytest.mark.parametrize("holds", ["nothing", "files"])
async def test_seating_a_tracked_folder_leaves_it_and_gits_exclude_alone(
    repo: Path, holds: str
) -> None:
    fill_folder(repo / "spec", holds)
    before = read_exclude(repo)

    await SpecCopyFiles().seat(str(repo), "spec", "tracked")

    assert read_exclude(repo) == before
    assert holds == "nothing" or (repo / "spec" / "orbit.toml").read_text() == "[lint]\n"


@pytest.mark.parametrize("holds", ["nothing", "files"])
async def test_seating_an_excluded_folder_ignores_it_whatever_it_holds(
    repo: Path, holds: str
) -> None:
    fill_folder(repo / "spec", holds)

    await SpecCopyFiles().seat(str(repo), "spec", "excluded")

    assert f"{build_spec_exclude('spec')}\n" in read_exclude(repo)
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == ""


async def test_seating_a_missing_folder_makes_it_empty_and_ignored(repo: Path) -> None:
    await SpecCopyFiles().seat(str(repo), "orbit-spec", "excluded")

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
        await SpecCopyFiles().seat(str(repo), "spec", "excluded")


async def test_a_checkout_whose_exclude_cant_be_written_fails_the_seating(repo: Path) -> None:
    info = repo / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "exclude").unlink(missing_ok=True)
    (info / "exclude").mkdir()
    with pytest.raises(SpecCopyFailed, match="exclude"):
        await SpecCopyFiles().seat(str(repo), "spec", "excluded")


async def test_unseating_an_excluded_folder_gives_back_the_exclude_file_held_before(
    repo: Path,
) -> None:
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text("*.log\n# mine\nbuild/\n")

    await SpecCopyFiles().seat(str(repo), "spec", "excluded")
    await SpecCopyFiles().unseat(str(repo), "spec", "excluded")

    assert exclude.read_text() == "*.log\n# mine\nbuild/\n"
    assert (repo / "spec").is_dir()


async def test_unseating_keeps_the_users_own_line_for_the_folder(repo: Path) -> None:
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text(f"{build_spec_exclude('spec')}\n")

    await SpecCopyFiles().seat(str(repo), "spec", "excluded")
    await SpecCopyFiles().unseat(str(repo), "spec", "excluded")

    assert exclude.read_text() == f"{build_spec_exclude('spec')}\n"


async def test_unseating_a_tracked_folder_leaves_gits_exclude_alone(repo: Path) -> None:
    exclude = repo / ".git" / "info" / "exclude"
    await SpecCopyFiles().seat(str(repo), "spec", "excluded")
    seated = exclude.read_text()

    await SpecCopyFiles().unseat(str(repo), "spec", "tracked")

    assert exclude.read_text() == seated


async def test_a_checkout_whose_exclude_cant_be_written_fails_the_unseating(repo: Path) -> None:
    info = repo / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "exclude").unlink(missing_ok=True)
    (info / "exclude").mkdir()
    with pytest.raises(SpecCopyFailed, match="exclude"):
        await SpecCopyFiles().unseat(str(repo), "spec", "excluded")


async def test_clearing_drops_the_lines_under_orbits_header_and_keeps_the_users(
    repo: Path,
) -> None:
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text(f"/spec/\n*.log\n{IGNORE_HEADER}\n/orbit-spec/\n/spec/\n")

    await SpecCopyFiles().clear(str(repo), ["/spec/", "/orbit-spec/"])

    assert exclude.read_text() == "/spec/\n*.log\n"


async def test_clearing_a_checkout_with_nothing_left_leaves_its_exclude_alone(repo: Path) -> None:
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text("*.log\n")

    await SpecCopyFiles().clear(str(repo), ["/spec/"])

    assert exclude.read_text() == "*.log\n"


async def test_a_checkout_whose_exclude_cant_be_written_fails_the_clearing(repo: Path) -> None:
    info = repo / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "exclude").unlink(missing_ok=True)
    (info / "exclude").mkdir()
    with pytest.raises(SpecCopyFailed, match="exclude"):
        await SpecCopyFiles().clear(str(repo), ["/spec/"])


PUT = {
    "spec/bug-regression/test_parse.py": "def test_parse():\n    assert False\n",
    "spec/orbit.toml": '[bug-regression]\ncommand = ["pytest", "spec/bug-regression"]\n',
}


async def test_putting_into_a_seated_folder_lets_git_commit_the_files(repo: Path) -> None:
    copies = SpecCopyFiles()
    await copies.seat(str(repo), "spec", "excluded")

    await copies.put(str(repo), "spec", PUT)

    assert (repo / "spec" / "orbit.toml").read_text() == PUT["spec/orbit.toml"]
    status = git(repo, "status", "--porcelain", "--untracked-files=all").splitlines()
    assert sorted(status) == ["?? spec/bug-regression/test_parse.py", "?? spec/orbit.toml"]
    assert stat.S_IMODE((repo / "spec" / "orbit.toml").stat().st_mode) == READABLE_FILE


async def test_putting_replaces_a_file_the_folder_has(repo: Path) -> None:
    (repo / "spec").mkdir()
    (repo / "spec" / "orbit.toml").write_text("[lint]\n")

    await SpecCopyFiles().put(str(repo), "spec", PUT)

    assert (repo / "spec" / "orbit.toml").read_text() == PUT["spec/orbit.toml"]


async def test_putting_a_file_orbits_copy_deletes_removes_it_for_the_next_commit(
    repo: Path,
) -> None:
    (repo / "spec" / "bug-regression").mkdir(parents=True)
    (repo / "spec" / "bug-regression" / "test_parse.py").write_text("proof\n")
    git(repo, "add", "spec")
    git(repo, "commit", "-q", "-m", "spec")

    await SpecCopyFiles().put(
        str(repo), "spec", {"spec/bug-regression/test_parse.py": None, "spec/gone.py": None}
    )

    status = git(repo, "status", "--porcelain").splitlines()
    assert status == ["D spec/bug-regression/test_parse.py"]


async def test_a_copy_leaves_out_the_files_it_deletes(tmp_path: Path) -> None:
    spec = SpecMount("spec", {"spec/lint/flag.py": "x = []\n", "spec/gone.py": None}, "excluded")

    await SpecCopyFiles().write(str(tmp_path), spec)

    assert sorted(path.name for path in tmp_path.rglob("*")) == ["flag.py", "lint"]


async def test_putting_through_a_symlinked_folder_fails_writing_nothing(
    repo: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (repo / "spec").symlink_to(elsewhere)

    with pytest.raises(SpecCopyFailed, match="'spec' is a symlink"):
        await SpecCopyFiles().put(str(repo), "spec", PUT)
    assert list(elsewhere.iterdir()) == []


async def test_putting_a_file_that_would_leave_the_folder_fails(repo: Path) -> None:
    with pytest.raises(SpecCopyFailed, match="would leave the copy's directory"):
        await SpecCopyFiles().put(str(repo), "spec", {"spec/../escape.py": "x\n"})
    assert not (repo / "escape.py").exists()


def make_variant_source(tmp_path: Path) -> Path:
    source = tmp_path / "spec-copy"
    (source / "bug-regression").mkdir(parents=True)
    (source / "bug-regression" / "test_parse.py").write_text("proof\n")
    (source / "fixtures").mkdir()
    (source / "fixtures" / "image.png").write_bytes(BINARY)
    (source / "linked.png").symlink_to("fixtures/image.png")
    return source


VARIANT = HiddenVariant(
    "F1",
    "spec",
    {"spec/bug-regression/test_parse_edge.py": "variant\n"},
    ("spec/bug-regression/test_parse.py",),
)


async def test_a_variants_copy_holds_the_folder_less_the_proofs_files_and_the_variants(
    tmp_path: Path,
) -> None:
    source, copy = make_variant_source(tmp_path), tmp_path / "hidden"
    copy.mkdir()

    await SpecCopyFiles().write_variant(str(copy), str(source), VARIANT)

    assert (copy / "bug-regression" / "test_parse_edge.py").read_text() == "variant\n"
    assert not (copy / "bug-regression" / "test_parse.py").exists()
    assert (copy / "fixtures" / "image.png").read_bytes() == BINARY
    assert os.readlink(copy / "linked.png") == "fixtures/image.png"
    assert (source / "bug-regression" / "test_parse.py").read_text() == "proof\n"
    assert not (source / "bug-regression" / "test_parse_edge.py").exists()


async def test_a_variants_copy_over_a_missing_folder_holds_only_the_variant(
    tmp_path: Path,
) -> None:
    copy = tmp_path / "hidden"
    copy.mkdir()

    await SpecCopyFiles().write_variant(str(copy), str(tmp_path / "absent"), VARIANT)

    assert [str(path.relative_to(copy)) for path in copy.rglob("*")] == [
        "bug-regression",
        "bug-regression/test_parse_edge.py",
    ]


async def test_a_variants_copy_never_follows_a_symlinked_folder(tmp_path: Path) -> None:
    outside, copy = tmp_path / "outside", tmp_path / "hidden"
    outside.mkdir()
    (outside / "secret").write_text("key\n")
    copy.mkdir()
    (tmp_path / "linked").symlink_to(outside)

    await SpecCopyFiles().write_variant(str(copy), str(tmp_path / "linked"), VARIANT)

    assert not (copy / "secret").exists()


async def test_a_variant_file_that_would_leave_the_copy_fails_it(tmp_path: Path) -> None:
    copy = tmp_path / "hidden"
    copy.mkdir()
    variant = HiddenVariant("F1", "spec", {"spec/../../escape.py": "x\n"})

    with pytest.raises(SpecCopyFailed, match="Couldn't write the copy of spec for F1's hidden"):
        await SpecCopyFiles().write_variant(str(copy), str(tmp_path / "absent"), variant)
    assert not (tmp_path / "escape.py").exists()


async def test_a_hidden_sets_files_are_written_by_their_paths_readable(tmp_path: Path) -> None:
    files = {"test_x.py": "made up\n", "cases/test_y.py": "also made up\n"}

    await SpecCopyFiles().write_hidden(str(tmp_path), files)

    assert (tmp_path / "test_x.py").read_text() == "made up\n"
    assert (tmp_path / "cases" / "test_y.py").read_text() == "also made up\n"
    assert stat.S_IMODE((tmp_path / "test_x.py").stat().st_mode) == READABLE_FILE


async def test_a_hidden_file_that_would_leave_the_directory_fails_writing_nothing_outside(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "hidden"
    directory.mkdir()

    with pytest.raises(SpecCopyFailed, match="would leave the copy's directory") as raised:
        await SpecCopyFiles().write_hidden(str(directory), {"../x": "SECRET-TEXT"})
    assert not (tmp_path / "x").exists()
    assert "SECRET-TEXT" not in str(raised.value)


async def test_a_hidden_file_through_a_symlink_fails_writing_nothing_outside(
    tmp_path: Path,
) -> None:
    directory, outside = tmp_path / "hidden", tmp_path / "outside"
    directory.mkdir()
    outside.mkdir()
    (directory / "linked").symlink_to(outside)

    with pytest.raises(SpecCopyFailed, match="would pass through the symlink 'linked'") as raised:
        await SpecCopyFiles().write_hidden(str(directory), {"linked/x.py": "SECRET-TEXT"})
    assert list(outside.iterdir()) == []
    assert "SECRET-TEXT" not in str(raised.value)
