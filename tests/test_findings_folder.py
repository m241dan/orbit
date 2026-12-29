import os
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from orbit.agent.application.ports import FindingsUnread, ReadFindingsFolder
from orbit.agent.domain.background_findings import (
    MAX_FINDING_BYTES,
    MAX_FINDING_FILES,
    NO_FINDINGS,
    FindingFile,
    FindingsRead,
    is_temporary_name,
    parse_finding,
    parse_finding_key,
)
from orbit.agent.external import findings_folder
from orbit.agent.external.findings_folder import read_findings_folder

_FILE_NAMES = st.one_of(
    st.from_regex(r"[a-z0-9-]{1,64}\.md", fullmatch=True),
    st.text(st.sampled_from("aZ9-_.mdé "), min_size=1, max_size=20),
    st.text(st.characters(codec="utf-8", exclude_characters="/\x00"), min_size=1, max_size=20),
).filter(lambda name: name not in (".", ".."))

_CONTENTS = st.one_of(st.binary(max_size=40), st.text(max_size=40).map(str.encode))


def write_findings(folder: Path, *names: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text(f"Title {name}\nbody\n")


def finding(name: str) -> FindingFile:
    return FindingFile(name.removesuffix(".md"), f"Title {name}", f"Title {name}\nbody\n")


def find_valid_keys(contents: dict[str, bytes]) -> set[str]:
    return {
        key
        for name, data in contents.items()
        if (key := parse_finding_key(name)) is not None and parse_finding(key, data) is not None
    }


def find_skipped_names(contents: dict[str, bytes], keys: set[str]) -> set[str]:
    return {
        name
        for name in contents
        if not is_temporary_name(name) and parse_finding_key(name) not in keys
    }


def test_read_findings_folder_is_a_read_findings_folder_port() -> None:
    reader: ReadFindingsFolder = read_findings_folder

    assert reader is read_findings_folder


def test_the_findings_in_a_folder_are_read_ordered_by_key(tmp_path: Path) -> None:
    write_findings(tmp_path / "findings", "b.md", "a.md")

    read = read_findings_folder(str(tmp_path / "findings"))

    assert read == FindingsRead((finding("a.md"), finding("b.md")), (), "whole")


def test_symlinks_directories_other_names_and_oversized_files_are_skipped_and_named(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "findings"
    write_findings(folder, "a.md")
    write_findings(tmp_path, "target.md")
    (folder / "c.md").symlink_to(tmp_path / "target.md")
    (folder / "d.md").mkdir()
    (folder / "e.txt").write_text("Title\n")
    (folder / "f.md").write_bytes(b"T" * (MAX_FINDING_BYTES + 1))

    read = read_findings_folder(str(folder))

    assert read == FindingsRead((finding("a.md"),), ("c.md", "d.md", "e.txt", "f.md"), "whole")


def test_a_fifo_named_as_a_finding_is_skipped_without_blocking(tmp_path: Path) -> None:
    folder = tmp_path / "findings"
    folder.mkdir()
    os.mkfifo(folder / "pipe.md")

    assert read_findings_folder(str(folder)) == FindingsRead((), ("pipe.md",), "whole")


def test_a_temporary_file_is_neither_read_nor_named(tmp_path: Path) -> None:
    write_findings(tmp_path / "findings", ".g.md.tmp")

    assert read_findings_folder(str(tmp_path / "findings")) == NO_FINDINGS


@pytest.mark.parametrize("missing", ["kept/findings", "findings"])
def test_a_missing_folder_is_an_empty_whole_read(tmp_path: Path, missing: str) -> None:
    assert read_findings_folder(str(tmp_path / missing)) == NO_FINDINGS


def test_a_findings_folder_that_is_a_symlink_reads_nothing_and_is_named(tmp_path: Path) -> None:
    write_findings(tmp_path / "elsewhere", "a.md")
    (tmp_path / "findings").symlink_to(tmp_path / "elsewhere")

    read = read_findings_folder(str(tmp_path / "findings"))

    assert read == FindingsRead((), ("findings",), "whole")


def test_a_kept_folder_that_is_a_file_reads_nothing_and_names_the_findings(
    tmp_path: Path,
) -> None:
    (tmp_path / "kept").write_text("not a folder")

    read = read_findings_folder(str(tmp_path / "kept" / "findings"))

    assert read == FindingsRead((), ("findings",), "whole")


def test_a_findings_file_in_place_of_the_folder_reads_nothing_and_is_named(
    tmp_path: Path,
) -> None:
    (tmp_path / "findings").write_text("not a folder")

    read = read_findings_folder(str(tmp_path / "findings"))

    assert read == FindingsRead((), ("findings",), "whole")


def test_more_files_than_the_limit_reads_the_first_by_name_and_is_cut(tmp_path: Path) -> None:
    names = [f"f{number:03}.md" for number in range(MAX_FINDING_FILES + 1)]
    write_findings(tmp_path / "findings", *names)

    read = read_findings_folder(str(tmp_path / "findings"))

    assert [each.key for each in read.findings] == [
        name.removesuffix(".md") for name in names[:MAX_FINDING_FILES]
    ]
    assert (read.skipped, read.extent) == ((), "cut")


def test_a_file_deleted_between_listing_and_reading_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "findings"
    write_findings(folder, "a.md", "b.md")
    listed = findings_folder._list_entries

    def list_then_delete(descriptor: int) -> dict[str, bool]:
        entries = listed(descriptor)
        (folder / "b.md").unlink()
        return entries

    monkeypatch.setattr(findings_folder, "_list_entries", list_then_delete)

    read = read_findings_folder(str(folder))

    assert read == FindingsRead((finding("a.md"),), ("b.md",), "whole")


def test_a_file_swapped_for_a_symlink_between_listing_and_reading_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "findings"
    write_findings(folder, "a.md")
    write_findings(tmp_path, "target.md")
    listed = findings_folder._list_entries

    def list_then_swap(descriptor: int) -> dict[str, bool]:
        entries = listed(descriptor)
        (folder / "a.md").unlink()
        (folder / "a.md").symlink_to(tmp_path / "target.md")
        return entries

    monkeypatch.setattr(findings_folder, "_list_entries", list_then_swap)

    assert read_findings_folder(str(folder)) == FindingsRead((), ("a.md",), "whole")


def test_a_file_that_fails_as_it_is_read_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_findings(tmp_path / "findings", "a.md")

    def fail(descriptor: int) -> bool:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(findings_folder, "_is_regular", fail)

    assert read_findings_folder(str(tmp_path / "findings")) == FindingsRead((), ("a.md",), "whole")


def test_a_folder_that_cant_be_listed_is_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "findings").mkdir()

    def refuse(descriptor: int) -> dict[str, bool]:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(findings_folder, "_list_entries", refuse)

    with pytest.raises(FindingsUnread, match=r"Couldn.t list .*findings"):
        read_findings_folder(str(tmp_path / "findings"))


def test_a_folder_that_cant_be_opened_is_unread(tmp_path: Path) -> None:
    unopenable = tmp_path / ("n" * 300)

    with pytest.raises(FindingsUnread, match="Couldn't open"):
        read_findings_folder(str(unopenable))


@settings(database=None, max_examples=50)
@given(st.dictionaries(_FILE_NAMES, _CONTENTS, max_size=6))
def test_any_folder_of_files_reads_without_raising_as_findings_named_by_their_keys(
    contents: dict[str, bytes],
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        for name, data in contents.items():
            (Path(folder) / name).write_bytes(data)

        read = read_findings_folder(folder)

    keys = find_valid_keys(contents)
    assert {finding.key for finding in read.findings} == keys
    assert set(read.skipped) == find_skipped_names(contents, keys)
    assert read.extent == "whole"
    assert all(each.text.encode() == contents[f"{each.key}.md"] for each in read.findings)
