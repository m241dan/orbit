"""Tests for storing the files messages carry in the workspace, against real directories and a
throwaway git repository."""

from datetime import date
from pathlib import Path

import pytest

from orbit.agent.application.ports import StoredUpload, Upload, UploadFailed
from orbit.agent.external.file_uploads import EXCLUDE_COMMENT, FileUploads
from orbit.agent.external.whole_files import write_whole_bytes
from tests.git_repo import init_repo

DAY = date(2026, 12, 10)

SPEC = Upload("spec.md", b"# Spec\n\nBuild it.\n")


def uploads_dir(root: Path) -> Path:
    return root / ".orbit" / "uploads"


async def test_a_file_is_stored_byte_identical_under_its_dated_name(tmp_path: Path) -> None:
    stored = await FileUploads(str(tmp_path)).store([SPEC], DAY)
    assert stored == (StoredUpload("2026-12-10-spec.md"),)
    assert (uploads_dir(tmp_path) / "2026-12-10-spec.md").read_bytes() == SPEC.data


async def test_a_second_file_of_the_same_name_the_same_day_is_numbered(tmp_path: Path) -> None:
    uploads = FileUploads(str(tmp_path))
    await uploads.store([SPEC], DAY)
    assert await uploads.store([SPEC, SPEC], DAY) == (
        StoredUpload("2026-12-10-spec-2.md"),
        StoredUpload("2026-12-10-spec-3.md"),
    )


async def test_a_pdfs_text_is_stored_beside_it(tmp_path: Path) -> None:
    stored = await FileUploads(str(tmp_path)).store([Upload("a.pdf", b"%PDF-", "Hello")], DAY)
    assert stored == (StoredUpload("2026-12-10-a.pdf", "2026-12-10-a.pdf.txt"),)
    assert (uploads_dir(tmp_path) / "2026-12-10-a.pdf.txt").read_text() == "Hello"


async def test_the_repository_ignores_the_uploads_with_one_line_however_many_stores(
    tmp_path: Path,
) -> None:
    root = init_repo(tmp_path / "repo")
    uploads = FileUploads(str(root))
    await uploads.store([SPEC], DAY)
    await uploads.store([SPEC], DAY)
    lines = (root / ".git" / "info" / "exclude").read_text().splitlines()
    assert lines.count(".orbit/uploads/") == 1
    assert lines[-2:] == [EXCLUDE_COMMENT, ".orbit/uploads/"]


async def test_a_repository_without_an_exclude_file_gets_one(tmp_path: Path) -> None:
    root = init_repo(tmp_path / "repo")
    (root / ".git" / "info" / "exclude").unlink()
    await FileUploads(str(root)).store([SPEC], DAY)
    exclude = (root / ".git" / "info" / "exclude").read_text()
    assert exclude == f"{EXCLUDE_COMMENT}\n.orbit/uploads/\n"


async def test_outside_a_repository_nothing_is_excluded(tmp_path: Path) -> None:
    await FileUploads(str(tmp_path)).store([SPEC], DAY)
    assert not (tmp_path / ".git").exists()


async def test_a_failed_second_write_removes_the_first_and_fails(tmp_path: Path) -> None:
    writes: list[Path] = []

    def write_once(path: Path, data: bytes) -> None:
        writes.append(path)
        if len(writes) > 1:
            raise OSError("No space left on device")
        write_whole_bytes(path, data)

    uploads = FileUploads(str(tmp_path), write_once)
    with pytest.raises(UploadFailed, match="No space left on device"):
        await uploads.store([SPEC, Upload("b.md", b"b")], DAY)
    assert list(uploads_dir(tmp_path).iterdir()) == []


async def test_an_uploads_directory_that_cant_be_made_fails(tmp_path: Path) -> None:
    (tmp_path / ".orbit").write_text("a file, not a directory")
    with pytest.raises(UploadFailed, match="Couldn't store the attachments"):
        await FileUploads(str(tmp_path)).store([SPEC], DAY)


async def test_removing_stored_files_removes_each_with_its_text(tmp_path: Path) -> None:
    uploads = FileUploads(str(tmp_path))
    pdf = Upload("a.pdf", b"%PDF", "Hello")
    stored = await uploads.store([SPEC, pdf], DAY)
    await uploads.store([SPEC], DAY)
    await uploads.remove(stored)
    assert sorted(path.name for path in uploads_dir(tmp_path).iterdir()) == ["2026-12-10-spec-2.md"]


async def test_removing_files_already_gone_skips_them(tmp_path: Path) -> None:
    uploads = FileUploads(str(tmp_path))
    await uploads.remove([StoredUpload("2026-12-10-gone.md", "2026-12-10-gone.md.txt")])
    assert not uploads_dir(tmp_path).exists()


async def test_files_that_cant_be_removed_fail_naming_the_directory(tmp_path: Path) -> None:
    uploads = FileUploads(str(tmp_path))
    [stored] = await uploads.store([SPEC], DAY)
    (uploads_dir(tmp_path) / stored.name).unlink()
    (uploads_dir(tmp_path) / stored.name).mkdir()
    with pytest.raises(UploadFailed, match=r"Couldn't remove the attachments in .*uploads"):
        await uploads.remove([stored])
