import asyncio
import threading
from datetime import date
from pathlib import Path

import pytest

from orbit.agent.application.ports import StoredUpload, Upload, UploadFailed
from orbit.agent.domain.uploads import name_pdf_text
from orbit.agent.external.file_uploads import (
    EXCLUDE_COMMENT,
    FileUploads,
    Write,
    make_uploads,
)
from orbit.agent.external.whole_files import create_whole_bytes
from tests.git_repo import git, init_repo
from tests.os_errors import DENIED, deny

DAY = date(2026, 12, 10)

SPEC = Upload("spec.md", b"# Spec\n\nBuild it.\n")


def uploads_dir(root: Path) -> Path:
    return root / ".orbit" / "uploads"


def write_after_another(name: str, data: bytes) -> Write:
    """Creates files as orbit does, but first has another store create ``name`` with ``data``,
    as if it got there after the listing."""

    def write(path: Path, content: bytes) -> None:
        if path.name == name and not path.exists():
            path.write_bytes(data)
        create_whole_bytes(path, content)

    return write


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
    assert stored[0].text == name_pdf_text(stored[0].name)


async def test_concurrent_stores_of_one_name_each_keep_their_own_file(tmp_path: Path) -> None:
    arrived = threading.Barrier(2, timeout=5)
    waited: set[int] = set()

    def write_together(path: Path, data: bytes) -> None:
        if threading.get_ident() not in waited:
            waited.add(threading.get_ident())
            arrived.wait()
        create_whole_bytes(path, data)

    uploads = FileUploads(str(tmp_path), write_together)
    first, second = await asyncio.gather(
        uploads.store([Upload("spec.md", b"first")], DAY),
        uploads.store([Upload("spec.md", b"second")], DAY),
    )
    assert {first[0].name, second[0].name} == {"2026-12-10-spec.md", "2026-12-10-spec-2.md"}
    assert (uploads_dir(tmp_path) / first[0].name).read_bytes() == b"first"
    assert (uploads_dir(tmp_path) / second[0].name).read_bytes() == b"second"


async def test_a_file_made_after_the_listing_is_kept_and_the_next_name_used(
    tmp_path: Path,
) -> None:
    uploads = FileUploads(str(tmp_path), write_after_another("2026-12-10-spec.md", b"other"))
    assert await uploads.store([SPEC], DAY) == (StoredUpload("2026-12-10-spec-2.md"),)
    assert (uploads_dir(tmp_path) / "2026-12-10-spec.md").read_bytes() == b"other"
    assert (uploads_dir(tmp_path) / "2026-12-10-spec-2.md").read_bytes() == SPEC.data


async def test_a_pdf_whose_text_name_is_taken_after_the_listing_moves_to_the_next_name(
    tmp_path: Path,
) -> None:
    write = write_after_another("2026-12-10-a.pdf.txt", b"other")
    stored = await FileUploads(str(tmp_path), write).store([Upload("a.pdf", b"%PDF-", "Hi")], DAY)
    assert stored == (StoredUpload("2026-12-10-a-2.pdf", "2026-12-10-a-2.pdf.txt"),)
    assert sorted(path.name for path in uploads_dir(tmp_path).iterdir()) == [
        "2026-12-10-a-2.pdf",
        "2026-12-10-a-2.pdf.txt",
        "2026-12-10-a.pdf.txt",
    ]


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


async def test_an_exclude_file_that_cant_be_read_fails_the_store(tmp_path: Path) -> None:
    root = init_repo(tmp_path / "repo")
    (root / ".git" / "info" / "exclude").write_bytes(b"# \xff\n")
    with pytest.raises(UploadFailed, match=r"Couldn't store the attachments in .*uploads: .*utf-8"):
        await FileUploads(str(root)).store([SPEC], DAY)
    assert not uploads_dir(root).exists()


async def test_a_second_store_leaves_the_exclude_file_byte_for_byte_unchanged(
    tmp_path: Path,
) -> None:
    root = init_repo(tmp_path / "repo")
    exclude = root / ".git" / "info" / "exclude"
    uploads = FileUploads(str(root))
    await uploads.store([SPEC], DAY)
    first = exclude.read_bytes()
    await uploads.store([SPEC], DAY)
    assert exclude.read_bytes() == first
    assert first.decode().splitlines().count(".orbit/uploads/") == 1


async def test_a_symlinked_exclude_file_fails_the_store_leaving_its_target_alone(
    tmp_path: Path,
) -> None:
    root = init_repo(tmp_path / "repo")
    target = tmp_path / "outside"
    target.write_text("mine\n")
    exclude = root / ".git" / "info" / "exclude"
    exclude.unlink()
    exclude.symlink_to(target)
    with pytest.raises(
        UploadFailed, match=r"Couldn't store the attachments in .*uploads: .*exclude.*symlink"
    ):
        await FileUploads(str(root)).store([SPEC], DAY)
    assert target.read_text() == "mine\n"
    assert not uploads_dir(root).exists()


async def test_a_symlinked_info_directory_fails_the_store_leaving_its_target_alone(
    tmp_path: Path,
) -> None:
    root = init_repo(tmp_path / "repo")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "exclude").write_text("mine\n")
    info = root / ".git" / "info"
    (info / "exclude").unlink()
    info.rmdir()
    info.symlink_to(outside, target_is_directory=True)
    with pytest.raises(UploadFailed, match="symlink"):
        await FileUploads(str(root)).store([SPEC], DAY)
    assert (outside / "exclude").read_text() == "mine\n"
    assert not uploads_dir(root).exists()


async def test_a_worktrees_store_excludes_the_uploads_in_its_shared_git_directory(
    repo: Path, tmp_path: Path
) -> None:
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "--quiet", "--detach", str(linked))
    await FileUploads(str(linked)).store([SPEC], DAY)
    exclude = (repo / ".git" / "info" / "exclude").read_text()
    assert exclude.splitlines()[-2:] == [EXCLUDE_COMMENT, ".orbit/uploads/"]


async def test_outside_a_repository_nothing_is_excluded(tmp_path: Path) -> None:
    await FileUploads(str(tmp_path)).store([SPEC], DAY)
    assert not (tmp_path / ".git").exists()


async def test_a_failed_second_write_removes_the_first_and_fails(tmp_path: Path) -> None:
    writes: list[Path] = []

    def write_once(path: Path, data: bytes) -> None:
        writes.append(path)
        if len(writes) > 1:
            raise deny(path)
        create_whole_bytes(path, data)

    uploads = FileUploads(str(tmp_path), write_once)
    with pytest.raises(UploadFailed) as failed:
        await uploads.store([SPEC, Upload("b.md", b"b")], DAY)
    assert str(failed.value) == (
        f"Couldn't store the attachments in {uploads_dir(tmp_path)}: {DENIED}"
    )
    assert list(uploads_dir(tmp_path).iterdir()) == []


async def test_a_failed_store_removes_only_the_files_it_created(tmp_path: Path) -> None:
    another = write_after_another("2026-12-10-spec.md", b"other")

    def write_then_fail(path: Path, data: bytes) -> None:
        if path.name == "2026-12-10-b.md":
            raise OSError("No space left on device")
        another(path, data)

    uploads = FileUploads(str(tmp_path), write_then_fail)
    with pytest.raises(UploadFailed, match="No space left on device"):
        await uploads.store([SPEC, Upload("b.md", b"b")], DAY)
    assert [path.name for path in uploads_dir(tmp_path).iterdir()] == ["2026-12-10-spec.md"]
    assert (uploads_dir(tmp_path) / "2026-12-10-spec.md").read_bytes() == b"other"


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


async def test_a_store_through_a_symlinked_orbit_directory_fails_writing_nothing(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / ".orbit").symlink_to(outside)
    with pytest.raises(UploadFailed, match="symlink"):
        await FileUploads(str(tmp_path / "project")).store([SPEC], DAY)
    assert list(outside.iterdir()) == []


async def test_a_store_through_a_symlinked_uploads_directory_fails_writing_nothing(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "project" / ".orbit").mkdir(parents=True)
    uploads_dir(tmp_path / "project").symlink_to(outside)
    with pytest.raises(UploadFailed, match="symlink"):
        await FileUploads(str(tmp_path / "project")).store([SPEC], DAY)
    assert list(outside.iterdir()) == []


async def test_removing_through_a_symlinked_uploads_directory_fails_removing_nothing(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "2026-12-10-spec.md").write_text("theirs")
    (tmp_path / "project" / ".orbit").mkdir(parents=True)
    uploads_dir(tmp_path / "project").symlink_to(outside)
    with pytest.raises(UploadFailed, match="Couldn't remove the attachments"):
        await FileUploads(str(tmp_path / "project")).remove([StoredUpload("2026-12-10-spec.md")])
    assert (outside / "2026-12-10-spec.md").read_text() == "theirs"


async def test_a_missing_uploads_directory_is_made_and_found(tmp_path: Path) -> None:
    assert await make_uploads(str(tmp_path)) == str(uploads_dir(tmp_path))
    assert uploads_dir(tmp_path).is_dir()


async def test_an_uploads_directory_already_there_is_kept_as_it_is(tmp_path: Path) -> None:
    uploads_dir(tmp_path).mkdir(parents=True)
    (uploads_dir(tmp_path) / "2026-12-14-spec.md").write_text("# Spec")
    assert await make_uploads(str(tmp_path)) == str(uploads_dir(tmp_path))
    assert (uploads_dir(tmp_path) / "2026-12-14-spec.md").read_text() == "# Spec"


async def test_no_uploads_directory_is_made_through_a_symlinked_orbit(tmp_path: Path) -> None:
    (tmp_path / "outside").mkdir()
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / ".orbit").symlink_to(tmp_path / "outside")
    assert await make_uploads(str(tmp_path / "project")) is None
    assert list((tmp_path / "outside").iterdir()) == []


async def test_a_symlinked_uploads_directory_isnt_made_or_found(tmp_path: Path) -> None:
    (tmp_path / "outside").mkdir()
    (tmp_path / "project" / ".orbit").mkdir(parents=True)
    uploads_dir(tmp_path / "project").symlink_to(tmp_path / "outside")
    assert await make_uploads(str(tmp_path / "project")) is None


async def test_an_uploads_file_that_isnt_a_directory_isnt_made_or_found(tmp_path: Path) -> None:
    (tmp_path / ".orbit").mkdir()
    uploads_dir(tmp_path).write_text("a file")
    assert await make_uploads(str(tmp_path)) is None
    assert uploads_dir(tmp_path).read_text() == "a file"


async def test_no_uploads_directory_is_made_under_an_orbit_file(tmp_path: Path) -> None:
    (tmp_path / ".orbit").write_text("a file")
    assert await make_uploads(str(tmp_path)) is None


async def test_an_uploads_directory_in_a_root_that_cant_be_looked_at_isnt_made(
    tmp_path: Path,
) -> None:
    assert await make_uploads(str(tmp_path / ("x" * 300))) is None
