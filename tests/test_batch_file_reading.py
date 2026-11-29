"""Reading a batch file and its repository list on the TUI's machine: the entries made absolute
from the list's directory, and the errors for a file missing, not TOML or breaking a rule."""

from pathlib import Path

import pytest

from orbit.protocol.batches import BatchFileError, BatchSpec
from orbit.tui.batch_files import read_batch_file

BATCH = """\
name = "bug-sweep"
repos = "lists/repos.txt"
hub = "hub"

[[stages]]
title = "Map"
goal = "Map it."
done = "Mapped."
"""


def written(
    tmp_path: Path, batch: str = BATCH, repos: str | None = "one\n# no\n\n/abs/two\n"
) -> Path:
    """The batch file ``batch`` in ``tmp_path``, with the repository list ``repos``, if any."""
    if repos is not None:
        (tmp_path / "lists").mkdir()
        (tmp_path / "lists" / "repos.txt").write_text(repos)
    file = tmp_path / "batch.toml"
    file.write_text(batch)
    return file


def problems(read: BatchSpec | BatchFileError) -> list[str]:
    assert isinstance(read, BatchFileError)
    return [problem.message for problem in read.problems]


def test_entries_are_made_absolute_from_the_list_and_the_hub_from_the_file(
    tmp_path: Path,
) -> None:
    spec = read_batch_file(written(tmp_path, repos="one\nhttps://example.com/r.git\n/abs/two\n"))
    assert isinstance(spec, BatchSpec)
    assert spec.repos == (
        str(tmp_path / "lists" / "one"),
        "https://example.com/r.git",
        "/abs/two",
    )
    assert spec.hub == str(tmp_path / "hub")


def test_a_relative_batch_file_is_read_from_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written(tmp_path, BATCH.replace('hub = "hub"\n', ""))
    monkeypatch.chdir(tmp_path)
    spec = read_batch_file(Path("batch.toml"))
    assert isinstance(spec, BatchSpec)
    assert spec.hub is None
    assert spec.repos[0] == str(tmp_path / "lists" / "one")


def test_a_missing_batch_file_says_it_cannot_be_read(tmp_path: Path) -> None:
    [message] = problems(read_batch_file(tmp_path / "gone.toml"))
    assert message.startswith(f"Can't read the batch file {tmp_path / 'gone.toml'}: ")


def test_a_missing_repository_list_says_it_cannot_be_read(tmp_path: Path) -> None:
    [message] = problems(read_batch_file(written(tmp_path, repos=None)))
    assert message.startswith("Can't read the repository list ")


def test_a_file_that_is_not_toml_says_so(tmp_path: Path) -> None:
    read = read_batch_file(written(tmp_path, "name = = 1"))
    assert isinstance(read, BatchFileError)
    assert read.kind == "not_toml"


def test_a_stage_missing_done_is_refused_naming_it(tmp_path: Path) -> None:
    [message] = problems(
        read_batch_file(written(tmp_path, BATCH.replace('done = "Mapped."\n', "")))
    )
    assert "Map" in message


def test_a_batch_file_naming_no_repository_list_says_so(tmp_path: Path) -> None:
    [message] = problems(read_batch_file(written(tmp_path, 'name = "x"\n', repos=None)))
    assert message.startswith("repos must name the repository list file")
