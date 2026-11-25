"""The rules every coder tree keeps on the files commits changed and on reading files at a
commit, checked on the fake the other tests use and on the real git tree alike, so that tests
built on the fake hold for the real one."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from orbit.agent.application.ports import CoderTree, TreeFailed
from orbit.agent.external.git_tree import GitCoderTree
from tests.agent_fakes import FakeTree
from tests.git_repo import commit_file, git

OLD = "src/x/external/auth.py"
NEW = "src/x/auth.py"
TEXTS = {
    "docs/index.md": "# The bundle\n\nIts root.\n",
    "docs/c d\u00e9.md": "---\ntype: concept\ntitle: \u00c9t\u00e9\n---\n\n\nBody \u2014 here.\n",
}
"""Files to commit, by path: with blank lines, non-ASCII text and a space in a name."""


@dataclass(frozen=True)
class Subject:
    """A ``tree`` under test, how to ``move`` a file in a commit of its own, which gives the
    commit before the move and the move's commit, and how to ``add`` files, their texts by
    path, in a commit of their own, which gives that commit."""

    tree: CoderTree
    move: Callable[[str, str], Awaitable[tuple[str, str]]]
    add: Callable[[Mapping[str, str]], Awaitable[str]]


def fake_subject() -> Subject:
    tree = FakeTree()

    async def move(old: str, new: str) -> tuple[str, str]:
        tree.move("c0", old, new)
        return "c0", "c1"

    async def add(texts: Mapping[str, str]) -> str:
        tree.files |= {("c1", path): text for path, text in texts.items()}
        return "c1"

    return Subject(tree, move, add)


def git_subject(repo: Path) -> Subject:
    async def move(old: str, new: str) -> tuple[str, str]:
        (repo / old).parent.mkdir(parents=True, exist_ok=True)
        commit_file(repo, old, "secret\n", "Add the file")
        start = git(repo, "rev-parse", "HEAD")
        git(repo, "mv", old, new)
        git(repo, "commit", "-q", "-m", "Move the file")
        return start, git(repo, "rev-parse", "HEAD")

    async def add(texts: Mapping[str, str]) -> str:
        for path, text in texts.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            commit_file(repo, path, text, f"Add {path}")
        return git(repo, "rev-parse", "HEAD")

    return Subject(GitCoderTree(str(repo)), move, add)


@pytest.fixture(params=["fake", "git"])
def subject(request: pytest.FixtureRequest, repo: Path) -> Subject:
    """Each coder tree in turn: the fake, and a real one over the throwaway ``repo``."""
    if request.param == "fake":
        return fake_subject()
    return git_subject(repo)


async def test_a_moved_file_changed_both_its_old_and_its_new_path(subject: Subject) -> None:
    start, end = await subject.move(OLD, NEW)
    assert sorted(await subject.tree.changed_files(start, end)) == [NEW, OLD]


async def test_read_files_gives_each_paths_text_at_the_commit_its_ends_stripped(
    subject: Subject,
) -> None:
    commit = await subject.add(TEXTS)
    read = await subject.tree.read_files(commit, list(TEXTS))
    assert read == {path: text.strip() for path, text in TEXTS.items()}


async def test_read_files_of_no_paths_gives_none(subject: Subject) -> None:
    commit = await subject.add(TEXTS)
    assert await subject.tree.read_files(commit, []) == {}


async def test_read_files_with_a_path_missing_at_the_commit_fails(subject: Subject) -> None:
    commit = await subject.add(TEXTS)
    with pytest.raises(TreeFailed, match="git cat-file failed"):
        await subject.tree.read_files(commit, ["docs/index.md", "docs/missing.md"])


async def test_read_files_at_an_unknown_commit_fails(subject: Subject) -> None:
    await subject.add(TEXTS)
    with pytest.raises(TreeFailed, match="git cat-file failed"):
        await subject.tree.read_files("0" * 40, ["docs/index.md"])
