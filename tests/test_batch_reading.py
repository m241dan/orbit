from collections.abc import Callable

from orbit.protocol.batches import BatchFileError, BatchSpec, read_batch
from tests.os_errors import DENIED, deny

BATCH = """\
name = "bug-sweep"
repos = "lists/repos.txt"
hub = "hub"

[[stages]]
title = "Map"
goal = "Map it."
done = "Mapped."
"""


def read_from(files: dict[str, str | bytes]) -> Callable[[str], str]:
    def read_text(path: str) -> str:
        if path not in files:
            raise FileNotFoundError(2, "No such file or directory", path)
        content = files[path]
        return content.decode() if isinstance(content, bytes) else content

    return read_text


def expand_user(path: str) -> str:
    return "/home/me" + path[1:] if path.startswith("~") else path


def read(files: dict[str, str | bytes], path: str = "batch.toml") -> BatchSpec | BatchFileError:
    return read_batch(path, "/work", read_from(files), expand_user)


def messages(result: BatchSpec | BatchFileError) -> list[str]:
    assert isinstance(result, BatchFileError)
    return [problem.message for problem in result.problems]


def test_a_good_file_is_read_with_its_entries_and_hub_made_absolute() -> None:
    spec = read({"/work/batch.toml": BATCH, "/work/lists/repos.txt": "one\n/abs/two\n"})

    assert isinstance(spec, BatchSpec)
    assert spec.repos == ("/work/lists/one", "/abs/two")
    assert spec.hub == "/work/hub"


def test_a_relative_batch_file_anchors_its_list_and_entries_from_the_base() -> None:
    files: dict[str, str | bytes] = {
        "/work/sub/batch.toml": BATCH,
        "/work/sub/lists/repos.txt": "../one\n./two\n",
    }

    spec = read(files, "./sub/batch.toml")

    assert isinstance(spec, BatchSpec)
    assert spec.repos == ("/work/sub/lists/../one", "/work/sub/lists/two")
    assert spec.hub == "/work/sub/hub"


def test_a_tilde_is_expanded_in_the_batch_file_the_list_and_entries() -> None:
    batch = BATCH.replace('"lists/repos.txt"', '"~/repos.txt"').replace('"hub"', '"~/hub"')
    files: dict[str, str | bytes] = {
        "/home/me/batch.toml": batch,
        "/home/me/repos.txt": "~/x\n",
    }

    spec = read(files, "~/batch.toml")

    assert isinstance(spec, BatchSpec)
    assert spec.repos == ("/home/me/x",)
    assert spec.hub == "/home/me/hub"


def test_an_other_scheme_entry_is_left_alone_for_the_rules_to_refuse() -> None:
    entries = "https://example.com/a.git\ngit@host:b.git\nftp://example.com/c\n"
    files: dict[str, str | bytes] = {
        "/work/batch.toml": BATCH,
        "/work/lists/repos.txt": entries,
    }

    result = read(files)

    assert isinstance(result, BatchFileError)
    assert result.kind == "invalid"
    assert any("ftp://example.com/c" in message for message in messages(result))


def test_url_entries_stay_as_they_are() -> None:
    entries = "https://example.com/a.git\ngit@host:b.git\n"
    files: dict[str, str | bytes] = {"/work/batch.toml": BATCH, "/work/lists/repos.txt": entries}

    spec = read(files)

    assert isinstance(spec, BatchSpec)
    assert spec.repos == ("https://example.com/a.git", "git@host:b.git")


def test_an_unreadable_batch_file_is_refused_as_unreadable() -> None:
    result = read({})

    assert isinstance(result, BatchFileError)
    assert result.kind == "unreadable"
    [message] = messages(result)
    assert message.startswith("Can't read the batch file /work/batch.toml: ")


def test_a_batch_file_that_is_not_text_is_refused_as_unreadable() -> None:
    result = read({"/work/batch.toml": b"\xff\xfe"})

    assert isinstance(result, BatchFileError)
    assert result.kind == "unreadable"
    assert messages(result) == ["Can't read the batch file /work/batch.toml: it isn't UTF-8"]


def test_a_batch_file_it_may_not_read_names_it_once_with_the_bare_reason() -> None:
    def read_denied(path: str) -> str:
        raise deny(path)

    result = read_batch("batch.toml", "/work", read_denied, expand_user)

    assert isinstance(result, BatchFileError)
    assert result.kind == "unreadable"
    assert messages(result) == [f"Can't read the batch file /work/batch.toml: {DENIED}"]


def test_a_batch_file_that_is_not_toml_is_refused_as_not_toml() -> None:
    result = read({"/work/batch.toml": "name = = 1"})

    assert isinstance(result, BatchFileError)
    assert result.kind == "not_toml"


def test_an_unreadable_repository_list_makes_the_batch_invalid() -> None:
    result = read({"/work/batch.toml": BATCH})

    assert isinstance(result, BatchFileError)
    assert result.kind == "invalid"
    [message] = messages(result)
    assert message.startswith("Can't read the repository list /work/lists/repos.txt: ")


def test_a_repository_list_that_is_not_text_makes_the_batch_invalid() -> None:
    result = read({"/work/batch.toml": BATCH, "/work/lists/repos.txt": b"\xff"})

    assert isinstance(result, BatchFileError)
    assert result.kind == "invalid"


def test_a_batch_breaking_a_rule_is_refused_with_its_problems() -> None:
    result = read({"/work/batch.toml": 'name = "x"\nrepos = "r"\n', "/work/r": "one\n"})

    assert isinstance(result, BatchFileError)
    assert result.kind == "invalid"
