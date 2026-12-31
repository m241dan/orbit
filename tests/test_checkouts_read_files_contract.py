from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from orbit.agent.application.ports import Checkouts, CopyChanges, FilesTooLarge
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from tests.git_repo import git
from tests.habitat_fakes import CHECKOUTS, FakeCheckouts

pytestmark = pytest.mark.usefixtures("git_identity")

PROOF = "spec/bug-regression/test_parse.py"
OTHER = "notes.txt"
COMMITTED = "a.txt"


@dataclass(frozen=True)
class Copy:
    """A copy at ``path`` of ``checkouts``, made at commit ``base``, whose new files ``write``
    adds by path with their text."""

    checkouts: Checkouts
    path: str
    base: str
    write: Callable[[str, str], None]


def fake_copy() -> Copy:
    checkouts = FakeCheckouts()
    path = f"{CHECKOUTS}/ws1/copy-1"
    checkouts.copy_changes[path] = {}
    checkouts.commit_files = lambda commit: {COMMITTED: "one\n"} if commit == "c0ffee" else {}

    def write(name: str, text: str) -> None:
        checkouts.copy_changes[path][name] = text

    return Copy(checkouts, path, "c0ffee", write)


async def git_copy(repo: Path, state: Path) -> Copy:
    checkouts = GitCheckouts(state, lambda workspace_id: GitMirror(state, workspace_id, str(repo)))
    base = git(repo, "rev-parse", "HEAD")
    path = Path(await checkouts.make("ws1", base, "copy-1"))

    def write(name: str, text: str) -> None:
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)

    return Copy(checkouts, str(path), base, write)


@pytest.fixture(params=["fake", "git"])
async def copy(request: pytest.FixtureRequest, repo: Path, state: Path) -> Copy:
    return fake_copy() if request.param == "fake" else await git_copy(repo, state)


async def test_reading_files_gives_only_the_named_files_the_copy_changed(copy: Copy) -> None:
    copy.write(PROOF, "assert False\n")
    copy.write(OTHER, "other\n")

    read = await copy.checkouts.read_files(copy.path, copy.base, [PROOF, "spec/gone.py"], 100)

    assert read == CopyChanges(copy.base, {PROOF: "assert False\n"})


async def test_reading_a_directory_of_new_files_gives_none_of_them(copy: Copy) -> None:
    copy.write(PROOF, "assert False\n")
    copy.write("spec/bug-regression/deps/a.js", "a\n")
    copy.write("spec/bug-regression/deps/b/c.js", "c\n")

    read = await copy.checkouts.read_files(
        copy.path, copy.base, [PROOF, "spec/bug-regression/deps"], 100
    )

    assert read == CopyChanges(copy.base, {PROOF: "assert False\n"})


async def test_reading_no_files_gives_none(copy: Copy) -> None:
    copy.write(OTHER, "other\n")

    read = await copy.checkouts.read_files(copy.path, copy.base, [], 100)

    assert read == CopyChanges(copy.base, {})


async def test_files_past_the_cap_in_all_give_their_size(copy: Copy) -> None:
    copy.write(PROOF, "a" * 60)
    copy.write("spec/bug-regression/conftest.py", "b" * 50)

    read = await copy.checkouts.read_files(
        copy.path, copy.base, [PROOF, "spec/bug-regression/conftest.py"], 100
    )

    assert read == FilesTooLarge(110)


async def test_files_at_the_cap_are_read(copy: Copy) -> None:
    copy.write(PROOF, "a" * 100)

    read = await copy.checkouts.read_files(copy.path, copy.base, [PROOF], 100)

    assert read == CopyChanges(copy.base, {PROOF: "a" * 100})


async def test_reading_since_a_start_gives_the_named_files_the_copy_changed_since_it(
    copy: Copy,
) -> None:
    copy.write(PROOF, "assert False\n")
    copy.write(OTHER, "other\n")
    read = await copy.checkouts.read_files(copy.path, copy.base, [], 100)
    assert isinstance(read, CopyChanges)

    since = await copy.checkouts.read_files_since(
        copy.path, read.start, [PROOF, "spec/gone.py"], 100
    )

    assert since == CopyChanges(copy.base, {PROOF: "assert False\n"})


async def test_files_past_the_cap_read_since_a_start_give_their_size(copy: Copy) -> None:
    copy.write(PROOF, "a" * 60)
    copy.write(OTHER, "b" * 50)

    since = await copy.checkouts.read_files_since(copy.path, copy.base, [PROOF, OTHER], 100)

    assert since == FilesTooLarge(110)


async def test_reading_a_committed_file_gives_its_text_as_the_commit_has_it(copy: Copy) -> None:
    copy.write(COMMITTED, "changed\n")
    await copy.checkouts.read_files(copy.path, copy.base, [COMMITTED], 100)

    read = await copy.checkouts.read_committed_file(copy.path, copy.base, COMMITTED, 100)

    assert read == "one"


async def test_reading_a_file_the_commit_doesnt_hold_gives_none(copy: Copy) -> None:
    await copy.checkouts.read_files(copy.path, copy.base, [OTHER], 100)

    read = await copy.checkouts.read_committed_file(copy.path, copy.base, OTHER, 100)

    assert read is None


async def test_reading_a_committed_file_past_the_cap_gives_its_size(copy: Copy) -> None:
    await copy.checkouts.read_files(copy.path, copy.base, [COMMITTED], 100)

    read = await copy.checkouts.read_committed_file(copy.path, copy.base, COMMITTED, 3)

    assert read == FilesTooLarge(4)
