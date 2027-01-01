from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from orbit.agent.application.ports import Checkouts, TreeFailed
from orbit.agent.external.git_checkouts import GitCheckouts
from orbit.agent.external.git_mirror import GitMirror
from tests.git_repo import commit_file, git
from tests.habitat_fakes import FakeCheckouts

pytestmark = pytest.mark.usefixtures("git_identity")

MISSING = "0" * 40


@dataclass(frozen=True)
class Moving:
    """A checkout at ``path`` of ``checkouts``, made at ``base``, whose next commit ``land`` makes
    and returns, and whose commit ``read_head`` tells."""

    checkouts: Checkouts
    path: str
    base: str
    land: Callable[[], str]
    read_head: Callable[[], str]


async def fake_moving() -> Moving:
    checkouts = FakeCheckouts()
    checkouts.missing_commits = {MISSING}
    path = await checkouts.make("ws1", "c0ffee", "checkout-1")
    return Moving(checkouts, path, "c0ffee", lambda: "c0ffee2", lambda: checkouts.heads[path])


async def git_moving(repo: Path, state: Path) -> Moving:
    mirror = GitMirror(state, "ws1", str(repo))
    checkouts = GitCheckouts(state, lambda _: mirror)
    base = git(repo, "rev-parse", "HEAD")
    path = Path(await checkouts.make("ws1", base, "checkout-1"))

    def land() -> str:
        commit_file(repo, "landed.txt", "landed\n", "Land a task.")
        return git(repo, "rev-parse", "HEAD")

    return Moving(checkouts, str(path), base, land, lambda: git(path, "rev-parse", "HEAD"))


@pytest.fixture(params=["fake", "git"])
async def moving(request: pytest.FixtureRequest, repo: Path, state: Path) -> Moving:
    return await fake_moving() if request.param == "fake" else await git_moving(repo, state)


async def test_moving_a_checkout_puts_it_at_the_commit_a_landing_made(moving: Moving) -> None:
    landed = moving.land()

    await moving.checkouts.move(moving.path, landed)

    assert moving.read_head() == landed


async def test_moving_to_a_commit_the_mirror_lacks_leaves_the_checkout_where_it_was(
    moving: Moving,
) -> None:
    with pytest.raises(TreeFailed):
        await moving.checkouts.move(moving.path, MISSING)

    assert moving.read_head() == moving.base


async def test_moving_a_checkout_never_made_fails(moving: Moving) -> None:
    with pytest.raises(TreeFailed):
        await moving.checkouts.move(str(Path(moving.path).with_name("checkout-9")), moving.base)
