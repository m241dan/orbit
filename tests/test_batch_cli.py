"""``orbit batch init`` and ``orbit batch check``, and the paths they read on this machine."""

from pathlib import Path

from pytest import MonkeyPatch
from typer.testing import CliRunner, Result

from orbit.agent.external.batch_paths import (
    make_path_absolute,
    make_paths_absolute,
    read_path_facts,
)
from orbit.cli import app
from orbit.cli.batch import BATCH_TEMPLATE
from orbit.protocol.batches import BatchSpec
from tests.git_repo import commit_file, git, init_repo

runner = CliRunner()


def _batch(*args: str) -> Result:
    return runner.invoke(app, ["batch", *args])


def _without_hub(path: Path) -> None:
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(line for line in lines if not line.startswith(("hub", "handoff"))))


def _repository(path: Path) -> Path:
    root = init_repo(path)
    commit_file(root, "a.txt", "one\n", "start")
    return root


def test_init_writes_the_batch_file_and_repos_list(tmp_path: Path) -> None:
    result = _batch("init", str(tmp_path / "batch.toml"))

    assert result.exit_code == 0, result.output
    assert (tmp_path / "batch.toml").read_text() == BATCH_TEMPLATE
    repos = (tmp_path / "repos.txt").read_text().splitlines()
    assert repos
    assert all(line.startswith("#") for line in repos)


def test_init_keeps_a_repos_list_there_is(tmp_path: Path) -> None:
    (tmp_path / "repos.txt").write_text("/code/one\n")

    _batch("init", str(tmp_path / "batch.toml"))

    assert (tmp_path / "repos.txt").read_text() == "/code/one\n"


def test_init_refuses_to_overwrite_a_batch_file(tmp_path: Path) -> None:
    batch = tmp_path / "batch.toml"
    batch.write_text("mine\n")

    result = _batch("init", str(batch))

    assert result.exit_code == 1
    assert "exists" in result.output
    assert batch.read_text() == "mine\n"


def test_check_on_the_template_refuses_the_empty_list(tmp_path: Path) -> None:
    _batch("init", str(tmp_path / "batch.toml"))

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 1
    assert "error: The repository list is empty; add a path or URL per line." in result.output


def test_check_accepts_the_template_listing_a_repository(tmp_path: Path) -> None:
    _batch("init", str(tmp_path / "batch.toml"))
    _without_hub(tmp_path / "batch.toml")
    _repository(tmp_path / "project")
    (tmp_path / "repos.txt").write_text("project\n")

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 0, result.output
    assert "Batch bug-sweep: 1 repositories, 1 stages." in result.output


def test_check_warns_of_a_missing_path_and_still_exits_0(tmp_path: Path) -> None:
    _batch("init", str(tmp_path / "batch.toml"))
    _without_hub(tmp_path / "batch.toml")
    (tmp_path / "repos.txt").write_text("gone\n")

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 0, result.output
    assert f"warning: {tmp_path / 'gone'} doesn't exist" in result.output


def test_check_refuses_a_hub_that_is_not_a_repository(tmp_path: Path) -> None:
    _batch("init", str(tmp_path / "batch.toml"))
    _repository(tmp_path / "project")
    (tmp_path / "repos.txt").write_text("project\n")

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 1
    assert "error: The hub /home/me/code/findings isn't a git repository." in result.output


def _write_listed_batch(tmp_path: Path, hub: str, entries: str) -> Path:
    _batch("init", str(tmp_path / "batch.toml"))
    batch = tmp_path / "batch.toml"
    batch.write_text(
        batch.read_text()
        .replace('repos = "repos.txt"', 'repos = "lists/repos.txt"')
        .replace('"/home/me/code/findings"', f'"{hub}"')
    )
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "repos.txt").write_text(entries)
    return batch


def test_check_anchors_a_relative_hub_and_entries_apart(tmp_path: Path) -> None:
    batch = _write_listed_batch(tmp_path, "findings", "findings\n")
    _repository(tmp_path / "findings")
    _repository(tmp_path / "lists" / "findings")

    result = _batch("check", str(batch))

    assert result.exit_code == 0, result.output
    assert "is in the repository list" not in result.output


def test_check_anchors_entries_at_the_list_and_the_hub_at_the_batch(tmp_path: Path) -> None:
    batch = _write_listed_batch(tmp_path, "findings", "../project\ngone\n")
    _repository(tmp_path / "findings")
    _repository(tmp_path / "project")

    result = _batch("check", str(batch))

    assert result.exit_code == 0, result.output
    assert f"warning: {tmp_path / 'lists' / 'gone'} doesn't exist" in result.output


def test_check_anchors_an_entry_with_a_scheme_after_a_slash_at_the_list(tmp_path: Path) -> None:
    batch = _write_listed_batch(tmp_path, "findings", "dir/x://y\n")
    _repository(tmp_path / "findings")

    result = _batch("check", str(batch))

    assert result.exit_code == 0, result.output
    assert f"warning: {tmp_path / 'lists' / 'dir' / 'x:' / 'y'} doesn't exist" in result.output


def test_check_refuses_a_missing_repository_list(tmp_path: Path) -> None:
    (tmp_path / "batch.toml").write_text(BATCH_TEMPLATE)

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 1
    assert f"error: Can't read the repository list {tmp_path / 'repos.txt'}" in result.output


def test_check_refuses_a_batch_file_without_repos(tmp_path: Path) -> None:
    (tmp_path / "batch.toml").write_text('name = "x"\n')

    assert _batch("check", str(tmp_path / "batch.toml")).exit_code == 1


def test_check_exits_2_for_a_batch_file_that_is_not_toml(tmp_path: Path) -> None:
    (tmp_path / "batch.toml").write_text("name = \n")

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 2
    assert "error: The batch file isn't TOML" in result.output


def test_check_exits_2_for_a_batch_file_it_cannot_read(tmp_path: Path) -> None:
    result = _batch("check", str(tmp_path / "missing.toml"))

    assert result.exit_code == 2
    assert "Can't read the batch file" in result.output


def test_check_exits_2_for_a_batch_file_that_is_not_text(tmp_path: Path) -> None:
    (tmp_path / "batch.toml").write_bytes(b"\xff\xfe")

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 2
    assert f"Can't read the batch file {tmp_path / 'batch.toml'}" in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_check_refuses_a_repository_list_that_is_not_text(tmp_path: Path) -> None:
    (tmp_path / "batch.toml").write_text(BATCH_TEMPLATE)
    (tmp_path / "repos.txt").write_bytes(b"\xff\xfe")

    result = _batch("check", str(tmp_path / "batch.toml"))

    assert result.exit_code == 1
    assert f"error: Can't read the repository list {tmp_path / 'repos.txt'}" in result.output


def test_path_facts_tell_a_repository_by_its_top_level_and_fingerprint(tmp_path: Path) -> None:
    root = _repository(tmp_path / "project")
    (root / "sub").mkdir()

    facts = read_path_facts(str(root / "sub"))

    assert facts.kind == "repository"
    assert facts.resolved == str(root.resolve())
    assert facts.fingerprint == git(root, "rev-list", "--max-parents=0", "HEAD") + " "


def test_path_facts_tell_missing_paths_and_plain_files_and_directories(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")
    (tmp_path / "plain").mkdir()

    kinds = [read_path_facts(str(tmp_path / name)).kind for name in ("gone", "file", "plain")]

    assert kinds == ["missing", "not_repository", "not_repository"]


def test_anchor_paths_makes_entries_and_hub_absolute_leaving_urls(tmp_path: Path) -> None:
    spec = BatchSpec(
        name="sweep",
        repos=("one", "/abs", "https://example.com/a.git", "http://example.com/b"),
        hub="hub",
    )

    anchored = make_paths_absolute(spec, tmp_path / "batch", tmp_path / "lists")

    assert anchored.repos == (
        str(tmp_path / "lists" / "one"),
        "/abs",
        "https://example.com/a.git",
        "http://example.com/b",
    )
    assert anchored.hub == str(tmp_path / "batch" / "hub")


def test_anchor_paths_anchors_relative_bases_at_the_working_directory(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    spec = BatchSpec(name="sweep", repos=("one",), hub="hub")

    anchored = make_paths_absolute(spec, Path("batch"), Path("lists"))

    assert anchored.repos == (str(Path.cwd() / "lists" / "one"),)
    assert anchored.hub == str(Path.cwd() / "batch" / "hub")


def test_anchor_path_anchors_a_relative_base_at_the_working_directory(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    assert make_path_absolute("repos.txt", Path("batch")) == Path.cwd() / "batch" / "repos.txt"


def test_anchor_paths_expands_a_tilde_in_an_entry(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    anchored = make_paths_absolute(BatchSpec(name="sweep", repos=("~/x",)), tmp_path, tmp_path)

    assert anchored.repos == (str(tmp_path / "x"),)


def test_anchor_paths_leaves_a_batch_without_a_hub_without_one(tmp_path: Path) -> None:
    assert make_paths_absolute(BatchSpec(name="sweep"), tmp_path, tmp_path).hub is None
