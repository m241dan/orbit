from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path

import pytest

from orbit.agent.application.ports import CoderTree, TreeFailed
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.external.checkout_tree import CheckoutCoderTree
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from orbit.agent.external.git_tree import GitCoderTree
from tests.agent_fakes import FakeTree
from tests.git_repo import commit_file, git

pytestmark = pytest.mark.usefixtures("git_identity")


OLD = "src/x/external/auth.py"
NEW = "src/x/auth.py"
TEXTS = {
    "docs/index.md": "# The bundle\n\nIts root.\n",
    "docs/c d\u00e9.md": "---\ntype: concept\ntitle: \u00c9t\u00e9\n---\n\n\nBody \u2014 here.\n",
}


@dataclass(frozen=True)
class Subject:
    """A ``tree`` under test, how to ``move`` a file in a commit of its own, which gives the
    commit before the move and the move's commit, and how to ``add`` files, their texts by
    path, in a commit of their own, which gives that commit."""

    tree: CoderTree
    move: Callable[[str, str], Awaitable[tuple[str, str]]]
    add: Callable[[Mapping[str, str]], Awaitable[str]]


def add_patch(path: str, text: str) -> FilePatch:
    return FilePatch(path, path, "added", added=tuple(text.split("\n")[:-1]))


def fake_subject() -> Subject:
    tree = FakeTree()

    async def move(old: str, new: str) -> tuple[str, str]:
        tree.move("c0", old, new)
        tree.file_patches["c1"] = [FilePatch(old, new, "changed")]
        return "c0", "c1"

    async def add(texts: Mapping[str, str]) -> str:
        tree.files |= {("c1", path): text for path, text in texts.items()}
        tree.tracked["c1"] = [*tree.tracked.get("c1", []), *texts]
        tree.file_patches["c1"] = [add_patch(path, text) for path, text in texts.items()]
        return "c1"

    return Subject(tree, move, add)


def checkout_tree(repo: Path, state: Path) -> CheckoutCoderTree:
    mirror = GitMirror(state, "ws1", str(repo))
    checkouts = GitCheckouts(state, lambda _: mirror)
    return CheckoutCoderTree(GitCoderTree(str(repo)), mirror, checkouts, "ws1")


def git_subject(repo: Path, state: Path) -> Subject:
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
            (repo / path).write_text(text)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "Add the files")
        return git(repo, "rev-parse", "HEAD")

    return Subject(checkout_tree(repo, state), move, add)


@dataclass(frozen=True)
class Holder:
    """A ``tree`` under test, ready for a task with no work in it, how to ``change`` a file in
    it without committing, and how to ``commit`` a change in it with a whole message, the base
    lacking that commit."""

    tree: CoderTree
    change: Callable[[], Awaitable[None]]
    commit: Callable[[str], Awaitable[None]]


async def fake_holder() -> Holder:
    tree = FakeTree()
    tree.holding = False
    await tree.prepare(keep=False)

    async def change() -> None:
        tree.holding = True

    async def commit(message: str) -> None:
        await tree.commit(message)
        tree.holding = False

    return Holder(tree, change, commit)


async def git_holder(repo: Path, state: Path) -> Holder:
    tree = checkout_tree(repo, state)
    path = Path(await tree.prepare(keep=False))

    async def change() -> None:
        (path / "a.txt").write_text("changed\n")

    async def commit(message: str) -> None:
        (path / f"{len(message)}.txt").write_text(message)
        await tree.commit(message)

    return Holder(tree, change, commit)


@pytest.fixture(params=["fake", "git"])
async def holder(request: pytest.FixtureRequest, repo: Path, state: Path) -> Holder:
    if request.param == "fake":
        return await fake_holder()
    return await git_holder(repo, state)


@pytest.fixture(params=["fake", "git"])
def subject(request: pytest.FixtureRequest, repo: Path, state: Path) -> Subject:
    if request.param == "fake":
        return fake_subject()
    return git_subject(repo, state)


async def test_a_moved_file_changed_both_its_old_and_its_new_path(subject: Subject) -> None:
    start, end = await subject.move(OLD, NEW)
    assert sorted(await subject.tree.changed_files(start, end)) == [NEW, OLD]


async def test_a_moved_file_reads_as_one_patch_from_its_old_path_to_its_new_one(
    subject: Subject,
) -> None:
    _, end = await subject.move(OLD, NEW)
    assert await subject.tree.read_patches([end]) == [FilePatch(OLD, NEW, "changed")]


async def test_added_files_read_as_patches_adding_their_lines_under_their_paths(
    subject: Subject,
) -> None:
    commit = await subject.add(TEXTS)
    patches = await subject.tree.read_patches([commit])
    assert sorted(patches, key=attrgetter("new_path")) == [
        add_patch(path, text) for path, text in sorted(TEXTS.items())
    ]


async def test_reading_the_patches_of_no_commits_gives_none(subject: Subject) -> None:
    await subject.add(TEXTS)
    assert await subject.tree.read_patches([]) == []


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


async def test_blob_ids_name_every_tracked_file_each_its_own(subject: Subject) -> None:
    commit = await subject.add(TEXTS)
    blob_ids = await subject.tree.read_blob_ids(commit)
    assert set(blob_ids) == set(await subject.tree.tracked_files(commit)) >= set(TEXTS)
    assert len({blob_ids[path] for path in TEXTS}) == len(TEXTS)


async def test_find_tracked_gives_the_paths_tracked_and_leaves_out_the_rest(
    subject: Subject,
) -> None:
    commit = await subject.add(TEXTS)
    asked = {*TEXTS, "docs/missing.md", "untracked.md"}
    assert await subject.tree.find_tracked(commit, asked) == set(TEXTS)


async def test_find_tracked_takes_glob_characters_literally(subject: Subject) -> None:
    commit = await subject.add({"f1": "one\n", "x": "ex\n", "f*": "star\n"})
    asked = {"f*", "f?", "[x]", "*"}
    assert await subject.tree.find_tracked(commit, asked) == {"f*"}


async def test_find_tracked_finds_a_bracketed_name_as_itself(subject: Subject) -> None:
    commit = await subject.add({"[x]": "bracket\n", "x": "ex\n"})
    assert await subject.tree.find_tracked(commit, {"[x]", "[y]"}) == {"[x]"}


async def test_find_tracked_leaves_out_directories_and_paths_git_doesnt_list(
    subject: Subject,
) -> None:
    commit = await subject.add(TEXTS)
    asked = {"docs", "docs/", "./docs/index.md", "/docs/index.md", "../docs/index.md", "", "."}
    assert await subject.tree.find_tracked(commit, asked) == frozenset()


async def test_find_tracked_of_no_paths_is_empty(subject: Subject) -> None:
    commit = await subject.add(TEXTS)
    assert await subject.tree.find_tracked(commit, ()) == frozenset()


async def test_read_blobs_gives_the_tracked_files_texts_and_leaves_out_the_rest(
    subject: Subject,
) -> None:
    commit = await subject.add(TEXTS)
    asked = {*TEXTS, "docs/missing.md", "docs", "../docs/index.md"}
    read = await subject.tree.read_blobs(commit, asked)
    assert read == {path: text.strip() for path, text in TEXTS.items()}


async def test_read_blobs_takes_glob_characters_literally(subject: Subject) -> None:
    commit = await subject.add({"f1": "one\n", "f*": "star\n"})
    assert await subject.tree.read_blobs(commit, {"f*", "f?"}) == {"f*": "star"}


async def test_read_blobs_of_no_paths_gives_none(subject: Subject) -> None:
    commit = await subject.add(TEXTS)
    assert await subject.tree.read_blobs(commit, ()) == {}


MESSAGES = ("Add A\n\nOrbit task:\n\nAdd A.", "Add B\n\nOrbit task:\n\nAdd B.")


async def test_a_clean_tree_at_its_base_has_no_changes_or_commits(holder: Holder) -> None:
    tree = holder.tree
    assert not await tree.has_changes()
    assert await tree.list_commits(await tree.base_commit(), await tree.head()) == []


async def test_a_tree_with_a_change_not_committed_has_changes(holder: Holder) -> None:
    await holder.change()
    assert await holder.tree.has_changes()


async def test_a_tree_whose_changes_were_committed_has_none(holder: Holder) -> None:
    await holder.commit(MESSAGES[0])
    assert not await holder.tree.has_changes()


async def test_the_commits_beyond_the_base_carry_their_whole_messages(holder: Holder) -> None:
    tree = holder.tree
    for each in MESSAGES:
        await holder.commit(each)
    commits = await tree.list_commits(await tree.base_commit(), await tree.head())
    assert await tree.messages([commit.id for commit in commits]) == list(MESSAGES)


async def test_saving_the_work_gives_a_commit_past_the_head_and_leaves_the_changes(
    holder: Holder,
) -> None:
    tree = holder.tree
    await holder.change()

    saved = await tree.save_work("refs/orbit/appeals/A1")

    assert saved != await tree.head()
    assert await tree.has_changes()


async def test_saved_work_is_listed_under_its_ref_until_dropped(holder: Holder) -> None:
    tree = holder.tree
    await holder.change()
    await tree.save_work("refs/orbit/appeals/A1")
    await tree.save_work("refs/orbit/appeals/A2")

    listed = await tree.list_work_refs()
    await tree.drop_work("refs/orbit/appeals/A1")
    await tree.drop_work("refs/orbit/appeals/A1")

    assert listed == ["refs/orbit/appeals/A1", "refs/orbit/appeals/A2"]
    assert await tree.list_work_refs() == ["refs/orbit/appeals/A2"]
