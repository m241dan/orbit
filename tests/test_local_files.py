"""The files on the TUI's machine that the prompt's ``@`` tokens attach: the disk's, relative to
the working directory with ``~`` expanded, and the in-memory stand-in, which both keep the same
contract."""

import base64
from pathlib import Path

import pytest

from orbit.tui.local_files import DiskFiles
from orbit.tui.view.attaching import FileUnreadable, LocalFiles
from tests.local_files_fakes import MemoryFiles

SPEC = b"# Spec\n"


def on_disk(root: Path, monkeypatch: pytest.MonkeyPatch) -> DiskFiles:
    """The disk, working in ``root``, which holds ``spec.md`` and ``docs/notes.md``."""
    (root / "docs").mkdir()
    (root / "spec.md").write_bytes(SPEC)
    (root / "docs" / "notes.md").write_bytes(b"n")
    monkeypatch.chdir(root)
    return DiskFiles()


def in_memory() -> MemoryFiles:
    """Memory, holding ``spec.md`` and ``docs/notes.md``."""
    files = MemoryFiles()
    files.contents = {"spec.md": SPEC, "docs/notes.md": b"n"}
    files.folders = {"": ("docs/", "spec.md"), "docs": ("notes.md",)}
    return files


@pytest.fixture(params=["disk", "memory"])
def files(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> LocalFiles:
    return on_disk(tmp_path, monkeypatch) if request.param == "disk" else in_memory()


async def test_a_file_has_its_size_and_anything_else_none(files: LocalFiles) -> None:
    sizes = await files.find_sizes(["spec.md", "docs/notes.md", "docs", "missing.md"])
    assert sizes == {"spec.md": len(SPEC), "docs/notes.md": 1, "docs": None, "missing.md": None}


async def test_a_file_reads_as_its_content_in_base64(files: LocalFiles) -> None:
    assert await files.read_encoded("spec.md") == base64.b64encode(SPEC).decode("ascii")


async def test_reading_what_isnt_a_file_names_it(files: LocalFiles) -> None:
    with pytest.raises(FileUnreadable, match=r"^missing\.md: "):
        await files.read_encoded("missing.md")


async def test_a_folder_lists_its_entries_folders_with_a_slash(files: LocalFiles) -> None:
    assert sorted(await files.list_names("")) == ["docs/", "spec.md"]
    assert await files.list_names("docs") == ("notes.md",)


async def test_a_folder_that_cant_be_listed_has_no_entries(files: LocalFiles) -> None:
    assert await files.list_names("missing") == ()


async def test_the_disk_expands_the_home_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = on_disk(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path / "docs"))
    assert await files.find_sizes(["~/notes.md"]) == {"~/notes.md": 1}
    assert await files.read_encoded("~/notes.md") == "bg=="
    assert await files.list_names("~") == ("notes.md",)
